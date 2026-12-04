"""The Pi's Bluetooth goes quiet two minutes after the program starts (standard variant).

Visible and "fast connectable", as BlueZ sets the radio up (main.conf FastConnectable=true, mtspi-adapters makes it
visible), the radio listens for devices that call it for 11.25 ms every 160 ms and answers searches every 2.56 s,
all ride long: radio time taken from the music going to the bike. On the ride of 3 Dec 2026 a switch-off made by
hand 120 s after power-on gave a clean ride. The rule:
- no device paired when the program starts (a new card): visible and fast connectable until power-off, so the
  phone and the bike can be paired without hurry;
- at least one device paired: visible and fast connectable for QUIET_AFTER_S (BT_QUIET_AFTER in /etc/default/mtspi,
  0 = never quiet), then neither. The radio still listens for the devices it knows, every 1.28 s as usual, so the
  bike and the iPhone reconnect as before. Pairing a new device then needs the next power-on (or the bench command
  "btvisible", which makes the Pi visible again for the same time).
- the choice is made once, at the start. If something switches the radio back on afterwards (the radio restarted
  and mtspi-adapters set it up again, BlueZ restarted) it is switched off again within CHECK_EVERY_S.

Visible goes through BlueZ (Adapter1.Discoverable). Fast connectable has no BlueZ property: it is asked of the kernel
through the Bluetooth management socket (the same command as "btmgmt fast-conn off"). The kernel lets anyone read
the setting, but changing it needs CAP_NET_ADMIN, which mtspi-bridge.service gives the bridge; without it the line
in the log says so and only the visibility is switched off.
"""
from __future__ import annotations

import asyncio
import ctypes
import os
import select
import socket
import struct
import time

from dbus_fast import Variant

from mtspi import bluez

QUIET_AFTER_S = 120       # seconds after the start; BT_QUIET_AFTER / --bt-quiet-after, 0 = never quiet
CHECK_EVERY_S = 10        # once quiet: how often it looks whether something switched the radio back on

# Bluetooth management socket (Linux; BlueZ doc/mgmt-protocol.rst)
AF_BLUETOOTH, BTPROTO_HCI, HCI_DEV_NONE, HCI_CHANNEL_CONTROL = 31, 1, 0xFFFF, 3
OP_READ_INFO, OP_SET_FAST_CONNECTABLE = 0x0004, 0x0008
EV_CMD_COMPLETE, EV_CMD_STATUS = 0x0001, 0x0002
SETTING_FAST_CONNECTABLE = 1 << 2
STATUS_PERMISSION_DENIED = 0x14


class MgmtError(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__("not allowed (the program lacks CAP_NET_ADMIN)" if status == STATUS_PERMISSION_DENIED
                         else f"status 0x{status:02x}")


def _mgmt(op, index, params=b"", timeout=3.0):
    """One command on a management socket of its own; the reply's return parameters (MgmtError if refused)."""
    s = socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)
    try:
        # Python's own bind() of an HCI socket always picks the raw channel, so the control channel is bound by libc
        addr = struct.pack("<HHH", AF_BLUETOOTH, HCI_DEV_NONE, HCI_CHANNEL_CONTROL)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.bind(s.fileno(), ctypes.c_char_p(addr), len(addr)) != 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        s.send(struct.pack("<HHH", op, index, len(params)) + params)
        end = time.monotonic() + timeout
        while True:       # the socket also gets every other event of the radio: wait for the answer to this command
            left = end - time.monotonic()
            if left <= 0 or not select.select([s], [], [], left)[0]:
                raise TimeoutError(f"no answer to management command 0x{op:04x}")
            data = s.recv(1024)
            if len(data) < 9:
                continue
            ev, idx, _ = struct.unpack_from("<HHH", data)
            rop, status = struct.unpack_from("<HB", data, 6)
            if ev in (EV_CMD_COMPLETE, EV_CMD_STATUS) and idx == index and rop == op:
                if status:
                    raise MgmtError(status)
                return data[9:]
    finally:
        s.close()


def fast_connectable(index, on=None):
    """Radio hciN: reads (on=None) or sets fast connectable; True/False as the kernel has it afterwards."""
    if on is None:
        info = _mgmt(OP_READ_INFO, index)
        settings = struct.unpack_from("<I", info, 13)[0]     # after address 6, version 1, maker 2, supported 4
    else:
        settings = struct.unpack_from("<I", _mgmt(OP_SET_FAST_CONNECTABLE, index, bytes([1 if on else 0])))[0]
    return bool(settings & SETTING_FAST_CONNECTABLE)


class RadioQuiet:
    """The choice and the watching (bridge.bt_quiet). read/set_* are the system's own; tests put fakes in their place."""

    def __init__(self, log, after_s=None):
        self.log = log
        self.after_s = QUIET_AFTER_S if after_s is None else after_s
        self.started = time.monotonic()
        self.visible_until = None       # while quiet: "btvisible" asked for the radio to be visible until then
        self.no_fast = set()            # radios whose fast connectable cannot be changed (already said in the log)
        self.bus = None

    # ---------------------------------------------------------------- the system
    async def objects(self):
        if not self.bus:
            self.bus = await bluez.system_bus()
        try:
            return (await asyncio.wait_for(bluez.call(self.bus, "org.bluez", "/", "org.freedesktop.DBus.ObjectManager",
                                                      "GetManagedObjects"), 8))[0]
        except Exception:
            self.bus.disconnect()
            self.bus = None
            raise

    async def set_discoverable(self, radio, on):
        await asyncio.wait_for(bluez.call(self.bus, "org.bluez", radio, "org.freedesktop.DBus.Properties", "Set", "ssv",
                                          ["org.bluez.Adapter1", "Discoverable", Variant("b", on)]), 8)

    async def fast(self, radio, on=None):
        return await asyncio.to_thread(fast_connectable, int(radio.rsplit("hci", 1)[1]), on)

    # ---------------------------------------------------------------- the rule
    async def run(self):
        if self.after_s <= 0:
            self.log("bt_visible", why="BT_QUIET_AFTER=0: visible and fast connectable all the time")
            return
        while True:                 # the choice: as soon as BlueZ shows a radio (its pairings are loaded by then)
            try:
                objs = await self.objects()
                if any("org.bluez.Adapter1" in i for i in objs.values()):
                    break
            except Exception:
                pass
            await asyncio.sleep(2)
        own = {bluez._v(i["org.bluez.Adapter1"].get("Address")) for i in objs.values() if "org.bluez.Adapter1" in i}
        paired = sum(1 for i in objs.values() if "org.bluez.Device1" in i and bluez._v(i["org.bluez.Device1"].get("Paired"))
                     and bluez._v(i["org.bluez.Device1"].get("Address")) not in own)
        if not paired:
            self.log("bt_visible", why="no device paired yet: visible until power-off, to pair the phone and the bike")
            return
        await asyncio.sleep(max(0.0, self.started + self.after_s - time.monotonic()))
        first, last_error = True, None
        while True:
            try:
                changed = await self.quiet_now()          # None while "btvisible" lasts
                ended = changed is not None and changed.pop("ended", False)
                if changed is not None and first:
                    first = False
                    self.log("bt_quiet", after_s=self.after_s, paired=paired, **changed,
                             why=f"{paired} device(s) paired at the start: not visible and not fast connectable after "
                                 f"{self.after_s} s (bike and iPhone still reconnect)")
                elif changed and changed.get("switched_off"):
                    self.log("bt_quiet_again", **changed, why="the bench's btvisible time is over" if ended
                             else "something switched the radio back on")
                last_error = None
            except Exception as e:
                error = f"{type(e).__name__}: {e}"[:160]
                if error != last_error:               # BlueZ down for a while: one line, not one every ten seconds
                    self.log("bt_quiet_error", error=error)
                last_error = error
            await asyncio.sleep(CHECK_EVERY_S)

    async def quiet_now(self):
        """Switches visibility and fast connectable off on every radio (nothing while "btvisible" lasts).
        Returns what was found switched on and switched off, for the log; None while "btvisible" lasts."""
        ended = self.visible_until is not None
        if ended:
            if time.monotonic() < self.visible_until:
                return None
            self.visible_until = None
        objs = await self.objects()
        off, kept = [], {}
        for radio, i in sorted(objs.items()):
            a = i.get("org.bluez.Adapter1")
            if a is None:
                continue
            name = radio.rsplit("/", 1)[-1]
            if bluez._v(a.get("Discoverable")):
                await self.set_discoverable(radio, False)
                off.append(name + " visible")
            if radio in self.no_fast:
                continue
            try:
                if await self.fast(radio):
                    await self.fast(radio, False)
                    off.append(name + " fast connectable")
            except (OSError, MgmtError) as e:
                self.no_fast.add(radio)            # the same answer would come every time: said once
                kept[name] = f"fast connectable left on: {e}"[:120]
        out = {"switched_off": off}
        if ended:
            out["ended"] = True
        if kept:
            out["left_on"] = kept
        return out

    async def visible_for(self, seconds):
        """Bench ("btvisible"): visible and fast connectable again for a while, then quiet again by itself."""
        objs = await self.objects()
        for radio, i in sorted(objs.items()):
            if "org.bluez.Adapter1" in i:
                await self.set_discoverable(radio, True)
                if radio not in self.no_fast:
                    try:
                        await self.fast(radio, True)
                    except (OSError, MgmtError):
                        pass
        self.visible_until = time.monotonic() + seconds
        self.log("bt_visible", seconds=seconds, why="asked from the bench (btvisible)")
