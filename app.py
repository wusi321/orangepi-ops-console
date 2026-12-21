"""Local web dashboard for the Orange Pi AI Pro serial console.

Start with::

    python app.py

The server binds to 127.0.0.1 only.  Serial credentials are read from the
environment (BOARD_USER / BOARD_PASS / BOARD_PORT) and are never written to
the report or returned by an API.
"""
from __future__ import annotations

import argparse
import atexit
import base64
import binascii
import json
import logging
import os
import re
import shlex
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from serial.tools import list_ports

from diagnostics import Diagnostics
from dsh_serial import SerialSession
from ssh_manager import SSHManager
from camera_stream import CameraStreamManager

BASE = Path(__file__).resolve().parent
WEB_DIR = BASE / "web"
DATA_DIR = BASE / "data"
LOG_DIR = BASE / "logs"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler()],
)
log = logging.getLogger("orange-console")


def list_serial_ports() -> list[dict]:
    result = []
    for item in list_ports.comports():
        result.append(
            {
                "device": item.device,
                "name": item.name,
                "description": item.description,
                "manufacturer": item.manufacturer,
                "hwid": item.hwid,
                "vid": item.vid,
                "pid": item.pid,
                "serial_number": item.serial_number,
            }
        )
    result.sort(key=lambda x: x["device"])
    return result


def guess_board_port() -> str:
    ports = list_serial_ports()
    for p in ports:
        blob = " ".join(str(p.get(k) or "") for k in ("description", "manufacturer", "hwid"))
        if re.search(r"CH343|CH340|CP210|FT232|USB Serial|USB-Enhanced", blob, re.I):
            return p["device"]
    return ports[0]["device"] if ports else "COM10"


# High-risk mutations are blocked from the browser terminal.  The dashboard
# labels itself read-only; this is a guard rail, not a security boundary.
DENY_PATTERNS = [
    (r"\b(reboot|poweroff|shutdown|halt)\b", "重启/关机"),
    (r"\binit\s+[0-6]\b", "切换运行级别"),
    (r"\bsystemctl\s+(start|stop|restart|reload|enable|disable|mask|unmask|reset-failed|daemon-reload)\b", "修改 systemd 服务"),
    (r"\bservice\s+\S+\s+(start|stop|restart|reload)\b", "修改系统服务"),
    (r"\bapt(?:-get)?\s+(install|remove|purge|upgrade|dist-upgrade|full-upgrade|autoremove|autoclean|clean|update|build-dep)\b", "修改软件包或刷新 apt 状态"),
    (r"\bapt\s+(install|remove|purge|upgrade|dist-upgrade|full-upgrade|autoremove|update)\b", "修改软件包或刷新 apt 状态"),
    (r"\b(dpkg|aptitude)\b.*(--install|-i\b|--remove|-r\b|--purge|--configure)\b", "修改软件包数据库"),
    (r"\brm\s+", "删除文件"),
    (r"\brmdir\s+", "删除目录"),
    (r"\bmv\s+", "移动/覆盖文件"),
    (r"\bcp\s+", "复制/覆盖文件"),
    (r"\binstall\s+", "写入文件"),
    (r"\bdd\s+", "块设备写入"),
    (r"\bmkfs", "格式化"),
    (r"\b(fdisk|parted|sfdisk|wipefs)\b", "修改分区"),
    (r"\b(mount|umount|swapon|swapoff)\b", "挂载或交换区操作"),
    (r"\b(chmod|chown|chgrp|useradd|usermod|userdel|passwd|visudo)\b", "修改权限/用户"),
    (r"\b(modprobe|insmod|rmmod|depmod)\b", "加载/卸载内核模块"),
    (r"\bnpu-smi\s+(set|reset)\b", "修改或重置 NPU"),
    (r"\b(tee|truncate|touch|mkdir|ln)\b", "写入文件"),
    (r"\b(sed)\b[^\n;|&]*-i\b", "原地修改文件"),
    (r"\b(wget)\b", "下载并写入文件"),
    (r"\b(curl)\b[^\n;|&]*(\s-o\s|\s-O\b|--output\b)", "下载并写入文件"),
    (r"\b(kill|pkill|killall)\b", "终止进程"),
    (r"\b(iptables|nft)\b", "修改防火墙"),
    (r"\bip\s+(addr|link|route)\s+(add|del|set|flush|change|replace)\b", "修改网络配置"),
    (r"\bnmcli\s+(connection\s+)?(up|down|modify|delete|add)\b", "修改网络连接"),
    (r"\bnetplan\s+apply\b", "应用网络配置"),
    (r"\bfind\b[^\n;|&]*-delete\b", "删除文件"),
    (r"\b(su|sudo)\b", "提权切换"),
]
REDIRECT_RE = re.compile(r">>?")


def validate_command(command: str) -> str | None:
    if not command.strip():
        return "命令为空"
    if len(command) > 1000:
        return "命令过长（上限 1000 字符）"
    if "\n" in command or "\r" in command:
        return "当前界面一次只允许一行命令"
    for pattern, reason in DENY_PATTERNS:
        if re.search(pattern, command, re.I):
            return f"已拦截高风险操作：{reason}。该面板当前为只读诊断模式。"
    scrubbed = re.sub(r"\d?>&\d", "", command)
    scrubbed = re.sub(r">\s*/dev/null", "", scrubbed)
    if REDIRECT_RE.search(scrubbed):
        return "已拦截文件重定向。该面板当前为只读诊断模式。"
    return None


class AppState:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.port = args.port
        self.host = args.host
        self.read_only = True
        self.default_port = args.board_port or os.environ.get("BOARD_PORT") or guess_board_port()
        self.default_baud = int(args.baud or os.environ.get("BOARD_BAUD") or 115200)
        self.default_user = os.environ.get("BOARD_USER") or "root"
        self.default_password = os.environ.get("BOARD_PASS") or ""
        self.session = SerialSession(
            port=self.default_port,
            baud=self.default_baud,
            username=self.default_user,
            password=self.default_password,
            log_dir=LOG_DIR,
        )
        self.ssh_manager = SSHManager(emit=self.session.emit)
        self.camera_manager = CameraStreamManager(self.ssh_manager, emit=self.session.emit)
        self.connect_lock = threading.Lock()
        self.report_lock = threading.Lock()
        self.state_lock = threading.RLock()
        self.collecting = False
        self.progress = {"label": "", "index": 0, "total": 0}
        self.report_error: str | None = None
        self.report_version = 0
        self.report = self._load_report()
        self.report_loaded_from = "cache" if self.report else None
        self.auto_report_pending = False
        self.last_server_event = time.time()

    def _load_report(self):
        path = DATA_DIR / "report.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            log.exception("failed to load cached report")
            return None

    def _save_report(self, report: dict) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DATA_DIR / "report.json.tmp"
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(DATA_DIR / "report.json")

    def status(self) -> dict:
        session_info = self.session.info()
        session_info["has_password"] = bool(self.session._password)
        report = self.report
        return {
            "server_time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "read_only": self.read_only,
            "mode": "readonly" if self.read_only else "operator",
            "session": session_info,
            "ssh": self.ssh_manager.status(),
            "camera": self.camera_manager.status(),
            "collecting": self.collecting,
            "progress": self.progress,
            "report_error": self.report_error,
            "report_version": self.report_version,
            "report": {
                "ready": report is not None,
                "generated_at": report.get("generated_at") if report else None,
                "summary": report.get("summary") if report else None,
                "duration_ms": report.get("duration_ms") if report else None,
                "host": report.get("host", {}).get("hostname") if report else None,
            },
            "ports": self._get_ports(),
        }

    def _get_ports(self):
        try:
            return list_serial_ports()
        except Exception:
            return []

    def connect(self, port=None, baud=None, username=None, password=None, collect=True) -> dict:
        with self.connect_lock:
            if self.session.state == "connected" and self.session.port == (port or self.default_port):
                if collect:
                    self.refresh_report_async()
                return self.status()
            if self.session.state == "connected":
                self.session.disconnect()
            self.session.port = port or self.default_port
            self.session.baud = int(baud or self.default_baud)
            self.session.username = username or self.default_user
            if password:
                self.session._password = password
            if not self.session._password:
                raise ValueError("未提供密码。请在连接面板输入密码，或通过 BOARD_PASS 环境变量启动。")
            self.session.connect()
            self.default_port = self.session.port
            self.default_baud = self.session.baud
            self.default_user = self.session.username
            if collect:
                self.refresh_report_async()
            return self.status()

    def disconnect(self) -> dict:
        self.session.disconnect()
        return self.status()

    def ssh_connect(self, host: str, port, username: str, password: str) -> dict:
        if self.read_only:
            raise ValueError("请先切换到管理员模式后再使用 SSH 交互终端")
        self.camera_manager.stop()
        self.ssh_manager.connect(host, port, username, password)
        return self.status()

    def ssh_disconnect(self) -> dict:
        self.camera_manager.stop()
        self.ssh_manager.disconnect("SSH 连接已断开")
        return self.status()

    def camera_start(self, fps=15) -> dict:
        if self.read_only:
            return {
                "ok": False,
                "error": "请先切换到管理员模式，再启动摄像头实时流",
                "camera": self.camera_manager.status(),
            }
        if not self.ssh_manager.connected():
            return {
                "ok": False,
                "error": "请先在左侧「SSH 登录」中连接板卡，再启动摄像头",
                "camera": self.camera_manager.status(),
            }
        try:
            camera = self.camera_manager.start(fps=fps)
            return {"ok": camera.get("state") in ("streaming", "starting"), "camera": camera}
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "camera": self.camera_manager.status(),
            }

    def camera_stop(self) -> dict:
        try:
            camera = self.camera_manager.stop()
            return {"ok": True, "camera": camera}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "camera": self.camera_manager.status()}

    def ssh_open_tab(self, cols=120, rows=32, title=None) -> dict:
        if self.read_only:
            return {"ok": False, "error": "请先切换到管理员模式后再打开 SSH 终端"}
        try:
            return self.ssh_manager.open_session(cols=cols, rows=rows, title=title)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def ssh_close_tab(self, session_id: str) -> dict:
        return {
            "ok": self.ssh_manager.close_session(str(session_id or ""), "终端标签已关闭")
        }

    def ssh_input(self, session_id: str, data_base64: str) -> dict:
        if self.read_only:
            return {"ok": False, "error": "只读模式已关闭 SSH 交互终端"}
        try:
            raw = base64.b64decode(str(data_base64 or ""), validate=True)
        except (binascii.Error, ValueError):
            return {"ok": False, "error": "SSH 输入数据编码无效"}
        if len(raw) > 64 * 1024:
            return {"ok": False, "error": "单次 SSH 输入过长"}
        try:
            self.ssh_manager.send(str(session_id or ""), raw)
            return {"ok": True, "bytes": len(raw)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def ssh_resize(self, session_id: str, cols, rows) -> dict:
        try:
            self.ssh_manager.resize(str(session_id or ""), int(cols), int(rows))
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------- fan / wifi
    def _run_fixed_command(self, command: str, timeout: float = 30.0) -> dict:
        if self.collecting:
            raise RuntimeError("只读巡检正在进行，请稍候")
        if self.session.state == "connected":
            result = self.session.run(command, timeout=timeout)
            return {
                "transport": "serial",
                "output": result.output,
                "exit_code": result.exit_code,
                "duration_ms": result.duration_ms,
            }
        if self.ssh_manager.connected():
            result = self.ssh_manager.run(command, timeout=timeout)
            if not result.get("ok"):
                raise RuntimeError(result.get("error") or "SSH 命令执行失败")
            return {
                "transport": "ssh",
                "output": result.get("output") or "",
                "exit_code": result.get("exit_code"),
                "duration_ms": result.get("duration_ms"),
            }
        raise RuntimeError("串口和 SSH 均未连接，无法执行外设命令")

    @staticmethod
    def _parse_fan_state(output: str) -> tuple[str | None, int | None]:
        mode_match = re.search(r"pwm-mode\s*:\s*([A-Za-z_-]+)", output, re.I)
        duty_match = re.search(r"pwm-duty-ratio[^\r\n:]*:\s*(\d+)", output, re.I)
        return (
            mode_match.group(1).lower() if mode_match else None,
            int(duty_match.group(1)) if duty_match else None,
        )

    def fan_query(self) -> dict:
        try:
            result = self._run_fixed_command(
                "npu-smi info -t pwm-mode; npu-smi info -t pwm-duty-ratio", timeout=40
            )
            mode, duty = self._parse_fan_state(result["output"])
            return {
                "ok": mode is not None,
                "mode": mode,
                "duty": duty,
                "transport": result["transport"],
                "output": result["output"],
                "error": None if mode is not None else "无法解析风扇 PWM 状态",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def fan_set_mode(self, mode: int) -> dict:
        if self.read_only:
            return {"ok": False, "error": "请先切换到管理员模式后再修改风扇 PWM"}
        if mode not in (0, 1):
            return {"ok": False, "error": "PWM 模式只能是 0（手动）或 1（自动）"}
        try:
            command = f"npu-smi set -t pwm-mode -d {mode}"
            result = self._run_fixed_command(command, timeout=40)
            state = self.fan_query()
            state["set_output"] = result["output"]
            state["set_exit_code"] = result["exit_code"]
            return state
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def fan_set_duty(self, duty: int) -> dict:
        if self.read_only:
            return {"ok": False, "error": "请先切换到管理员模式后再修改风扇占空比"}
        try:
            duty = int(duty)
        except (TypeError, ValueError):
            return {"ok": False, "error": "占空比必须是 0–100 的整数"}
        if duty < 0 or duty > 100:
            return {"ok": False, "error": "占空比必须在 0–100 之间"}
        state = self.fan_query()
        if not state.get("ok"):
            return state
        if state.get("mode") != "manual":
            return {"ok": False, "error": "当前不是手动 PWM 模式，请先切换为手动模式"}
        try:
            command = f"npu-smi set -t pwm-duty-ratio -d {duty}"
            result = self._run_fixed_command(command, timeout=40)
            state = self.fan_query()
            state["set_output"] = result["output"]
            state["set_exit_code"] = result["exit_code"]
            return state
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def _nmcli_fields(line: str) -> list[str]:
        fields: list[str] = []
        buf: list[str] = []
        escaped = False
        for char in line:
            if escaped:
                buf.append(char)
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == ":":
                fields.append("".join(buf))
                buf = []
            else:
                buf.append(char)
        if escaped:
            buf.append("\\")
        fields.append("".join(buf))
        return fields

    def wifi_scan(self) -> dict:
        if self.collecting:
            return {"ok": False, "error": "只读巡检正在进行，请稍候"}
        if self.session.state != "connected":
            return {"ok": False, "error": "WiFi 扫描需要串口连接（SSH 不用于此面板）"}
        try:
            result = self.session.run(
                "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list --rescan yes",
                timeout=60,
            )
            networks: dict[str, dict] = {}
            for line in result.output.splitlines():
                fields = self._nmcli_fields(line)
                if len(fields) < 4:
                    continue
                in_use, ssid, signal_raw, security = fields[:4]
                ssid = ssid.strip()
                if not ssid:
                    continue
                try:
                    signal = int(signal_raw or 0)
                except ValueError:
                    signal = 0
                security = (security or "").strip()
                open_network = security in ("", "--", "none")
                current = in_use.strip() == "*"
                existing = networks.get(ssid)
                if existing is None or signal > existing["signal"]:
                    networks[ssid] = {
                        "ssid": ssid,
                        "signal": signal,
                        "security": security or "--",
                        "open": open_network,
                        "active": current or bool(existing and existing.get("active")),
                    }
                else:
                    if current:
                        existing["active"] = True
            items = sorted(
                networks.values(), key=lambda item: (not item["active"], -item["signal"], item["ssid"])
            )
            active = next((item["ssid"] for item in items if item["active"]), None)
            return {
                "ok": True,
                "networks": items,
                "current": active,
                "output": result.output,
                "exit_code": result.exit_code,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def wifi_connect(self, ssid: str, password: str) -> dict:
        if self.read_only:
            return {"ok": False, "error": "请先切换到管理员模式后再连接 WiFi"}
        if self.collecting:
            return {"ok": False, "error": "只读巡检正在进行，请稍候"}
        if self.session.state != "connected":
            return {"ok": False, "error": "WiFi 连接需要串口连接（SSH 不用于此面板）"}
        ssid = str(ssid or "")
        password = str(password or "")
        if not ssid:
            return {"ok": False, "error": "请选择要连接的 WiFi"}
        if "\n" in ssid or "\r" in ssid or "\n" in password or "\r" in password:
            return {"ok": False, "error": "SSID 或密码不能包含换行"}
        quoted_ssid = shlex.quote(ssid)
        if password:
            command = (
                f"nmcli device wifi connect {quoted_ssid} "
                f"password {shlex.quote(password)} ifname wlan0"
            )
            display = f"nmcli device wifi connect {quoted_ssid} password '***' ifname wlan0"
        else:
            command = f"nmcli device wifi connect {quoted_ssid} ifname wlan0"
            display = command
        try:
            result = self.session.run(command, timeout=90, display=display)
            return {
                "ok": result.exit_code == 0,
                "ssid": ssid,
                "output": result.output,
                "exit_code": result.exit_code,
                "duration_ms": result.duration_ms,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def refresh_report_async(self) -> None:
        with self.state_lock:
            if self.collecting:
                return
            self.collecting = True
            self.report_error = None
            self.progress = {"label": "启动巡检", "index": 0, "total": 23}
        threading.Thread(target=self._collect_worker, name="report-collector", daemon=True).start()

    def _collect_worker(self) -> None:
        with self.report_lock:
            try:
                if self.session.state != "connected":
                    raise RuntimeError("串口尚未连接")
                log.info("starting read-only board inspection")

                def progress(label, index, total):
                    with self.state_lock:
                        if index > total:
                            total = 23
                        self.progress = {"label": label, "index": index, "total": total}

                report = Diagnostics(
                    self.session, raw_dir=DATA_DIR, progress=progress
                ).collect()
                self._save_report(report)
                with self.state_lock:
                    self.report = report
                    self.report_loaded_from = "live"
                    self.report_version += 1
                    self.progress = {"label": "巡检完成", "index": 23, "total": 23}
                log.info(
                    "inspection finished in %.1fs (%s findings)",
                    report["duration_ms"] / 1000,
                    len(report["findings"]),
                )
            except Exception as exc:
                log.exception("inspection failed")
                with self.state_lock:
                    self.report_error = str(exc)
            finally:
                with self.state_lock:
                    self.collecting = False

    def set_mode(self, mode: str, confirm: bool = False) -> dict:
        if mode not in ("readonly", "operator"):
            raise ValueError("未知操作模式")
        if mode == "operator" and not confirm:
            raise ValueError("切换到管理员模式需要明确确认")
        if mode == "readonly" and not self.read_only:
            # A native SSH shell cannot be restricted by the serial command
            # filter.  Leave no interactive root shell behind when locking the
            # console back to read-only.
            self.camera_manager.stop()
            self.ssh_manager.disconnect("已切回只读模式，SSH 交互终端已关闭")
        self.read_only = mode == "readonly"
        label = "只读巡检" if self.read_only else "管理员终端"
        self.session.emit("info", f"操作模式切换为：{label}")
        log.info("operation mode -> %s", "readonly" if self.read_only else "operator")
        return self.status()

    def run_command(self, command: str) -> dict:
        if self.collecting:
            return {"ok": False, "error": "只读巡检正在进行，请稍后再执行命令"}
        if self.session.state != "connected":
            return {"ok": False, "error": "串口尚未连接"}
        if self.read_only:
            reason = validate_command(command)
            if reason:
                return {"ok": False, "blocked": True, "error": reason}
            timeout = 90
        else:
            if not command.strip():
                return {"ok": False, "error": "命令为空"}
            if len(command) > 3000:
                return {"ok": False, "error": "管理员模式命令过长（上限 3000 字符）"}
            if "\n" in command or "\r" in command:
                return {"ok": False, "error": "当前操作台一次只执行一条单行 shell 命令"}
            timeout = 300
        try:
            result = self.session.run(command, timeout=timeout)
            return {
                "ok": True,
                "command": command,
                "output": result.output,
                "exit_code": result.exit_code,
                "duration_ms": result.duration_ms,
                "timed_out": result.timed_out,
                "interrupted": result.interrupted,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def interrupt_command(self) -> dict:
        if self.collecting:
            return {"ok": False, "error": "只读巡检正在进行，不能中断终端命令"}
        return self.session.interrupt()

    def power_action(self, action: str, confirm: bool = False) -> dict:
        specs = {
            "sync": ("sync", False),
            "cancel": ("shutdown -c", False),
            "poweroff": ("systemctl poweroff", True),
            "reboot": ("systemctl reboot", True),
        }
        if action not in specs:
            return {"ok": False, "error": "未知电源操作"}
        if self.read_only:
            return {"ok": False, "error": "请先切换到管理员模式后再执行电源操作"}
        if self.collecting:
            return {"ok": False, "error": "只读巡检正在进行，请稍后再执行电源操作"}
        if self.session.state != "connected":
            return {"ok": False, "error": "串口尚未连接"}
        _, needs_confirm = specs[action]
        if needs_confirm and not confirm:
            return {"ok": False, "error": "关机/重启需要二次确认"}
        try:
            result = self.session.power_action(action)
            result["action"] = action
            return result
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


class Handler(BaseHTTPRequestHandler):
    server_version = "OrangePiConsole/1.0"

    @property
    def app(self) -> AppState:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quiet request log
        log.debug("http " + fmt, *args)

    def _send(self, body: bytes, status: int = 200, content_type: str = "application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"), status=status)

    def _file(self, path: Path):
        if not path.exists() or not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        suffix = path.suffix.lower()
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }.get(suffix, "application/octet-stream")
        self._send(path.read_bytes(), content_type=content_type)

    def _ssh_stream(self, session_id: str) -> None:
        manager = self.app.ssh_manager
        session = manager.get_session(session_id)
        if session is None:
            self._json({"error": "SSH 终端不存在或已关闭"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        cursor = 0
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                data, cursor, closed, reason = session.read_from(cursor, 15.0)
                if data:
                    for offset in range(0, len(data), 8192):
                        chunk = base64.b64encode(data[offset:offset + 8192]).decode("ascii")
                        self.wfile.write(f"event: output\ndata: {chunk}\n\n".encode("ascii"))
                    self.wfile.flush()
                if closed:
                    payload = json.dumps({"reason": reason or "closed"}, ensure_ascii=False)
                    self.wfile.write(f"event: closed\ndata: {payload}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    break
                if not data:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        except Exception as exc:
            log.warning("SSH stream failed: %s", exc)
        finally:
            manager.close_session(session_id, "SSE 连接已断开")

    def _camera_frame(self) -> None:
        frame, _seq, _state = self.app.camera_manager.latest_frame()
        if not frame:
            self._json({"error": "摄像头尚未产生画面"}, 404)
            return
        self._send(frame, content_type="image/jpeg")

    def _camera_stream(self) -> None:
        manager = self.app.camera_manager
        snapshot = manager.status()
        if not snapshot.get("active"):
            self._json({"error": "摄像头实时流未启动"}, 503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        last_seq = 0
        try:
            while True:
                frame, seq, state, _error = manager.wait_frame(last_seq, 5.0)
                if frame and seq != last_seq:
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                        + frame
                        + b"\r\n"
                    )
                    self.wfile.flush()
                    last_seq = seq
                    continue
                if state not in ("starting", "streaming"):
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        except Exception as exc:
            log.warning("camera MJPEG stream failed: %s", exc)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 256 * 1024:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/":
                self._file(WEB_DIR / "index.html")
            elif path.startswith("/static/"):
                rel = path[len("/static/"):]
                candidate = (WEB_DIR / rel).resolve()
                if WEB_DIR.resolve() not in candidate.parents:
                    self._json({"error": "invalid path"}, 403)
                    return
                self._file(candidate)
            elif path == "/api/ssh/stream":
                session_id = (query.get("session") or [""])[0]
                self._ssh_stream(session_id)
                return
            elif path == "/api/camera/stream":
                self._camera_stream()
                return
            elif path == "/api/camera/frame.jpg":
                self._camera_frame()
                return
            elif path == "/api/camera/status":
                self._json(self.app.camera_manager.status())
            elif path == "/api/status":
                self._json(self.app.status())
            elif path == "/api/report":
                if self.app.report is None:
                    self._json({"error": "报告尚未生成"}, 404)
                else:
                    self._json(self.app.report)
            elif path == "/api/ports":
                self._json({"ports": self.app._get_ports()})
            elif path == "/api/events":
                after = int((query.get("after") or ["0"])[0] or 0)
                self._json({"events": self.app.session.events(after)})
            elif path == "/api/session":
                self._json(self.app.session.info())
            elif path in ("/favicon.ico", "/apple-touch-icon.png"):
                self.send_response(204)
                self.end_headers()
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:
            log.exception("GET %s failed", path)
            self._json({"error": str(exc)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            if path == "/api/connect":
                try:
                    status = self.app.connect(
                        port=body.get("port"),
                        baud=body.get("baud"),
                        username=body.get("username"),
                        password=body.get("password"),
                        collect=body.get("collect", True),
                    )
                    self._json(status)
                except Exception as exc:
                    self._json({"error": str(exc), "status": self.app.status()}, 502)
            elif path == "/api/disconnect":
                self._json(self.app.disconnect())
            elif path == "/api/report/refresh":
                if self.app.session.state != "connected":
                    self._json({"error": "串口尚未连接，无法开始巡检"}, 409)
                else:
                    self.app.refresh_report_async()
                    self._json(self.app.status())
            elif path == "/api/mode":
                try:
                    self._json(
                        self.app.set_mode(
                            str(body.get("mode", "")), bool(body.get("confirm", False))
                        )
                    )
                except ValueError as exc:
                    self._json({"error": str(exc)}, 400)
            elif path == "/api/power":
                self._json(
                    self.app.power_action(
                        str(body.get("action", "")), bool(body.get("confirm", False))
                    )
                )
            elif path == "/api/command":
                command = str(body.get("command", ""))
                self._json(self.app.run_command(command))
            elif path == "/api/interrupt":
                self._json(self.app.interrupt_command())
            elif path == "/api/ssh/connect":
                try:
                    self._json(
                        self.app.ssh_connect(
                            host=body.get("host", ""),
                            port=body.get("port", 22),
                            username=body.get("username", ""),
                            password=body.get("password", ""),
                        )
                    )
                except ValueError as exc:
                    self._json({"error": str(exc), "status": self.app.status()}, 400)
                except Exception as exc:
                    self._json({"error": str(exc), "status": self.app.status()}, 502)
            elif path == "/api/ssh/disconnect":
                self._json(self.app.ssh_disconnect())
            elif path == "/api/ssh/tabs":
                self._json(
                    self.app.ssh_open_tab(
                        cols=body.get("cols", 120),
                        rows=body.get("rows", 32),
                        title=body.get("title"),
                    )
                )
            elif path == "/api/ssh/close":
                self._json(self.app.ssh_close_tab(str(body.get("session", ""))))
            elif path == "/api/ssh/input":
                self._json(
                    self.app.ssh_input(
                        str(body.get("session", "")), str(body.get("data", ""))
                    )
                )
            elif path == "/api/ssh/resize":
                self._json(
                    self.app.ssh_resize(
                        str(body.get("session", "")),
                        body.get("cols", 120),
                        body.get("rows", 32),
                    )
                )
            elif path == "/api/camera/start":
                self._json(self.app.camera_start(body.get("fps", 15)))
            elif path == "/api/camera/stop":
                self._json(self.app.camera_stop())
            elif path == "/api/fan/query":
                self._json(self.app.fan_query())
            elif path == "/api/fan/mode":
                self._json(self.app.fan_set_mode(body.get("mode", -1)))
            elif path == "/api/fan/duty":
                self._json(self.app.fan_set_duty(body.get("duty")))
            elif path == "/api/wifi/scan":
                self._json(self.app.wifi_scan())
            elif path == "/api/wifi/connect":
                self._json(
                    self.app.wifi_connect(
                        str(body.get("ssid", "")), str(body.get("password", ""))
                    )
                )
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:
            log.exception("POST %s failed", path)
            self._json({"error": str(exc)}, 500)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    app: AppState

    def __init__(self, addr, handler, app: AppState):
        super().__init__(addr, handler)
        self.app = app


def auto_connect(app: AppState):
    if not app.default_password:
        log.info("BOARD_PASS not set; auto-connect is skipped")
        return
    time.sleep(0.6)
    try:
        log.info("auto-connecting to %s @ %s", app.default_port, app.default_baud)
        app.connect(port=app.default_port, baud=app.default_baud, collect=True)
        log.info("auto-connect and inspection queued")
    except Exception as exc:
        log.warning("auto-connect failed: %s", exc)


def main():
    parser = argparse.ArgumentParser(description="Orange Pi AI Pro serial dashboard")
    parser.add_argument("--port", type=int, default=int(os.environ.get("CONSOLE_PORT", "8765")))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--board-port", default=None)
    parser.add_argument("--baud", default=None)
    parser.add_argument("--no-auto-connect", action="store_true")
    args = parser.parse_args()

    app = AppState(args)
    server = Server((args.host, args.port), Handler, app)
    log.info("dashboard listening on http://%s:%s", args.host, args.port)
    print(f"DASHBOARD_URL=http://{args.host}:{args.port}", flush=True)

    def cleanup() -> None:
        try:
            app.camera_manager.stop()
        except Exception:
            pass
        try:
            app.ssh_manager.disconnect("服务退出")
        except Exception:
            pass
        try:
            app.session.disconnect()
        except Exception:
            pass

    atexit.register(cleanup)
    if not args.no_auto_connect:
        threading.Thread(target=auto_connect, args=(app,), name="auto-connect", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("stopping")
        try:
            cleanup()
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
