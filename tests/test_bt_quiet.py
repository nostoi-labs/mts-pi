"""The Pi's Bluetooth goes quiet two minutes after the start, if the card already knows a device (mtspi/btquiet.py).
On the ride of 3 Dec 2026 the same switch-off made by hand gave a clean ride. Fake BlueZ and fake kernel here.
python -m pytest tests, or python tests/test_bt_quiet.py"""
import asyncio
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from mtspi import btquiet  # noqa: E402

RADIO = "/org/bluez/hci0"
OWN = "AA:BB:CC:00:00:00"            # made-up addresses


class FakeRadio(btquiet.RadioQuiet):
    def __init__(self, devices, after_s=0.05, fast_error=None):
        self.logs = []
        super().__init__(lambda e, **kw: self.logs.append((e, kw)), after_s)
        self.devices = devices
        self.discoverable, self.fast_on = True, True       # as BlueZ and main.conf leave the radio at the start
        self.fast_error = fast_error
        self.fast_sets = []

    async def objects(self):
        objs = {RADIO: {"org.bluez.Adapter1": {"Address": OWN, "Discoverable": self.discoverable}}}
        for i, (addr, paired) in enumerate(self.devices):
            objs[f"{RADIO}/dev_{i}"] = {"org.bluez.Device1": {"Address": addr, "Paired": paired}}
        return objs

    async def set_discoverable(self, radio, on):
        assert radio == RADIO
        self.discoverable = on

    async def fast(self, radio, on=None):
        if on is None:
            return self.fast_on
        self.fast_sets.append(on)
        if self.fast_error:
            raise self.fast_error
        self.fast_on = on
        return on


def run_for(r, seconds, during=None):
    async def main():
        task = asyncio.ensure_future(r.run())
        if during:
            await during(r)
        await asyncio.sleep(seconds)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    saved = btquiet.CHECK_EVERY_S
    btquiet.CHECK_EVERY_S = 0.01
    try:
        asyncio.run(main())
    finally:
        btquiet.CHECK_EVERY_S = saved
    return [e for e, _ in r.logs]


def test_a_new_card_stays_visible_and_fast():
    r = FakeRadio([("AA:BB:CC:00:00:01", False)])          # seen but never paired: still a new card
    assert run_for(r, 0.2) == ["bt_visible"]
    assert r.discoverable and r.fast_on and not r.fast_sets
    assert "no device paired" in r.logs[0][1]["why"]


def test_the_pi_paired_with_its_own_other_radio_is_not_a_device():
    r = FakeRadio([(OWN, True)])
    assert run_for(r, 0.2) == ["bt_visible"] and r.discoverable and r.fast_on


def test_a_card_that_knows_a_device_goes_quiet_after_the_time_and_not_before():
    r = FakeRadio([("AA:BB:CC:00:00:01", True), ("AA:BB:CC:00:00:02", False)], after_s=0.3)

    async def before(r):
        await asyncio.sleep(0.15)
        assert r.discoverable and r.fast_on and r.logs == []      # the first part of the time: untouched
    assert run_for(r, 0.4, before) == ["bt_quiet"]
    assert not r.discoverable and not r.fast_on
    kw = r.logs[0][1]
    assert kw["paired"] == 1 and kw["switched_off"] == ["hci0 visible", "hci0 fast connectable"] and "left_on" not in kw


def test_switched_back_on_by_something_else_it_goes_quiet_again():
    r = FakeRadio([("AA:BB:CC:00:00:01", True)])

    async def radio_set_up_again(r):          # the radio restarted and mtspi-adapters made it visible again
        await asyncio.sleep(0.15)
        r.discoverable = r.fast_on = True
    assert run_for(r, 0.3, radio_set_up_again) == ["bt_quiet", "bt_quiet_again"]
    assert not r.discoverable and not r.fast_on
    assert r.logs[1][1]["why"] == "something switched the radio back on"


def test_without_the_capability_visibility_still_goes_off_and_it_is_said_once():
    r = FakeRadio([("AA:BB:CC:00:00:01", True)], fast_error=btquiet.MgmtError(btquiet.STATUS_PERMISSION_DENIED))
    assert run_for(r, 0.3) == ["bt_quiet"]
    assert not r.discoverable and r.fast_on and r.fast_sets == [False]     # tried once, not every ten seconds
    assert "CAP_NET_ADMIN" in r.logs[0][1]["left_on"]["hci0"]


def test_zero_means_never_quiet():
    r = FakeRadio([("AA:BB:CC:00:00:01", True)], after_s=0)
    assert run_for(r, 0.1) == ["bt_visible"] and r.discoverable and r.fast_on


def test_btvisible_makes_it_visible_for_a_while_then_quiet_again():
    r = FakeRadio([("AA:BB:CC:00:00:01", True)])

    async def bench(r):
        await asyncio.sleep(0.15)
        assert not r.discoverable
        await r.visible_for(0.2)
        assert r.discoverable and r.fast_on
        await asyncio.sleep(0.1)
        assert r.discoverable and r.fast_on                           # still within the time asked for
    assert run_for(r, 0.25, bench) == ["bt_quiet", "bt_visible", "bt_quiet_again"]
    assert not r.discoverable and not r.fast_on
    assert r.logs[2][1]["why"] == "the bench's btvisible time is over"


# ------------------------------------------------------------------ the kernel's management socket
class FakeSock:
    """Gives back the replies it was loaded with; keeps what was sent."""

    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def fileno(self):
        return 99

    def send(self, data):
        self.sent.append(data)

    def recv(self, n):
        return self.replies.pop(0)

    def close(self):
        pass


def with_kernel(replies, fn):
    sock = FakeSock(replies)

    class Libc:
        def bind(self, fd, addr, size):
            Libc.addr = addr.value if hasattr(addr, "value") else addr
            return 0
    saved = btquiet.socket.socket, btquiet.ctypes.CDLL, btquiet.select.select
    btquiet.socket.socket = lambda *a: sock
    btquiet.ctypes.CDLL = lambda *a, **kw: Libc()
    btquiet.select.select = lambda r, w, x, t: (r, [], [])
    try:
        return fn(), sock
    finally:
        btquiet.socket.socket, btquiet.ctypes.CDLL, btquiet.select.select = saved


def event(code, index, payload):
    return struct.pack("<HHH", code, index, len(payload)) + payload


def test_fast_connectable_off_is_the_management_command_8_and_other_events_are_skipped():
    other = event(0x0006, 0, struct.pack("<I", 0x1B))                                 # "new settings", not our answer
    done = event(btquiet.EV_CMD_COMPLETE, 0, struct.pack("<HB", 0x0008, 0) + struct.pack("<I", 0x1B & ~4))
    on, sock = with_kernel([other, done], lambda: btquiet.fast_connectable(0, False))
    assert on is False
    assert sock.sent == [struct.pack("<HHH", 0x0008, 0, 1) + b"\x00"]


def test_fast_connectable_is_read_from_the_controller_information():
    info = b"\x01" * 6 + b"\x09" + b"\x0f\x00" + struct.pack("<I", 0xFFFF) + struct.pack("<I", 0x1F) + b"\x00" * 263
    reply = event(btquiet.EV_CMD_COMPLETE, 0, struct.pack("<HB", 0x0004, 0) + info)
    on, sock = with_kernel([reply], lambda: btquiet.fast_connectable(0))
    assert on is True and sock.sent == [struct.pack("<HHH", 0x0004, 0, 0)]


def test_without_the_capability_the_kernel_says_permission_denied():
    denied = event(btquiet.EV_CMD_STATUS, 0, struct.pack("<HB", 0x0008, 0x14))

    def fn():
        try:
            btquiet.fast_connectable(0, False)
        except btquiet.MgmtError as e:
            return e.status
    status, _ = with_kernel([denied], fn)
    assert status == 0x14


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
