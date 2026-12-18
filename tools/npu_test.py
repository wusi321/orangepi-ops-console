"""Upload and run tools/npu_smoke.py on the board over the serial console.

The dashboard must be disconnected from COM10 while this helper runs.
The test lives only in /tmp for the duration of the run and is removed afterward.
"""
from __future__ import annotations

import base64
import os
import sys
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dsh_serial import SerialSession  # noqa: E402

PORT = os.environ.get("BOARD_PORT", "COM10")
BAUD = int(os.environ.get("BOARD_BAUD", "115200"))
SMOKE = Path(os.environ.get("NPU_SMOKE", str(PROJECT / "tools" / "npu_smoke.py")))
LABEL = os.environ.get("NPU_TEST_LABEL", "npu-test")
TEST_TIMEOUT = float(os.environ.get("NPU_TEST_TIMEOUT", "240"))


def show(title: str, result, lines: list[str]) -> None:
    header = f"\n===== {title} (rc={result.exit_code}, {result.duration_ms}ms) ====="
    print(header, flush=True)
    print(result.output, flush=True)
    lines.append(header)
    lines.append(result.output)
    if result.timed_out:
        print("[TIMEOUT]", flush=True)
        lines.append("[TIMEOUT]")


def preflight_commands():
    return [
        ("npu before", "npu-smi info 2>&1", 40),
        ("health before", "npu-smi info -t health -i 0 2>&1", 30),
        ("temperature before", "npu-smi info -t temp -i 0 2>&1", 30),
        ("ecc before", "npu-smi info -t ecc -i 0 2>&1", 30),
        ("common before", "npu-smi info -t common -i 0 2>&1", 30),
        ("fan before", "npu-smi info -t pwm-mode 2>&1; npu-smi info -t pwm-duty-ratio 2>&1", 30),
        ("fault count before", "grep -h 'FaultMgrReport 289' /var/log/npu/slog/device-0/*.log 2>/dev/null | wc -l", 30),
    ]


def postflight_commands():
    return [
        ("npu after", "npu-smi info 2>&1", 40),
        ("health after", "npu-smi info -t health -i 0 2>&1", 30),
        ("temperature after", "npu-smi info -t temp -i 0 2>&1", 30),
        ("ecc after", "npu-smi info -t ecc -i 0 2>&1", 30),
        ("common after", "npu-smi info -t common -i 0 2>&1", 30),
        ("fault count after", "grep -h 'FaultMgrReport 289' /var/log/npu/slog/device-0/*.log 2>/dev/null | wc -l", 30),
        ("npu log after", "tail -n 35 /var/log/npu/slog/device-0/*.log 2>&1", 30),
        ("kernel log after", "dmesg -T 2>/dev/null | grep -Ei 'ascend|davinci|npu|fault|alarm|error' | tail -30", 40),
    ]


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    lines: list[str] = []
    session = SerialSession(
        port=PORT,
        baud=BAUD,
        username=os.environ.get("BOARD_USER", "root"),
        password=os.environ.get("BOARD_PASS", ""),
        log_dir=PROJECT / "logs",
    )
    try:
        session.connect()
        for title, cmd, timeout in preflight_commands():
            show(title, session.run(cmd, timeout=timeout), lines)

        raw = SMOKE.read_bytes()
        encoded = base64.b64encode(raw).decode("ascii")
        show(
            "upload prepare",
            session.run(
                "rm -f /tmp/dsh_npu_smoke.py /tmp/dsh_npu_smoke.b64; echo PREPARED",
                timeout=20,
            ),
            lines,
        )
        for index in range(0, len(encoded), 1000):
            chunk = encoded[index:index + 1000]
            result = session.run(
                "printf '%s' " + repr(chunk) + " >> /tmp/dsh_npu_smoke.b64",
                timeout=20,
            )
            if result.exit_code != 0:
                show(f"upload chunk {index // 1000 + 1}", result, lines)
        show(
            "upload decode",
            session.run(
                "base64 -d /tmp/dsh_npu_smoke.b64 > /tmp/dsh_npu_smoke.py && "
                "python3 -m py_compile /tmp/dsh_npu_smoke.py && echo UPLOAD_OK",
                timeout=30,
            ),
            lines,
        )

        test_result = session.run("python3 /tmp/dsh_npu_smoke.py 2>&1", timeout=TEST_TIMEOUT)
        show("NPU smoke test", test_result, lines)

        for title, cmd, timeout in postflight_commands():
            show(title, session.run(cmd, timeout=timeout), lines)

        out = PROJECT / "logs" / f"{LABEL}-{stamp}.txt"
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"\nSaved output: {out}", flush=True)
        return 0 if test_result.exit_code == 0 else 1
    finally:
        try:
            session.run("rm -f /tmp/dsh_npu_smoke.py /tmp/dsh_npu_smoke.b64", timeout=20)
        except Exception:
            pass
        session.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
