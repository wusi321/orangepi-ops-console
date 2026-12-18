"""Send Ctrl-C to a stuck foreground command and restore the shell.

The dashboard must not be holding the serial port while this runs.
"""
from __future__ import annotations

import argparse
import re
import sys
import time

import serial

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])")


def clean(text: str) -> str:
    text = ANSI_RE.sub("", text)
    return text.replace("\r\n", "\n").replace("\r", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", default="COM10")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    ser = serial.Serial(
        args.port,
        args.baud,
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

    chunks: list[bytes] = []

    def drain(seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            data = ser.read(4096)
            if data:
                chunks.append(data)
            else:
                time.sleep(0.05)

    def run(text: str, wait: float = 2.5) -> None:
        ser.write((text + "\r").encode("utf-8"))
        ser.flush()
        drain(wait)

    try:
        drain(0.8)
        for _ in range(3):
            ser.write(b"\x03")
            ser.flush()
            drain(0.8)

        # If the shell is free, this echo marker comes back.  If the installer
        # still owns the foreground, it will consume the line instead.
        run("echo __DSH_ABORT_OK__", 3.0)
        text = clean(b"".join(chunks).decode("utf-8", "replace"))
        print(text[-6000:])

        if "__DSH_ABORT_OK__" not in text:
            print(
                "\nABORT_CHECK_FAILED: command did not return to a shell prompt",
                file=sys.stderr,
            )
            return 2

        # Restore a normal prompt and local echo so a later session is usable
        # even if the dashboard is not immediately restarted.
        chunks.clear()
        run(
            "stty echo; export PS1='(base) \\u@\\h:\\w# '; "
            "printf '\\n__DSH_RESTORE__\\n'",
            2.0,
        )
        restored = clean(b"".join(chunks).decode("utf-8", "replace"))
        print(restored[-2000:])
        if "__DSH_RESTORE__" not in restored:
            print("RESTORE_CHECK_FAILED", file=sys.stderr)
            return 3
        print("SHELL_RESTORED_OK")
        return 0
    finally:
        ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
