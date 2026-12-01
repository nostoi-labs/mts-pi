#!/usr/bin/env python3
"""Why a Bluetooth link ended, written down.

When the bike's link drops, BlueZ and our own programs only see that it is gone ("Connection timed out"); the radio
itself says why, in the event it sends for every link that closes. On 29 Nov 2026 the whole link to the bike was
lost for seven seconds at the end of a ride and nothing in the logs could tell a lost signal from a link the bike
closed. This listens to the radio's own events (it sends nothing) and writes one JSON line for every link that opens
or closes, with the reason in words, and for every voice link somebody asks for: an iPhone set to send its calls to a
"Bluetooth headset" asks the Pi for one at every call, and that request is the first sign of it.

Lines go to standard output (the system journal) and, with MTSPI_LOG_DIR set, to bt-links.jsonl in that folder.
Needs CAP_NET_RAW (mtspi-btlinks.service gives it)."""
import json
import os
import socket
import struct
import sys
import time

REASONS = {0x04: "no answer: the other side is not there (page timeout)", 0x05: "authentication failed", 0x08: "timeout: the other side stopped answering (signal lost)",
           0x13: "closed by the other side", 0x14: "closed by the other side (low on resources)",
           0x15: "closed by the other side (switching off)", 0x16: "closed by the Pi",
           0x1A: "unsupported feature", 0x22: "timeout inside the radio (LMP)", 0x28: "instant passed",
           0x3B: "connection parameters refused", 0x3D: "encryption check failed", 0x3E: "never got established"}
LINK = {0: "voice (SCO)", 1: "data (ACL)", 2: "voice (eSCO)"}
EV_CONN_COMPLETE, EV_CONN_REQUEST, EV_DISCONN_COMPLETE, EV_SYNC_COMPLETE = 0x03, 0x04, 0x05, 0x2C


def addr(b):
    return ":".join(f"{x:02X}" for x in reversed(b))


def read_event(p, links):
    """One packet from the radio → the line to write (a dict) or None. `links` (handle → (address, kind)) is kept
    up to date: the event that closes a link carries only its handle."""
    if len(p) < 3 or p[0] != 0x04:
        return None
    ev, d = p[1], p[3:]
    if ev == EV_CONN_REQUEST and len(d) >= 10:
        kind = LINK.get(d[9], str(d[9]))
        return {"event": "bt_link_asked", "peer": addr(d[0:6]), "kind": kind} if d[9] != 1 else None
    if ev in (EV_CONN_COMPLETE, EV_SYNC_COMPLETE) and len(d) >= 10:
        status, handle = d[0], struct.unpack_from("<H", d, 1)[0] & 0x0FFF
        kind = LINK.get(d[9], str(d[9]))
        if status:
            return {"event": "bt_link_failed", "peer": addr(d[3:9]), "kind": kind, "status": status,
                    "why": REASONS.get(status, f"code 0x{status:02X}")}
        links[handle] = (addr(d[3:9]), kind)
        return {"event": "bt_link_open", "peer": addr(d[3:9]), "kind": kind, "handle": handle}
    if ev == EV_DISCONN_COMPLETE and len(d) >= 4:
        handle, reason = struct.unpack_from("<H", d, 1)[0] & 0x0FFF, d[3]
        peer, kind = links.pop(handle, (None, None))
        return {"event": "bt_link_closed", "peer": peer, "kind": kind, "handle": handle, "reason": reason,
                "why": REASONS.get(reason, f"code 0x{reason:02X}")}
    return None


def repeated(line, failed, now, every_s=300.0):
    """True for a failed attempt that says nothing new: the same peer failing in the same way within five minutes.
    At home the Pi calls the bike every nine seconds and gets no answer every time (seen on its first evening)."""
    if line.get("event") != "bt_link_failed":
        return False
    key = (line.get("peer"), line.get("status"))
    if now - failed.get(key, -1e9) < every_s:
        return True
    failed[key] = now
    return False


def open_links(sock, dev=0):
    """The links that are already up when this starts (handle → (address, kind))."""
    import fcntl
    links = {}
    try:
        buf = bytearray(struct.pack("<HH", dev, 16) + bytes(16 * 16))
        fcntl.ioctl(sock.fileno(), 0x800448D4, buf)                      # HCIGETCONNLIST
        for i in range(min(struct.unpack_from("<H", buf, 2)[0], 16)):
            o = 4 + 16 * i
            links[struct.unpack_from("<H", buf, o)[0]] = (addr(buf[o + 2:o + 8]), LINK.get(buf[o + 8], "?"))
    except OSError:
        pass
    return links


def main():
    dev = int(os.environ.get("BT_DEV", "0"))
    out = None
    folder = os.environ.get("MTSPI_LOG_DIR")
    if folder:
        try:
            path = os.path.join(folder, "bt-links.jsonl")
            if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
                os.replace(path, path + ".1")
            out = open(path, "a", buffering=1)
        except OSError:
            out = None
    while True:
        try:
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
            s.bind((dev,))
            low = (1 << EV_CONN_COMPLETE) | (1 << EV_CONN_REQUEST) | (1 << EV_DISCONN_COMPLETE)
            s.setsockopt(socket.SOL_HCI, socket.HCI_FILTER, struct.pack("<IIIH2x", 1 << 4, low, 1 << (EV_SYNC_COMPLETE - 32), 0))
        except OSError as e:
            print(json.dumps({"t": round(time.time(), 3), "event": "bt_links_waiting", "error": str(e)[:80]}), flush=True)
            time.sleep(10)
            continue
        links = open_links(s, dev)
        failed = {}                      # (peer, status) → when it was last written
        while True:
            try:
                line = read_event(s.recv(260), links)
            except OSError:
                break                                                    # the radio restarted: open it again
            if line and repeated(line, failed, time.monotonic()):
                continue
            if line:
                text = json.dumps({"t": round(time.time(), 3), **line})
                print(text, flush=True)
                if out:
                    out.write(text + "\n")
        s.close()
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
