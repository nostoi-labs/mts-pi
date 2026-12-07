"""The installer from a terminal:

    python -m mtspi_installer cards                       the cards that may be written (and what was refused, why)
    python -m mtspi_installer latest                      the newest card image on GitHub
    python -m mtspi_installer write --card disk25         downloads the newest image and writes it
        --image FILE          an image already downloaded (.img.xz or .img) instead of the newest
        --set KEY=VALUE       a setting for mtspi.txt (WIFI_COUNTRY=IT, SIRI=on, CARPLAY_NAME=MTS ...), as often as needed
        --icon FILE.png       the picture for the CarPlay icon
        --keep                leave the card mounted at the end instead of ejecting it
        --yes                 do not ask before erasing the card
"""
import argparse
import os
import sys
import time

from . import cards, config, releases, writer

if sys.platform == "win32":
    CACHE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "MTS Pi Installer", "Cache")
else:
    CACHE = os.path.expanduser("~/Library/Caches/MTS Pi Installer" if sys.platform == "darwin" else "~/.cache/mts-pi-installer")


def install(card, image=None, values=None, icon_png=None, eject=True, progress=None, allow_virtual=False, cache=CACHE):
    """Everything in order: image (downloaded if not given), card, settings. Returns a summary. Raises
    releases.DownloadError, writer.WriteError or ValueError (a setting that is not valid) with a readable reason."""
    progress = progress or (lambda *a: None)
    cleaned, errors = config.clean(values or {})
    if errors:
        raise ValueError("; ".join(f"{k}: {v}" for k, v in errors.items()))
    if icon_png and not config.is_png(icon_png):
        raise ValueError("the icon must be a PNG picture, smaller than 2 MB")
    if card.refused:
        raise writer.WriteError(f"{card.device} is not written: {card.refused}")
    if image:
        writer.image_kind(image)
    version = None
    if not image:
        found = releases.latest()
        version = found["version"]
        image = releases.download(found, cache, progress)
    with writer.Awake():
        written = writer.write(image, card, progress, recheck=lambda: cards.find(card.device, allow_virtual))
        out = {"image": os.path.basename(image), "version": version, "bytes": written, "card": card.as_dict()}
        try:
            out.update(settings(card, cleaned, icon_png, eject, progress))
        except writer.NotShown as e:
            # everything needed to finish later, when the card is back: see finish()
            e.pending = dict(out, values=cleaned, icon=icon_png, partitions=writer.image_partitions(image))
            raise
    return out


def settings(card, cleaned, icon_png=None, eject=True, progress=None):
    """Fills in the settings on a card that already holds MTS Pi (just written, or written another day)."""
    progress = progress or (lambda *a: None)
    progress("settings", 0, 1)
    boot = writer.boot_folder(card)
    applied = config.apply(boot, cleaned, icon_png)
    progress("settings", 1, 1)
    ejected = bool(eject and writer.release(card, True))
    if not eject:
        writer.release(card, False)
    return {"settings": applied, "boot": None if ejected else boot, "ejected": ejected, "eject_failed": bool(eject and not ejected)}


def finish(pending, eject=True, progress=None, allow_virtual=False):
    """The card that was written and then not shown is back in the reader: found again by its size and by the
    partitions the image left on it, and given its settings. Nothing is written but the settings."""
    want = pending.get("partitions")
    for card in cards.list_cards(allow_virtual):
        if card.refused or card.size != pending["card"]["size"]:
            continue
        if want and sorted(p[1] for p in card.layout if p[1]) != want:
            continue
        out = {k: pending[k] for k in ("image", "version", "bytes")}
        out["card"] = card.as_dict()
        out.update(settings(card, pending["values"], pending.get("icon"), eject, progress))
        return out
    raise writer.WriteError("the card that was written is not in the reader: put it in and try again")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["elevated-write"]:              # Windows: the copy of this program that writes the card (win.py)
        from . import win
        return win.helper(argv[1:])
    ap = argparse.ArgumentParser(prog="mtspi_installer", description="Writes the MTS Pi card.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("cards", "latest"):
        sub.add_parser(name)
    st = sub.add_parser("settings", help="fill in the settings of a card that already holds MTS Pi")
    st.add_argument("--card", required=True)
    st.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    st.add_argument("--icon")
    st.add_argument("--keep", action="store_true")
    w = sub.add_parser("write")
    w.add_argument("--card", required=True)
    w.add_argument("--image")
    w.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    w.add_argument("--icon")
    w.add_argument("--keep", action="store_true")
    w.add_argument("--yes", action="store_true")
    ap.add_argument("--test-images", action="store_true", help="also accept disk images attached as disks (tests)")
    a = ap.parse_args(argv)
    virtual = a.test_images or os.environ.get("MTSPI_INSTALLER_TEST_IMAGES") == "1"
    if a.cmd == "cards":
        for c in cards.list_cards(virtual):
            print(f"{c.device:8} {c.gb:>8} GB  {c.name:28} {'OK' if not c.refused else 'refused: ' + c.refused}"
                  + (f"   (on it now: {', '.join(c.volumes)})" if c.volumes and not c.refused else ""))
        return 0
    if a.cmd == "latest":
        try:
            f = releases.latest()
        except releases.DownloadError as e:
            print("NOT DONE:", e)
            return 1
        print(f"{f['version']}  {f['name']}  {f['size'] / 1e6:.0f} MB  published {f['published']}\n{f['url']}")
        return 0
    card = cards.find(a.card, virtual)
    if card is None:
        print(f"no disk {a.card}")
        return 1
    if card.refused:
        print(f"{card.device} is not written: {card.refused}")
        return 1
    values = dict(kv.split("=", 1) for kv in a.set)
    icon = open(a.icon, "rb").read() if a.icon else None
    if a.cmd == "settings":
        cleaned, errors = config.clean(values)
        if errors:
            print("NOT DONE:", "; ".join(f"{k}: {v}" for k, v in errors.items()))
            return 1
        try:
            out = settings(card, cleaned, icon, eject=not a.keep)
        except (writer.WriteError, ValueError) as e:
            print("NOT DONE:", e)
            return 1
        print("Settings:", out["settings"] or "none")
        print("The card was ejected." if out["ejected"] else f"The card is still mounted: {out['boot']}")
        return 0
    print(f"Card: {card.device}, {card.gb} GB, {card.name}" + (f", holding: {', '.join(card.volumes)}" if card.volumes else ""))
    if not a.yes and input("Everything on it will be erased. Type yes to go on: ").strip().lower() != "yes":
        return 1
    last = {"stage": None, "t": 0.0}

    def progress(stage, done, total):
        now = time.monotonic()
        if stage != last["stage"] or now - last["t"] > 5 or done >= total:
            if stage != last["stage"] or now - last["t"] > 5:
                print(f"  {stage:9} {100 * done / max(total, 1):5.1f} %", flush=True)
                last.update(stage=stage, t=now)
    try:
        t0 = time.monotonic()
        out = install(card, a.image, values, icon, eject=not a.keep, progress=progress, allow_virtual=virtual)
    except (releases.DownloadError, writer.WriteError, ValueError) as e:
        print("NOT DONE:", e)
        return 1
    print(f"Done in {time.monotonic() - t0:.0f} s: {out['image']} on {card.device}, {out['bytes'] / 1e9:.2f} GB written and read back.")
    print("Settings:", out["settings"] or "none")
    if out["eject_failed"]:
        print("The card could NOT be ejected: eject it from the Finder before taking it out.")
    print("The card was ejected: it can be taken out." if out["ejected"] else f"The card is still mounted: {out['boot']}")
    return 0
