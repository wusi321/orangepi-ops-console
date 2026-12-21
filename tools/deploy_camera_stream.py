r"""Deploy and build the CAMERA1 MJPEG helper on the board over SSH.

Usage (PowerShell):
    $env:BOARD_HOST = "192.168.76.200"
    $env:BOARD_PASS = "<root-password>"
    python tools\deploy_camera_stream.py

The patched vendor sample lives in vendor/camera-stream (Apache-2.0).  It adds
a VI-CAMERA1 stdout stream (fd 3 -> SSH) and an ffmpeg NV21 -> MJPEG encoder.
"""
from __future__ import annotations

import io
import os
import tarfile
import sys
from pathlib import Path

import paramiko

PROJECT = Path(__file__).resolve().parent.parent
SOURCE = PROJECT / "vendor" / "camera-stream"
TARGET = "/opt/camera-stream/src"
BUILD = f"{TARGET}/build/vi_stream"


def monitor(command: str, timeout: float = 300.0) -> str:
    channel = client.get_transport().open_session(timeout=15)
    channel.settimeout(timeout)
    channel.exec_command(command)
    chunks: list[str] = []
    while True:
        if channel.recv_ready():
            chunks.append(channel.recv(16384).decode("utf-8", "replace"))
        elif channel.exit_status_ready():
            while channel.recv_ready():
                chunks.append(channel.recv(16384).decode("utf-8", "replace"))
            break
        elif channel.closed:
            break
        else:
            import time as _time
            _time.sleep(0.05)
    return "".join(chunks)


def main() -> int:
    password = os.environ.get("BOARD_PASS", "")
    if not password:
        print("BOARD_PASS is not set", file=sys.stderr)
        return 2
    host = os.environ.get("BOARD_HOST", "192.168.76.200")
    user = os.environ.get("BOARD_USER", "root")
    port = int(os.environ.get("BOARD_PORT", "22"))
    if not SOURCE.is_dir():
        print(f"source not found: {SOURCE}", file=sys.stderr)
        return 2
    global client
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, port, user, password, timeout=15)
    try:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for path in sorted(SOURCE.rglob("*")):
                if not path.is_file():
                    continue
                if "__pycache__" in path.parts or path.suffix.lower() in {".o", ".so", ".pyc"}:
                    continue
                tf.add(path, arcname=str(path.relative_to(SOURCE)))
        sftp = client.open_sftp()
        with sftp.open("/tmp/dsh-camera-stream-src.tar.gz", "wb") as remote:
            remote.write(buf.getvalue())
        sftp.close()
        command = (
            "pkill -x vi_stream || true; "
            f"rm -rf {TARGET} && mkdir -p {TARGET} && "
            f"tar xzf /tmp/dsh-camera-stream-src.tar.gz -C {TARGET} && "
            f"cd {TARGET} && mkdir -p build && cd build && "
            "export NPU_HOST_INC=/usr/local/Ascend/ascend-toolkit/latest/runtime/include "
            "NPU_HOST_LIB=/usr/local/Ascend/ascend-toolkit/latest/aarch64-linux/lib64; "
            "cmake .. -DCMAKE_C_COMPILER=gcc -DCMAKE_SKIP_RPATH=TRUE >/tmp/dsh-camera-stream-cmake.log 2>&1 && "
            "make -j3"
        )
        output = monitor(command, timeout=300)
        print(output[-8000:])
        status = monitor(f"test -x {BUILD} && echo DEPLOY_OK || echo DEPLOY_FAILED")
        print(status.strip())
        return 0 if "DEPLOY_OK" in status else 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
