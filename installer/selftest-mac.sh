#!/bin/bash
# Drives the built app through a whole write, with the same calls its buttons make, on a disk image attached as a disk
# (never a real card): a small image with a settings partition is made, written, read back, and its settings filled in.
#     ./selftest-mac.sh            after ./build-mac.sh
set -eu
cd "$(dirname "$0")"
APP=${APP:-"dist/MTS Pi Installer.app/Contents/MacOS/MTS Pi Installer"}     # APP=... to drive another copy (the signed one)
T=$(mktemp -d); DEV=""
trap '[ -n "$DEV" ] && diskutil eject "$DEV" >/dev/null 2>&1; rm -rf "$T"' EXIT
hdiutil create -megabytes 40 -fs MS-DOS -volname BOOTFS -layout MBRSPUD "$T/src.dmg" >/dev/null 2>&1
mkdir "$T/m"; hdiutil attach "$T/src.dmg" -mountpoint "$T/m" -nobrowse >/dev/null 2>&1
cp ../system/mtspi.txt "$T/m/"; echo "console=serial0,115200 rootwait" > "$T/m/cmdline.txt"; hdiutil detach "$T/m" >/dev/null 2>&1
hdiutil convert "$T/src.dmg" -format UDTO -o "$T/mts-pi-selftest.img" >/dev/null 2>&1
python3 -c "import lzma,sys; open(sys.argv[2],'wb').write(lzma.compress(open(sys.argv[1],'rb').read(), preset=1))" "$T/mts-pi-selftest.img.cdr" "$T/mts-pi-selftest.img.xz"
mkfile -n 64m "$T/card.img"
DEV=$(hdiutil attach -imagekey diskimage-class=CRawDiskImage -nomount "$T/card.img" 2>/dev/null | awk 'NR==1{print $1}')
JOB="{\"card\":\"${DEV#/dev/}\",\"image\":\"$T/mts-pi-selftest.img.xz\",\"country\":\"it\",\"name\":\"MTS\",\"eject\":false}"
MTSPI_INSTALLER_TEST_IMAGES=1 MTSPI_INSTALLER_SELFTEST_JOB="$JOB" "$APP" --selftest "$T/out.json"
python3 - "$T/out.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
r = d.get("result") or {}
text = open(r["boot"] + "/mtspi.txt").read() if r.get("boot") else ""
# (the image is so small that reading it back can be over between two looks of the page: "verify" may not be seen)
# and the settings step is over in less than that too: the stages seen are printed, not required
ok = (d.get("mode") == "done"
      and r.get("settings") == {"WIFI_COUNTRY": "IT", "CARPLAY_NAME": "MTS", "SIRI": "on"}
      and "WIFI_COUNTRY=IT" in text and "CARPLAY_NAME=MTS" in text and "SIRI=on" in text)
print("window self-test:", "OK" if ok else "FAILED", "|", d.get("mode"), d.get("stages"), r.get("settings"), d.get("error") or "")
sys.exit(0 if ok else 1)
PY
