"""The installer for computers (installer/mtspi_installer): which disks it refuses, the image from GitHub, the
writing with its read-back, the settings file. The last test writes a real (small) image to a disk image attached
as a disk, on a Mac only.
python tests/test_installer.py"""
import contextlib
import hashlib
import io
import json
import lzma
import os
import struct
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "installer"))

from mtspi_installer import cards, cli, config, releases, writer  # noqa: E402

# as `diskutil info -plist` describes them on a Mac mini with a USB card reader and a four-bay disk enclosure
SD_IN_USB_READER = {"WholeDisk": True, "TotalSize": 63864569856, "MediaName": "MassStorageClass", "BusProtocol": "USB",
                    "Internal": False, "Removable": True, "RemovableMedia": True, "Ejectable": True,
                    "WritableMedia": True, "VirtualOrPhysical": "Physical", "OSInternalMedia": False}
ENCLOSURE_DISK = dict(SD_IN_USB_READER, TotalSize=4000787030016, MediaName="TDAS", Removable=False, RemovableMedia=False)
INTERNAL_SSD = {"WholeDisk": True, "TotalSize": 1000555581440, "MediaName": "APPLE SSD", "BusProtocol": "Apple Fabric",
                "Internal": True, "Removable": False, "RemovableMedia": False, "Ejectable": False,
                "WritableMedia": True, "VirtualOrPhysical": "Unknown"}
DISK_IMAGE = dict(SD_IN_USB_READER, MediaName="Disk Image", BusProtocol="Disk Image", VirtualOrPhysical="Virtual",
                  TotalSize=19_000_000_000)
BUILT_IN_SLOT = dict(SD_IN_USB_READER, BusProtocol="Secure Digital", Internal=True, MediaName="Built In SDXC Reader")


@contextlib.contextmanager
def raises(kind, text=""):
    try:
        yield
    except kind as e:
        assert text in str(e), f"{text!r} not in {e}"
        return
    raise AssertionError(f"{kind.__name__} was expected")


# ------------------------------------------------------------ which disks

def test_a_card_in_a_reader_is_offered_and_every_other_kind_of_disk_is_refused():
    assert cards.refusal(SD_IN_USB_READER) == ""
    assert cards.refusal(BUILT_IN_SLOT) == ""                       # the slot of a laptop counts as inside the computer
    assert "fixed disk" in cards.refusal(ENCLOSURE_DISK)            # external and "ejectable", but not a card
    assert "inside this computer" in cards.refusal(INTERNAL_SSD)
    assert "disk image" in cards.refusal(DISK_IMAGE)
    assert "too large" in cards.refusal(dict(SD_IN_USB_READER, TotalSize=2 * 10**12))      # a removable 2 TB disk
    assert "too small" in cards.refusal(dict(SD_IN_USB_READER, TotalSize=4 * 10**9))
    assert "write-protected" in cards.refusal(dict(SD_IN_USB_READER, WritableMedia=False))
    assert "system" in cards.refusal(dict(SD_IN_USB_READER, OSInternalMedia=True))
    assert "whole disk" in cards.refusal(dict(SD_IN_USB_READER, WholeDisk=False))          # a partition, not a card
    assert cards.refusal(DISK_IMAGE, allow_virtual=True) == ""      # only the tests ask for this
    assert "fixed disk" in cards.refusal(ENCLOSURE_DISK, allow_virtual=True)


def test_the_list_puts_writable_cards_first_and_never_shows_the_computers_own_disks():
    infos = {"disk0": INTERNAL_SSD, "disk6": ENCLOSURE_DISK, "disk25": SD_IN_USB_READER, "disk3": dict(INTERNAL_SSD)}
    listing = {"AllDisksAndPartitions": [
        {"DeviceIdentifier": "disk0", "Partitions": []},
        {"DeviceIdentifier": "disk3", "APFSPhysicalStores": [], "APFSVolumes": []},
        {"DeviceIdentifier": "disk6", "Partitions": [{"VolumeName": "EFI"}]},
        {"DeviceIdentifier": "disk25", "Partitions": [{"VolumeName": "bootfs"}, {"Content": "Linux"}]}]}
    plist = lambda args: listing if args[0] == "list" else infos[args[-1]]
    found = cards.list_cards(plist=plist) if sys.platform == "darwin" else None
    if found is None:
        return
    assert [(c.device, bool(c.refused)) for c in found] == [("disk25", False), ("disk6", True)]
    assert found[0].volumes == ["bootfs"] and found[0].raw == "/dev/rdisk25" and found[0].gb == 63.9
    assert cards.find("/dev/disk25", plist=plist).device == "disk25" and cards.find("disk9", plist=plist) is None


def test_a_card_swapped_after_it_was_chosen_is_not_the_same_card():
    blank = (("Windows_FAT_32", 63864569856, "NO NAME", "11111111-2222"),)
    mts = (("Windows_FAT_32", 536870912, "bootfs", "72DA48C0-1D73"), ("Linux", 3791650816, "", ""))
    chosen = cards.Card("disk25", 63864569856, "MassStorageClass", layout=blank)
    assert chosen.same_as(cards.Card("disk25", 63864569856, "MassStorageClass", layout=blank))
    assert not chosen.same_as(cards.Card("disk25", 4000787030016, "TDAS", layout=blank))    # the number went to another disk
    assert not chosen.same_as(cards.Card("disk25", 31914983424, "MassStorageClass", layout=blank))
    # another card of the same make in the same reader: same number, same size, same name. What is on it tells them apart
    assert not chosen.same_as(cards.Card("disk25", 63864569856, "MassStorageClass", layout=mts))
    assert not chosen.same_as(cards.Card("disk25", 63864569856, "MassStorageClass", layout=blank, refused="write-protected"))
    assert not chosen.same_as(None)
    assert chosen.as_dict()["id"] == chosen.ident and len(chosen.ident) == 20


def test_two_cards_written_from_the_same_image_are_told_apart_by_the_dates_of_their_files():
    """The working card and a spare made from the same image: same partitions, same names, same identifiers."""
    with tempfile.TemporaryDirectory() as tmp:
        a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
        for d, when in ((a, 1_795_000_000), (b, 1_795_300_000)):
            os.mkdir(d)
            for name in ("mtspi.txt", "cmdline.txt"):
                open(os.path.join(d, name), "w").write("same content\n")
                os.utime(os.path.join(d, name), (when, when))
        assert cards.fingerprint(a) != cards.fingerprint(b) and cards.fingerprint(a) == cards.fingerprint(a)
        assert cards.fingerprint(None) == () and cards.fingerprint(os.path.join(tmp, "nowhere")) == ()
        twin = lambda mount: cards.Card("disk25", 63864569856, "MassStorageClass", layout=(
            ("Windows_FAT_32", 536870912, "bootfs", "72DA48C0", cards.fingerprint(mount)), ("Linux", 3791650816, "", "", ())))
        assert twin(a).same_as(twin(a)) and not twin(a).same_as(twin(b))


def test_the_window_writes_only_the_card_that_was_on_the_screen():
    """The page sends back the word it got with the list; the word dies when the card leaves its place."""
    try:
        from mtspi_installer import app
    except ImportError:                              # no pywebview here
        return
    blank = (("Windows_FAT_32", 63864569856, "NO NAME", "1111"),)
    other = (("Windows_FAT_32", 536870912, "bootfs", "72DA"), ("Linux", 3791650816, "", ""))
    in_reader = [cards.Card("disk25", 63864569856, "MassStorageClass", layout=blank)]
    api, wrote = app.Api(), []
    real = (cards.list_cards, cards.find, cli.install)
    cards.list_cards = lambda allow_virtual=False: list(in_reader)
    cards.find = lambda device, allow_virtual=False: next((c for c in in_reader if c.device == device), None)
    cli.install = lambda card, *a, **k: wrote.append(card.layout) or {"ok": True}
    try:
        shown = api.cards()[0]
        assert shown["token"] and api.cards()[0]["token"] == shown["token"]         # the same card keeps its word
        job = {"card": "disk25", "token": shown["token"], "values": {}}
        api._run(dict(job))
        assert api.job["state"] == "done" and wrote == [blank]
        # the card is taken out and another of the same make goes in, at the same disk number
        in_reader[:] = [cards.Card("disk25", 63864569856, "MassStorageClass", layout=other)]
        api._run(dict(job))                          # ... even before the list has been asked again
        assert api.job["state"] == "error" and "no longer the one" in api.job["message"] and wrote == [blank]
        assert api.cards()[0]["token"] != shown["token"]
        api._run(dict(job))                          # ... and after
        assert api.job["state"] == "error" and wrote == [blank]
        # the same card taken out and put back: the old word is dead, it must be chosen again on the screen
        in_reader[:] = []
        api.cards()
        in_reader[:] = [cards.Card("disk25", 63864569856, "MassStorageClass", layout=blank)]
        api.cards()
        api._run(dict(job))
        assert api.job["state"] == "error" and wrote == [blank]
        api._run({"card": "disk25", "values": {}})   # a page that sends no word writes nothing
        assert api.job["state"] == "error" and wrote == [blank]
    finally:
        cards.list_cards, cards.find, cli.install = real


# ------------------------------------------------------------ the image from GitHub

def release(tag, files, draft=False, prerelease=True):
    return {"tag_name": tag, "name": f"MTS Pi {tag}", "draft": draft, "prerelease": prerelease,
            "published_at": "2026-11-18T23:33:10Z", "html_url": f"https://example.org/{tag}",
            "assets": [{"name": n, "size": 10, "browser_download_url": f"https://example.org/{tag}/{n}"} for n in files]}


def test_the_newest_published_release_with_an_image_is_the_one():
    listed = [release("image-beta8", ["mts-pi-beta8.img.xz", "mts-pi-beta8.img.xz.sha256"], draft=True),
              release("notes-only", ["README.pdf"]),
              release("image-beta7", ["mts-pi-beta7.img.xz", "mts-pi-beta7.img.xz.sha256", "mts-pi-update-beta7.tar.gz"]),
              release("image-beta6", ["mts-pi-beta6.img.xz"])]
    found = releases.pick(listed)
    assert found["version"] == "beta7" and found["name"] == "mts-pi-beta7.img.xz"
    assert found["sha256_url"].endswith("mts-pi-beta7.img.xz.sha256") and found["published"] == "2026-11-18"
    assert releases.pick(listed, allow_beta=False) is None
    assert releases.pick([]) is None
    assert releases.parse_sha256("ab" * 32 + "  mts-pi-beta7.img.xz\n") == "ab" * 32
    assert releases.parse_sha256("<html>Not Found</html>") is None


class Response:
    def __init__(self, read, status):
        self.read, self.status = read, status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Server:
    """Stands in for GitHub: serves one file and its checksum, and can cut the download short once."""

    def __init__(self, data, cut_at=None, checksum=None):
        self.data, self.cut_at, self.requests = data, cut_at, []
        self.checksum = checksum or hashlib.sha256(data).hexdigest()

    def get(self, url, headers=None, timeout=30):
        self.requests.append((url, dict(headers or {})))
        if url.endswith(".sha256"):
            return Response(lambda n=-1: f"{self.checksum}  x\n".encode(), 200)
        start = int((headers or {}).get("Range", "bytes=0-")[6:-1])
        body = io.BytesIO(self.data[start:])

        def read(n=-1):
            if self.cut_at is not None:
                room = self.cut_at - start - body.tell()
                if room <= 0:
                    self.cut_at = None
                    if self.quiet:
                        return b""                  # as a real connection closed early: no error, just no more data
                    raise OSError("connection reset")
                n = min(n, room)
            return body.read(n)
        return Response(read, 206 if start else 200)

    quiet = False


def test_a_download_cut_half_way_goes_on_and_a_damaged_one_is_thrown_away():
    data = os.urandom(900_000)
    image = {"name": "mts-pi-beta7.img.xz", "size": len(data), "url": "https://example.org/i", "sha256_url": "https://example.org/i.sha256"}
    with tempfile.TemporaryDirectory() as tmp:
        server = Server(data, cut_at=400_000)
        with raises(releases.DownloadError, "goes on from where it was"):
            releases.download(image, tmp, get=server.get)
        part = os.path.join(tmp, image["name"] + ".part")
        assert 0 < os.path.getsize(part) < len(data)
        path = releases.download(image, tmp, get=server.get)                # the second try asks only for the rest
        assert open(path, "rb").read() == data and not os.path.exists(part)
        assert server.requests[-1][1]["Range"].startswith("bytes=4")
        before = len(server.requests)
        assert releases.download(image, tmp, get=server.get) == path        # already there and intact: only the checksum is asked
        assert [u for u, _ in server.requests[before:]] == ["https://example.org/i.sha256"]
    with tempfile.TemporaryDirectory() as tmp:
        with raises(releases.DownloadError, "damaged"):
            releases.download(image, tmp, get=Server(data, checksum="0" * 64).get)
        assert os.listdir(tmp) == []                                        # nothing damaged is left to be written to a card


def test_a_connection_that_closes_early_without_an_error_is_not_taken_for_the_whole_file():
    data = os.urandom(600_000)
    for sha_url in ("https://example.org/i.sha256", None):                  # with a published checksum and without
        image = {"name": "mts-pi-beta7.img.xz", "size": len(data), "url": "https://example.org/i", "sha256_url": sha_url}
        with tempfile.TemporaryDirectory() as tmp:
            server = Server(data, cut_at=250_000)
            server.quiet = True
            with raises(releases.DownloadError, "stopped at 41 %"):
                releases.download(image, tmp, get=server.get)
            assert os.listdir(tmp) == [image["name"] + ".part"]             # kept, to go on from there; never the final name
            path = releases.download(image, tmp, get=server.get)
            assert open(path, "rb").read() == data
            with open(path, "r+b") as f:                                    # a kept file that is no longer whole is not trusted
                f.truncate(1000)
            assert open(releases.download(image, tmp, get=Server(data).get), "rb").read() == data
            with open(os.path.join(tmp, image["name"] + ".part"), "wb") as f:   # a leftover larger than the file can be
                f.write(b"x" * (len(data) + 10))
            os.remove(path)
            assert open(releases.download(image, tmp, get=Server(data).get), "rb").read() == data


# ------------------------------------------------------------ the writing

def packed_image(tmp, size, name="image.img.xz"):
    data = os.urandom(size)
    path = os.path.join(tmp, name)
    with open(path, "wb") as f:
        f.write(lzma.compress(data) if name.endswith(".xz") else data)
    return path, data


def file_card(tmp, size):
    """A plain file standing in for the card: written and read back like one."""
    path = os.path.join(tmp, "card")
    with open(path, "wb") as f:
        f.truncate(size)
    card = cards.Card("disk99", size, "Stand-in")
    ran = []
    run = lambda cmd, timeout=120: ran.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")
    return card, path, (lambda c: os.open(path, os.O_RDWR)), run, ran


def test_the_size_of_the_image_is_known_before_anything_is_written():
    with tempfile.TemporaryDirectory() as tmp:
        path, data = packed_image(tmp, 300_001)
        assert writer.xz_size(path) == 300_001 and writer.image_size(path) == 300_001
        plain, _ = packed_image(tmp, 4096, "plain.img")
        assert writer.image_size(plain) == 4096 and writer.xz_size(plain) is None
        # several streams one after the other, with zeros between them: the sum, never only the last one
        many = os.path.join(tmp, "many.img.xz")
        with open(many, "wb") as f:
            f.write(lzma.compress(os.urandom(3_000_000)) + b"\0" * 8 + lzma.compress(os.urandom(2_000_000)) + b"\0" * 4)
        assert writer.xz_size(many) == 5_000_000
        cut = os.path.join(tmp, "cut.img.xz")
        with open(cut, "wb") as f:
            f.write(open(path, "rb").read()[:-40])
        assert writer.xz_size(cut) is None                                  # cut short: unknown, not a wrong number
        for name in ("image.img.gz", "image.zip", "notes.txt"):
            with raises(writer.WriteError, "not a card image"):
                writer.image_size(os.path.join(tmp, name))


def test_the_image_ends_up_on_the_card_byte_for_byte_and_is_read_back():
    with tempfile.TemporaryDirectory() as tmp:
        for name, size in (("image.img.xz", 5_000_123), ("plain.img", 1_000_000)):      # neither is a whole number of sectors
            image, data = packed_image(tmp, size, name)
            card, path, opener, run, ran = file_card(tmp, 8_000_000)
            stages = []
            written = writer.write(image, card, lambda s, d, t: stages.append((s, d, t)), opener, run, recheck=lambda: card)
            on_card = open(path, "rb").read()
            assert written == size and on_card[:size] == data and set(on_card[size:]) <= {0}
            assert ran[0][:3] == ["diskutil", "unmountDisk", "force"]                   # released before the first byte
            assert [s for s, _, _ in stages if s == "write"] and stages[-1][0] == "verify" and stages[-1][1] == stages[-1][2]


def test_a_card_that_is_too_small_or_no_longer_the_same_is_not_touched():
    with tempfile.TemporaryDirectory() as tmp:
        image, _ = packed_image(tmp, 2_000_000)
        card, path, opener, run, ran = file_card(tmp, 1_000_000)
        with raises(writer.WriteError, "too small"):
            writer.write(image, card, None, opener, run)
        card, path, opener, run, ran = file_card(tmp, 4_000_000)
        other = cards.Card("disk99", 4000787030016, "TDAS")
        for now in (other, None):                               # the number now belongs to another disk, or to none
            with raises(writer.WriteError, "has changed"):
                writer.write(image, card, None, opener, run, recheck=lambda: now)
        assert ran == [] and set(open(path, "rb").read()) == {0}    # not even released, and not one byte written


def test_a_card_that_gives_back_something_else_is_reported():
    with tempfile.TemporaryDirectory() as tmp:
        image, _ = packed_image(tmp, 1_500_000)
        card, path, opener, run, _ = file_card(tmp, 4_000_000)
        real_read, calls = os.read, []

        def faulty(fd, n):
            data = real_read(fd, n)
            calls.append(1)
            return bytes([data[0] ^ 1]) + data[1:] if data else data
        writer.os.read = faulty
        try:
            with raises(writer.WriteError, "is not what was written"):
                writer.write(image, card, None, opener, run)
        finally:
            writer.os.read = real_read
        assert calls


def test_a_damaged_or_cut_image_file_is_named_as_such():
    with tempfile.TemporaryDirectory() as tmp:
        image, _ = packed_image(tmp, 1_500_000)
        whole = open(image, "rb").read()
        with open(image, "r+b") as f:
            f.seek(100_000)
            f.write(b"\0" * 5000)
        card, path, opener, run, _ = file_card(tmp, 4_000_000)
        with raises(writer.WriteError, "damaged or incomplete"):
            writer.write(image, card, None, opener, run)
        with open(image, "wb") as f:                                        # a download that stopped half way
            f.write(whole[: len(whole) // 2])
        with raises(writer.WriteError, "damaged or incomplete"):
            writer.write(image, card, None, opener, run)


def test_the_card_is_looked_at_again_after_it_has_been_opened():
    """Opening can wait for a password for minutes: what is open then must still be the card that was chosen."""
    with tempfile.TemporaryDirectory() as tmp:
        image, _ = packed_image(tmp, 1_000_000)
        card, path, opener, run, _ = file_card(tmp, 4_000_000)
        looks = []

        def recheck():                              # the same card before the password, another disk after it
            looks.append(1)
            return card if len(looks) == 1 else cards.Card("disk99", 8_000_000, "Another reader")
        with raises(writer.WriteError, "has changed"):
            writer.write(image, card, None, opener, run, recheck=recheck)
        assert len(looks) >= 2 and set(open(path, "rb").read()) == {0}       # opened, and not one byte written
        looks.clear()
        with raises(writer.WriteError, "has changed"):                       # or nothing at all at that place any more
            writer.write(image, card, None, opener, run, recheck=lambda: card if not looks.append(1) and len(looks) == 1 else None)
        assert set(open(path, "rb").read()) == {0}
        smaller = os.path.join(tmp, "smaller")
        with open(smaller, "wb") as f:
            f.truncate(3_000_000)                   # what got opened is not as large as the card that was chosen
        with raises(writer.WriteError, "has changed"):
            writer.write(image, card, None, lambda c: os.open(smaller, os.O_RDWR), run)
        assert set(open(smaller, "rb").read()) == {0}


def mbr(*megabytes):
    """A first sector with a partition table: one entry per size."""
    table, start = bytearray(512), 8192
    for i, mb in enumerate(megabytes):
        sectors = mb * 2048
        table[446 + 16 * i: 462 + 16 * i] = struct.pack("<8xII", start, sectors)
        table[446 + 16 * i + 4] = 0x0C if i == 0 else 0x83
        start += sectors
    table[510:512] = b"\x55\xaa"
    return bytes(table)


def test_another_card_of_the_same_make_put_in_while_the_password_is_typed_is_not_written():
    """Held open, a card shows the system nothing of what is on it: its own partition table is read instead."""
    with tempfile.TemporaryDirectory() as tmp:
        image, data = packed_image(tmp, 1_000_000)
        mts = (("Windows_FAT_32", 512 << 20, "bootfs", "72DA"), ("Linux", 3616 << 20, "", ""))
        card, path, opener, run, _ = file_card(tmp, 8_000_000)
        card.layout = mts
        hidden = cards.Card(card.device, card.size, card.name)                  # what the system says while it is open
        looks = []
        recheck = lambda: card if not looks.append(1) and len(looks) == 1 else hidden
        with open(path, "r+b") as f:                                            # in the reader now: a card with one big partition
            f.write(mbr(59000))
        with raises(writer.WriteError, "has changed"):
            writer.write(image, card, None, opener, run, recheck=recheck)
        assert open(path, "rb").read(512) == mbr(59000)                         # left as it was
        with open(path, "r+b") as f:                                            # the card that was chosen: written
            f.write(mbr(512, 3616))
        looks.clear()
        assert writer.write(image, card, None, opener, run, recheck=recheck) == len(data)
        assert open(path, "rb").read()[:len(data)] == data
        assert writer.partition_sizes(os.open(path, os.O_RDONLY)) is None       # random data now: no table, nothing to compare
        # tables this does not compare: an extended partition (the system lists what is inside), a GPT header gone mad
        odd = bytearray(mbr(512, 3616)); odd[446 + 16 + 4] = 0x05
        gpt = bytearray(mbr(1)); gpt[446 + 4] = 0xEE
        head = bytearray(512); head[:8] = b"EFI PART"; struct.pack_into("<QII", head, 72, 2, 2**31, 2**31)
        for first, second in ((bytes(odd), b""), (bytes(gpt), bytes(head))):
            with open(path, "r+b") as f:
                f.write(first + second)
            assert writer.partition_sizes(os.open(path, os.O_RDONLY)) is None


# ------------------------------------------------------------ the settings

TEMPLATE = open(os.path.join(HERE, "..", "system", "mtspi.txt"), encoding="utf-8").read()


def test_settings_are_checked_before_anything_is_written():
    good = {"WIFI_COUNTRY": " it ", "WIFI_NAME": "Casa", "WIFI_PASSWORD": "longenough", "SIRI": "ON", "LOGS": "card",
            "CARPLAY_NAME": "MTS", "SSH_KEY": "", "PROTECT": None}
    assert config.clean({"WIFI_NAME": "Casa\nSSH_KEY=ssh-ed25519 AAAA", "WIFI_PASSWORD": "longenough"})[1].keys() == {"WIFI_NAME"}
    assert "WIFI_PASSWORD" in config.clean({"WIFI_NAME": "Casa", "WIFI_PASSWORD": "long\renough"})[1]
    cleaned, errors = config.clean(good)
    assert errors == {}
    assert cleaned == {"WIFI_COUNTRY": "IT", "WIFI_NAME": "Casa", "WIFI_PASSWORD": "longenough", "SIRI": "on",
                       "LOGS": "card", "CARPLAY_NAME": "MTS"}
    bad = {"WIFI_COUNTRY": "Italy", "WIFI_NAME": "Casa", "SIRI": "maybe", "CARPLAY_NAME": "a name far too long",
           "SSH_KEY": "my key", "COLOUR": "red"}
    _, errors = config.clean(bad)
    assert set(errors) == {"WIFI_COUNTRY", "WIFI_PASSWORD", "SIRI", "CARPLAY_NAME", "SSH_KEY", "COLOUR"}
    # the tyre sensors are not offered (since 0.8): their lines are refused like any other this program does not know
    assert config.clean({"TPMS": "on", "TPMS_FRONT": "00:51:E4"})[1] == dict.fromkeys(("TPMS", "TPMS_FRONT"), "not a setting this program knows")
    assert config.clean({})[0] == {} and config.clean({"LOGS": "memory"})[0] == {}


def test_the_cards_own_file_is_filled_in_and_stays_readable():
    text = config.render(TEMPLATE.replace("\n", "\r\n"), {"WIFI_COUNTRY": "IT", "SIRI": "on", "CARPLAY_NAME": "MTS"})
    lines = text.split("\n")
    assert "\r" not in text and text.endswith("\n") and not text.endswith("\n\n")
    assert "WIFI_COUNTRY=IT" in lines and "SIRI=on" in lines and "WIFI_NAME=" in lines and "PROTECT=" in lines
    assert lines.count("WIFI_COUNTRY=IT") == 1 and len([l for l in lines if l.startswith("#")]) > 15   # every explanation kept
    assert lines.count("CARPLAY_NAME=MTS") == 1 and "CARPLAY_ICON=" in lines      # filled in where the file has the line
    assert not any("TPMS" in l for l in lines)
    old = config.render("# an older card\nWIFI_COUNTRY=\n", {"CARPLAY_NAME": "MTS"}).split("\n")
    assert old[-3].startswith("# The name under the icon") and old[-2] == "CARPLAY_NAME=MTS"   # a line the file lacks comes with its explanation
    again = config.render(text, {"SIRI": "off", "CARPLAY_NAME": "Duc"})      # run twice: values replaced, nothing doubled
    assert again.count("CARPLAY_NAME=") == 1 and "CARPLAY_NAME=Duc" in again and "SIRI=off" in again


def test_settings_and_icon_go_on_the_boot_partition():
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
    with tempfile.TemporaryDirectory() as boot:
        open(os.path.join(boot, "mtspi.txt"), "w").write(TEMPLATE)
        shown = config.apply(boot, {"WIFI_NAME": "Casa", "WIFI_PASSWORD": "longenough", "CARPLAY_NAME": "MTS"}, png)
        text = open(os.path.join(boot, "mtspi.txt")).read()
        assert 'WIFI_PASSWORD="longenough"' in text and 'WIFI_NAME="Casa"' in text and "CARPLAY_ICON=mtspi-icon.png" in text
        assert shown["WIFI_PASSWORD"] == "(hidden)" and open(os.path.join(boot, "mtspi-icon.png"), "rb").read() == png
        assert sorted(os.listdir(boot)) == ["mtspi-icon.png", "mtspi.txt"]       # no half-written file left behind
        with raises(ValueError, "PNG"):
            config.apply(boot, {}, b"GIF89a....")
    with tempfile.TemporaryDirectory() as boot:                      # an image without the file: one is made
        config.apply(boot, {"WIFI_COUNTRY": "IT"})
        assert "WIFI_COUNTRY=IT" in open(os.path.join(boot, "mtspi.txt")).read()


def test_a_card_written_but_not_shown_gets_its_settings_when_it_is_back():
    """With its screen locked a Mac does not mount a memory card: the write ends well, the settings cannot be filled
    in. Nothing is lost and nothing is written again: when the card is back, only the settings are done."""
    with tempfile.TemporaryDirectory() as tmp:
        image = os.path.join(tmp, "mts-pi-test.img.xz")
        with open(image, "wb") as f:
            f.write(lzma.compress(mbr(512, 3616) + os.urandom(100_000)))
        assert writer.image_partitions(image) == [512 << 20, 3616 << 20]
        card = cards.Card("disk99", 16 * 10**9, "Stand-in")
        boot = os.path.join(tmp, "boot")
        os.mkdir(boot)
        open(os.path.join(boot, "mtspi.txt"), "w").write(TEMPLATE)
        real = (writer.write, writer.boot_folder, writer.release, cards.list_cards)
        shown = []                                  # the computer does not show the card at first
        writer.write = lambda image, card, progress=None, **k: 100_000

        def boot_folder(c, **k):
            if not shown:
                raise writer.NotShown("the computer does not show its settings partition")
            return boot
        writer.boot_folder, writer.release = boot_folder, lambda c, eject=True, **k: True
        back = cards.Card("disk7", 16 * 10**9, "Stand-in", layout=(("Windows_FAT_32", 512 << 20, "bootfs", "72DA", ()), ("Linux", 3616 << 20, "", "", ())))
        other = cards.Card("disk8", 16 * 10**9, "Stand-in", layout=(("Windows_FAT_32", 16 * 10**9, "NO NAME", "1111", ()),))
        cards.list_cards = lambda allow_virtual=False: [other, back]
        try:
            try:
                cli.install(card, image, {"WIFI_COUNTRY": "it", "SIRI": "on"})
                raise AssertionError("NotShown was expected")
            except writer.NotShown as e:
                pending = e.pending
            assert pending["values"] == {"WIFI_COUNTRY": "IT", "SIRI": "on"} and pending["bytes"] == 100_000
            assert "WIFI_COUNTRY=IT" not in open(os.path.join(boot, "mtspi.txt")).read()
            with raises(writer.NotShown):
                cli.finish(pending)                  # still not shown: nothing done, and it can be asked again
            shown.append(1)                          # taken out and put back, screen unlocked: it got another disk number
            out = cli.finish(pending)
            assert out["card"]["device"] == "disk7" and out["bytes"] == 100_000 and out["settings"]["WIFI_COUNTRY"] == "IT"
            assert "WIFI_COUNTRY=IT" in open(os.path.join(boot, "mtspi.txt")).read()
            cards.list_cards = lambda allow_virtual=False: [other]      # only another card in the reader: not touched
            with raises(writer.WriteError, "not in the reader"):
                cli.finish(pending)
        finally:
            writer.write, writer.boot_folder, writer.release, cards.list_cards = real


def test_nothing_is_downloaded_or_written_when_a_setting_is_wrong():
    card = cards.Card("disk99", 16 * 10**9, "Stand-in")
    with raises(ValueError, "WIFI_COUNTRY"):
        cli.install(card, "/nonexistent.img.xz", {"WIFI_COUNTRY": "Italy"})
    with raises(writer.WriteError, "fixed disk"):
        cli.install(cards.Card("disk6", 4 * 10**12, "TDAS", refused="a fixed disk (hard disk or SSD), not a card"), "/nonexistent.img.xz", {})
    with raises(writer.WriteError, "not a card image"):
        cli.install(card, "/somewhere/image.img.gz", {})


# Windows describes its disks in its own words (Get-Disk and Win32_DiskDrive, see mtspi_installer/win.py)
WIN_CARD = {"Number": 1, "Name": "Generic STORAGE DEVICE", "Bus": "USB", "Size": 31914983424, "Boot": False, "System": False,
            "ReadOnly": False, "Offline": False, "Media": "Removable Media",
            "Parts": [{"Size": 536870912, "Type": "FAT32 XINT13", "Letter": "E", "Label": "bootfs", "FS": "FAT32", "Id": "v1", "Paths": ["E:\\"]}]}
WIN_SYSTEM = {"Number": 0, "Name": "NVMe disk", "Bus": "NVMe", "Size": 512 * 10**9, "Boot": True, "System": True,
              "ReadOnly": False, "Offline": False, "Media": "Fixed hard disk media", "Parts": []}
WIN_USB_SSD = dict(WIN_CARD, Number=2, Name="Samsung T7", Size=250 * 10**9, Media="External hard disk media", Parts=[])
WIN_SD_SLOT = dict(WIN_CARD, Number=3, Name="SDHC Card", Bus="SD", Media="Fixed hard disk media")
WIN_VHD = dict(WIN_CARD, Number=4, Name="Msft Virtual Disk", Bus="File Backed Virtual", Media="Fixed hard disk media", Size=8 * 10**9)


def test_windows_offers_only_cards_and_sticks_too():
    from mtspi_installer import win
    run = lambda script, timeout=90: types.SimpleNamespace(stdout=json.dumps([WIN_SYSTEM, WIN_CARD, WIN_USB_SSD, WIN_SD_SLOT, WIN_VHD]))
    found = {c.device: c for c in win.list_cards(False, run)}
    assert "PhysicalDrive0" not in found                               # the computer's own disk is never even shown
    assert not found["PhysicalDrive1"].refused and found["PhysicalDrive1"].volumes == ["bootfs"]
    assert found["PhysicalDrive1"].raw == "\\\\.\\PhysicalDrive1"
    assert "fixed disk" in found["PhysicalDrive2"].refused             # an SSD in a USB box
    assert not found["PhysicalDrive3"].refused                         # a card in the computer's own slot
    assert "disk image" in found["PhysicalDrive4"].refused
    assert not {c.device: c for c in win.list_cards(True, run)}["PhysicalDrive4"].refused      # the tests' own disks
    assert [c.device for c in win.list_cards(False, run)][:2] == ["PhysicalDrive1", "PhysicalDrive3"]   # writable ones first
    one = lambda script, timeout=90: types.SimpleNamespace(stdout=json.dumps(WIN_CARD))               # one disk: no list
    assert [c.device for c in win.list_cards(False, one)] == ["PhysicalDrive1"]
    assert win.list_cards(False, lambda s, timeout=90: types.SimpleNamespace(stdout="")) == []


def test_every_sentence_the_program_can_say_has_its_italian_one_in_the_page():
    """The page is in two languages; what the program itself says comes in English. Each fixed sentence must be in
    the page's list, or the Italian page shows a line of English in the middle."""
    page = open(os.path.join(HERE, "..", "installer", "mtspi_installer", "ui", "index.html"), encoding="utf-8").read()
    bad = {"WIFI_COUNTRY": "Italy", "WIFI_NAME": "x" * 40, "WIFI_PASSWORD": "short", "SSH_KEY": "my key", "SIRI": "maybe",
           "LOGS": "disk", "CARPLAY_NAME": "a name far too long", "COLOUR": "red"}
    sentences = set(config.clean(bad)[1].values())
    sentences |= set(config.clean({"WIFI_NAME": "a\nb"})[1].values()) | set(config.clean({"WIFI_NAME": "Casa"})[1].values())
    for info in (ENCLOSURE_DISK, INTERNAL_SSD, DISK_IMAGE, dict(SD_IN_USB_READER, TotalSize=2 * 10**12),
                 dict(SD_IN_USB_READER, TotalSize=4 * 10**9), dict(SD_IN_USB_READER, WritableMedia=False),
                 dict(SD_IN_USB_READER, OSInternalMedia=True), dict(SD_IN_USB_READER, WholeDisk=False)):
        sentences.add(cards.refusal(info))
    assert len(sentences) >= 18, sorted(sentences)
    from mtspi_installer import win
    sentences |= set(win.SENTENCES)
    for d in (dict(WIN_CARD, Bus="NVMe"), dict(WIN_CARD, Boot=True), dict(WIN_CARD, Media="External hard disk media"),
              dict(WIN_CARD, ReadOnly=True), dict(WIN_CARD, Size=4 * 10**9), dict(WIN_CARD, Size=2 * 10**12),
              dict(WIN_CARD, Bus="File Backed Virtual")):
        sentences.add(win.refusal(d, False, cards.MIN_BYTES, cards.MAX_BYTES))
    missing = sorted(x for x in sentences if f'"{x}":' not in page)
    assert not missing, missing


# ------------------------------------------------------------ the real thing, small (Mac only)

def test_a_real_image_written_to_a_disk_image_attached_as_a_disk():
    if sys.platform != "darwin":
        return
    sh = lambda *cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        # the "card image": one FAT partition named bootfs holding the settings file, as the real one starts
        dmg, raw = os.path.join(tmp, "src.dmg"), os.path.join(tmp, "mts-pi-test.img")
        assert sh("hdiutil", "create", "-megabytes", "40", "-fs", "MS-DOS", "-volname", "BOOTFS", "-layout", "MBRSPUD", dmg).returncode == 0
        mount = os.path.join(tmp, "m")
        os.mkdir(mount)
        assert sh("hdiutil", "attach", dmg, "-mountpoint", mount, "-nobrowse").returncode == 0
        open(os.path.join(mount, "mtspi.txt"), "w").write(TEMPLATE)
        open(os.path.join(mount, "cmdline.txt"), "w").write("console=serial0,115200 root=PARTUUID=0-02 rootwait\n")
        assert sh("hdiutil", "detach", mount).returncode == 0
        assert sh("hdiutil", "convert", dmg, "-format", "UDTO", "-o", raw).returncode == 0
        with open(raw + ".cdr", "rb") as f, lzma.open(raw + ".xz", "wb", preset=1) as z:
            z.write(f.read())
        # the "card": 64 MB of zeros attached as a disk
        blank = os.path.join(tmp, "card.img")
        with open(blank, "wb") as f:
            f.truncate(64 << 20)
        r = sh("hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", blank)
        assert r.returncode == 0, r.stderr
        device = r.stdout.split()[0].replace("/dev/", "")
        try:
            card = cards.find(device, allow_virtual=True)
            assert card is not None and card.refused == "", card
            assert cards.find(device).refused                           # without the tests' switch it is refused
            out = cli.install(card, raw + ".xz", {"WIFI_COUNTRY": "it", "SIRI": "on", "CARPLAY_NAME": "MTS"},
                              b"\x89PNG\r\n\x1a\n" + b"\0" * 64, eject=False, allow_virtual=True)
            text = open(os.path.join(out["boot"], "mtspi.txt")).read()
            assert "WIFI_COUNTRY=IT" in text and "SIRI=on" in text and "CARPLAY_ICON=mtspi-icon.png" in text
            assert os.path.exists(os.path.join(out["boot"], "mtspi-icon.png"))
            assert out["bytes"] == os.path.getsize(raw + ".cdr") and not out["ejected"]
        finally:
            sh("hdiutil", "detach", "/dev/" + device, "-force")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
