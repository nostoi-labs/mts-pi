"""system/wifi-mode.sh: no looking for the home network while the Wi-Fi Direct link to the dashboard is up.
A scan takes the Pi's only radio off the dashboard's channel for seconds, and moving to the home network would end the
picture on the dashboard. The functions of the script are run with stand-in commands (bash, Linux or Mac).
python -m pytest tests, or python tests/test_wifi_mode_dash.py"""
import os
import re
import subprocess
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

LS = r'''#!/bin/bash
# stand-in for ls: the network interfaces in $FAKE/net; anything else goes to the real ls
if [ "$1" = /sys/class/net ]; then cat "$FAKE/net"; else exec /bin/ls "$@"; fi
'''
WPA_CLI = r'''#!/bin/bash
# stand-in for wpa_cli: notes the command; the scan finds the network called "Home Test"
echo "${@: -1}" >> "$FAKE/wpa"
[ "${@: -1}" = scan_results ] && printf 'bssid / frequency / signal level / flags / ssid\n00:00:00:00:00:00\t2412\t-40\t[WPA2-PSK-CCMP][ESS]\tHome Test\n'
exit 0
'''


def functions(names):
    text = open(os.path.join(ROOT, "system/wifi-mode.sh")).read()
    return "\n".join(re.search(rf"^{n}\(\) {{.*?^}}", text, re.S | re.M).group(0) for n in names)


def home_visible(interfaces):
    """Exit status of home_visible (0 = it would move to the home network) and the wpa_cli commands it gave."""
    with tempfile.TemporaryDirectory() as t:
        b = os.path.join(t, "bin")
        os.mkdir(b)
        for name, body in {"ls": LS, "wpa_cli": WPA_CLI, "sleep": "#!/bin/sh\nexit 0\n"}.items():
            with open(os.path.join(b, name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(b, name), 0o755)
        with open(os.path.join(t, "net"), "w") as f:
            f.write("".join(i + "\n" for i in interfaces))
        script = ('HOME_SSID="Home Test"; WPA="wpa_cli -p /run/wpa_p2p -i wlan0"\n'
                  + functions(["dash_link_up", "home_ssids", "home_visible"]) + "\nhome_visible\n")
        env = dict(os.environ, PATH=b + os.pathsep + os.environ["PATH"], FAKE=t)
        rc = subprocess.run(["bash", "-c", script], env=env, timeout=30).returncode
        try:
            wpa = open(os.path.join(t, "wpa")).read().split()
        except FileNotFoundError:
            wpa = []
        return rc, wpa


def test_no_dashboard_link_the_home_network_is_looked_for_as_before():
    assert home_visible(["lo", "wlan0"]) == (0, ["scan", "scan_results"])


def test_with_the_dashboard_link_up_there_is_no_scan_and_no_move():
    assert home_visible(["lo", "wlan0", "p2p-dev-wlan0", "p2p-wlan0-3"]) == (1, [])


def test_the_p2p_device_alone_is_not_a_link_to_the_dashboard():
    # p2p-dev-wlan0 is there whenever the Wi-Fi Direct program runs, with or without the dashboard
    assert home_visible(["lo", "wlan0", "p2p-dev-wlan0"]) == (0, ["scan", "scan_results"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
