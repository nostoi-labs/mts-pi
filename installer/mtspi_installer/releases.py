"""The latest card image published on GitHub: found, downloaded (a download cut half way goes on from where it
stopped) and checked against the checksum published next to it."""
import hashlib
import json
import os
import re
import ssl
import sys
import urllib.request

REPO = "nostoi-labs/mts-pi"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
AGENT = "mts-pi-installer"
IMAGE = re.compile(r"^mts-pi-(?P<version>[\w.\-]+)\.img\.xz$")


class DownloadError(Exception):
    pass


def _trust():
    """The certificates the system itself trusts. A Python that does not come with macOS (the one inside this program
    when it is packaged, too) knows none, and every download failed with "certificate verify failed"."""
    context = ssl.create_default_context()
    if sys.platform == "darwin" and os.path.exists("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def _ask_windows(url):
    """Windows keeps only the root certificates it has needed so far, and fetches the others the first time one of
    its own programs meets them. Python reads that store but never makes it grow: on a computer that has not been
    to GitHub yet every download failed with "unable to get local issuer certificate" (a fresh Windows 11, 23 Nov
    2026: 14 roots in the store). So the system's own downloader is sent to the same address once, headers only;
    the certificate is checked by Python all the same, afterwards, against what Windows put in its store."""
    import subprocess
    for cmd in (["curl.exe", "-s", "-I", "-L", "--max-time", "25", "-o", "NUL", url],
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 f"try {{ Invoke-WebRequest -UseBasicParsing -Method Head -Uri '{url}' -TimeoutSec 25 | Out-Null }} catch {{}}"]):
        try:
            subprocess.run(cmd, capture_output=True, timeout=40, creationflags=0x08000000)     # no console window
            return
        except (OSError, subprocess.SubprocessError):
            continue


def _get(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=dict({"User-Agent": AGENT, "Accept": "application/vnd.github+json"}, **(headers or {})))
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_trust())
    except OSError as e:
        if sys.platform != "win32" or "CERTIFICATE_VERIFY_FAILED" not in str(e) or not url.startswith("https://"):
            raise
    _ask_windows(url)
    return urllib.request.urlopen(req, timeout=timeout, context=_trust())


def pick(releases, allow_beta=True):
    """The newest published release that holds a card image. Betas count (so far there is nothing else)."""
    for r in releases:                              # GitHub lists the newest first
        if r.get("draft") or (r.get("prerelease") and not allow_beta):
            continue
        assets = {a["name"]: a for a in r.get("assets", [])}
        for name, a in assets.items():
            m = IMAGE.match(name)
            if m:
                sha = assets.get(name + ".sha256")
                return {"version": m.group("version"), "title": r.get("name") or r.get("tag_name") or name,
                        "published": (r.get("published_at") or "")[:10], "notes_url": r.get("html_url"),
                        "name": name, "size": int(a.get("size") or 0), "url": a["browser_download_url"],
                        "sha256_url": sha["browser_download_url"] if sha else None}
    return None


def latest(get=_get):
    try:
        with get(API) as r:
            found = pick(json.load(r))
    except (OSError, ValueError) as e:
        raise DownloadError(f"GitHub could not be reached: {e}")
    if not found:
        raise DownloadError("no card image found among the releases")
    return found


def parse_sha256(text):
    """The first word of a .sha256 file ("<64 hex digits>  name")."""
    m = re.match(r"\s*([0-9a-fA-F]{64})\b", text or "")
    return m.group(1).lower() if m else None


def sha256_file(path, progress=None):
    h, done, total = hashlib.sha256(), 0, os.path.getsize(path)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
            done += len(block)
            if progress:
                progress("check", done, total)
    return h.hexdigest()


def download(image, folder, progress=None, get=_get):
    """The image in folder, complete and checked. Returns its path. An image already there and intact is not
    downloaded again; a partial one is continued."""
    os.makedirs(folder, exist_ok=True)
    dest, part = os.path.join(folder, image["name"]), os.path.join(folder, image["name"] + ".part")
    wanted = None
    if image.get("sha256_url"):
        try:
            with get(image["sha256_url"]) as r:
                wanted = parse_sha256(r.read(200).decode("ascii", "replace"))
        except OSError as e:
            raise DownloadError(f"the checksum could not be downloaded: {e}")
    total = image.get("size") or 0
    if os.path.exists(dest):                        # kept from another time: used only if it is whole and intact
        if (not total or os.path.getsize(dest) == total) and (not wanted or sha256_file(dest, progress) == wanted):
            return dest
        os.remove(dest)
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if total and have > total:                      # more than the file can be: not ours, or of another version
        os.remove(part)
        have = 0
    if not (total and have == total):
        try:
            r = get(image["url"], {"Range": f"bytes={have}-"} if have else None, timeout=60)
            if have and r.status != 206:            # the server sent the whole file again
                have = 0
            with r, open(part, "ab" if have else "wb") as f:
                done = have
                for block in iter(lambda: r.read(1 << 18), b""):
                    f.write(block)
                    done += len(block)
                    if progress:
                        progress("download", done, total or done)
        except OSError as e:
            raise DownloadError(f"the download stopped ({e}): start again, it goes on from where it was")
    got = os.path.getsize(part)
    if total and got < total:                       # the connection closed early, without an error
        raise DownloadError(f"the download stopped at {100 * got // total} %: start again, it goes on from where it was")
    if (total and got != total) or (wanted and sha256_file(part, progress) != wanted):
        os.remove(part)
        raise DownloadError("the downloaded file is damaged (its size or its checksum is wrong): it was deleted, start again")
    os.replace(part, dest)
    return dest
