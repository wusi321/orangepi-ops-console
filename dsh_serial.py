"""Serial console session for the Orange Pi AI Pro diagnostic dashboard.

Only depends on :mod:`pyserial` and the Python standard library.  The session
keeps a single TTY alive, turns off local echo, installs a private prompt and
uses per-command markers so command output can be separated reliably.
"""
from __future__ import annotations

import codecs
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import serial

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])")
PROMPT_RE = re.compile(r"(?m)^(?:\([^)]*\)\s*)?[^\n\r]*[#$] $")
PRIVATE_PROMPT_RE = re.compile(r"(?m)^__DSH_PROMPT__ \r?$")
LOGIN_RE = re.compile(r"(?i)login:\s*$")
PASSWORD_RE = re.compile(r"(?i)password:\s*$")


def clean_terminal(text: str) -> str:
    text = ANSI_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "")
    return text


@dataclass
class CommandResult:
    command: str
    output: str
    exit_code: int | None
    duration_ms: int
    timed_out: bool = False
    interrupted: bool = False

    def as_dict(self) -> dict:
        return {
            "command": self.command,
            "output": self.output,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "interrupted": self.interrupted,
        }


class SerialSession:
    """Thread-safe, auto-login serial console."""

    def __init__(
        self,
        port: str = "COM10",
        baud: int = 115200,
        username: str = "root",
        password: str = "",
        log_dir: str | Path = "logs",
        on_event: Callable[[dict], None] | None = None,
    ):
        self.port = port
        self.baud = baud
        self.username = username
        self._password = password
        self.log_dir = Path(log_dir)
        self.on_event = on_event

        self._serial: serial.Serial | None = None
        self._reader: threading.Thread | None = None
        self._connection_lock = threading.RLock()
        self._command_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._interrupt_lock = threading.Lock()
        self._interrupt_event = threading.Event()
        self._active_command_id: str | None = None
        self._condition = threading.Condition()
        self._buffer = ""
        self._max_buffer = 4 * 1024 * 1024
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._stop = threading.Event()
        self._raw_log_path: Path | None = None
        self._raw_log = None
        self._event_lock = threading.Lock()
        self._events: deque[dict] = deque(maxlen=8000)
        self._event_id = 0
        self._command_counter = 0
        self._last_rx = 0.0
        self.state = "disconnected"  # disconnected / connecting / connected / error
        self.last_error: str | None = None
        self.connected_at: float | None = None
        self.last_command: str | None = None
        self.last_prompt_at: float | None = None
        self._login_notes: list[str] = []

    # ------------------------------------------------------------------ events
    def emit(self, kind: str, text: str, **extra) -> None:
        with self._event_lock:
            self._event_id += 1
            event = {
                "id": self._event_id,
                "ts": time.time(),
                "kind": kind,
                "text": text,
                **extra,
            }
            self._events.append(event)
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass

    def events(self, after: int = 0) -> list[dict]:
        with self._event_lock:
            return [e for e in self._events if e["id"] > after]

    def recent_events(self, limit: int = 200) -> list[dict]:
        with self._event_lock:
            return list(self._events)[-limit:]

    def clear_events(self) -> None:
        with self._event_lock:
            self._events.clear()

    # ----------------------------------------------------------- low-level I/O
    def _set_state(self, state: str, error: str | None = None) -> None:
        self.state = state
        self.last_error = error
        if state == "connected":
            self.connected_at = time.time()
        self.emit("state", state, state=state, error=error)

    def _reader_loop(self) -> None:
        assert self._serial is not None
        while not self._stop.is_set():
            try:
                data = self._serial.read(4096)
            except Exception as exc:  # port removed / closed from another thread
                if not self._stop.is_set():
                    self._set_state("error", f"串口读取失败: {exc}")
                break
            if not data:
                continue
            text = self._decoder.decode(data)
            if not text:
                continue
            with self._condition:
                self._buffer += text
                if len(self._buffer) > self._max_buffer:
                    drop = len(self._buffer) - self._max_buffer
                    self._buffer = self._buffer[drop:]
                self._last_rx = time.time()
                self._condition.notify_all()
            if self._raw_log:
                try:
                    self._raw_log.write(text)
                    self._raw_log.flush()
                except Exception:
                    pass

    def _send(self, text: str) -> None:
        with self._write_lock:
            ser = self._serial
            if ser is None:
                raise RuntimeError("串口未打开")
            ser.write(text.encode("utf-8"))
            ser.flush()

    def _start_reader(self) -> None:
        self._stop.clear()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._reader = threading.Thread(
            target=self._reader_loop, name="serial-reader", daemon=True
        )
        self._reader.start()

    def _open_raw_log(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._raw_log_path = self.log_dir / f"serial-{stamp}.log"
        self._raw_log = self._raw_log_path.open("a", encoding="utf-8", errors="replace")

    def _close_raw_log(self) -> None:
        if self._raw_log:
            try:
                self._raw_log.close()
            finally:
                self._raw_log = None

    # --------------------------------------------------------------- buffer API
    def _clear_buffer(self) -> None:
        with self._condition:
            self._buffer = ""

    def _snapshot(self) -> str:
        with self._condition:
            return self._buffer

    def _wait_for_regex(self, pattern: re.Pattern, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                match = pattern.search(self._buffer)
                if match:
                    return match.group(0)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(min(remaining, 0.25))

    def _wait_for_clean_regex(self, pattern: re.Pattern, timeout: float):
        """Like _wait_for_regex, but ignores terminal escape sequences."""
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                match = pattern.search(clean_terminal(self._buffer))
                if match:
                    return match.group(0)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(min(remaining, 0.25))

    def _wait_for_any(self, patterns: Iterable[re.Pattern], timeout: float):
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                for pattern in patterns:
                    match = pattern.search(self._buffer)
                    if match:
                        return pattern, match
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None, None
                self._condition.wait(min(remaining, 0.25))

    # ------------------------------------------------------------------ connect
    def connect(self) -> None:
        with self._connection_lock:
            if self.state == "connected":
                return
            self._set_state("connecting")
            self._login_notes = []
            try:
                self._open_raw_log()
                self._serial = serial.Serial(
                    self.port,
                    self.baud,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=0.15,
                    write_timeout=3,
                    xonxoff=False,
                    rtscts=False,
                    dsrdtr=False,
                )
                # Make sure DTR/RTS are not holding the board in reset.
                try:
                    self._serial.dtr = False
                    self._serial.rts = False
                except Exception:
                    pass
                self._serial.reset_input_buffer()
                self._buffer = ""
                self._start_reader()
                self.emit("info", f"串口 {self.port} 已打开，开始识别登录状态")
                self._login()
                self._prepare_shell()
                self._set_state("connected")
                self.emit("info", "root 登录成功，串口控制台就绪")
            except Exception as exc:
                self.last_error = str(exc)
                self._set_state("error", str(exc))
                self._close_transport()
                raise

    def _login(self) -> None:
        """Walk the Linux getty login prompt, or adopt an existing shell."""
        self._clear_buffer()
        self._send("\r")
        deadline = time.monotonic() + 25
        sent_user = False
        sent_password = False
        logged_in = False

        while time.monotonic() < deadline:
            text = self._snapshot()
            clean = clean_terminal(text)

            # An already logged-in root shell (e.g. after a GUI reconnect).
            if not sent_user and not sent_password and (
                PROMPT_RE.search(clean) or PRIVATE_PROMPT_RE.search(clean)
            ):
                tail = clean[-400:].lower()
                if "login:" not in tail and "password:" not in tail:
                    logged_in = True
                    break

            if not sent_user and LOGIN_RE.search(clean):
                self.emit("info", "检测到 login 提示，发送用户名")
                self._send(self.username + "\r")
                sent_user = True
            elif not sent_password and PASSWORD_RE.search(clean):
                self.emit("info", "检测到 Password 提示，发送密码")
                self._send(self._password + "\r")
                sent_user = True
                sent_password = True

            if sent_user and sent_password and (
                PROMPT_RE.search(clean) or PRIVATE_PROMPT_RE.search(clean)
            ):
                # The password prompt itself is gone once the login banner and
                # shell prompt have been printed.
                tail = clean[-600:].lower()
                if "password:" not in tail:
                    logged_in = True
                    break
            with self._condition:
                self._condition.wait(0.2)

        if not logged_in:
            clean_tail = clean_terminal(self._snapshot())[-800:]
            raise RuntimeError(f"串口登录超时，最后输出: {clean_tail!r}")

    def _prepare_shell(self) -> None:
        self._clear_buffer()
        # The marker is produced through a split format string, so the echoed
        # command line itself can never look like a completed marker.
        cmd = (
            "set +o history; stty -echo; export PS1='__DSH_PROMPT__ '; "
            "export PAGER=cat SYSTEMD_PAGER=cat GIT_PAGER=cat MANPAGER=cat NMCLI_PAGER=cat; "
            "printf '\\n__DSH_%s__\\n' READY\r"
        )
        self._send(cmd)
        ready = re.compile(r"__DSH_READY__")
        prompt = re.compile(r"__DSH_PROMPT__ ")
        if self._wait_for_regex(ready, 12) is None:
            raise RuntimeError("无法初始化串口 shell 提示符")
        if self._wait_for_regex(prompt, 8) is None:
            raise RuntimeError("已登录但未出现私有 shell 提示符")
        self._clear_buffer()
        self.last_prompt_at = time.time()

    # --------------------------------------------------------------- command API
    def _ensure_connected(self) -> None:
        if self.state != "connected" or self._serial is None:
            raise RuntimeError("串口尚未连接")

    def run(self, command: str, timeout: float = 90, display: str | None = None) -> CommandResult:
        """Run one shell command and return its captured output.

        The shell's echo is disabled after connect, which lets the markers be
        located exactly.  The interactive shell protocol used here supports one
        physical shell line per call.  A pending command can be stopped with
        :meth:`interrupt`; the HTTP API uses that for the UI's interrupt button.

        ``display`` replaces the command text in events / status for commands
        that carry secrets (for example a WiFi password).
        """
        with self._command_lock:
            self._ensure_connected()
            command = command.rstrip("\r\n")
            event_command = display or command
            if not command.strip():
                return CommandResult(event_command, "", 0, 0)
            if "\n" in command or "\r" in command:
                raise ValueError("图形面板一次只执行一条单行命令")
            self.last_command = event_command
            self._command_counter += 1
            cid = f"{self._command_counter:05d}{uuid.uuid4().hex[:6]}"
            with self._interrupt_lock:
                self._active_command_id = cid
                self._interrupt_event.clear()
            try:
                return self._run_with_markers(command, timeout, cid, event_command)
            finally:
                with self._interrupt_lock:
                    if self._active_command_id == cid:
                        self._active_command_id = None
                        self._interrupt_event.clear()

    def interrupt(self) -> dict:
        """Request interruption of the currently executing shell command."""
        with self._interrupt_lock:
            active = self._active_command_id
            if not active:
                return {"ok": False, "error": "当前没有正在执行的终端命令"}
            self._interrupt_event.set()
            command = self.last_command
        try:
            self._send("\x03")
        except Exception as exc:
            return {"ok": False, "error": f"发送 Ctrl-C 失败：{exc}"}
        self.emit("warning", f"用户请求中断：{command}", command=command)
        return {"ok": True, "interrupted": True, "command": command, "message": "已发送 Ctrl-C"}

    def _run_with_markers(self, command: str, timeout: float, cid: str, event_command: str) -> CommandResult:
        begin_marker = f"__DSH_B_{cid}__"
        end_marker = f"__DSH_E_{cid}__"
        self._clear_buffer()
        # Keep this as ONE physical line: an interactive shell prints a prompt
        # between input lines, which would end up inside the captured block if
        # we fed begin / command / end as separate lines.  The brace group
        # preserves the command's exit code.
        payload = (
            "printf '\\n__DSH_%s_%s__\\n' 'B' "
            f"'{cid}'; {{ {command}; }}; __dsh_rc=$?; "
            "printf '\\n__DSH_%s_%s__ rc=%s\\n' 'E' "
            f"'{cid}' \"$__dsh_rc\"\r"
        )
        started = time.perf_counter()
        self.emit("command", event_command, command=event_command)
        self._send(payload)
        end_re = re.compile(re.escape(end_marker) + r" rc=(-?\d+)")
        deadline = time.monotonic() + timeout
        text = ""
        exit_code = None
        timed_out = False
        while True:
            snapshot = self._snapshot()
            end_match = end_re.search(snapshot)
            begin_match = re.search(re.escape(begin_marker), snapshot)
            if end_match and begin_match and end_match.start() > begin_match.end():
                text = snapshot[begin_match.end():end_match.start()]
                exit_code = int(end_match.group(1))
                break
            if self._interrupt_event.is_set():
                text = snapshot
                break
            if time.monotonic() >= deadline:
                timed_out = True
                text = snapshot
                break
            with self._condition:
                self._condition.wait(0.15)
        duration = int((time.perf_counter() - started) * 1000)

        if self._interrupt_event.is_set() and not timed_out and exit_code is None:
            self.emit("warning", f"命令被用户中断：{event_command}", command=event_command)
            # Give the shell a short window to print its private prompt.  If it
            # is still busy, send one more Ctrl-C; this method still returns so
            # the UI cannot remain locked forever.
            if self._wait_for_clean_regex(PRIVATE_PROMPT_RE, 4.0) is None:
                try:
                    self._send("\x03")
                except Exception:
                    pass
                self._wait_for_clean_regex(PRIVATE_PROMPT_RE, 3.0)
            time.sleep(0.2)
            final_snapshot = self._snapshot()
            begin_match = re.search(re.escape(begin_marker), final_snapshot)
            if begin_match:
                final_snapshot = final_snapshot[begin_match.end():]
            output = self._clean_output(final_snapshot)
            output = re.sub(r"(?m)^__DSH_PROMPT__.*$", "", output).strip()
            self._clear_buffer()
            self.last_prompt_at = time.time()
            self.emit("interrupt", event_command, command=event_command)
            return CommandResult(command, output, None, duration, False, True)

        if timed_out:
            self.emit("warning", f"命令超时（{timeout}s），发送 Ctrl-C: {event_command}")
            try:
                self._send("\x03")
            except Exception:
                pass
            # Give the shell a moment to settle.
            time.sleep(0.4)
            # Drain any partial output so it cannot pollute the next call.
            self._clear_buffer()
            output = self._clean_output(text)
            self.emit("timeout", event_command, command=event_command)
            return CommandResult(command, output, None, duration, True)
        output = self._clean_output(text)
        self.emit(
            "result",
            output[:2000],
            command=event_command,
            exit_code=exit_code,
            duration_ms=duration,
        )
        # Wait for the prompt, but never fail the command if it is slow.
        self.last_prompt_at = time.time()
        return CommandResult(command, output, exit_code, duration)

    @staticmethod
    def _clean_output(text: str) -> str:
        text = clean_terminal(text)
        # Markers occasionally leave one surrounding newline.
        return text.strip("\n")

    def power_action(self, action: str) -> dict:
        """Execute an approved power action.

        shutdown/reboot deliberately close the local serial transport right
        after the command is sent: the board will drop the console and there is
        no reliable end marker.  This method is only reachable through the
        operator-mode API.
        """
        specs = {
            "sync": ("sync", False),
            "cancel": ("shutdown -c", False),
            "poweroff": ("systemctl poweroff", True),
            "reboot": ("systemctl reboot", True),
        }
        if action not in specs:
            raise ValueError("unknown power action")
        command, closes = specs[action]
        with self._command_lock:
            self._ensure_connected()
            if not closes:
                result = self.run(command, timeout=30)
                return {
                    "ok": True,
                    "action": action,
                    "command": command,
                    "output": result.output,
                    "exit_code": result.exit_code,
                    "duration_ms": result.duration_ms,
                    "disconnected": False,
                }
            # Flush filesystem caches before asking systemd to power off.
            sync_result = self.run("sync", timeout=20)
            self.last_command = command
            self.emit("warning", f"电源操作：{command}")
            self._send(command + "\r")
            # Give systemd time to read and act on the command before the local
            # bridge is closed.  Do not send any cleanup text afterwards.
            time.sleep(1.0)
            with self._connection_lock:
                self._close_transport()
            self.connected_at = None
            self._set_state("disconnected")
            self.emit("info", f"已发送 {command}，串口会话已关闭")
            return {
                "ok": True,
                "action": action,
                "command": f"sync; {command}",
                "output": sync_result.output,
                "exit_code": sync_result.exit_code,
                "duration_ms": sync_result.duration_ms,
                "message": "电源命令已发送；串口连接已关闭",
                "disconnected": True,
            }

    def ping(self) -> bool:
        try:
            with self._command_lock:
                self._clear_buffer()
                self._send("printf '\\n__DSH_%s_%s__\\n' 'P' 'ING'\r")
                return self._wait_for_regex(re.compile(r"__DSH_P_ING__"), 5) is not None
        except Exception:
            return False

    # ---------------------------------------------------------------- disconnect
    def _close_transport(self) -> None:
        self._stop.set()
        ser = self._serial
        self._serial = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        if self._reader and self._reader.is_alive() and self._reader is not threading.current_thread():
            self._reader.join(timeout=1.5)
        self._close_raw_log()

    def disconnect(self) -> None:
        # Keep lock order consistent with run(): command lock first, then
        # connection lock.  This avoids a lock inversion with disconnect.
        with self._command_lock:
            with self._connection_lock:
                # If the GUI is closed while the board TTY is still logged in,
                # restore local echo and a normal-looking prompt so the next
                # MobaXterm/PuTTY session is usable.  This only touches the
                # current login shell; it does not modify persistent config.
                if self.state == "connected" and self._serial is not None:
                    try:
                        self._send(
                            "stty echo; export PS1='(base) \\u@\\h:\\w# '; "
                            "printf '\\n__DSH_RESTORE__\\n'\r"
                        )
                        self._wait_for_regex(re.compile(r"__DSH_RESTORE__"), 3.0)
                        time.sleep(0.15)
                    except Exception:
                        pass
                self._close_transport()
            self.connected_at = None
            if self.state != "disconnected":
                self._set_state("disconnected")
            self.emit("info", "串口已断开")

    def __enter__(self) -> "SerialSession":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()

    @property
    def raw_log_path(self) -> str | None:
        return str(self._raw_log_path) if self._raw_log_path else None

    def info(self) -> dict:
        return {
            "state": self.state,
            "port": self.port,
            "baud": self.baud,
            "username": self.username,
            "last_error": self.last_error,
            "connected_at": self.connected_at,
            "last_command": self.last_command,
            "raw_log": self.raw_log_path,
            "event_count": self._event_id,
        }
