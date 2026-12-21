"""Read-only camera wiring/sensor diagnostic over the serial console."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dsh_serial import SerialSession

COMMANDS = [
    ("ls -la /boot 2>&1 | head -40", 15),
    ("ls -l /usr/local/Ascend/driver/lib64/libsns_* 2>&1", 15),
    ("i2cdetect -l 2>&1", 15),
    ("ls /sys/bus/i2c/devices | sort", 15),
    ("for b in 0 1 2 3; do echo ===I2C-$b===; i2cdetect -y -r $b 2>&1; done", 45),
    ("cat /opt/opi_test/camera/update_dt.sh", 15),
    ("cat /opt/opi_test/camera/test_two.sh", 15),
    ("dmesg -T 2>/dev/null | grep -Ei 'imx|sensor|mipi|camera|i2c|ov5647' | tail -50", 20),
    ("lsmod | grep -Ei 'sns|sensor|imx' | head -30", 15),
    ("find /sys/firmware/devicetree/base -maxdepth 3 \\( -iname '*imx*' -o -iname '*ov5647*' -o -iname '*camera*' \\) 2>/dev/null | head -40", 20),
]


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    session = SerialSession(password=password, log_dir="logs")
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
