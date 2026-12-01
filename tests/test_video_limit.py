"""How many pictures a second the dashboard is sent at most (mtspi/bridge.py, 29 Nov 2026)."""
import asyncio
import os
import sys
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mtspi import bridge as br  # noqa: E402


def test_the_lowest_limit_that_applies_wins():
    assert br.video_ceiling(12) == (12.0, "always")
    assert br.video_ceiling(12, call=2) == (2.0, "call")
    assert br.video_ceiling(12, music=6) == (6.0, "music")
    assert br.video_ceiling(12, call=20, music=15) == (12.0, "always")     # asking for more than the ceiling changes nothing
    assert br.video_ceiling(0) == (0, None) and br.video_ceiling(None, 0, None) == (0, None)
    assert br.video_ceiling(0, call=5) == (5.0, "call")                    # no ceiling: the others still count


def limiter(dash=12, call_fps=0, music_fps=None):
    b = br.Bridge.__new__(br.Bridge)
    b.logs = []
    b.log = lambda event, **kw: b.logs.append((event, kw))
    b.a = types.SimpleNamespace(dash_fps=dash, call_fps=call_fps, music_fps=music_fps)
    b.call, b.audio_src = None, {}
    b.session = types.SimpleNamespace(min_interval=None)
    return b


def run(b, steps):
    """Runs the limiter's loop; before each of its sleeps the next step is applied. Returns the intervals it set."""
    seen, todo = [], list(steps)

    async def tick(_s):
        seen.append(b.session.min_interval)
        if not todo:
            raise asyncio.CancelledError
        todo.pop(0)(b)

    real, asyncio.sleep = asyncio.sleep, tick
    try:
        try:
            asyncio.run(b.call_video_limit())
        except asyncio.CancelledError:
            pass
    finally:
        asyncio.sleep = real
    return seen


def test_twelve_a_second_at_all_times_unless_told_otherwise():
    """The default: with nothing playing, with music, in a call, never more than 12 a second."""
    b = limiter()
    seen = run(b, [lambda b: b.audio_src.update(carplay=time.monotonic()),      # music starts
                   lambda b: setattr(b, "call", {"state": "active"}),            # a call
                   lambda b: setattr(b, "call", None)])
    assert seen == [1 / 12] * 4
    assert b.logs == [("video_limit", {"fps": 12.0, "why": "always"})]           # one line: nothing ever changed


def test_a_lower_limit_for_calls_and_for_music_and_no_limit_at_all():
    b = limiter(call_fps=2, music_fps=6)
    seen = run(b, [lambda b: b.audio_src.update(carplay=time.monotonic()),
                   lambda b: setattr(b, "call", {"state": "active"}),            # the call wins over the music
                   lambda b: (setattr(b, "call", None), b.audio_src.update(carplay=0))])
    assert seen == [1 / 12, 1 / 6, 1 / 2, 1 / 12]
    assert [kw["why"] for _e, kw in b.logs] == ["always", "music", "call", "always"]
    b = limiter(dash=0)
    assert run(b, []) == [0.0] and b.logs == [("video_limit", {"fps": None, "why": None})]


def test_the_live_command_moves_the_ceiling():
    b = limiter()
    seen = run(b, [lambda b: setattr(b, "dash_fps", 13)])                        # what "dashfps=13" does
    assert seen == [1 / 12, 1 / 13]


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
