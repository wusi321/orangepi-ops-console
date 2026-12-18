"""Fetch a file from the board over the serial console using base64."""
import base64
import hashlib
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dsh_serial import SerialSession  # noqa: E402

remote = sys.argv[1]
local = Path(sys.argv[2])
session = SerialSession(
    port=os.environ.get("BOARD_PORT", "COM10"),
    baud=int(os.environ.get("BOARD_BAUD", "115200")),
    username=os.environ.get("BOARD_USER", "root"),
    password=os.environ.get("BOARD_PASS", ""),
    log_dir=PROJECT / "logs",
)
try:
    session.connect()
    size = session.run("ls -l " + remote, timeout=20)
    print(size.output, flush=True)
    result = session.run("base64 -w0 " + remote, timeout=180)
    payload = "".join(result.output.split())
    raw = base64.b64decode(payload)
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(raw)
    print(f"local={local} bytes={len(raw)} sha256={hashlib.sha256(raw).hexdigest()}", flush=True)
finally:
    session.disconnect()
