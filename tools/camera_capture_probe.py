"""Try the vendor VI camera sample for IMX219 / IMX477 and fetch a captured frame."""
from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dsh_serial import SerialSession

CAMERA_DIR = "/opt/opi_test/camera"


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    camera_num = int(os.environ.get("CAMERA_NUM", "1"))
    sensor_filter = os.environ.get("CAMERA_SENSOR", "all")
    types = (("imx219", 1), ("imx477", 2))
    if sensor_filter != "all":
        types = tuple(item for item in types if item[0] == sensor_filter)
    session = SerialSession(password=password, log_dir="logs")
    session.connect()
    print("CONNECTED", flush=True)
    output_dir = Path(__file__).resolve().parent.parent / "logs"
    output_dir.mkdir(exist_ok=True)
    try:
        for label, sensor_type in types:
            command = (
                f"cd {CAMERA_DIR} && rm -f vi_pipe*.yuv /tmp/camera-*.jpg; "
                f"timeout 20 ./vi_l1_sample 1 {camera_num} {sensor_type}; "
                "echo __SAMPLE_RC=$?; "
                "ls -l --time-style=+%H:%M:%S vi_pipe*.yuv 2>&1"
            )
            result = session.run(command, timeout=50)
            report = output_dir / f"camera-probe-20261221-cam{camera_num}-{label}.txt"
            report.write_text(result.output, encoding="utf-8")
            print(f"\n=== {label} (type {sensor_type}) rc={result.exit_code} timed_out={result.timed_out} ===", flush=True)
            print(result.output[-6000:], flush=True)
            files = re.findall(r"(vi_pipe\d+_chn\d+_w\d+_h\d+\.yuv)", result.output)
            if not files:
                continue
            source = files[-1]
            jpg_on_board = f"/tmp/camera-{label}.jpg"
            convert = (
                f"cd {CAMERA_DIR} && ffmpeg -y -hide_banner -loglevel error "
                f"-f rawvideo -pix_fmt yuv420p -s 1920x1080 -i {source} "
                f"-frames:v 1 {jpg_on_board} && ls -lh {jpg_on_board}"
            )
            conv = session.run(convert, timeout=60)
            print("\n--- ffmpeg ---", flush=True)
            print(conv.output, flush=True)
            if conv.exit_code != 0 or f"camera-{label}.jpg" not in conv.output:
                continue
            fetch = session.run(f"base64 -w0 {jpg_on_board}", timeout=120)
            payload = re.sub(r"\s+", "", fetch.output)
            try:
                data = base64.b64decode(payload, validate=True)
            except Exception as exc:
                print(f"base64 decode failed: {exc}", file=sys.stderr)
                continue
            target = Path(__file__).resolve().parents[2] / f"camera-20261221-cam{camera_num}-{label}.jpg"
            target.write_bytes(data)
            print(f"SAVED {target} ({len(data)} bytes)", flush=True)
            print(f"SUCCESS_SENSOR={label}", flush=True)
            return 0
        print("NO_FRAME_CAPTURED", flush=True)
        return 1
    finally:
        session.disconnect()
        print("\nDISCONNECTED", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
