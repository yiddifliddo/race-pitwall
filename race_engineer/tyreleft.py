"""Tyre figures as the driver reads them: percent LEFT, a new tyre 100% (Le Mans Ultimate shows tread
left, never wear). The plans work in percent worn inside (raceday's "wear": 8.4 is 8.4% worn); every
figure shown or said is turned into percent left here, at the last moment, so "FR 9%" can never be
read as 9% left when it meant 9% worn.

  left(worn)            91.6 for 8.4% worn (None when it is not a figure)
  left_pct(worn)        the whole percent left as shown or said: 92 for 8.4% worn. Past the wear limit
                        never reads as the limit: 75.4% worn is 24.6% left, shown "24%", never "25%"
  left_view(wear)       a plan's "wear" ({"FL", "FR", "RL", "RR"} or {"worst"}, % worn) as whole
                        percent left, the same keys
  worn_to_left(text)    any "43% worn" / "43 percent worn" in words from elsewhere (Claude's answers)
                        said as left: "57% left" / "57 percent left"
  says_worn(text)       the words give a tyre figure as worn ("43% worn", "43 percent worn"): the
                        check the tests make of every line the driver sees or hears

The limit is LIMIT_LEFT_PCT percent left (raceplan.TYRE_LIMIT_PCT: tread below it is a finished set).

Standard library only. Pure: no clock, no files, nothing of the engineer.
"""
from __future__ import annotations

import math
import re

LIMIT_LEFT_PCT = 25.0     # the wear limit as tread left (raceplan.TYRE_LIMIT_PCT: checked in the tests)
WHEELS = ("FL", "FR", "RL", "RR")

# "43% worn", "43 % worn", "43 percent worn", "43.5% worn", "43%worn" (any case).
_WORN = re.compile(r"(\d+(?:\.\d+)?)(\s*)(%|percent)(\s*)worn\b", re.I)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def left(worn) -> float | None:
    """Percent left for a wear in percent worn, 0 to 100; None when it is not a figure."""
    w = _num(worn)
    return None if w is None else max(0.0, min(100.0, 100.0 - w))


def left_pct(worn, limit_left: float = LIMIT_LEFT_PCT) -> int | None:
    """The whole percent left as it is shown or said (8.4% worn: 92). Past the limit never reads as
    the limit: 75.4% worn is 24.6% left, "24", never "25"."""
    x = left(worn)
    if x is None:
        return None
    n = round(x)
    if limit_left is not None and x < limit_left - 1e-9:
        n = min(n, math.ceil(limit_left - 1e-9) - 1)
    return int(max(0, min(100, n)))


def left_view(wear, limit_left: float = LIMIT_LEFT_PCT) -> dict | None:
    """A plan's wear ({"FL", "FR", "RL", "RR"} or {"worst"}, % worn) as whole percent left with the
    same keys (None where a corner has no figure); None when it is not one."""
    if not isinstance(wear, dict):
        return None
    if "worst" in wear:
        return {"worst": left_pct(wear.get("worst"), limit_left)}
    return {c: left_pct(wear.get(c), limit_left) for c in WHEELS}


def worn_to_left(text):
    """Words from elsewhere (Claude's answers) with every tyre figure given as worn said as left:
    "Front right 81% worn at the flag" -> "Front right 19% left at the flag". Anything else as it is."""
    if not isinstance(text, str) or not text:
        return text

    def one(m: re.Match) -> str:
        n = left(float(m.group(1)))
        shown = f"{n:.1f}".rstrip("0").rstrip(".") if "." in m.group(1) else f"{round(n):.0f}"
        return f"{shown}{m.group(2)}{m.group(3)}{m.group(4) or ' '}left"
    return _WORN.sub(one, text)


def says_worn(text) -> bool:
    """The words give a tyre figure as percent worn."""
    return isinstance(text, str) and bool(_WORN.search(text))
