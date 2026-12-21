"""Upload an image to the board and run the preinstalled YOLOv5s OM on it."""
from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dsh_serial import SerialSession

PROJECT = Path(__file__).resolve().parent.parent
SCRIPT = PROJECT / "tools" / "yolo_infer.py"
SAMPLE = "/home/HwHiAiUser/samples/notebooks/01-yolov5"


def upload(session: SerialSession, local: Path, remote: str) -> None:
    encoded = base64.b64encode(local.read_bytes()).decode("ascii")
    session.run(f"rm -f {remote} {remote}.b64; echo PREPARED", timeout=20)
    step = 3000
    for index in range(0, len(encoded), step):
        chunk = encoded[index:index + step]
        result = session.run(
            "printf '%s' " + repr(chunk) + f" >> {remote}.b64",
            timeout=20,
        )
        if result.exit_code != 0:
            raise RuntimeError(f"upload failed at {index}: {result.output[-500:]}")
    result = session.run(
        f"base64 -d {remote}.b64 > {remote} && rm -f {remote}.b64 && "
        f"ls -l {remote}",
        timeout=30,
    )
    print(result.output, flush=True)


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    cases = [
        ("raw", PROJECT / "logs" / "yolo-camera1-rotated-960-q78.jpg"),
        ("bright", PROJECT / "logs" / "yolo-camera1-rotated-bright-960-q78.jpg"),
    ]
    threshold = os.environ.get("YOLO_CONF", "0.4")
    session = SerialSession(password=password, log_dir="logs")
    session.connect()
    print("CONNECTED", flush=True)
    try:
        upload(session, SCRIPT, "/tmp/dsh_yolo_infer.py")
        check = session.run("python3 -m py_compile /tmp/dsh_yolo_infer.py && echo UPLOAD_OK", timeout=30)
        print(check.output, flush=True)
        for label, path in cases:
            remote = f"/tmp/dsh_camera1_{label}.jpg"
            upload(session, path, remote)
        for label, _ in cases:
            remote = f"/tmp/dsh_camera1_{label}.jpg"
            output = f"/tmp/yolo_camera1_{label}.jpg"
            cmd = (
                f"cd {SAMPLE} && YOLO_IMAGE={remote} YOLO_OUTPUT={output} "
                f"YOLO_CONF={threshold} python3 /tmp/dsh_yolo_infer.py 2>&1"
            )
            result = session.run(cmd, timeout=240)
            report = PROJECT / "logs" / f"yolo-camera1-{label}-conf{threshold}.txt"
            report.write_text(result.output, encoding="utf-8")
            print(f"\n=== {label} conf={threshold} rc={result.exit_code} timed_out={result.timed_out} ===", flush=True)
            print(result.output[-8000:], flush=True)
            if result.exit_code == 0 and "RESULT OK" in result.output:
                fetched = session.run(f"base64 -w0 {output}", timeout=120)
                payload = "".join(fetched.output.split())
                annotated = PROJECT / "logs" / f"yolo-camera1-{label}-annotated.jpg"
                annotated.write_bytes(base64.b64decode(payload))
                print(f"SAVED {annotated} ({annotated.stat().st_size} bytes)", flush=True)
        return 0
    finally:
        session.disconnect()
        print("DISCONNECTED", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
