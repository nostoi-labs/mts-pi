"""The window. The page (ui/index.html) asks, this file answers: everything that touches the network, the disks or the
card is done here, by the same code the command line uses.

    python -m mtspi_installer.app                 the window
    python -m mtspi_installer.app --selftest F    opens the window, lets the page call the program, writes what it got to F
"""
import base64
import json
import os
import secrets
import sys
import threading
import webbrowser

import webview

from . import __version__, cards, cli, config, releases, writer

UI = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "ui", "index.html")
VIRTUAL = os.environ.get("MTSPI_INSTALLER_TEST_IMAGES") == "1"
GUIDE = "https://github.com/nostoi-labs/mts-pi"


class Api:
    """What the page can call. Every answer is plain data; nothing here raises towards the page."""

    def __init__(self):
        self._window = None            # with an underscore: the window library hands every other attribute to the page
        self.job = {"state": "idle"}
        self.lock = threading.Lock()
        self.known = {}                 # device -> (what the card was when last listed, a word made up for it)
        self.pending = None             # a card written but not shown by the computer: what is left to do on it

    def info(self):
        return {"version": __version__, "platform": sys.platform}

    def latest(self):
        try:
            return dict(releases.latest(), ok=True)
        except releases.DownloadError as e:
            return {"ok": False, "error": str(e)}

    def cards(self):
        """The list for the page. Each card comes with a word made up when it was first seen in its place: the word is
        thrown away as soon as that place is empty or holds something else, and writing needs the word. So what gets
        written is the card that was on the screen, not whatever sits at the same disk number later."""
        try:
            found = cards.list_cards(VIRTUAL)
        except Exception:                            # diskutil slow or failing just now: no answer, which is not "no cards"
            return None
        with self.lock:
            now = {c.device: c.ident for c in found if not c.refused}
            self.known = {d: (i, self.known[d][1] if d in self.known and self.known[d][0] == i else secrets.token_hex(8))
                          for d, i in now.items()}
            return [dict(c.as_dict(), token=self.known.get(c.device, (None, ""))[1]) for c in found]

    def pick_image(self):
        found = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("Card image (*.xz;*.img)",))
        if not found:
            return None
        path = found[0]
        if not path.endswith((".img.xz", ".img")):
            return None
        return {"path": path, "name": os.path.basename(path), "size": os.path.getsize(path)}

    def check(self, values):
        return {"errors": config.clean(values or {})[1]}

    def start(self, job):
        with self.lock:
            if self.job.get("state") == "running":
                return {"ok": False, "error": "a card is already being written"}
            self.job = {"state": "running", "stage": "write" if job.get("image") else "download", "done": 0, "total": 1}
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return {"ok": True}

    def _run(self, job):
        def progress(stage, done, total):
            self.job = {"state": "running", "stage": stage, "done": done, "total": total}
        try:
            card = cards.find(job["card"], VIRTUAL)
            with self.lock:
                ident, token = self.known.get(job["card"], (None, None))
            if card is None or card.refused or not token or token != job.get("token") or card.ident != ident:
                raise writer.WriteError("the card is no longer the one that was chosen (taken out, or another one "
                                        "put in): nothing was written. Choose the card again.")
            icon = base64.b64decode(job["icon"]) if job.get("icon") else None
            out = cli.install(card, job.get("image"), job.get("values") or {}, icon, eject=bool(job.get("eject", True)),
                              progress=progress, allow_virtual=VIRTUAL)
            self.job = {"state": "done", "result": out}
        except writer.NotShown as e:
            self.pending = getattr(e, "pending", None)
            self.job = {"state": "error", "message": str(e), "can_finish": bool(self.pending)}
        except (releases.DownloadError, writer.WriteError, ValueError) as e:
            self.job = {"state": "error", "message": str(e)}
        except Exception as e:                       # anything unforeseen is shown too, never a window that stays busy
            self.job = {"state": "error", "message": f"{type(e).__name__}: {e}"}

    def finish(self, eject=True):
        """The card that was written but not shown is back in: only its settings are filled in."""
        with self.lock:
            if self.job.get("state") == "running" or not self.pending:
                return {"ok": False, "error": "nothing to finish"}
            self.job = {"state": "running", "stage": "settings", "done": 0, "total": 1}
        threading.Thread(target=self._finish, args=(bool(eject),), daemon=True).start()
        return {"ok": True}

    def _finish(self, eject):
        try:
            out = cli.finish(self.pending, eject, allow_virtual=VIRTUAL)
            self.pending = None
            self.job = {"state": "done", "result": out}
        except writer.WriteError as e:
            self.job = {"state": "error", "message": str(e), "can_finish": True}
        except Exception as e:
            self.job = {"state": "error", "message": f"{type(e).__name__}: {e}", "can_finish": True}

    def progress(self):
        return self.job

    def open(self, url):
        if str(url).startswith(GUIDE):               # the page can only open the project's own guide
            webbrowser.open(url)
        return True

    def quit(self):
        """The Quit button. The window is asked to close; and since a window that was asked and stayed open has been
        seen once (23 Nov 2026, after a write, on a Mac used through a remote desktop: not reproduced), the program
        also ends by itself two seconds later. Nothing is being written at this point: there is nothing to lose."""
        if self.job.get("state") != "running":
            self._window.destroy()
            t = threading.Timer(2.0, os._exit, [0])
            t.daemon = True
            t.start()
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["elevated-write"]:              # Windows: the copy of this program that writes the card (win.py)
        from . import win
        return win.helper(argv[1:])
    api = Api()
    api._window = webview.create_window("MTS Pi Installer", UI, js_api=api, width=900, height=660, resizable=False)
    # a window closed while a card is being written would leave the card half written without a word: it stays open
    api._window.events.closing += lambda: api.job.get("state") != "running"
    if argv[:1] == ["--selftest"]:
        def selftest():                              # the page's own function is asynchronous: started, then asked for
            import time
            job = os.environ.get("MTSPI_INSTALLER_SELFTEST_JOB")
            call = f"selftestWrite({job})" if job else "selftest()"
            api._window.evaluate_js("window.__st = null; " + call + ".then(r => { window.__st = r; }, e => { window.__st = 'ERROR ' + e; })")
            out = None
            for _ in range(400 if job else 40):
                time.sleep(0.5)
                out = api._window.evaluate_js("window.__st")
                if out:
                    break
            open(argv[1], "w").write(out if isinstance(out, str) else json.dumps(out))
            api._window.destroy()
        api._window.events.loaded += lambda: threading.Timer(1.0, selftest).start()
    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
