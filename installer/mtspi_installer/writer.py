"""The image onto the card: every byte written is read back and compared, and nothing is written unless the card is
still the one that was chosen."""
import hashlib
import lzma
import os
import socket
import struct
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:             # Windows: what fcntl is used for here is done in win.py
    fcntl = None
WINDOWS = sys.platform == "win32"
if WINDOWS:
    from . import win

BLOCK = 4 << 20                 # written and read 4 MiB at a time, always whole 512-byte sectors


class WriteError(Exception):
    pass


class NotShown(WriteError):
    """The card is written and read back, but the computer does not show its settings partition. Not a failed
    write: the settings can be filled in when the card is back, without writing it again."""


class Awake:
    """The computer kept awake, screen included, for as long as a card is being written. macOS does not mount a
    memory card while its screen is locked, and a screen that locks by itself in the minutes a write takes left the
    card written but without its settings (seen on 23 Nov 2026, on a Mac nobody was sitting at)."""

    def __enter__(self):
        self.p = self.w = None
        if WINDOWS:
            self.w = win.Awake().__enter__()
        if sys.platform == "darwin":
            try:
                self.p = subprocess.Popen(["caffeinate", "-dimsu", "-w", str(os.getpid())],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        return self

    def __exit__(self, *exc):
        if self.p:
            self.p.terminate()
        if self.w:
            self.w.__exit__()
        return False


def xz_size(path):
    """How large the image is once unpacked, read from the end of the .xz file (None if it cannot be told).
    Known before anything is written, so that a card that is too small is refused while it is still intact.
    A file made of several streams one after the other is followed back to its beginning; anything that does not
    add up (a file cut short, something that is not xz) gives None, never a number that is too small."""
    try:
        with open(path, "rb") as f:
            end = f.seek(0, os.SEEK_END)
            total = 0
            while end > 0:
                while end >= 4:                         # zeros between streams, in fours
                    f.seek(end - 4)
                    if f.read(4) != b"\0\0\0\0":
                        break
                    end -= 4
                if end < 32:
                    return None
                f.seek(end - 12)
                footer = f.read(12)
                if footer[-2:] != b"YZ":
                    return None
                index_size = (struct.unpack("<I", footer[4:8])[0] + 1) * 4
                f.seek(end - 12 - index_size)
                index = f.read(index_size)
                if len(index) != index_size or index[0] != 0:
                    return None
                pos = 1

                def number():
                    nonlocal pos
                    value = shift = 0
                    while True:
                        b = index[pos]
                        pos += 1
                        value |= (b & 0x7F) << shift
                        if not b & 0x80:
                            return value
                        shift += 7
                blocks = 0
                for _ in range(number()):
                    blocks += (number() + 3) // 4 * 4   # each block is padded to a multiple of four
                    total += number()
                start = end - 12 - index_size - blocks - 12
                if start < 0:
                    return None
                f.seek(start)
                if f.read(6) != b"\xfd7zXZ\0":
                    return None
                end = start
            return total
    except (OSError, IndexError, struct.error):
        return None


def image_kind(path):
    """"xz" or "img"; anything else is refused before a card is touched (it would be written as it is, and not start)."""
    name = os.path.basename(path).lower()
    if name.endswith(".img.xz"):
        return "xz"
    if name.endswith(".img"):
        return "img"
    raise WriteError(f"not a card image (the name must end in .img.xz or .img): {os.path.basename(path)}")


def image_size(path):
    return xz_size(path) if image_kind(path) == "xz" else os.path.getsize(path)


def device_bytes(fd):
    """The size of what is open, asked to the device itself (a plain file in the tests: its length)."""
    try:
        if WINDOWS:
            return win.device_bytes(fd)
        if sys.platform == "darwin":
            block = struct.unpack("I", fcntl.ioctl(fd, 0x40046418, b"\0" * 4))[0]      # DKIOCGETBLOCKSIZE
            count = struct.unpack("Q", fcntl.ioctl(fd, 0x40086419, b"\0" * 8))[0]      # DKIOCGETBLOCKCOUNT
            return block * count
    except OSError:
        pass
    return os.fstat(fd).st_size


def device_block(fd):
    try:
        if WINDOWS:
            return win.device_block(fd)
        if sys.platform == "darwin":
            return struct.unpack("I", fcntl.ioctl(fd, 0x40046418, b"\0" * 4))[0] or 512
    except OSError:
        pass
    return 512


def partition_sizes(fd, block=None):
    """The sizes of the partitions of what is open, read from its own partition table (None when there is none
    that this reads). The card is held open at this point and the system no longer says what is on it: this is how
    it is told from another card of the same make that took its place while the password was being typed."""
    try:
        block = block or device_block(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        first = os.read(fd, max(512, block))
        if len(first) < 512 or first[510:512] != b"\x55\xaa":
            return None
        entries = [first[446 + 16 * i: 462 + 16 * i] for i in range(4)]
        if any(e[4] in (0x05, 0x0F, 0x85) for e in entries):        # an extended partition: the system lists what is inside it
            return None
        if any(e[4] == 0xEE for e in entries):                       # a GUID partition table behind it
            os.lseek(fd, block, os.SEEK_SET)
            head = os.read(fd, max(512, block))
            if head[:8] != b"EFI PART":
                return None
            start, count, size = struct.unpack_from("<QII", head, 72)
            if not (0 < count <= 512 and 128 <= size <= 1024 and 0 < start < 1 << 40):
                return None                                         # not a table to trust: nothing to compare
            os.lseek(fd, start * block, os.SEEK_SET)
            want = (count * size + block - 1) // block * block
            table = os.read(fd, want)
            sizes = []
            for i in range(count):
                e = table[i * size:(i + 1) * size]
                if len(e) >= 48 and e[:16] != b"\0" * 16:
                    lo, hi = struct.unpack_from("<QQ", e, 32)
                    sizes.append((hi - lo + 1) * block)
            return sorted(sizes)
        return sorted(struct.unpack("<I", e[12:16])[0] * block for e in entries if e[4] and struct.unpack("<I", e[12:16])[0])
    except (OSError, struct.error, ValueError, OverflowError, MemoryError):
        return None
    finally:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
        except OSError:
            pass


def still_the_card(fd, card, now):
    """With the card open, right before the first byte: the open device has the card's size, the system still
    shows the same card at that place, and its partitions are the ones seen when it was chosen."""
    if device_bytes(fd) != card.size or (now is not None and not card.same_place(now)):
        return False
    before = sorted(p[1] for p in card.layout if p[1])
    on_it = partition_sizes(fd)
    return not before or on_it is None or on_it == before


def image_partitions(image):
    """The sizes of the partitions the image will leave on the card, from its own first sectors (None if it has no
    table this reads). It is how a card just written is recognised when it comes back."""
    import tempfile
    try:
        with (lzma.open(image) if image_kind(image) == "xz" else open(image, "rb")) as f:
            head = f.read(1 << 16)
    except (OSError, lzma.LZMAError, EOFError):
        return None
    with tempfile.TemporaryFile() as t:
        t.write(head)
        t.flush()
        return partition_sizes(t.fileno(), 512)


def flush(fd):
    """Everything out of the computer and out of the reader's own memory, as far as they obey. F_FULLFSYNC already
    asks the device to empty its own cache; the separate command for that (DKIOCSYNCHRONIZECACHE) is not sent as
    well: one such command is enough, and card readers answer the less usual ones in their own ways."""
    for attempt in ((lambda: fcntl.fcntl(fd, 51)) if sys.platform == "darwin" else None,     # F_FULLFSYNC
                    lambda: os.fsync(fd)):
        try:
            if attempt:
                attempt()
        except OSError:
            pass


class _Counted:
    """The packed file as lzma reads it, counting how far it has got (the progress of the writing)."""

    def __init__(self, f):
        self.f, self.done = f, 0

    def read(self, n=-1):
        data = self.f.read(n)
        self.done += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self.f, name)


def _run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def unmount(card, run=_run):
    if WINDOWS:
        return                  # done while the card is written, by locking its volumes (win.Volumes)
    r = run(["diskutil", "unmountDisk", "force", card.node])
    if r.returncode != 0:
        raise WriteError(f"the card is in use and could not be released: {(r.stderr or r.stdout).strip()[-200:]}")


def open_card(card):
    """The card opened for reading and writing. macOS lets an ordinary user do that only after the administrator's
    password: authopen shows the system's own password window and hands the open card back."""
    if WINDOWS:
        return win.open_card(card)
    try:
        return os.open(card.raw, os.O_RDWR)
    except PermissionError:
        pass
    except OSError as e:
        raise WriteError(f"the card could not be opened: {e.strerror or e}")
    if sys.platform != "darwin":
        raise WriteError("writing a card needs administrator rights")
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    fds, p = [], None
    try:
        p = subprocess.Popen(["/usr/libexec/authopen", "-stdoutpipe", "-o", str(os.O_RDWR), card.raw],
                             stdout=theirs.fileno(), stderr=subprocess.DEVNULL)
        theirs.close()
        theirs = None
        _, fds, _, _ = socket.recv_fds(ours, 64, 1)     # waits for as long as the password window is open
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
    except OSError as e:
        for fd in fds:
            os.close(fd)
        raise WriteError(f"the card could not be opened: {e.strerror or e}")
    finally:
        ours.close()
        if theirs is not None:
            theirs.close()
    if not fds:
        raise WriteError("the card was not opened (password window closed, or the password was wrong)")
    return fds[0]


def write(image, card, progress=None, opener=open_card, run=_run, recheck=None):
    """The image on the card, verified. progress(stage, done, total) with stage "write" then "verify".
    recheck() must say again which card this is, right before the first byte is written."""
    progress = progress or (lambda *a: None)
    kind = image_kind(image)
    need = image_size(image)
    if need and need > card.size:
        raise WriteError(f"the card is too small: the image needs {need / 1e9:.1f} GB, the card has {card.size / 1e9:.1f} GB")
    changed = "the card has changed since it was chosen (taken out, or another one put in): nothing was written"
    if recheck is not None and not card.same_as(recheck()):
        raise WriteError(changed)
    if WINDOWS and opener is open_card and not win.is_admin():
        # the program has no right to open a disk: a copy of it, started with the system's permission window, does
        # all of the rest of this function and says how far it has got
        return win.write_elevated(image, card, progress, allow_virtual=card.protocol in win.VIRTUAL_BUSES)
    unmount(card, run)
    fd = opener(card)
    # Opening can take as long as the password window stays on the screen: what is open now is looked at again, by
    # asking the open device for its size and the system for the card behind that name, before the first byte.
    try:
        if recheck is not None and recheck() is None:
            raise WriteError(changed)
        if not still_the_card(fd, card, recheck() if recheck is not None else None):
            raise WriteError(changed)
    except BaseException:
        os.close(fd)
        raise
    digest, written, real = hashlib.sha256(), 0, 0      # real: the image itself, without the zeros that fill the last sector
    # Windows: the start of the card, where the partition table is, goes on last (see win.py), and the volumes that
    # are on the card now stay locked until the end
    head, held = b"", (win.Volumes(card) if WINDOWS and opener is open_card else None)
    try:
        if held:
            held.__enter__()
        packed_total = os.path.getsize(image)
        with open(image, "rb") as packed:
            counted = _Counted(packed)
            src = lzma.open(counted) if kind == "xz" else counted
            while True:
                block = src.read(BLOCK)
                if not block:
                    break
                digest.update(block)
                real += len(block)
                if len(block) % 512:
                    block += b"\0" * (512 - len(block) % 512)       # the card is written in whole sectors
                if WINDOWS and not written:
                    head = block[:win.FIRST_LAST]
                    block = b"\0" * len(head) + block[len(head):]
                view = memoryview(block)
                while view:
                    n = os.write(fd, view)
                    if n <= 0:
                        raise WriteError("the card stopped accepting data")
                    view = view[n:]
                written += len(block)
                if written > card.size:
                    raise WriteError("the image is larger than the card")
                # how far the card has got, not how far the packed file has been read: the end of an image is
                # mostly empty space, which packs to nothing, and the bar stood at 99 % for the minutes a slow card
                # took to write it (seen on 23 Nov 2026)
                if need:
                    progress("write", min(written, need), need)
                else:
                    progress("write", min(counted.done, packed_total), packed_total)
        if not real:
            raise WriteError("the image is empty")
        if head:
            os.lseek(fd, 0, os.SEEK_SET)
            view = memoryview(head)
            while view:
                n = os.write(fd, view)
                if n <= 0:
                    raise WriteError("the card stopped accepting data")
                view = view[n:]
        flush(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        check, seen = hashlib.sha256(), 0
        while seen < written:
            block = os.read(fd, min(BLOCK, written - seen))
            if not block:
                raise WriteError("the card could not be read back to the end")
            check.update(block[:max(0, real - seen)])
            seen += len(block)
            progress("verify", seen, written)
        if check.digest() != digest.digest():
            raise WriteError("what is on the card is not what was written: the card (or the reader) is faulty. Try another card.")
    except (lzma.LZMAError, EOFError) as e:
        raise WriteError(f"the image file is damaged or incomplete ({e}). The card was being written: it must be "
                         f"written again, with a good image")
    except OSError as e:
        raise WriteError(f"the card could not be written: {e.strerror or e}")
    finally:
        if held:
            held.__exit__()
            win.reread(fd)
        os.close(fd)
    return real


def boot_folder(card, run=_run, wait_s=40, plist=None):
    """Where the card's boot partition (the small one every computer can read) is mounted, mounting it if needed."""
    if WINDOWS:
        return win.boot_folder(card, wait_s)
    import plistlib
    deadline = time.monotonic() + wait_s
    while True:
        run(["diskutil", "mountDisk", card.node])
        out = subprocess.run(["diskutil", "list", "-plist", card.node], capture_output=True, timeout=60).stdout if plist is None else plist()
        try:
            disks = plistlib.loads(out).get("AllDisksAndPartitions", []) if isinstance(out, bytes) else out
        except Exception:
            disks = []
        for disk in disks:
            for part in disk.get("Partitions", []):
                where = part.get("MountPoint")
                # the Pi's own boot partition, not just any partition a computer can read
                if where and "FAT" in (part.get("Content") or "") and (
                        os.path.exists(os.path.join(where, "cmdline.txt")) or os.path.exists(os.path.join(where, "config.txt"))):
                    return where
        if time.monotonic() > deadline:
            raise NotShown("the card is written and was read back without one difference, but the computer does not "
                           "show its settings partition (it does not while its screen is locked, for instance). Take "
                           "the card out and put it back: the settings are then filled in without writing it again.")
        time.sleep(2)


def release(card, eject=True, run=_run):
    """At the end: with eject the card can be pulled out; without, it stays mounted on the computer."""
    if WINDOWS:
        return win.release(card, eject)
    subprocess.run(["sync"])
    if eject:
        r = run(["diskutil", "eject", card.node])
        return r.returncode == 0
    return True
