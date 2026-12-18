"""Connect the board to a Wi-Fi network over the USB-TTL serial console.

Usage:
    WIFI_SSID="..." WIFI_PASS="..." python tools/wifi.py scan
    WIFI_SSID="..." WIFI_PASS="..." python tools/wifi.py connect

Credentials are read from the environment so they are not stored in this file.
The dashboard must be disconnected from COM10 before this helper runs.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dsh_serial import SerialSession  # noqa: E402

SSID = os.environ.get("WIFI_SSID", "")
PASSWORD = os.environ.get("WIFI_PASS", "")
PORT = os.environ.get("BOARD_PORT", "COM10")
BAUD = int(os.environ.get("BOARD_BAUD", "115200"))


def show(title: str, result) -> None:
    print(f"\n===== {title} (rc={result.exit_code}, {result.duration_ms}ms) =====", flush=True)
    print(result.output, flush=True)
    if result.timed_out:
        print("[TIMEOUT]", flush=True)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "scan"
    if mode == "connect" and (not SSID or not PASSWORD):
        print("WIFI_SSID / WIFI_PASS missing", file=sys.stderr)
        return 2

    session = SerialSession(
        port=PORT,
        baud=BAUD,
        username=os.environ.get("BOARD_USER", "root"),
        password=os.environ.get("BOARD_PASS", ""),
        log_dir=PROJECT / "logs",
    )
    try:
        session.connect()
        if mode == "scan":
            for title, cmd, timeout in [
                ("wifi radio", "nmcli radio wifi 2>&1", 20),
                ("rfkill", "rfkill list wifi 2>&1", 20),
                ("regulatory domain", "iw reg get 2>&1 | head -20", 20),
                ("interfaces", "nmcli device status 2>&1", 20),
                ("known connections", "nmcli -f NAME,TYPE,DEVICE connection show 2>&1 | head -30", 20),
                (
                    "wifi scan",
                    "nmcli -f IN-USE,SSID,SIGNAL,SECURITY,CHAN device wifi list --rescan yes 2>&1",
                    60,
                ),
            ]:
                show(title, session.run(cmd, timeout=timeout))
            return 0

        # 1) Backup network configuration before creating/updating a profile.
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"/root/backups/network-backup-{stamp}.tar.gz"
        backup_cmd = (
            "mkdir -p /root/backups; "
            f"tar -czf {shlex.quote(backup)} "
            "/etc/NetworkManager/system-connections /etc/NetworkManager/NetworkManager.conf "
            "/etc/netplan 2>&1; echo ---BACKUP---; ls -lh " + shlex.quote(backup)
        )
        show("network backup", session.run(backup_cmd, timeout=30))

        # 2) Base state and scan.
        for title, cmd, timeout in [
            ("wifi radio", "nmcli radio wifi 2>&1", 20),
            ("rfkill", "rfkill list wifi 2>&1", 20),
            ("interfaces", "nmcli device status 2>&1", 20),
            (
                "wifi scan",
                "nmcli -f IN-USE,SSID,SIGNAL,SECURITY,CHAN device wifi list --rescan yes 2>&1",
                60,
            ),
        ]:
            show(title, session.run(cmd, timeout=timeout))

        # Make sure the radio is enabled.  This is part of the approved Wi-Fi
        # bring-up and does not alter unrelated system services.
        radio = session.run("nmcli radio wifi 2>&1", timeout=15).output.strip().lower()
        if radio != "enabled":
            show("enable wifi radio", session.run("nmcli radio wifi on 2>&1", timeout=20))
            time.sleep(2)
        rfkill = session.run("rfkill list wifi 2>&1", timeout=15)
        if "Soft blocked: yes" in rfkill.output or "Hard blocked: yes" in rfkill.output:
            show("unblock wifi", session.run("rfkill unblock wifi 2>&1", timeout=20))
            time.sleep(2)

        ssid_q = shlex.quote(SSID)
        pass_q = shlex.quote(PASSWORD)
        connect_cmd = (
            "nmcli -w 45 device wifi connect "
            f"{ssid_q} password {pass_q} ifname wlan0 2>&1"
        )
        result = session.run(connect_cmd, timeout=75)
        show("wifi connect", result)

        # If the network is hidden, scan output cannot confirm it.  Try once
        # more with hidden=yes only when the first attempt reports no SSID.
        combined = result.output.lower()
        if result.exit_code != 0 and ("no network with ssid" in combined or "not found" in combined):
            hidden_cmd = (
                "nmcli -w 45 device wifi connect "
                f"{ssid_q} password {pass_q} ifname wlan0 hidden yes 2>&1"
            )
            show("wifi connect (hidden fallback)", session.run(hidden_cmd, timeout=75))

        time.sleep(3)
        # 3) Verify link, address, routes, DNS and timing.
        for title, cmd, timeout in [
            ("interface state", "nmcli device status 2>&1", 20),
            ("wifi link", "iw dev wlan0 link 2>&1", 20),
            ("address", "ip -br addr show wlan0 2>&1", 20),
            ("route", "ip route 2>&1", 20),
            (
                "ip4/dns",
                "nmcli -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS device show wlan0 2>&1 | head -30",
                20,
            ),
            ("dns resolution", "getent hosts repo.huaweicloud.com 2>&1; echo RC=$?", 25),
            ("internet probe", "ping -c 2 -W 2 223.5.5.5 2>&1 | tail -5", 20),
            ("time", "date -Is; timedatectl 2>&1 | head -15", 20),
        ]:
            show(title, session.run(cmd, timeout=timeout))
        return 0
    finally:
        session.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
