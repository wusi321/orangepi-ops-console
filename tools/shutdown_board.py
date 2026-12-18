"""Gracefully power off the board over the serial console.

Used only after explicit user instruction.  The dashboard must be disconnected
from COM10 first.  No cleanup command is sent after poweroff.
"""
import os
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dsh_serial import SerialSession, clean_terminal  # noqa: E402

session = SerialSession(
    port=os.environ.get("BOARD_PORT", "COM10"),
    baud=int(os.environ.get("BOARD_BAUD", "115200")),
    username=os.environ.get("BOARD_USER", "root"),
    password=os.environ.get("BOARD_PASS", ""),
    log_dir=PROJECT / "logs",
)
try:
    session.connect()
    print("connected; running sync", flush=True)
    result = session.run("sync", timeout=20)
    print("sync rc=", result.exit_code, flush=True)
    # Raw send because systemd may cut the console before a marker can return.
    session._send("systemctl poweroff\r")
    deadline = time.time() + 35
    while time.time() < deadline:
        time.sleep(1)
        text = clean_terminal(session._snapshot())
        tail = text[-2000:]
        if "Power down" in text or "reboot: Power down" in text or "Shutting down" in text:
            print(tail, flush=True)
            # Keep reading a few seconds for the final shutdown messages.
            time.sleep(4)
            print(clean_terminal(session._snapshot())[-3000:], flush=True)
            break
    else:
        print("waiting period ended; last output:", flush=True)
        print(clean_terminal(session._snapshot())[-3000:], flush=True)
finally:
    try:
        session._close_transport()
    except Exception:
        pass
