"""Which disks may be written. The whole point of this file is what it refuses: writing a card image to the wrong
disk destroys it, so a disk is offered only when everything says it is a memory card or a USB stick.

On a Mac an external hard disk, a disk enclosure with four drives and an SD card in a USB reader are all "external":
what tells them apart is the media being removable (the card can leave the reader), and the size."""
import hashlib
import os
import plistlib
import subprocess
import sys
from dataclasses import dataclass, field

MIN_BYTES = 7 * 10**9          # an "8 GB" card; the image needs about 6
MAX_BYTES = 300 * 10**9        # a 256 GB card is the largest thing anybody would use; a backup disk is larger


@dataclass
class Card:
    device: str                 # "disk25"
    size: int
    name: str                   # what the reader or the stick calls itself
    protocol: str = ""
    volumes: list = field(default_factory=list)      # names of the volumes on it now (they will be erased)
    refused: str = ""           # empty when it may be written, otherwise why not
    layout: tuple = ()          # what is on it: kind, size, name and identifier of each partition

    @property
    def node(self):
        return "\\\\.\\" + self.device if self.device.startswith("PhysicalDrive") else "/dev/" + self.device

    @property
    def raw(self):
        return self.node if self.device.startswith("PhysicalDrive") else "/dev/r" + self.device

    @property
    def gb(self):
        return round(self.size / 1e9, 1)

    @property
    def ident(self):
        """One short word for "this very card": its place, its size, the reader's name and what is on it. Two cards
        of the same make in the same reader differ in what is on them (unless one is a copy of the other)."""
        return hashlib.sha256(repr((self.device, self.size, self.name, self.layout)).encode()).hexdigest()[:20]

    def same_as(self, other):
        """Still the card that was chosen, and still one that may be written? Disk numbers are given again when
        something is unplugged, and another card in the same reader has the same size and the same name."""
        return other is not None and not other.refused and self.ident == other.ident

    def same_place(self, other):
        """The weaker question, for the moment when the card is held open for writing: the system then hides what
        is on it, so only its place, its size and the reader's name can be asked."""
        return other is not None and not other.refused and \
            (self.device, self.size, self.name) == (other.device, other.size, other.name)

    def as_dict(self):
        return {"device": self.device, "size": self.size, "gb": self.gb, "name": self.name, "protocol": self.protocol,
                "volumes": self.volumes, "refused": self.refused, "id": self.ident}


def refusal(info, allow_virtual=False):
    """Why a disk, as `diskutil info -plist` describes it, must not be written; "" when it may."""
    size = int(info.get("TotalSize") or info.get("Size") or 0)
    if not info.get("WholeDisk", True):
        return "not a whole disk"
    kind = info.get("VirtualOrPhysical")
    if kind == "Virtual" and not allow_virtual:
        return "a disk image, not a card"
    if info.get("OSInternalMedia") or info.get("SystemImage"):
        return "part of this computer's system"
    built_in_slot = info.get("BusProtocol") == "Secure Digital"
    if info.get("Internal") and not built_in_slot:
        return "a disk inside this computer"
    if not (info.get("RemovableMedia") or info.get("Removable") or built_in_slot or (kind == "Virtual" and allow_virtual)):
        return "a fixed disk (hard disk or SSD), not a card"
    if info.get("WritableMedia") is False:
        return "write-protected (the small switch on the side of the card?)"
    if size < MIN_BYTES and not (kind == "Virtual" and allow_virtual):
        return "too small (8 GB at least)"
    if size > MAX_BYTES:
        return "too large to be a memory card"
    return ""


def fingerprint(mount, stat=os.stat):
    """What tells one card from its twin. Two cards written from the same image have the same partitions, names and
    identifiers; the files the Pi and this program rewrite on the boot partition do not have the same dates. Read
    only from a partition the computer has mounted, with no rights at all."""
    if not mount:
        return ()
    found = []
    for name in ("mtspi.txt", "cmdline.txt", "config.txt", "mts-pi-update-result.txt"):
        try:
            st = stat(os.path.join(mount, name))
            found.append((name, st.st_size, int(st.st_mtime)))
        except OSError:
            pass
    return tuple(found)


def _plist(args):
    out = subprocess.run(["diskutil"] + args, capture_output=True, timeout=60).stdout
    return plistlib.loads(out) if out else {}


def list_cards(allow_virtual=False, plist=_plist):
    """Every external disk with the reason it is refused, the writable ones first. macOS and Windows."""
    if sys.platform == "win32":
        from . import win
        return win.list_cards(allow_virtual)
    if sys.platform != "darwin":
        raise NotImplementedError("listing cards is written for macOS and Windows only, so far")
    listing = plist(["list", "-plist"])
    cards = []
    for disk in listing.get("AllDisksAndPartitions", []):
        device = disk.get("DeviceIdentifier", "")
        if not device or disk.get("APFSPhysicalStores") is not None:        # a synthesized APFS container
            continue
        info = plist(["info", "-plist", device])
        if not info:
            continue
        if info.get("Internal") and info.get("BusProtocol") != "Secure Digital":
            continue                                                        # never even shown
        volumes = [p.get("VolumeName") for p in disk.get("Partitions", []) if p.get("VolumeName")]
        if disk.get("VolumeName"):
            volumes.append(disk["VolumeName"])
        layout = tuple((p.get("Content", ""), int(p.get("Size") or 0), p.get("VolumeName", ""), p.get("VolumeUUID", ""),
                        fingerprint(p.get("MountPoint")))
                       for p in disk.get("Partitions", []))
        cards.append(Card(device, int(info.get("TotalSize") or info.get("Size") or 0),
                          (info.get("MediaName") or info.get("IORegistryEntryName") or "disk").strip(),
                          info.get("BusProtocol") or "", volumes, refusal(info, allow_virtual), layout))
    return sorted(cards, key=lambda c: (bool(c.refused), c.device))


def find(device, allow_virtual=False, plist=_plist):
    device = device.replace("/dev/", "").lstrip("r") if device.startswith(("/dev/", "rdisk")) else device
    device = device.replace("\\\\.\\", "")
    for c in list_cards(allow_virtual, plist):
        if c.device == device:
            return c
    return None
