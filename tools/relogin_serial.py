"""Log out the root serial shell and log in again to get a fresh .bashrc env."""
from __future__ import annotations

import os
import re
import sys
import time

import serial

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])")


def clean(data: bytes) -> str:
    text = ANSI_RE.sub("", data.decode("utf-8", "replace"))
    return text.replace("\r\n", "\n").replace("\r", "")


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS not set", file=sys.stderr)
        return 2
    ser = serial.Serial(
        "COM10",
        115200,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0.2,
        write_timeout=3,
        xonxoff=False,
        rtscts=False,
        dsrdtr=False,
    )
    ser.dtr = False
    ser.rts = False

    def read_for(seconds: float) -> bytes:
        deadline = time.monotonic() + seconds
        data = b""
        while time.monotonic() < deadline:
            chunk = ser.read(4096)
            if chunk:
                data += chunk
            else:
                time.sleep(0.05)
        return data

    def wait_for(pattern: str, timeout: float) -> tuple[bool, bytes]:
        deadline = time.monotonic() + timeout
        data = b""
        regex = re.compile(pattern, re.I)
        while time.monotonic() < deadline:
            chunk = ser.read(4096)
            if chunk:
                data += chunk
                if regex.search(clean(data)):
                    return True, data
            else:
                time.sleep(0.05)
        return False, data

    try:
        ser.write(b"\r")
        ser.flush()
        # The dashboard's disconnect leaves the normal prompt.  Exit that shell
        # so getty prints a fresh login prompt.
        ser.write(b"exit\r")
        ser.flush()
        ok, data = wait_for(r"login:", 15)
        if not ok:
            print(clean(data)[-2000:])
            print("NO_LOGIN_PROMPT", file=sys.stderr)
            return 3
        ser.write(b"root\r")
        ser.flush()
        ok, data = wait_for(r"password:", 10)
        if not ok:
            print(clean(data)[-2000:])
            print("NO_PASSWORD_PROMPT", file=sys.stderr)
            return 4
        ser.write(password.encode() + b"\r")
        ser.flush()
        ok, data = wait_for(r"root@orangepi.*[#$] ", 25)
        if not ok:
            print(clean(data)[-3000:])
            print("LOGIN_TIMEOUT", file=sys.stderr)
            return 5
        print("LOGIN_OK")
        ser.write(
            b"echo __RELOGIN_OK__; echo ROS=$ROS_DISTRO; "
            b"python3 -c \"import torch, torch_npu; print('NPU', torch.npu.is_available())\"\r"
        )
        ser.flush()
        ok, data = wait_for(r"NPU True", 30)
        print(clean(data)[-2500:])
        if not ok:
            print("NPU_CHECK_FAILED", file=sys.stderr)
            return 6
        print("FRESH_ENV_NPU_OK")
        return 0
    finally:
        ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
