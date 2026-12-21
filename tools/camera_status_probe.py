"""Read-only camera/system status probe over the serial console."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dsh_serial import SerialSession

COMMANDS = [
    ("uptime", 15),
    ("uname -a", 15),
    ("who", 15),
    ("ls -l /dev/video* /dev/media* 2>&1", 15),
    ("v4l2-ctl --list-devices 2>&1 | head -40", 20),
    ("ls -la /opt/opi_test/camera", 15),
    ("dmesg -T 2>/dev/null | grep -Ei 'imx|ov5647|imx477|sensor|camera|mipi|i2c' | tail -80", 20),
]


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    session = SerialSession(
        port=os.environ.get("BOARD_PORT", "COM10"),
        baud=int(os.environ.get("BOARD_BAUD", "115200")),
        username=os.environ.get("BOARD_USER", "root"),
        password=password,
        log_dir=os.environ.get("BOARD_LOG_DIR", "logs"),
    )
    session.connect()
    print("CONNECTED", flush=True)
    try:
        for command, timeout in COMMANDS:
            result = session.run(command, timeout=timeout)
            print(f"\n=== {command} [rc={result.exit_code} timed_out={result.timed_out}] ===", flush=True)
            print(result.output, flush=True)
    finally:
        session.disconnect()
        print("\nDISCONNECTED", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
