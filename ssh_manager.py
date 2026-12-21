"""Interactive SSH support for the local Orange Pi dashboard.

The browser never talks SSH directly.  Paramiko opens one SSH connection to the
board; the board's SSH server gives each terminal tab its own channel/PTY.  The
frontend reads terminal bytes over an SSE stream and posts typed input back.
"""
from __future__ import annotations

import socket
import threading
import time
import uuid
from typing import Callable

import paramiko

MAX_BUFFER = 1024 * 1024


class SSHTerminalSession:
    """One interactive shell channel with a replayable output buffer."""

    def __init__(self, session_id: str, channel, title: str):
        self.id = session_id
        self.title = title
        self.created_at = time.time()
        self._channel = channel
        self._condition = threading.Condition()
        self._send_lock = threading.Lock()
        self._buffer = bytearray()
        self._base = 0
        self._pos = 0
        self._closed = False
        self._close_reason = ""
        try:
            self._channel.settimeout(0.2)
        except Exception:
            pass
        self._reader = threading.Thread(
            target=self._reader_loop, name=f"ssh-reader-{session_id[-6:]}", daemon=True
        )
        self._reader.start()

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    def _reader_loop(self) -> None:
        while True:
            with self._condition:
                if self._closed:
                    return
            try:
                data = self._channel.recv(8192)
            except (socket.timeout, TimeoutError):
                continue
            except Exception as exc:  # channel closed / transport lost
                self._mark_closed(str(exc))
                return
            if not data:
                self._mark_closed("远端 shell 已关闭")
                return
            self._append(data)

    def _append(self, data: bytes) -> None:
        with self._condition:
            self._buffer.extend(data)
            self._pos += len(data)
            if len(self._buffer) > MAX_BUFFER:
                drop = len(self._buffer) - MAX_BUFFER
                del self._buffer[:drop]
                self._base += drop
            self._condition.notify_all()

    def _mark_closed(self, reason: str) -> None:
        with self._condition:
            if not self._closed:
                self._close_reason = reason
            self._closed = True
            self._condition.notify_all()

    def read_from(self, cursor: int | None, timeout: float = 15.0):
        """Return (bytes, new_cursor, closed, close_reason)."""
        with self._condition:
            if cursor is None:
                cursor = self._base
            cursor = max(self._base, min(int(cursor), self._pos))
            if cursor == self._pos and not self._closed:
                self._condition.wait(timeout)
            if cursor < self._base:
                cursor = self._base
            data = bytes(self._buffer[cursor - self._base :])
            return data, self._pos, self._closed, self._close_reason

    def send(self, data: bytes) -> None:
        if not data:
            return
        if self.closed:
            raise RuntimeError("SSH 终端已关闭")
        with self._send_lock:
            self._channel.sendall(data)

    def resize(self, cols: int, rows: int) -> None:
        cols = max(20, min(int(cols), 400))
        rows = max(4, min(int(rows), 200))
        if self.closed:
            return
        self._channel.resize_pty(width=cols, height=rows)

    def close(self, reason: str = "已关闭") -> None:
        with self._condition:
            self._closed = True
            if not self._close_reason:
                self._close_reason = reason
            self._condition.notify_all()
        try:
            self._channel.close()
        except Exception:
            pass
        if self._reader.is_alive() and self._reader is not threading.current_thread():
            self._reader.join(timeout=1.0)


class SSHManager:
    def __init__(self, emit: Callable | None = None):
        self._emit = emit or (lambda *args, **kwargs: None)
        self._lock = threading.RLock()
        self._client: paramiko.SSHClient | None = None
        self._host: str = ""
        self._port: int = 22
        self._username: str = ""
        self._password: str = ""
        self._state: str = "disconnected"
        self._last_error: str | None = None
        self._connected_at: float | None = None
        self._sessions: dict[str, SSHTerminalSession] = {}
        self._session_seq = 0

    # ------------------------------------------------------------------ events
    def _emit_event(self, kind: str, text: str) -> None:
        try:
            self._emit(kind, text)
        except Exception:
            pass

    # --------------------------------------------------------------- transport
    def _transport_active_locked(self) -> bool:
        if self._client is None:
            return False
        transport = self._client.get_transport()
        return bool(transport is not None and transport.is_active())

    def _close_sessions_locked(self) -> None:
        sessions = list(self._sessions.values())
        self._sessions.clear()
        for session in sessions:
            try:
                session.close("SSH 连接关闭")
            except Exception:
                pass

    def _close_client_locked(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        self._password = ""

    def disconnect(self, reason: str = "SSH 已断开") -> None:
        with self._lock:
            had_connection = self._client is not None or bool(self._sessions)
            self._close_sessions_locked()
            self._close_client_locked()
            self._state = "disconnected"
            self._connected_at = None
            self._last_error = None
            if had_connection:
                self._emit_event("info", reason)

    def status(self) -> dict:
        with self._lock:
            if self._state == "connected" and not self._transport_active_locked():
                self._close_sessions_locked()
                self._close_client_locked()
                self._state = "error"
                self._connected_at = None
                self._last_error = "SSH 连接已断开"
                self._emit_event("warning", "SSH 连接已断开")
            return {
                "state": self._state,
                "host": self._host,
                "port": self._port,
                "username": self._username,
                "connected_at": self._connected_at,
                "last_error": self._last_error,
                "session_count": len(self._sessions),
                "has_password": bool(self._password),
            }

    def connected(self) -> bool:
        with self._lock:
            return self._state == "connected" and self._transport_active_locked()

    def connect(self, host: str, port: int, username: str, password: str) -> dict:
        host = str(host or "").strip()
        username = str(username or "").strip()
        if not host:
            raise ValueError("SSH 主机/IP 不能为空")
        if not username:
            raise ValueError("SSH 用户名不能为空")
        if not password:
            raise ValueError("SSH 密码不能为空")
        try:
            port = int(port or 22)
        except (TypeError, ValueError):
            raise ValueError("SSH 端口无效")
        if port < 1 or port > 65535:
            raise ValueError("SSH 端口无效")
        with self._lock:
            self._close_sessions_locked()
            self._close_client_locked()
            self._state = "connecting"
            self._last_error = None
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                client.connect(
                    hostname=host,
                    port=port,
                    username=username,
                    password=password,
                    timeout=10,
                    banner_timeout=10,
                    auth_timeout=10,
                    look_for_keys=False,
                    allow_agent=False,
                )
                transport = client.get_transport()
                if transport is not None:
                    transport.set_keepalive(30)
            except Exception as exc:
                try:
                    client.close()
                except Exception:
                    pass
                self._state = "error"
                self._last_error = str(exc)
                self._emit_event("error", f"SSH 连接失败：{username}@{host}:{port} - {exc}")
                raise RuntimeError(f"SSH 连接失败：{exc}") from exc
            self._client = client
            self._host = host
            self._port = port
            self._username = username
            self._state = "connected"
            self._last_error = None
            self._connected_at = time.time()
            # The established transport can open as many tabs as needed; do not
            # keep the password in process memory after the handshake succeeds.
            self._password = ""
            self._emit_event("info", f"SSH 已连接：{username}@{host}:{port}")
            return self.status()

    # ------------------------------------------------------------ shell tabs
    def open_session(self, cols: int = 120, rows: int = 32, title: str | None = None) -> dict:
        with self._lock:
            if self._state != "connected" or not self._transport_active_locked():
                raise RuntimeError("SSH 尚未连接或连接已断开")
            transport = self._client.get_transport()
            channel = transport.open_session()
            channel.get_pty(
                term="xterm-256color",
                width=max(20, min(int(cols or 120), 400)),
                height=max(4, min(int(rows or 32), 200)),
            )
            channel.invoke_shell()
            self._session_seq += 1
            session_id = f"ssh-{self._session_seq}-{uuid.uuid4().hex[:6]}"
            session_title = title or f"SSH {self._session_seq}"
            session = SSHTerminalSession(session_id, channel, session_title)
            self._sessions[session_id] = session
            self._emit_event("info", f"打开 SSH 终端：{session_title}")
            return {"ok": True, "session_id": session_id, "title": session_title}

    def get_session(self, session_id: str) -> SSHTerminalSession | None:
        with self._lock:
            return self._sessions.get(session_id)

    def close_session(self, session_id: str, reason: str = "终端已关闭") -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        session.close(reason)
        self._emit_event("info", f"关闭 SSH 终端：{session.title}")
        return True

    def send(self, session_id: str, data: bytes) -> None:
        session = self.get_session(session_id)
        if session is None:
            raise RuntimeError("SSH 终端不存在或已关闭")
        session.send(data)

    def resize(self, session_id: str, cols: int, rows: int) -> None:
        session = self.get_session(session_id)
        if session is None:
            raise RuntimeError("SSH 终端不存在或已关闭")
        session.resize(cols, rows)

    # ---------------------------------------------------------- exec helpers
    def open_exec_stream(self, command: str, timeout: float | None = None):
        """Open a long-lived exec channel on the existing SSH transport.

        Used by the camera stream: the remote command owns the channel until
        the board-side camera process exits or the channel is closed.
        """
        with self._lock:
            if self._state != "connected" or not self._transport_active_locked():
                raise RuntimeError("SSH 尚未连接或连接已断开")
            transport = self._client.get_transport()
        if transport is None:
            raise RuntimeError("SSH transport 不可用")
        channel = transport.open_session(timeout=10)
        channel.exec_command(command)
        if timeout is not None:
            channel.settimeout(timeout)
        return channel

    def run(self, command: str, timeout: float = 30.0) -> dict:
        """Run a non-interactive command on a separate SSH channel."""
        with self._lock:
            if self._state != "connected" or not self._transport_active_locked():
                raise RuntimeError("SSH 尚未连接或连接已断开")
            client = self._client
        start = time.perf_counter()
        stdin = stdout = stderr = None
        try:
            stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
            if stdout.channel is not None:
                stdout.channel.settimeout(timeout)
            out = stdout.read()
            err = stderr.read()
            code = stdout.channel.recv_exit_status() if stdout.channel is not None else None
            duration = int((time.perf_counter() - start) * 1000)
            self._emit_event("command", command)
            return {
                "ok": True,
                "command": command,
                "output": out.decode("utf-8", "replace"),
                "stderr": err.decode("utf-8", "replace"),
                "exit_code": code,
                "duration_ms": duration,
            }
        except Exception as exc:
            duration = int((time.perf_counter() - start) * 1000)
            return {"ok": False, "command": command, "error": str(exc), "duration_ms": duration}
        finally:
            for stream in (stdin, stdout, stderr):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
