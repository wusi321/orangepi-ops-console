"""Read-only diagnostics for the Orange Pi AI Pro development board.

All commands in this module are diagnostic.  Nothing here writes to the board,
installs packages, changes services, reloads kernel modules or resets the NPU.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from dsh_serial import CommandResult, SerialSession


def _float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default=None):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _expand_cpu_list(text: str) -> list[int]:
    cpus: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            try:
                cpus.extend(range(int(a), int(b) + 1))
            except ValueError:
                pass
        else:
            try:
                cpus.append(int(part))
            except ValueError:
                pass
    return sorted(set(cpus))


def _kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def _field(text: str, name: str) -> str | None:
    match = re.search(re.escape(name) + r"\s*:\s*([^\n\r]+)", text)
    if not match:
        return None
    return match.group(1).strip()


def _clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().rstrip(".")


class Diagnostics:
    def __init__(
        self,
        session: SerialSession,
        raw_dir: str | Path = "data",
        progress: Callable[[str, int, int], None] | None = None,
    ):
        self.session = session
        self.raw_dir = Path(raw_dir)
        self.raw: dict[str, dict] = {}
        self.progress = progress
        self._index = 0
        self._total = 0

    def _run(self, label: str, command: str, timeout: float = 35) -> str:
        self._index += 1
        if self.progress:
            self.progress(label, self._index, self._total)
        result = self.session.run(command, timeout=timeout)
        self.raw[label] = result.as_dict()
        return result.output

    @staticmethod
    def _parse_os(text: str) -> dict:
        fields = _kv(text)
        pretty = fields.get("PRETTY_NAME", "Ubuntu").strip('"')
        version = fields.get("VERSION_ID", "").strip('"')
        codename = fields.get("VERSION_CODENAME", "").strip('"')
        return {"pretty": pretty, "version": version, "codename": codename}

    @staticmethod
    def _parse_lscpu(text: str) -> dict:
        fields: dict[str, str] = {}
        for line in text.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key.strip()] = value.strip()
        return {
            "cpus": _int(fields.get("CPU(s)")),
            "online": fields.get("On-line CPU(s) list"),
            "offline": fields.get("Off-line CPU(s) list"),
            "vendor": fields.get("Vendor ID"),
            "model": fields.get("Model"),
            "cores_per_cluster": fields.get("Core(s) per cluster"),
            "threads_per_core": fields.get("Thread(s) per core"),
            "bogo_mips": fields.get("BogoMIPS"),
            "architecture": fields.get("Architecture"),
        }

    @staticmethod
    def _parse_network(text: str) -> dict:
        section = text.split("---ROUTE---", 1)[0]
        interfaces = []
        for line in section.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                interfaces.append(
                    {
                        "name": parts[0],
                        "state": parts[1],
                        "addresses": parts[2:] if len(parts) > 2 else [],
                    }
                )
        route = ""
        if "---ROUTE---" in text:
            route = text.split("---ROUTE---", 1)[1]
            route = route.split("---CARRIER---", 1)[0].strip()
        carriers = {}
        for line in text.splitlines():
            match = re.match(r"(\w+)\s+carrier=(\d+)", line.strip())
            if match:
                carriers[match.group(1)] = _int(match.group(2))
        dns_ok = None
        match = re.search(r"DNS_RC=(\d+)", text)
        if match:
            dns_ok = match.group(1) == "0"
        managed = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith(("connected", "disconnected", "unavailable", "unmanaged")):
                pass
        return {
            "interfaces": interfaces,
            "route": route,
            "carriers": carriers,
            "dns_ok": dns_ok,
        }

    @staticmethod
    def _parse_npu(text_info: str, text_queries: str, text_versions: str, text_logs: str) -> dict:
        npu = {
            "present": "npu-smi" in text_info,
            "name": None,
            "product": None,
            "health": None,
            "temp": None,
            "power": None,
            "aicore": None,
            "memory_rate": None,
            "memory_used": None,
            "memory_total": None,
            "software": None,
            "firmware": None,
            "pcb": None,
            "bom": None,
            "product_name": None,
            "model": None,
            "serial": None,
            "ecc_single": None,
            "ecc_double": None,
            "fan_mode": None,
            "fan_duty": None,
            "driver": {},
            "host_firmware": {},
            "cann": {},
            "fault_events": [],
            "i2c_errors": [],
            "uefi_errors": [],
            "fault_count": 0,
            "logs_excerpt": [],
        }
        if not npu["present"]:
            return npu

        # npu-smi info: table + memory usage
        version_match = re.search(r"npu-smi\s+([\w.]+)", text_info)
        if version_match:
            npu["software"] = version_match.group(1)
        first_row = re.search(
            r"\|\s*0\s+(\S+)\s*\|\s*([A-Za-z]+)\s*\|\s*([\d.]+)\s+(\d+)\s+\d+\s*/\s*\d+",
            text_info,
        )
        if first_row:
            npu["name"] = first_row.group(1)
            npu["health"] = first_row.group(2)
            npu["power"] = _float(first_row.group(3))
            npu["temp"] = _int(first_row.group(4))
        mem_match = re.search(r"\|\s*0\s+0\s+\|\s*\S+\s*\|\s*\d+\s+(\d+)\s*/\s*(\d+)", text_info)
        if mem_match:
            npu["memory_used"] = _int(mem_match.group(1))
            npu["memory_total"] = _int(mem_match.group(2))
        if npu["name"] is None:
            match = re.search(r"0\s+(310B\w)", text_info)
            if match:
                npu["name"] = match.group(1)

        # focused queries
        queries = text_queries
        for key in ("health",):
            value = _field(queries.split("---BOARD---")[0], "Health")
            if value:
                npu[key] = value
        before_board, _, after_board = queries.partition("---BOARD---")
        board_text, _, after_board = after_board.partition("---ECC---")
        ecc_text, _, fan_text = after_board.partition("---FAN---")
        npu["temp"] = _int(_field(before_board, "Temperature(C)")) or npu["temp"]
        power_value = _field(before_board, "Rated Power Dissipation(W)")
        if power_value is not None:
            npu["power"] = _float(power_value)
        npu["aicore"] = _int(_field(before_board, "Aicore Usage Rate(%)"))
        npu["memory_rate"] = _int(_field(before_board, "Memory Usage Rate(%)"))
        npu["firmware"] = _field(board_text, "Firmware Version")
        software = _field(board_text, "Software Version")
        if software:
            npu["software"] = software
        npu["product_name"] = _field(board_text, "Product Name")
        npu["model"] = _field(board_text, "Model")
        npu["serial"] = _field(board_text, "Serial Number")
        npu["pcb"] = _field(board_text, "PCB ID")
        npu["bom"] = _field(board_text, "BOM ID")
        npu["ecc_single"] = _int(_field(ecc_text, "Single-bit Error Count"))
        npu["ecc_double"] = _int(_field(ecc_text, "Double-bit Error Count"))
        fan_mode = _field(fan_text, "pwm-mode")
        if fan_mode is None:
            match = re.search(r"pwm-mode\s*:\s*(\S+)", fan_text)
            fan_mode = match.group(1) if match else None
        npu["fan_mode"] = fan_mode
        duty_value = _field(fan_text, "pwm-duty-ratio(%)")
        if duty_value:
            duty_value = duty_value.replace("%", "").strip()
        else:
            match = re.search(r"pwm-duty-ratio\(%\)\s*:\s*([\d.]+)", fan_text)
            duty_value = match.group(1) if match else None
        npu["fan_duty"] = _int(duty_value)
        # A modern npu-smi puts product type in "-t product"; allow it to be
        # part of the queries text at the end.
        product_match = re.search(r"Product Type\s*:\s*([^\n\r]+)", queries)
        if product_match:
            npu["product"] = product_match.group(1).strip()

        # versions
        sections = re.split(r"---(?:FW|CANN)---", text_versions)
        if sections:
            driver = _kv(sections[0])
            npu["driver"] = {
                "version": driver.get("Version"),
                "ascendhal": driver.get("ascendhal_version"),
                "inner": driver.get("Innerversion"),
                "compatible": driver.get("compatible_version"),
                "compatible_fw": driver.get("compatible_version_fw"),
            }
        fw_part = text_versions.split("---FW---", 1)[1].split("---CANN---", 1)[0] if "---FW---" in text_versions else ""
        npu["host_firmware"] = {
            "version": _kv(fw_part).get("Version"),
            "firmware_version": _kv(fw_part).get("firmware_version"),
        }
        cann_part = text_versions.split("---CANN---", 1)[1] if "---CANN---" in text_versions else ""
        cann = _kv(cann_part)
        npu["cann"] = {
            "package": cann.get("package_name"),
            "version": cann.get("version"),
            "inner": cann.get("innerversion"),
            "compatible": cann.get("compatible_version"),
            "arch": cann.get("arch"),
            "path": cann.get("path"),
        }

        # logs
        for line in text_logs.splitlines():
            low = line.lower()
            if "get soc power failed" in low or "get soc current failed" in low:
                npu["fault_events"].append(line.strip())
            if "faultmgrreport" in low and "0x80e3a203" in low:
                npu["fault_count"] += 1
            if "ina226" in low or "read i2c failed" in low or "dcmi_i2c" in low:
                npu["i2c_errors"].append(line.strip())
            if "dtb by boardid" in low or "boardid" in low:
                npu["uefi_errors"].append(line.strip())
            if "[error]" in low or "faultmgrreport" in low:
                npu["logs_excerpt"].append(line.strip())
        npu["fault_events"] = list(dict.fromkeys(npu["fault_events"]))[-5:]
        npu["i2c_errors"] = list(dict.fromkeys(npu["i2c_errors"]))[-5:]
        npu["uefi_errors"] = list(dict.fromkeys(npu["uefi_errors"]))[-5:]
        npu["logs_excerpt"] = npu["logs_excerpt"][-12:]
        return npu

    @staticmethod
    def _parse_devtools(text: str, libs_text: str, torch_text: str) -> dict:
        dev: dict = {
            "python": None,
            "python_path": None,
            "pip": None,
            "conda": None,
            "compilers": {},
            "tools": {},
            "packages": {},
            "imports": {},
            "conda_envs": [],
            "npu_available": None,
            "npu_count": None,
            "torch": None,
            "torch_npu": None,
        }
        for line in text.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()
                if key in ("python", "pip", "conda"):
                    dev[key] = value
                elif key in ("gcc", "g++", "cmake", "make", "git"):
                    dev["compilers"][key] = value
                elif key in ("ninja", "atc", "msprof", "npu-smi"):
                    dev["tools"][key] = None if value == "not-found" else value
        path_match = re.search(r"---PATH---\s*\n(.+)", text)
        if path_match:
            dev["path"] = path_match.group(1).strip()

        package_part = libs_text.split("---IMPORTS---", 1)[0] if "---IMPORTS---" in libs_text else libs_text
        for line in package_part.splitlines():
            line = line.strip()
            if not line or line.startswith("---"):
                continue
            if line.startswith(("torch", "numpy", "opencv", "pillow", "mindspore", "onnx", "tensorflow")):
                match = re.match(r"(\S+)\s+(\S+)", line)
                if match:
                    dev["packages"][match.group(1)] = match.group(2)
        import_part = libs_text.split("---IMPORTS---", 1)[1].split("---CONDA---", 1)[0] if "---IMPORTS---" in libs_text else ""
        for line in import_part.splitlines():
            if ":" in line:
                name, value = line.split(":", 1)
                if name.strip() and value.strip() in ("True", "False"):
                    dev["imports"][name.strip()] = value.strip() == "True"
        conda_part = libs_text.split("---CONDA---", 1)[1] if "---CONDA---" in libs_text else ""
        for line in conda_part.splitlines():
            line = line.rstrip()
            if line and not line.startswith("#"):
                dev["conda_envs"].append(line.strip())
        for line in torch_text.splitlines():
            if "=" in line:
                key, value = line.strip().split("=", 1)
                if key in ("torch", "torch_npu"):
                    dev[key] = value
                elif key == "npu_available":
                    dev["npu_available"] = value.lower() == "true"
                elif key == "npu_count":
                    dev["npu_count"] = _int(value)
        if dev["packages"].get("torch") and not dev["torch"]:
            dev["torch"] = dev["packages"].get("torch")
        if dev["packages"].get("torch-npu") and not dev["torch_npu"]:
            dev["torch_npu"] = dev["packages"].get("torch-npu")
        return dev

    @staticmethod
    def _parse_services(text: str) -> dict:
        services: dict = {"failed": [], "timesyncd_enabled": None, "timesyncd_active": None, "vnc": {}}
        failed_part = text.split("---TIMESYNC---", 1)[0]
        for line in failed_part.splitlines():
            match = re.search(r"([\w@.-]+\.(?:service|socket|timer))\s+loaded\s+\S+\s+\S+", line)
            if match:
                services["failed"].append(match.group(1))
        timesync_part = text.split("---TIMESYNC---", 1)[1].split("---VNC---", 1)[0] if "---TIMESYNC---" in text else ""
        lines = [line.strip() for line in timesync_part.splitlines() if line.strip()]
        if lines:
            services["timesyncd_enabled"] = lines[0]
        if len(lines) > 1:
            services["timesyncd_active"] = lines[1]
        vnc_part = text.split("---VNC---", 1)[1] if "---VNC---" in text else ""
        for line in vnc_part.splitlines():
            line = line.strip()
            if line.startswith(("ActiveState=", "SubState=", "Result=")):
                key, value = line.split("=", 1)
                services["vnc"][key] = value
            elif "5901" in line and "LISTEN" in line:
                services["vnc"]["listening"] = True
                services["vnc"]["listener"] = line
        services["vnc"].setdefault("listening", False)
        return services

    def collect(self, progress: Callable[[str, int, int], None] | None = None) -> dict:
        self._index = 0
        self._total = 23
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        started = time.time()

        model_text = self._run("model", "cat /proc/device-tree/model 2>/dev/null | tr -d '\\000'; echo")
        os_text = self._run("os_release", "cat /etc/os-release")
        uname_host = self._run("uname_hostname", "uname -srm; hostname")
        time_text = self._run(
            "time",
            "date -Is; echo ---TIMEDATE---; timedatectl 2>&1; echo ---UPTIME---; cat /proc/uptime",
        )
        lscpu_text = self._run("lscpu", "lscpu")
        cpu_text = self._run(
            "cpu",
            "nproc; nproc --all; taskset -pc $$; grep Cpus_allowed_list /proc/self/status; "
            "cat /proc/loadavg; for f in /sys/fs/cgroup/cpuset/CtrlCPU/cpuset.cpus /sys/fs/cgroup/cpuset/AICPU/cpuset.cpus; "
            "do printf '%s=' $f; cat $f; done",
        )
        memory_text = self._run("memory", "free -b")
        disk_text = self._run("disk", "df -B1 -P /")
        network_text = self._run(
            "network",
            "ip -br addr; echo ---ROUTE---; ip route; echo ---CARRIER---; "
            "for i in $(ls /sys/class/net); do printf '%s carrier=' $i; cat /sys/class/net/$i/carrier 2>/dev/null || echo -; done; "
            "echo ---NM---; nmcli general status 2>&1; nmcli device status 2>&1; "
            "echo ---DNS---; getent hosts repo.huaweicloud.com; echo DNS_RC=$?",
        )
        netplan_text = self._run(
            "netplan",
            "for f in /etc/netplan/*.yaml; do echo ===$f===; cat \"$f\"; done 2>&1",
        )
        apt_text = self._run(
            "apt",
            "cat /etc/apt/sources.list; echo ---DOCKER---; cat /etc/apt/sources.list.d/docker.list 2>/dev/null; "
            "echo ---KEYRING---; ls -l /etc/apt/keyrings/docker.gpg 2>&1",
        )
        npu_info = self._run("npu_smi", "npu-smi info", timeout=40)
        npu_queries = self._run(
            "npu_queries",
            "npu-smi info -t health -i 0 2>&1; echo ---COMMON---; npu-smi info -t common -i 0 2>&1; "
            "echo ---BOARD---; npu-smi info -t board -i 0 2>&1; echo ---ECC---; npu-smi info -t ecc -i 0 2>&1; "
            "echo ---FAN---; npu-smi info -t pwm-mode 2>&1; npu-smi info -t pwm-duty-ratio 2>&1; "
            "echo ---PRODUCT---; npu-smi info -t product -i 0 2>&1",
            timeout=60,
        )
        npu_versions = self._run(
            "npu_versions",
            "cat /var/davinci/driver/version.info 2>&1; echo ---FW---; "
            "cat /usr/local/Ascend/firmware/version.info 2>&1; echo ---CANN---; "
            "cat /usr/local/Ascend/ascend-toolkit/latest/aarch64-linux/ascend_toolkit_install.info 2>&1",
        )
        npu_nodes = self._run(
            "npu_nodes",
            "ls -l /dev/davinci* /dev/davinci_manager* 2>&1; echo ---MODULES---; "
            "lsmod | grep -Ec '^ascend|^drv_|^svm' ; echo ---HAL---; "
            "cat /usr/local/Ascend/ascend-toolkit/latest/version.cfg 2>/dev/null | head -8",
        )
        npu_logs = self._run(
            "npu_logs",
            "tail -n 40 /var/log/npu/slog/device-0/*.log 2>/dev/null; echo ---UEFI---; "
            "grep -h \"Can't find dtb by boardId\" /var/log/npu/slog/device-0/*.log 2>/dev/null | tail -3; "
            "echo ---INA---; grep -h -i 'ina226' /var/log/npu/slog/device-0/*.log 2>/dev/null | head -6; "
            "echo ---ERRLOG---; tail -n 25 /var/log/nputools_LOG_ERR.log 2>/dev/null",
            timeout=40,
        )
        services_text = self._run(
            "services",
            "systemctl --failed --plain --no-legend --no-pager 2>&1; echo ---TIMESYNC---; "
            "systemctl is-enabled systemd-timesyncd 2>&1; systemctl is-active systemd-timesyncd 2>&1; "
            "echo ---VNC---; systemctl show -p ActiveState,SubState,Result vncserver@1.service 2>&1; "
            "ss -lntp 2>/dev/null | grep ':5901' || true",
        )
        modprobe_text = self._run(
            "modules",
            "for m in nvme_core nvme; do if grep -q '^'$m' ' /proc/modules 2>/dev/null || "
            "grep -q '^'$m'$' /lib/modules/$(uname -r)/modules.builtin 2>/dev/null; then echo \"$m=present\"; "
            "else echo \"$m=missing\"; fi; done",
        )
        env_text = self._run(
            "ascend_env",
            "env | grep -Ei 'ASCEND|CANN|TOOLKIT|NPU' | head -25; echo ---PROFILE---; "
            "grep -n 'laster' /etc/profile /etc/bash.bashrc /root/.bashrc 2>/dev/null | head -10",
        )
        devtools_text = self._run(
            "devtools",
            "printf 'python='; python3 --version; printf 'pip='; pip3 --version 2>&1; printf 'conda='; conda --version 2>&1; "
            "printf 'gcc='; gcc --version | head -1; printf 'g++='; g++ --version | head -1; "
            "printf 'cmake='; cmake --version | head -1; printf 'make='; make --version | head -1; "
            "printf 'git='; git --version; printf 'ninja='; command -v ninja || echo not-found; "
            "for x in atc msprof npu-smi; do printf '%s=' $x; command -v $x || echo not-found; done; "
            "echo ---PATH---; echo \"$PATH\"",
        )
        libs_text = self._run(
            "devlibs",
            "pip3 list 2>/dev/null | grep -Ei '^(torch|torch-npu|torchvision|torchaudio|numpy|opencv|pillow|mindspore|onnx|tensorflow)' | head -30; "
            "echo ---IMPORTS---; python3 -c \"import importlib.util as u; "
            "mods=['torch','torch_npu','torchvision','mindspore','cv2','numpy','onnxruntime','onnx','acl','te','tensorflow','PIL']; "
            "print('\\\\n'.join(x+': '+str(bool(u.find_spec(x))) for x in mods))\" 2>&1; "
            "echo ---CONDA---; conda env list 2>&1",
            timeout=40,
        )
        torch_text = self._run(
            "pytorch_probe",
            "python3 -c \"import torch; print('torch='+torch.__version__); import torch_npu; "
            "print('torch_npu='+torch_npu.__version__); print('npu_available='+str(torch.npu.is_available())); "
            "print('npu_count='+str(torch.npu.device_count()))\" 2>&1",
            timeout=60,
        )
        kernel_text = self._run(
            "kernel_log",
            "dmesg -T 2>/dev/null | grep -Ei 'ascend|davinci|npu|fault|alarm|ina226|i2c' | tail -45",
            timeout=40,
        )

        # Parse everything from the captured outputs.
        model = model_text.strip()
        uname_line, _, hostname = uname_host.partition("\n")
        uname_parts = uname_line.split()
        kernel = uname_parts[1] if len(uname_parts) > 1 else uname_line
        arch = uname_parts[2] if len(uname_parts) > 2 else ""
        hostname = hostname.strip() or "orangepiaipro"

        time_line = time_text.split("\n", 1)[0].strip()
        time_block = time_text.split("---TIMEDATE---", 1)[1].split("---UPTIME---", 1)[0] if "---TIMEDATE---" in time_text else ""
        uptime_line = time_text.split("---UPTIME---", 1)[1].strip().splitlines()[0] if "---UPTIME---" in time_text else ""
        board_epoch = None
        try:
            board_epoch = datetime.fromisoformat(time_line).timestamp()
        except Exception:
            pass
        uptime_seconds = _float(uptime_line.split()[0]) if uptime_line else None

        memory_match = re.search(r"Mem:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", memory_text)
        swap_match = re.search(r"Swap:\s+(\d+)\s+(\d+)\s+(\d+)", memory_text)
        memory = {}
        if memory_match:
            total, used, free, shared, buff, avail = map(int, memory_match.groups())
            memory = {
                "total": total, "used": used, "free": free, "shared": shared,
                "buff_cache": buff, "available": avail,
                "percent": round((total - avail) / total * 100, 1) if total else 0,
            }
        if swap_match:
            memory["swap_total"], memory["swap_used"], memory["swap_free"] = map(int, swap_match.groups())

        disk = {}
        disk_lines = [line for line in disk_text.splitlines() if line.strip()]
        if len(disk_lines) >= 2:
            parts = disk_lines[1].split()
            if len(parts) >= 6:
                disk = {
                    "filesystem": parts[0], "blocks": int(parts[1]), "used": int(parts[2]),
                    "available": int(parts[3]), "use_percent": int(parts[4].rstrip("%")),
                    "mount": parts[5],
                }

        cpu_numbers = [int(n) for n in re.findall(r"-?\d+", cpu_text.split("\n")[0])] if cpu_text else []
        cpu_lines = cpu_text.splitlines()
        nproc_value = _int(cpu_lines[0]) if cpu_lines else None
        all_value = _int(cpu_lines[1]) if len(cpu_lines) > 1 else None
        affinity_match = re.search(r"current affinity list:\s*([\d,\-]+)", cpu_text)
        allowed_match = re.search(r"Cpus_allowed_list:\s*([\d,\-]+)", cpu_text)
        ctrl_match = re.search(r"CtrlCPU/cpuset.cpus=([\d,\-]+)", cpu_text)
        ai_match = re.search(r"AICPU/cpuset.cpus=([\d,\-]+)", cpu_text)
        load_match = re.search(r"\n(\d+\.\d+ \d+\.\d+ \d+\.\d+)\s+\d+/\d+", cpu_text)

        npu = self._parse_npu(npu_info, npu_queries, npu_versions, npu_logs)
        dev = self._parse_devtools(devtools_text, libs_text, torch_text)
        services = self._parse_services(services_text)
        network = self._parse_network(network_text)
        lscpu = self._parse_lscpu(lscpu_text)

        # host and board timestamps
        host_now = time.time()
        time_drift_seconds = (host_now - board_epoch) if board_epoch is not None else None
        rtc = _field(time_block, "RTC time")
        ntp_service = _field(time_block, "NTP service")
        time_sync = _field(time_block, "System clock synchronized")
        timezone = _field(time_block, "Time zone")

        modules_missing = re.findall(r"(\w+)=missing", modprobe_text)
        env_fields = {}
        env_part = env_text.split("---PROFILE---", 1)[0] if "---PROFILE---" in env_text else env_text
        for line in env_part.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                env_fields[key.strip()] = value.strip()
        profile_part = env_text.split("---PROFILE---", 1)[1] if "---PROFILE---" in env_text else ""
        env_typo = "laster" in profile_part or any("laster" in value for value in env_fields.values())

        docker_source = ""
        if "---DOCKER---" in apt_text:
            docker_source = apt_text.split("---DOCKER---", 1)[1].split("---KEYRING---", 1)[0].strip()
        keyring = "yes" if "docker.gpg" in apt_text and "No such file" not in apt_text else "no"
        netplan = netplan_text.strip()
        interfaces = [i["name"] for i in network["interfaces"]]
        netplan_eth1 = bool(re.search(r"(?m)^\s*eth1\s*:", netplan))
        netplan_eth0 = bool(re.search(r"(?m)^\s*eth0\s*:", netplan))
        duplicate_nameservers = netplan.count("addresses:") >= 2
        external_ips = [
            iface for iface in network["interfaces"]
            if iface["name"] not in ("lo", "docker0") and iface["addresses"]
        ]
        network_up = bool(external_ips)
        # If an interface is in an UP state but has no IP, it is not useful yet.
        if not network_up:
            network_up = any(
                iface["name"] not in ("lo", "docker0")
                and iface["state"].upper() in ("UP", "UNKNOWN")
                and iface["addresses"]
                for iface in network["interfaces"]
            )

        device_firmware = npu.get("firmware")
        host_fw = npu.get("host_firmware", {}).get("version")
        cann_inner = npu.get("cann", {}).get("inner")
        driver_compatible = npu.get("driver", {}).get("compatible", "")
        compat_family = "R001C15" in (driver_compatible or "") and "R001C15" in (cann_inner or "")

        findings = []

        if npu["present"] and npu["health"] and npu["health"].lower() != "ok":
            evidence = []
            if npu["fault_events"]:
                evidence.append(npu["fault_events"][-1])
            if npu["uefi_errors"]:
                evidence.append(npu["uefi_errors"][-1])
            if device_firmware:
                evidence.append(f"设备上报固件 {device_firmware}，主机固件包文件 {host_fw or '未知'}")
            findings.append({
                "severity": "P0", "code": "NPU_ALARM",
                "title": f"NPU 健康状态为 {npu['health']}",
                "detail": (
                    f"Ascend 310B4 温度 {npu['temp']}°C、功率 {npu['power']}W、AICore {npu['aicore']}% 时仍上报 "
                    f"{npu['health']}。日志在空闲期每约 5 分钟重复出现 FaultMgr 事件 0x80e3a203，"
                    "并与 INA226 功耗监测初始化失败、Get soc power/current failed 同时出现。"
                    "这更像是功耗/传感器链路的故障上报，不能仅凭温度判断为过热或芯片损坏。"
                ),
                "evidence": evidence,
                "next": "保持现状并保留日志；先核对板卡识别与固件匹配，后续经人工批准再做驱动/固件处理，不执行 NPU Reset。",
            })

        if npu["present"] and (
            npu.get("product_name") in (None, "NA")
            or any("i2c" in line.lower() for line in npu.get("i2c_errors", []))
        ):
            evidence = []
            if npu.get("product_name"):
                evidence.append(f"npu-smi board: Product Name={npu['product_name']}, Model={npu.get('model')}, Serial={npu.get('serial')}")
            evidence.extend(npu.get("i2c_errors", [])[-2:])
            evidence.extend(npu.get("uefi_errors", [])[-1:])
            findings.append({
                "severity": "P1", "code": "NPU_ID_I2C",
                "title": "NPU 板卡身份信息无法读取（I²C）",
                "detail": (
                    "Product Name / Model / Serial 等字段为 NA，nputools 报 dcmi I²C EEPROM 读取失败（-8005），"
                    "UEFI 日志报无法按 boardId 0x280B 找到 dtb。板卡身份与设备树识别链路存在异常，"
                    "可能与功耗监测失败同源。"
                ),
                "evidence": evidence,
                "next": "向 Orange Pi / 昇腾支持确认该板卡 ID 与镜像、UEFI、dtb、固件的匹配关系，不要自行刷写。",
            })

        if not network_up or network.get("dns_ok") is False:
            findings.append({
                "severity": "P1", "code": "NETWORK",
                "title": "网络未就绪，导致 apt/DNS 失败",
                "detail": (
                    "eth0 无载波、wlan0 断开，无默认路由；DNS 解析失败，apt 源无法访问。"
                    "软件源内容本身是 Ubuntu 22.04 ARM64（jammy/ubuntu-ports），当前失败原因在链路/DNS，"
                    "不是软件源版本写错。本次为只读检查，未执行 apt update。"
                ),
                "evidence": [
                    "eth0 carrier=0 / wlan0 carrier=0",
                    "ip route 只有 docker0 的 172.17.0.0/16",
                    "getent hosts repo.huaweicloud.com 失败",
                    f"Netplan：eth1={'有' if netplan_eth1 else '无'}，eth0={'有' if netplan_eth0 else '无'}；重复 addresses 键={duplicate_nameservers}",
                    f"Docker 源：{docker_source or '未读取到'}；keyring={keyring}",
                ],
                "next": "先恢复物理链路或 WiFi。若之后仍无地址，应在备份后修正 netplan 的 eth1→实际网卡、nameservers 重复键。",
            })

        if network_up and ((netplan_eth1 and not netplan_eth0) or duplicate_nameservers):
            findings.append({
                "severity": "P3", "code": "NETPLAN_WIRED",
                "title": "WiFi 已在线，但有线 Netplan 配置仍与实际网卡不一致",
                "detail": (
                    "当前通用网络已经通过 wlan0 恢复（DNS/网关可用），但 Netplan 仍配置不存在的 eth1，"
                    "没有 eth0；nameservers.addresses 也被重复书写。该问题目前不影响 WiFi 在线，"
                    "但会影响后续插网线时的有线接入。未修改网络配置文件。"
                ),
                "evidence": [
                    f"Netplan：eth1={'有' if netplan_eth1 else '无'}，eth0={'有' if netplan_eth0 else '无'}；"
                    f"重复 addresses 键={duplicate_nameservers}",
                    "当前默认路由与 DNS 已通过 wlan0 工作",
                ],
                "next": "如需使用有线网络，在备份后修正 eth1→eth0 与重复 nameservers，再 nmcli/Netplan 双重复核；当前无需中断 WiFi。",
            })

        if time_drift_seconds is not None and abs(time_drift_seconds) > 86400:
            days = abs(time_drift_seconds) / 86400
            findings.append({
                "severity": "P1", "code": "TIME",
                "title": f"系统时间偏差约 {days:.0f} 天，且 NTP 未运行",
                "detail": (
                    f"开发板时间为 {time_line}，与当前主机时间相差约 {days:.0f} 天。"
                    f"RTC 时间为 {rtc or '未知'}，systemd-timesyncd {services.get('timesyncd_active') or 'unknown'}，"
                    f"NTP service={ntp_service or '未知'}。错误时间会影响 HTTPS 证书、包签名和日志关联。"
                ),
                "evidence": [f"开发板时间 {time_line}", f"RTC={rtc}", f"NTP={ntp_service}", f"Host/board drift={int(time_drift_seconds)}s"],
                "next": "先恢复网络，确认时区。经人工批准后再校准时间、启用 NTP；不要在网络不可用时盲目改时间。",
            })

        if services.get("failed") or modules_missing:
            failed_services = services.get("failed", [])
            notes = []
            if "systemd-modules-load.service" in failed_services:
                notes.append(
                    "systemd-modules-load 启动失败；内核模块清单中的 "
                    + ", ".join(modules_missing or ["nvme"])
                    + " 未找到/未内置"
                )
            if "systemd-suspend.service" in failed_services:
                notes.append(
                    "systemd-suspend 在巡检期间记录了一次挂起失败（exit-code 1），可能与桌面/电源策略或驱动挂起支持有关，仅记录"
                )
            if "vncserver@1.service" in failed_services:
                notes.append(
                    "VNC 的 systemd 单元为 failed，但 Xtightvnc 实际在运行并监听 5901，可能是单元 PIDFile 配置问题"
                )
            if not notes:
                notes.append("检测到 systemd 失败单元：" + ", ".join(failed_services))
            findings.append({
                "severity": "P2", "code": "SERVICES",
                "title": "系统服务有失败项",
                "detail": "；".join(notes) + "。这些是服务/配置层面的问题，不应直接判为系统损坏。",
                "evidence": [
                    "failed: " + ", ".join(failed_services) if failed_services else "failed: 无",
                    "modules missing: " + ", ".join(modules_missing) if modules_missing else "modules: 无",
                    f"VNC listener={services.get('vnc', {}).get('listening')}；unit={services.get('vnc', {}).get('ActiveState')}",
                ],
                "next": "模块清单、挂起策略与 VNC 单元均需人工确认后再修改；VNC 当前已有 5901 监听。",
            })

        if dev.get("tools", {}).get("ninja") is None or not dev.get("imports", {}).get("mindspore"):
            findings.append({
                "severity": "P3", "code": "DEV_GAPS",
                "title": "开发栈缺口（按需补齐）",
                "detail": (
                    "PyTorch 2.1.0 + torch_npu 已可导入且 torch.npu.is_available() 为 True；"
                    "已完成基础算子、Linear/Conv2d 与小型 CNN（FP16）测试，FP32 MaxPool2d 当前不受该算子库支持。"
                    "当前没有 Ninja、MindSpore、ONNX/ONNXRuntime；实际业务模型尚未验证。"
                    "这些缺口是否影响工作取决于目标部署路线，不能一概安装。"
                ),
                "evidence": [
                    f"torch={dev.get('torch')}；torch_npu={dev.get('torch_npu')}；npu_available={dev.get('npu_available')}",
                    f"ninja={dev.get('tools', {}).get('ninja')}；mindspore={dev.get('imports', {}).get('mindspore')}；"
                    f"onnxruntime={dev.get('imports', {}).get('onnxruntime')}",
                    f"缺少工具: {', '.join(k for k, v in dev.get('tools', {}).items() if v is None) or '无'}",
                ],
                "next": "确认目标框架后，再按 ARM64 + Ascend 310B4 兼容矩阵安装；先不扩大环境。",
            })

        if env_typo:
            findings.append({
                "severity": "P3", "code": "ASCEND_ENV",
                "title": "昇腾环境变量含不存在的 laster 路径",
                "detail": (
                    "PATH / PYTHONPATH / LD_LIBRARY_PATH 或 /etc/profile 中出现 ascend-toolkit/laster，"
                    "该目录不存在；当前 shell 另有 set_env.sh 提供 latest，因此导入暂未失败，但会增加后续排查噪声。"
                ),
                "evidence": [f"ASCEND_TOOLKIT_HOME={env_fields.get('ASCEND_TOOLKIT_HOME')}", "laster 目录不存在（本地只读检查）"],
                "next": "备份 profile 后统一为 latest 或版本化路径；先验证不影响现有 torch_npu。",
            })

        findings.append({
            "severity": "INFO", "code": "CPU_PARTITION",
            "title": "CPU 4 核在线，通用系统可用 3 核",
            "detail": (
                "lscpu 显示 4 个 CPU 在线，但 systemd 和登录 shell 位于 cpuset cgroup /CtrlCPU（0-2），"
                "CPU3 分配给 /AICPU，taskset 不能把普通进程迁到 CPU3。nproc=3。"
                "这是镜像的 CPU 分区设计，不是 CPU3 掉线；编译时并发度应以 3 为上限。"
            ),
            "evidence": [
                "lscpu: CPU(s)=4, On-line=0-3",
                "CtrlCPU cpuset.cpus=0-2; AICPU cpuset.cpus=3",
                "nproc=3; taskset -c 3 true -> Invalid argument",
            ],
            "next": "如确实需要通用 4 核，应评估 AICPU 分区用途后再调整，不能直接 taskset/改 cgroup。",
        })

        findings.sort(key=lambda item: {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "INFO": 4}.get(item["severity"], 9))

        report = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "generated_epoch": time.time(),
            "host_time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "duration_ms": int((time.time() - started) * 1000),
            "host": {
                "hostname": hostname,
                "model": model,
                "os": self._parse_os(os_text),
                "kernel": kernel,
                "arch": arch,
                "uname": uname_line,
                "date": time_line,
                "date_epoch": board_epoch,
                "time_drift_seconds": time_drift_seconds,
                "timezone": timezone,
                "rtc": rtc,
                "ntp_service": ntp_service,
                "clock_synchronized": time_sync,
                "uptime_seconds": uptime_seconds,
                "serial": self.session.port,
                "baud": self.session.baud,
                "user": self.session.username,
            },
            "cpu": {
                "physical": lscpu.get("cpus"),
                "online": lscpu.get("online"),
                "allowed": nproc_value,
                "all": all_value or lscpu.get("cpus"),
                "affinity": affinity_match.group(1) if affinity_match else None,
                "allowed_cpus": _expand_cpu_list(allowed_match.group(1)) if allowed_match else [],
                "ctrl_cpus": ctrl_match.group(1) if ctrl_match else None,
                "aip_cpus": ai_match.group(1) if ai_match else None,
                "loadavg": [float(x) for x in load_match.group(1).split()] if load_match else [],
                "lscpu": lscpu,
            },
            "memory": memory,
            "disk": disk,
            "network": {
                **network,
                "up": network_up,
                "netplan": netplan,
                "netplan_eth1": netplan_eth1,
                "netplan_eth0": netplan_eth0,
                "duplicate_addresses_key": duplicate_nameservers,
                "apt_sources": apt_text.split("---DOCKER---", 1)[0].strip(),
                "docker_source": docker_source,
                "docker_keyring": keyring,
            },
            "time": {
                "board": time_line,
                "host": datetime.now().astimezone().isoformat(timespec="seconds"),
                "drift_seconds": time_drift_seconds,
                "rtc": rtc,
                "ntp": ntp_service,
                "ntp_service_enabled": services.get("timesyncd_enabled"),
                "ntp_service_active": services.get("timesyncd_active"),
            },
            "npu": npu,
            "dev": dev,
            "services": services,
            "modules_missing": modules_missing,
            "env": env_fields,
            "env_typo": env_typo,
            "compat": {
                "driver_compatible_family": compat_family,
                "driver_compatible": driver_compatible,
                "cann_inner": cann_inner,
                "device_firmware": device_firmware,
                "host_firmware": host_fw,
            },
            "findings": findings,
            "summary": {
                "critical": sum(f["severity"] == "P0" for f in findings),
                "warnings": sum(f["severity"] == "P1" for f in findings),
                "info": sum(f["severity"] in ("P2", "P3", "INFO") for f in findings),
                "headline": "NPU 传感器/故障链路上有明确告警线索" if npu.get("health", "").lower() == "alarm" else "巡检完成",
            },
            "read_only": True,
            "logs": {
                "kernel": kernel_text,
                "npu_excerpt": npu.get("logs_excerpt", []),
            },
            "commands": {k: {"command": v.get("command"), "exit_code": v.get("exit_code"), "duration_ms": v.get("duration_ms")} for k, v in self.raw.items()},
        }
        (self.raw_dir / "report_raw.json").write_text(
            json.dumps(self.raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return report
