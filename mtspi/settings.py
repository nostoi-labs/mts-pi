"""Pi settings (JSON file on the writable partition; on the bench in ~/.config)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass

from . import i18n

IDLE_CHOICES = [30, 60, 120, 0]          # seconds; 0 = never
QUALITY_CHOICES = [80, 55]               # JPEG: high, low (10 Nov 2026, standard variant at 2.4 GHz, moving map: q80 22 fps, q55 24; CarPlay ~18)
FPS_CHOICES = [15, 19, 30]               # pictures a second asked of CarPlay; 30 is the most the Carlinkit gives
FPS_DEFAULT = 19
# The phone delivers fewer pictures than it is asked for, and every one it sends is decoded whether the dashboard
# takes it or not. Bench, 24-25 Nov 2026, a satellite map following a route with music: asked for 15 it gave 11 a
# second, for 19 it gave 16, for 30 it gave 20; the bridge's work was 69%, 80% and 160% of one processor, the Pi at
# 56, 58.5 and over 60 C, where it starts slowing itself down (from 20 asked upwards).
# 15 from 29 Nov 2026 (it was 19 from 25 Nov, 15 from 23 Nov, 30 before): that day on the bike the music
# skipped whenever the dashboard was sent more than 12 pictures a second, so 12 is now the most it is sent
# (bridge.py, --dash-fps) and asking the phone for more than it takes to fill those is work and heat for nothing.
# Bench that evening, 12 sent: asked for 15 and for 19 the pictures arrived equally evenly (1.4% and 1.1% late by
# half a period); asked for 12, the same number as sent, twice as many were late. 19 and 30 stay to compare.
# 19 by default since 4 Dec 2026, still 12 sent at most: on the bike the picture came more evenly asked for 19 than
# for 15 (3 Dec 2026: pauses of the picture 2.3-2.5 a minute in the two evening rides at 19, 8.4 in the morning at
# 15; other things changed between them too), and a simulation of the sending fed with the rides' timings gave
# 11.0 pictures a second sent instead of 10.6, with half as many late (4.2% of the gaps over 125 ms instead of 8.6%).
# There was a "maximum" (q90, 20 fps) until 22 Nov 2026: twice the data to the dashboard and about 5 °C more, for a
# picture that looks the same on the bike. Removed; a card that had it saved goes back to high.


@dataclass
class Settings:
    lang: str = "en"
    carplay_autostart: bool = True
    carplay_idle_off: int = 0            # 0 = never: without CarPlay (Carlinkit config) no audio reaches the bike
    jpeg_quality: int = 80
    carplay_fps: int = FPS_DEFAULT

    @classmethod
    def load(cls, path: str) -> "Settings":
        s = cls()
        try:
            with open(path) as f:
                data = json.load(f)
            for k, v in data.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
        if s.jpeg_quality not in QUALITY_CHOICES:
            s.jpeg_quality = QUALITY_CHOICES[0]
        # The settings page no longer has a row for the pictures a second (1 Dec 2026): the dashboard is sent 12 at
        # most whatever CarPlay is asked for, so the rider's choice only made the Pi work harder. A number saved by an
        # earlier version (15, 19 or 30) is not taken up: every card asks for FPS_DEFAULT, and the file gets it at
        # the next save. CARPLAY_FPS in /etc/default/mtspi still fixes another number.
        s.carplay_fps = FPS_DEFAULT
        i18n.set_lang(s.lang)
        return s

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(asdict(self), f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def idle_label(v: int) -> str:
    if v == 0:
        return i18n.t("s_never")
    return i18n.t("s_after", v=f"{v} s" if v < 60 else f"{v // 60} min")


def quality_label(v: int) -> str:
    return {80: i18n.t("s_q_high"), 55: i18n.t("s_q_low")}.get(v, str(v))
