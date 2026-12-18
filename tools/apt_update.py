"""Back up APT configuration and run a read-mostly APT index refresh on the board.

The dashboard must be disconnected from COM10 while this helper runs.
Deletes nothing; installs/upgrades nothing.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dsh_serial import SerialSession  # noqa: E402

PORT = os.environ.get("BOARD_PORT", "COM10")
BAUD = int(os.environ.get("BOARD_BAUD", "115200"))


def show(title: str, result, output_lines: list[str]) -> None:
    header = f"\n===== {title} (rc={result.exit_code}, {result.duration_ms}ms) ====="
    print(header, flush=True)
    print(result.output, flush=True)
    output_lines.append(header)
    output_lines.append(result.output)
    if result.timed_out:
        print("[TIMEOUT]", flush=True)
        output_lines.append("[TIMEOUT]")


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"/root/backups/apt-sources-{stamp}.tar.gz"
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
        commands = [
            ("apt sources", "cat /etc/apt/sources.list 2>&1; echo ---D---; "
             "grep -RhvE '^[[:space:]]*(#|$)' /etc/apt/sources.list.d 2>&1", 30),
            ("time", "date -Is; timedatectl | head -10", 20),
            ("dns", "getent hosts repo.huaweicloud.com | head -2; echo RC=$?", 20),
            ("mirror http", "curl -I --max-time 10 http://repo.huaweicloud.com/ubuntu-ports/ 2>&1 | head -8", 30),
            ("backup apt config",
             "mkdir -p /root/backups; "
             f"tar -czf {backup} /etc/apt/sources.list /etc/apt/sources.list.d /etc/apt/keyrings 2>&1; "
             f"echo ---BACKUP---; ls -lh {backup}", 40),
            ("apt update",
             "LC_ALL=C DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=2 "
             "-o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 update 2>&1", 240),
            ("apt check", "apt-get check 2>&1", 60),
            ("dpkg audit", "dpkg --audit 2>&1", 30),
            ("apt policy", "apt-cache policy 2>&1 | head -30", 30),
        ]
        for title, cmd, timeout in commands:
            result = session.run(cmd, timeout=timeout)
            show(title, result, lines)
        out = PROJECT / "logs" / f"apt-update-{stamp}.txt"
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"\nSaved output: {out}", flush=True)
        return 0
    finally:
        session.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
