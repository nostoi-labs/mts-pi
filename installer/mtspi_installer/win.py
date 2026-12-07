"""Windows: what the rest of the program asks the system for (cards.py, writer.py), done the Windows way.

Listing the disks needs no rights. Writing a disk needs an administrator: the program itself does not run as one.
When a card is written it starts a second copy of itself with the system's own permission window ("Do you want to
allow this app to make changes to your device?"), and that copy does nothing but write the card and say how far it
has got. On macOS the same job is done by authopen and the password window.

Two things Windows does differently, both learned from what other card writers do:
  - the volumes on the card are locked and taken off the system for as long as the card is written, otherwise the
    system refuses writes into the space of a file system it has mounted;
  - the first sectors, where the partition table is, are written last: a system that sees the new table half-way
    through mounts what it finds and then refuses the rest.
"""
import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import time

NO_WINDOW = 0x08000000                      # CREATE_NO_WINDOW: no black window flashing behind the program
PREFIX = "PhysicalDrive"
CARD_BUSES = ("USB", "SD", "MMC")          # where a memory card or a stick can be; everything else is never shown
VIRTUAL_BUSES = ("File Backed Virtual", "Virtual", "Storage Spaces")
FIRST_LAST = 1 << 20                        # the start of the card that is written last
# what this file can say to the person (each one has its Italian in the page: tests/test_installer.py checks)
IN_USE = "the card is in use and could not be released: close the windows and programs that show it, and try again"
REFUSED = "the card was not opened (permission refused in the Windows window)"
NO_HELPER = "the part of the program that writes the card did not start"
BAD_HELPER = "the part of the program that writes the card did not answer as expected"
SILENT = "the writing of the card stopped without a word: the card may be half written, write it again"
SENTENCES = (IN_USE, REFUSED, NO_HELPER, BAD_HELPER, SILENT)

LIST = r"""
$ErrorActionPreference = 'SilentlyContinue'
$out = @(Get-Disk | ForEach-Object {
  $n = $_.Number
  [pscustomobject]@{ Number = $n; Name = "$($_.FriendlyName)"; Bus = "$($_.BusType)"; Size = [int64]$_.Size
    Boot = [bool]$_.IsBoot; System = [bool]$_.IsSystem; ReadOnly = [bool]$_.IsReadOnly; Offline = [bool]$_.IsOffline
    Media = "$((Get-CimInstance Win32_DiskDrive -Filter "Index=$n").MediaType)"
    Parts = @(Get-Partition -DiskNumber $n | ForEach-Object {
      $v = $_ | Get-Volume
      [pscustomobject]@{ Size = [int64]$_.Size; Type = "$($_.Type)"; Letter = "$($_.DriveLetter)".Trim([char]0)
        Label = "$($v.FileSystemLabel)"; FS = "$($v.FileSystem)"; Id = "$($v.UniqueId)"; Paths = @($_.AccessPaths) } }) } })
ConvertTo-Json -Depth 5 -Compress -InputObject $out
"""


def powershell(script, timeout=90):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)


def disks(run=powershell):
    out = run(LIST).stdout.strip()
    try:
        found = json.loads(out) if out else []
    except ValueError:
        return []
    return found if isinstance(found, list) else [found]


def refusal(d, allow_virtual=False, min_bytes=0, max_bytes=0):
    """Why a disk, as Windows describes it, must not be written; "" when it may."""
    virtual = d.get("Bus") in VIRTUAL_BUSES
    if virtual and not allow_virtual:
        return "a disk image, not a card"
    if d.get("Boot") or d.get("System"):
        return "part of this computer's system"
    if not virtual:
        if d.get("Bus") not in CARD_BUSES:
            return "a disk inside this computer"
        # a hard disk or an SSD in a USB box says "External hard disk media"; a card in a reader and a stick say
        # "Removable Media". A card in the computer's own slot (bus SD or MMC) is a card whatever it says.
        if d.get("Bus") == "USB" and "removable" not in (d.get("Media") or "").lower():
            return "a fixed disk (hard disk or SSD), not a card"
    if d.get("ReadOnly"):
        return "write-protected (the small switch on the side of the card?)"
    size = int(d.get("Size") or 0)
    if size < min_bytes and not (virtual and allow_virtual):
        return "too small (8 GB at least)"
    if size > max_bytes:
        return "too large to be a memory card"
    return ""


def mount_of(part):
    return part["Letter"] + ":\\" if part.get("Letter") else ""


def list_cards(allow_virtual=False, run=powershell):
    from . import cards
    found = []
    for d in disks(run):
        if d.get("Bus") not in CARD_BUSES + VIRTUAL_BUSES:
            continue                                    # the computer's own disks: never even shown
        parts = d.get("Parts") or []
        volumes = [p.get("Label") or mount_of(p).rstrip("\\") for p in parts if p.get("Label") or p.get("Letter")]
        layout = tuple((p.get("Type", ""), int(p.get("Size") or 0), p.get("Label", ""), p.get("Id", ""),
                        cards.fingerprint(mount_of(p))) for p in parts)
        found.append(cards.Card(f"{PREFIX}{d['Number']}", int(d.get("Size") or 0), (d.get("Name") or "disk").strip(),
                                d.get("Bus") or "", volumes,
                                refusal(d, allow_virtual, cards.MIN_BYTES, cards.MAX_BYTES), layout))
    return sorted(found, key=lambda c: (bool(c.refused), c.device))


def number(card):
    return int(card.device[len(PREFIX):])


def parts_of(card, run=powershell):
    for d in disks(run):
        if d.get("Number") == number(card):
            return d.get("Parts") or []
    return []


# ---------------------------------------------------------------- the device itself

def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                              ctypes.c_uint32, ctypes.c_void_p]
    k.DeviceIoControl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                  ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.FlushFileBuffers.argtypes = [ctypes.c_void_p]
    return k


def ioctl(handle, code, out_bytes=0):
    buf = ctypes.create_string_buffer(out_bytes) if out_bytes else None
    got = ctypes.c_uint32(0)
    if not _k32().DeviceIoControl(handle, code, None, 0, buf, out_bytes, ctypes.byref(got), None):
        raise OSError(ctypes.get_last_error(), ctypes.FormatError(ctypes.get_last_error()).strip())
    return buf.raw[:got.value] if buf else b""


def handle_of(fd):
    import msvcrt
    return msvcrt.get_osfhandle(fd)


def device_bytes(fd):
    import struct
    return struct.unpack("<q", ioctl(handle_of(fd), 0x0007405C, 8))[0]             # IOCTL_DISK_GET_LENGTH_INFO


def device_block(fd):
    import struct
    return struct.unpack_from("<I", ioctl(handle_of(fd), 0x00070000, 24), 20)[0] or 512    # IOCTL_DISK_GET_DRIVE_GEOMETRY


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


class Volumes:
    """The volumes that are on the card now, locked and taken off the system until the writing is over."""

    def __init__(self, card, run=powershell):
        self.card, self.run, self.handles = card, run, []

    def __enter__(self):
        k = _k32()
        for p in parts_of(self.card, self.run):
            paths = ([f"\\\\.\\{p['Letter']}:"] if p.get("Letter") else []) + \
                    [a.rstrip("\\") for a in (p.get("Paths") or []) if a and a.startswith("\\\\?\\Volume")]
            for path in paths[:1]:
                h = k.CreateFileW(path, 0xC0000000, 3, None, 3, 0, None)       # read+write, shared, OPEN_EXISTING
                if h in (None, ctypes.c_void_p(-1).value):
                    continue
                locked = False
                for _ in range(10):                                           # a window showing the card lets go in a moment
                    try:
                        ioctl(h, 0x00090018)                                  # FSCTL_LOCK_VOLUME
                        locked = True
                        break
                    except OSError:
                        time.sleep(0.5)
                try:
                    ioctl(h, 0x00090020)                                      # FSCTL_DISMOUNT_VOLUME
                except OSError:
                    if not locked:
                        k.CloseHandle(h)
                        from .writer import WriteError
                        raise WriteError(IN_USE)
                self.handles.append(h)
        return self

    def __exit__(self, *exc):
        k = _k32()
        for h in self.handles:
            k.CloseHandle(h)
        return False


def open_card(card):
    from .writer import WriteError
    try:
        return os.open("\\\\.\\" + card.device, os.O_RDWR | os.O_BINARY)
    except PermissionError:
        raise WriteError("writing a card needs administrator rights")
    except OSError as e:
        raise WriteError(f"the card could not be opened: {e.strerror or e}")


def reread(fd):
    """The system told to look at the card's new partition table."""
    try:
        ioctl(handle_of(fd), 0x00070140)                                      # IOCTL_DISK_UPDATE_PROPERTIES
    except OSError:
        pass


def show_boot(card, run=powershell):
    """After writing, as administrator: the system looks at the card again, and the boot partition gets a drive
    letter if the system did not give it one by itself."""
    n = number(card)
    run(f"Update-HostStorageCache; Start-Sleep 2; Get-Partition -DiskNumber {n} | Where-Object {{ -not $_.DriveLetter -and "
        f"$_.Type -like 'FAT*' }} | ForEach-Object {{ $_ | Add-PartitionAccessPath -AssignDriveLetter }}", timeout=60)


def boot_folder(card, wait_s=40, run=powershell):
    from .writer import NotShown
    deadline = time.monotonic() + wait_s
    while True:
        for p in parts_of(card, run):
            where = mount_of(p)
            if where and "FAT" in (p.get("FS") or p.get("Type") or "").upper() and (
                    os.path.exists(os.path.join(where, "cmdline.txt")) or os.path.exists(os.path.join(where, "config.txt"))):
                return where
        if time.monotonic() > deadline:
            raise NotShown("the card is written and was read back without one difference, but the computer does not "
                           "show its settings partition. Take the card out and put it back: the settings are then "
                           "filled in without writing it again.")
        time.sleep(2)


def release(card, eject=True, run=powershell):
    """At the end: with eject the card can be pulled out (what "Eject" in the file manager does)."""
    if not eject:
        return True
    letters = [p["Letter"] for p in parts_of(card, run) if p.get("Letter")]
    if not letters:
        return True
    for letter in letters:
        run(f"$s = New-Object -ComObject Shell.Application; $i = $s.NameSpace(17).ParseName('{letter}:'); "
            f"if ($i) {{ $i.InvokeVerb('Eject') }}; Start-Sleep 3", timeout=30)
    return not any(p.get("Letter") for p in parts_of(card, run))


class Awake:
    def __enter__(self):
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)   # continuous, system, display
        except (AttributeError, OSError):
            pass
        return self

    def __exit__(self, *exc):
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        except (AttributeError, OSError):
            pass
        return False


# ---------------------------------------------------------------- the copy that writes, as administrator

def _command(args):
    """This program started again: the packaged one is its own file, the one run from the sources is Python."""
    if getattr(sys, "frozen", False):
        return sys.executable, args
    return sys.executable, ["-m", "mtspi_installer"] + args


def _runas(exe, args):
    class Info(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint32), ("fMask", ctypes.c_ulong), ("hwnd", ctypes.c_void_p),
                    ("lpVerb", ctypes.c_wchar_p), ("lpFile", ctypes.c_wchar_p), ("lpParameters", ctypes.c_wchar_p),
                    ("lpDirectory", ctypes.c_wchar_p), ("nShow", ctypes.c_int), ("hInstApp", ctypes.c_void_p),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
                    ("dwHotKey", ctypes.c_uint32), ("hIcon", ctypes.c_void_p), ("hProcess", ctypes.c_void_p)]
    info = Info()
    info.cbSize = ctypes.sizeof(Info)
    info.fMask = 0x00000040                                                   # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb, info.lpFile = "runas", exe
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = os.getcwd()
    info.nShow = 0                                                            # SW_HIDE
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        return None, ctypes.get_last_error()
    return info.hProcess, 0


def write_elevated(image, card, progress, allow_virtual=False):
    """Called by the program itself, which has no rights: the card is written by a copy started with the system's
    permission window. Returns the number of bytes of the image, as writer.write does."""
    from .writer import WriteError
    token = secrets.token_hex(16)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(1.0)
    exe, args = _command(["elevated-write", str(server.getsockname()[1]), token])
    process, error = _runas(exe, args)
    if process is None:
        server.close()
        if error == 1223:                                                     # ERROR_CANCELLED: "No" in the window
            raise WriteError(REFUSED)
        raise WriteError(f"the card could not be opened: {ctypes.FormatError(error).strip()}")
    k = _k32()
    conn = None
    try:
        deadline = time.monotonic() + 60
        while conn is None:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                code = ctypes.c_uint32(259)
                ctypes.windll.kernel32.GetExitCodeProcess(ctypes.c_void_p(process), ctypes.byref(code))
                if code.value != 259 or time.monotonic() > deadline:          # 259 = still running
                    raise WriteError(NO_HELPER)
        conn.settimeout(None)
        f = conn.makefile("rw", encoding="utf-8", newline="\n")
        if f.readline().strip() != token:
            raise WriteError(BAD_HELPER)
        f.write(json.dumps({"image": image, "device": card.device, "ident": card.ident, "virtual": allow_virtual}) + "\n")
        f.flush()
        for line in f:
            msg = json.loads(line)
            if "progress" in msg:
                progress(*msg["progress"])
            elif "done" in msg:
                return msg["done"]
            elif "error" in msg:
                raise WriteError(msg["error"])
        raise WriteError(SILENT)
    finally:
        if conn is not None:
            conn.close()
        server.close()
        k.CloseHandle(process)


def helper(argv):
    """The copy started as administrator: `elevated-write PORT TOKEN`. It takes its orders from the program that
    started it, over a connection inside this computer, and writes only a disk that passes the same refusals."""
    from . import cards, writer
    conn = socket.create_connection(("127.0.0.1", int(argv[0])), timeout=30)
    conn.settimeout(None)
    f = conn.makefile("rw", encoding="utf-8", newline="\n")

    def say(msg):
        f.write(json.dumps(msg) + "\n")
        f.flush()
    try:
        say_token = argv[1]
        f.write(say_token + "\n")
        f.flush()
        job = json.loads(f.readline())
        virtual = bool(job.get("virtual"))
        card = cards.find(job["device"], virtual)
        if card is None or card.refused or card.ident != job["ident"]:
            raise writer.WriteError("the card has changed since it was chosen (taken out, or another one put in): "
                                    "nothing was written")
        last = [None, 0.0]

        def progress(stage, done, total):
            now = time.monotonic()
            if stage != last[0] or now - last[1] > 0.3 or done >= total:
                last[0], last[1] = stage, now
                say({"progress": [stage, done, total]})
        real = writer.write(image=job["image"], card=card, progress=progress,
                            recheck=lambda: cards.find(job["device"], virtual))
        show_boot(card)
        say({"done": real})
        return 0
    except writer.WriteError as e:
        say({"error": str(e)})
    except Exception as e:                                                    # never a copy that dies without a word
        try:
            say({"error": f"{type(e).__name__}: {e}"})
        except OSError:
            pass
    finally:
        conn.close()
    return 1
