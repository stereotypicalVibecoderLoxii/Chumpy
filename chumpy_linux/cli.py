"""chumpyctl — CLI and IPC client for Hyprland keybinds, Quickshell, and Waybar."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from dataclasses import replace

from .core.models import STANDALONE_SUBSCRIPTION_ID, TunnelMode
from .core.storage import ChumpyStorage
from .core.wayland import gui_ipc_socket_path
from .gui.flags import split_leading_flag_and_stickers


def send_gui_command(cmd: dict, timeout: float = 5.0) -> dict | None:
    sock_path = gui_ipc_socket_path()
    if not sock_path.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(sock_path))
            s.sendall((json.dumps(cmd) + "\n").encode("utf-8"))
            chunks: list[bytes] = []
            while True:
                c = s.recv(65536)
                if not c:
                    break
                chunks.append(c)
                if b"\n" in c:
                    break
            return json.loads(b"".join(chunks).decode("utf-8"))
    except Exception:
        return None


def _offline_status(storage: ChumpyStorage) -> dict:
    conn = storage.load_connection_settings()
    ui = storage.load_ui_settings()
    prof = (
        storage.get_profile(conn.selected_profile_id)
        if conn.selected_profile_id
        else None
    )
    sub = (
        storage.get_subscription(conn.selected_subscription_id)
        if conn.selected_subscription_id
        and conn.selected_subscription_id != STANDALONE_SUBSCRIPTION_ID
        else None
    )
    flag, clean = "", ""
    if prof is not None:
        raw_lbl = prof.display_label(ui.mask_addresses)
        flag_opt, _stickers, clean = split_leading_flag_and_stickers(raw_lbl, ui.emoji_stickers)
        flag = flag_opt or ""
    standalone_lbl = "Standalone configs" if ui.language == "en" else "Отдельные конфиги"
    return {
        "ok": True,
        "gui_running": False,
        "state": "DOWN",
        "mode": conn.tunnel_mode.value,
        "server": clean,
        "flag": flag,
        "profile_id": prof.id if prof else None,
        "subscription": sub.name if sub else (standalone_lbl if conn.selected_subscription_id == STANDALONE_SUBSCRIPTION_ID else ""),
        "ping_ms": prof.test_delay_millis if prof else None,
        "rx_bytes": 0,
        "tx_bytes": 0,
        "rx_bps": 0,
        "tx_bps": 0,
        "uptime_sec": 0,
        "socks_port": conn.local_socks_port,
        "http_port": conn.local_http_port,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chumpyctl", description="Control Chumpy VPN from CLI / Hyprland / Quickshell")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show tunnel status (for Waybar / Quickshell)")
    p_status.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    sub.add_parser("connect", help="Connect active server")
    sub.add_parser("disconnect", help="Disconnect active tunnel")
    sub.add_parser("toggle", help="Toggle VPN connection")
    sub.add_parser("show", help="Show or raise the GUI window")
    sub.add_parser("ping", help="Measure latency for servers")
    sub.add_parser("update", help="Refresh active subscription")

    p_mode = sub.add_parser("mode", help="Get or set mode (tun / proxy / mixed)")
    p_mode.add_argument("value", nargs="?", choices=["tun", "proxy", "mixed"])

    p_srv = sub.add_parser("server", help="Select server by id, next, or prev")
    p_srv.add_argument("target", choices=["next", "prev"], nargs="?", default=None)
    p_srv.add_argument("--id", dest="profile_id", default=None)

    p_servers = sub.add_parser("servers", help="List servers in current subscription")
    p_servers.add_argument("--json", action="store_true")

    p_add = sub.add_parser("add", help="Import subscription URL, chumpy:// link, or config")
    p_add.add_argument("value")

    args = parser.parse_args(argv)
    storage = ChumpyStorage()

    try:
        if args.command == "status":
            resp = send_gui_command({"cmd": "status"}) or _offline_status(storage)
            if args.json:
                print(json.dumps(resp, ensure_ascii=False))
            else:
                st = resp.get("state", "DOWN")
                mode = resp.get("mode", "TUN")
                srv = resp.get("server") or "—"
                ping = f"{resp['ping_ms']} ms" if resp.get("ping_ms") else "—"
                print(f"{st} [{mode}] · {srv} ({ping})")
            return 0

        if args.command == "mode":
            if args.value is None:
                resp = send_gui_command({"cmd": "status"}) or _offline_status(storage)
                print(resp.get("mode", "TUN"))
                return 0
            new_mode = TunnelMode(args.value.upper())
            resp = send_gui_command({"cmd": "set_mode", "mode": new_mode.value})
            if resp is None:
                conn = storage.load_connection_settings()
                storage.save_connection_settings(replace(conn, tunnel_mode=new_mode))
            print(new_mode.value)
            return 0

        if args.command == "servers":
            resp = send_gui_command({"cmd": "servers"})
            if resp is None:
                conn = storage.load_connection_settings()
                ui = storage.load_ui_settings()
                rows = []
                for p in storage.list_profiles(conn.selected_subscription_id):
                    if p.concealed:
                        continue
                    flag_opt, _stk, clean = split_leading_flag_and_stickers(
                        p.display_label(ui.mask_addresses), ui.emoji_stickers
                    )
                    rows.append(
                        {
                            "id": p.id,
                            "name": clean,
                            "flag": flag_opt or "",
                            "type": p.type.value,
                            "ping_ms": p.test_delay_millis,
                            "pinned": p.pinned,
                            "selected": p.id == conn.selected_profile_id,
                        }
                    )
            else:
                rows = [
                    {
                        "id": r.get("id", ""),
                        "name": r.get("name", r.get("title", "")),
                        "flag": r.get("flag", ""),
                        "type": r.get("type", ""),
                        "ping_ms": (
                            r["ping_ms"]
                            if "ping_ms" in r
                            else (r["pingMs"] if r.get("pingMs", -1) >= 0 else None)
                        ),
                        "pinned": bool(r.get("pinned")),
                        "selected": bool(r.get("selected")),
                    }
                    for r in resp.get("servers", [])
                ]
            if args.json:
                print(json.dumps(rows, ensure_ascii=False))
            else:
                for r in rows:
                    mark = "*" if r.get("selected") else ("📌" if r.get("pinned") else " ")
                    ping = f"{r['ping_ms']}ms" if r.get("ping_ms") is not None else "—"
                    print(f"{mark} {r['id']}  {r['name']} ({r['type']}, {ping})")
            return 0

        if args.command in ("connect", "disconnect", "toggle", "show", "ping", "update"):
            resp = send_gui_command({"cmd": args.command})
            if resp is None:
                print("Chumpy GUI is not running.", file=sys.stderr)
                return 1
            if not resp.get("ok", True):
                print(resp.get("error", "Command failed"), file=sys.stderr)
                return 1
            return 0

        if args.command == "server":
            payload: dict = {"cmd": "select_server"}
            if args.profile_id:
                payload["profile_id"] = args.profile_id
            elif args.target:
                payload["step"] = args.target
            resp = send_gui_command(payload)
            if resp is None:
                print("Chumpy GUI is not running.", file=sys.stderr)
                return 1
            if not resp.get("ok", True):
                print(resp.get("error", "Failed"), file=sys.stderr)
                return 1
            return 0

        if args.command == "add":
            resp = send_gui_command({"cmd": "add", "value": args.value}, timeout=30.0)
            if resp is None:
                print("Chumpy GUI is not running.", file=sys.stderr)
                return 1
            if not resp.get("ok", True):
                print(resp.get("error", "Import failed"), file=sys.stderr)
                return 1
            return 0

        return 0
    finally:
        storage.close()


if __name__ == "__main__":
    sys.exit(main())
