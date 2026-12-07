# MTS Pi Installer

A small program for your computer that prepares the card for the Raspberry Pi in one go, without Raspberry Pi Imager:
it downloads the newest card image from the [Releases page](https://github.com/nostoi-labs/mts-pi/releases) and
checks it, shows the memory cards it can write, asks for the settings (country, Siri, the name and picture of the
CarPlay icon, home Wi-Fi) and writes everything to the card.

**State: released with MTS Pi beta8 (Dec 2026) as a download for Mac (Apple silicon, signed and notarized) and Windows (x64, also runs on Arm PCs; not signed yet, tried less).**

## What it will and will not write

Writing a card image to the wrong disk destroys it, so the list holds only memory cards and USB sticks: a disk is
offered when its media is removable (the card can leave the reader) and it is between 8 and 300 GB. Hard disks and
SSDs in USB boxes, the disks of the computer and disk images are never offered; the window says how many disks it left out and why.

Between choosing a card and writing it, cards can be swapped, and the system gives a disk number again to whatever is
plugged in next. So the card on the screen comes with a word made up for it, which dies when the card leaves its
place; writing needs that word. A card is told from another of the same make in the same reader by what is on it
(its partitions). And because the password window can stay open for minutes, the card is looked at once more after
it has been opened, by reading its own partition table, before the first byte is written. After writing, the whole
card is read back and compared.

## Run it (macOS)

```
cd installer
uv venv .venv && uv pip install --python .venv/bin/python pywebview pyinstaller
.venv/bin/python -m mtspi_installer.app          # the window
python3 -m mtspi_installer cards                 # or from a terminal: the cards, and what was refused
python3 -m mtspi_installer write --card disk4 --set WIFI_COUNTRY=IT --set SIRI=on
python3 -m mtspi_installer settings --card disk4 --set SIRI=off     # only the settings, on a card that holds MTS Pi
./build-mac.sh                                   # dist/MTS Pi Installer.app
./selftest-mac.sh                                # drives the built app through a whole write on a disk image
```

macOS asks for the administrator's password when the card is opened for writing (its own window, through
`authopen`); the program itself does not run as administrator.

## Signing (macOS)

`build-mac.sh` leaves the app with a local signature only. For other people's Macs it is signed and notarised
with the developer's own account: every `.so` and `libpython3.12.dylib` in `Contents/Frameworks` one by one, then the
app, with a Developer ID Application identity and the hardened runtime (`codesign --options runtime --timestamp`);
the one entitlement it needs is `com.apple.security.cs.allow-unsigned-executable-memory` (no
`disable-library-validation`: all the libraries carry the same team's signature); then `notarytool submit` and
`stapler staple`. `spctl -a -vv` must answer "accepted, source=Notarized Developer ID". Version 0.1 went through
this way on 23 Nov 2026.

## What is tried and what is not

| | |
|---|---|
| Newest image found on GitHub, downloaded, checked, written to a 64 GB card, read back | done on a Mac mini, 23 Nov 2026: 4.3 GB in a little over three minutes |
| Card compared with the image by other tools | the same, outside the settings partition (which is changed on purpose) |
| Settings and icon on the card | read back from the card |
| The window, driven through a whole write | on a disk image attached as a disk (`selftest-mac.sh`) |
| The password window of macOS | never seen: on the test machine the card had been opened to the user beforehand |
| The check after opening, on a real card | done; a first version refused the right card (a card held open shows the system none of its partitions), found only by writing a real card again |
| A card written by it started in a Pi | done (version 0.8, Dec 2026), then used on a bike |
| A Mac whose screen locks during the write | seen once by accident: macOS mounts no memory card while its screen is locked, so the card was written but its settings were not. Now the computer is kept awake during a write, and a card that was not shown gets its settings when it is back (`settings` on the command line, a button in the window), without being written again |
| Windows | built with `build-win.ps1` (x64); a whole write tried in a Windows 11 virtual machine, not yet on a real PC |

## Layout

```
mtspi_installer/
  cards.py      which disks may be written
  releases.py   the newest image on GitHub, download and checksum
  writer.py     image onto the card, read back
  config.py     mtspi.txt and the icon on the card
  cli.py        the command line, and install(): everything in order
  app.py        the window (pywebview);  ui/index.html  the page it shows
```

Tests: `python tests/test_installer.py` from the repository's folder.
