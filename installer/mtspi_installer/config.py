"""The settings file on the card (mtspi.txt on the boot partition) and the picture for the CarPlay icon.
The file that the image itself carries is kept as it is, comments included: only the lines of the settings that were
chosen are filled in, so the card stays readable and editable by hand afterwards."""
import os
import re

ICON_FILE = "mtspi-icon.png"
# what the installer can set: key -> how the value is checked (a function returning the cleaned value or raising ValueError)


def _country(v):
    v = v.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", v):
        raise ValueError("two letters, like IT or DE")
    return v


def _wifi_name(v):
    if not 0 < len(v.encode()) <= 32:
        raise ValueError("a Wi-Fi name is 1 to 32 characters")
    return v


def _wifi_password(v):
    if not (8 <= len(v) <= 63 or re.fullmatch(r"[0-9a-fA-F]{64}", v)):
        raise ValueError("a Wi-Fi password is 8 to 63 characters")
    return v


def _ssh_key(v):
    v = " ".join(v.split())
    if not re.match(r"(ssh-(ed25519|rsa)|ecdsa-sha2-\S+|sk-\S+) [A-Za-z0-9+/=]{20,}", v):
        raise ValueError("this is not a public SSH key (it starts with ssh-ed25519 or ssh-rsa)")
    return v


def _on_off(v):
    v = str(v).strip().lower()
    if v in ("on", "yes", "1", "true"):
        return "on"
    if v in ("off", "no", "0", "false"):
        return "off"
    raise ValueError("on or off")


def _logs(v):
    v = v.strip().lower()
    if v not in ("card", "memory"):
        raise ValueError("card or memory")
    return v


def _name(v):
    v = v.strip()
    if not re.fullmatch(r"[A-Za-z0-9 ._\-]{1,12}", v):
        raise ValueError("1 to 12 letters, digits or spaces")
    return v


CHECKS = {
    "WIFI_COUNTRY": _country, "WIFI_NAME": _wifi_name, "WIFI_PASSWORD": _wifi_password, "SSH_KEY": _ssh_key,
    "SIRI": _on_off, "PROTECT": _on_off, "LOGS": _logs,
    "CARPLAY_NAME": _name,
}
# written under their own heading when the image's file does not have the line yet
ADDED = {
    "CARPLAY_NAME": "# The name under the icon that brings you back from CarPlay to the Pi's own page (12 characters at most).",
    "CARPLAY_ICON": "# The picture of that icon: a PNG file on this partition.",
}


def clean(values):
    """The settings checked. Returns (cleaned, errors): empty values are left out, a wrong one is named in errors."""
    cleaned, errors = {}, {}
    for key, value in values.items():
        if value is None or str(value).strip() == "":
            continue
        if key not in CHECKS:
            errors[key] = "not a setting this program knows"
            continue
        if any(ord(c) < 32 or ord(c) == 127 for c in str(value)):      # a new line would become a line of the file
            errors[key] = "it holds a character that cannot be typed (a new line, a tab)"
            continue
        try:
            cleaned[key] = CHECKS[key](str(value))
        except ValueError as e:
            errors[key] = str(e)
    if ("WIFI_NAME" in cleaned) != ("WIFI_PASSWORD" in cleaned) and "WIFI_NAME" not in errors and "WIFI_PASSWORD" not in errors:
        errors["WIFI_PASSWORD" if "WIFI_NAME" in cleaned else "WIFI_NAME"] = "the home Wi-Fi needs both its name and its password"
    if cleaned.get("LOGS") == "memory":
        del cleaned["LOGS"]                         # the default: the line stays empty
    return cleaned, errors


def render(template, values):
    """The text of mtspi.txt with these settings filled in. A line "KEY=" already in the file gets its value; a key
    the file does not have is added at the end, with a line of explanation."""
    lines = template.replace("\r\n", "\n").split("\n")
    # The Pi takes one pair of double quotes off a value and the spaces around it. The Wi-Fi name and password are
    # written inside a pair of their own, so that quotes and spaces that belong to them arrive as they are.
    left = {k: (f'"{v}"' if k in ("WIFI_NAME", "WIFI_PASSWORD") else v) for k, v in values.items()}
    for i, line in enumerate(lines):
        m = re.match(r"\s*([A-Z_]+)\s*=", line)
        if m and m.group(1) in left:
            lines[i] = f"{m.group(1)}={left.pop(m.group(1))}"
    if left:
        while lines and not lines[-1].strip():
            lines.pop()
        for key in [k for k in CHECKS if k in left] + [k for k in left if k not in CHECKS]:
            if key in ADDED:
                lines += ["", ADDED[key]]
            lines.append(f"{key}={left[key]}")
    return "\n".join(lines).rstrip("\n") + "\n"


def is_png(data):
    return data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) < 2 << 20


def apply(boot, values, icon_png=None):
    """Writes the settings (and the icon) on the boot partition mounted at boot. Returns what was written, with the
    Wi-Fi password hidden."""
    path = os.path.join(boot, "mtspi.txt")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            template = f.read()
    except OSError:
        template = "# MTS Pi - optional settings.\n"
    values = dict(values)
    if icon_png:
        if not is_png(icon_png):
            raise ValueError("the icon must be a PNG picture, smaller than 2 MB")
        with open(os.path.join(boot, ICON_FILE), "wb") as f:
            f.write(icon_png)
            f.flush()
            os.fsync(f.fileno())
        values["CARPLAY_ICON"] = ICON_FILE
    text = render(template, values)
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return {k: ("(hidden)" if k == "WIFI_PASSWORD" else v) for k, v in values.items()}
