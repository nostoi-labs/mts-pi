"""The reconnection round at power-on (system/adapters.sh): blocked devices are skipped and the bike is called first.
On 3 Dec 2026 a blocked helmet was called first at every power-on and the bike waited behind it (~5 s).
Runs the script with stand-in system commands (bash and /bin/sh, so Linux or Mac). Made-up addresses.
python -m pytest tests, or python tests/test_boot_round.py"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
R = "/org/bluez/hci0/dev_"

BUSCTL = r'''#!/bin/bash
# stand-in for busctl: devices and properties from $FAKE/props ("path property value"), calls written to $FAKE/calls
args=(); for a in "$@"; do case "$a" in --system|--timeout=*) ;; *) args+=("$a") ;; esac; done
case "${args[0]}" in
    tree) cut -d' ' -f1 "$FAKE/props" | sort -u ;;
    get-property) v=$(grep "^${args[2]} ${args[4]} " "$FAKE/props" | cut -d' ' -f3-); [ -n "$v" ] && echo "$v" ;;
    call) echo "${args[2]} ${args[4]}" >> "$FAKE/calls" ;;
esac
exit 0
'''
SYSTEMD_RUN = r'''#!/bin/bash
# stand-in for systemd-run: runs the command here and now, with the variables it was given
while [ $# -gt 0 ]; do
    case "$1" in --unit) shift 2 ;; --setenv=*) export "${1#--setenv=}"; shift ;; --*) shift ;; *) break ;; esac
done
# the Pi's /bin/sh is dash: use it when this machine has it
[ "$1" = /bin/sh ] && command -v dash >/dev/null && { shift; exec dash "$@"; }
exec "$@"
'''
TIMEOUT = '#!/bin/sh\nshift\nexec "$@"\n'
NOTHING = "#!/bin/sh\nexit 0\n"


def round_calls(devices, bike_addr=None):
    """devices: [(address, name, paired, blocked)] in the order BlueZ lists them. The Connect calls, in order."""
    with tempfile.TemporaryDirectory() as t:
        b = os.path.join(t, "bin")
        os.mkdir(b)
        for name, text in {"busctl": BUSCTL, "systemd-run": SYSTEMD_RUN, "timeout": TIMEOUT, "sleep": NOTHING,
                           "rfkill": NOTHING, "hciconfig": NOTHING, "hcitool": NOTHING}.items():
            with open(os.path.join(b, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(b, name), 0o755)
        with open(os.path.join(t, "props"), "w") as f:
            for addr, name, paired, blocked in devices:
                p = R + addr.replace(":", "_")
                f.write(f'{p} Name s "{name}"\n{p} Paired b {str(paired).lower()}\n{p} Blocked b {str(blocked).lower()}\n')
        env = dict(os.environ, PATH=b + os.pathsep + os.environ["PATH"], FAKE=t)
        env.pop("BIKE_ADDR", None)
        if bike_addr:
            env["BIKE_ADDR"] = bike_addr
        subprocess.run(["bash", "system/adapters.sh"], cwd=ROOT, env=env, check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            lines = open(os.path.join(t, "calls")).read().split("\n")
        except FileNotFoundError:
            return []
        return [ln.split()[0][len(R):] for ln in lines if ln.endswith(" Connect")]


HELMET = ("AA:BB:CC:00:00:01", "Helmet", True, True)
PHONE = ("AA:BB:CC:00:00:02", "Phone", True, False)
BIKE = ("AA:BB:CC:00:00:03", "DUCATI_MTS", True, False)
SEEN = ("AA:BB:CC:00:00:04", "Somebody's phone", False, False)


def test_the_bike_first_and_no_blocked_or_unpaired_device():
    assert round_calls([HELMET, PHONE, SEEN, BIKE]) == ["AA_BB_CC_00_00_03", "AA_BB_CC_00_00_02"]


def test_bike_found_by_its_address_when_bike_addr_is_set():
    other = ("AA:BB:CC:00:00:05", "My bike", True, False)
    assert round_calls([PHONE, BIKE, other], bike_addr="aa:bb:cc:00:00:05") == \
        ["AA_BB_CC_00_00_05", "AA_BB_CC_00_00_02", "AA_BB_CC_00_00_03"]


def test_no_bike_paired_the_phones_are_still_called():
    assert round_calls([HELMET, PHONE]) == ["AA_BB_CC_00_00_02"]


def test_nothing_for_systemd_to_replace():
    """systemd-run hands the script to systemd, which replaces every ${...} itself before the shell runs: the script
    must have none (on the Pi on 4 Dec 2026 "${dev##*/dev_}" became an empty string)."""
    text = open(os.path.join(ROOT, "system", "adapters.sh")).read()
    script = text[text.index("systemd-run"):].split("/bin/sh -c '", 1)[1].split("' >/dev/null", 1)[0]
    assert "${" not in script
    assert script.rstrip().endswith("true")       # a device that does not answer must not leave a failed unit


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
