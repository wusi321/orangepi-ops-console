"""Reboot the board over serial, then wait until a fresh login prompt appears."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dsh_serial import SerialSession, clean_terminal


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    port = os.environ.get("BOARD_PORT", "COM10")
    session = SerialSession(password=password, log_dir="logs")
    session.connect()
    print("CONNECTED; booting", flush=True)
    result = session.run("uptime", timeout=15)
    print(result.output.strip(), flush=True)
    outcome = session.power_action("reboot")
    print("REBOOT_SENT", outcome, flush=True)

    # The board drops the console, then comes back with getty.  Keep the port
    # open only while waiting; do not send input until the fresh login prompt.
    deadline = time.monotonic() + 180
    text = ""
    ser = None
    opened_at = None
    try:
        while time.monotonic() < deadline:
            if ser is None:
                try:
                    ser = serial.Serial(port, 115200, timeout=0.2, write_timeout=3)
                    ser.dtr = False
                    ser.rts = False
                    opened_at = time.monotonic()
                    print("WAIT_PORT_OPEN", flush=True)
                except Exception as exc:
                    time.sleep(1)
                    continue
            chunk = ser.read(8192)
            if chunk:
                text += chunk.decode("utf-8", "replace")
                text = text[-200000:]
                if re.search(r"login:\s*$", text, re.I):
                    print("LOGIN_PROMPT_SEEN", flush=True)
                    print(text[-4000:], flush=True)
                    return 0
            else:
                time.sleep(0.05)
        print("LOGIN_PROMPT_TIMEOUT", flush=True)
        print(text[-4000:], flush=True)
        return 3
    finally:
        if ser is not None:
            ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
