"""Claude's words for Ask Bernie checked against the app's own figures for the plan as shown.

Claude makes Ask Bernie's call and writes its headline (at most eight words) and a short reason; every
number of the plan is the app's own (bernie.app_sums). Before Claude's words are shown, the headline
as a whole and each sentence of the reason are checked against the figures of the plan as it is shown
(facts): a place ("P5", "5th place", "out in fifth"), a lap ("lap 32", "28 laps"), a car number ("#12",
"car 12"), litres, percent, seconds (a gap, the stop), the fuel ratio, the stops still to make, and
the tyres (which corners change and the kind fitted). Spoken forms count as the figures they say
("nought point eight one" is 0.81, "third" is 3rd, "under a second") and sensible rounding passes
("2 seconds" for 2.4, "about 50 litres" for 54; problems):

    a figure the plan does not have         "Rejoin P4." when the app has P6 to P8
    a direction against it                  gain against lose (on the plan in force, on places),
                                            ahead against behind (the cars either side at the rejoin),
                                            box against stay out
    tyres the plan does not fit             "Two fronts." when it changes the lefts, "All new wets."
                                            when it keeps Mediums on

The headline names the call and the stop, so its places and seconds must be the plan's own; so must
those of a sentence of the reason about the rejoin or the stop itself (REJOIN). Any other sentence of
the reason may also give a figure from the race picture Claude was sent (the payload's live numbers:
the tread left per corner, the cars around and their gaps, the fuel, the laps left), never the app's
own first plan (`calculated`) or the plan in force (`current_plan`): those are not the plan shown.

A sentence that fails is dropped and the rest of the reason is kept (keep_sentences); a headline that
fails gives way to the app's own (bernie.app_headline: "Box next lap. All New Mediums."). Rival
drivers' names are words, not figures: they are never looked at. Standard library only.
"""
from __future__ import annotations

import math
import re

WHEELS = ("FL", "FR", "RL", "RR")
ALL = frozenset(WHEELS)
FRONT, REAR = frozenset(("FL", "FR")), frozenset(("RL", "RR"))
LEFT, RIGHT = frozenset(("FL", "RL")), frozenset(("FR", "RR"))
COMPARE_SAME_S = 3.0          # bernie.plan_words: closer than this is "About the same as plan A."
KINDS = ("place", "secs", "laptime", "lap_no", "laps", "litres", "pct", "ratio", "car", "mins", "temp", "sets",
         "stops")
LABEL = {"place": "place", "secs": "seconds", "laptime": "lap time", "lap_no": "lap", "laps": "laps",
         "litres": "litres", "pct": "percent", "ratio": "fuel ratio", "car": "car", "mins": "minutes",
         "temp": "temperature", "sets": "sets", "stops": "stops", "bare": "number"}
# The race picture's parts that are not the plan shown: the app's own first plan and the plan in force.
NOT_SHOWN = frozenset(("calculated", "current_plan", "plans", "box_lap"))
SPOKEN = "\u2063"             # put after a number said in words, so a bare "one" is never a figure


# -- spoken numbers as digits --------------------------------------------------------------------

_W1 = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEEN = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
         "nineteen")
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_ORD = {"first": 1, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
        "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15,
        "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20,
        "thirtieth": 30, "fortieth": 40, "fiftieth": 50}
_VAL = {w: i + 1 for i, w in enumerate(_W1)} | {w: i + 10 for i, w in enumerate(_TEEN)} \
    | {w: (i + 2) * 10 for i, w in enumerate(_TENS)} | {"zero": 0, "nought": 0, "oh": 0}
_DIG = {"zero": "0", "nought": "0", "oh": "0"} | {w: str(i + 1) for i, w in enumerate(_W1)}
_W1_RX, _TEEN_RX, _TENS_RX = "|".join(_W1), "|".join(_TEEN), "|".join(_TENS)
_CARD_RX = rf"(?:(?:{_TENS_RX})(?:[-\s](?:{_W1_RX}))?|{_TEEN_RX}|{_W1_RX}|zero|nought)"
_DECIMAL = re.compile(rf"\b(?:(?P<i>{_CARD_RX}|\d+)\s+)?point(?P<d>(?:\s+(?:zero|nought|oh|{_W1_RX}|\d))+)\b")
_TENS_UNITS = re.compile(rf"\b(?P<t>{_TENS_RX})(?:[-\s](?P<u>{_W1_RX}))?\b")
_SMALL = re.compile(rf"\b(?P<w>{_TEEN_RX}|{_W1_RX}|zero|nought)\b")
_ORDS = re.compile(rf"\b(?:(?P<t>{_TENS_RX})[-\s])?(?P<o>{'|'.join(_ORD)})\b")
# "second" is a place only after a word that makes it one ("in second", "the second car"), never in
# "a second ahead": the unit.
_SECOND_ORD = re.compile(r"\b(?P<pre>the|in|to|into|our|your|its|from|of|up to|down to|back to)\s+second\b"
                         r"(?!\s+(?:ahead|behind|quicker|faster|slower|a lap|per lap|off|gap|or so|clear)\b)")
_A_SECOND = re.compile(r"\ba second(?=\s+(?:ahead|behind|quicker|faster|slower|a lap|per lap|off|gap|clear|or so|"
                       r"longer|shorter|more|less|better|worse|in hand|up|down)\b|\s*[.,;!?]|\s*$)")
_UNDER_A_SECOND = re.compile(r"\b(under|within|over|about|around|nearly|almost|roughly|than|just|only)\s+a\s+second\b")


def _num_words(m: re.Match) -> str:
    t = _VAL[m.group("t")]
    return f"{t + (_VAL[m.group('u')] if m.group('u') else 0)}{SPOKEN}"


def _card_value(words: str) -> int | None:
    words = words.strip()
    if words.isdigit():
        return int(words)
    m = re.fullmatch(rf"(?P<t>{_TENS_RX})(?:[-\s](?P<u>{_W1_RX}))?", words)
    if m:
        return _VAL[m.group("t")] + (_VAL[m.group("u")] if m.group("u") else 0)
    return _VAL.get(words)


def _decimal(m: re.Match) -> str:
    i = _card_value(m.group("i")) if m.group("i") else 0
    digits = "".join(_DIG.get(w, w) for w in m.group("d").split())
    return f"{i if i is not None else 0}.{digits}{SPOKEN}"


def spoken(text: str) -> str:
    """`text` in lower case with numbers said in words as digits, each with SPOKEN after it: "nought
    point eight one" -> "0.81", "twenty-two laps" -> "22 laps", "out in third" -> "out in 3rd", "half a
    second" -> "0.5 seconds", "under a second" -> "under 1 second"."""
    s = text.lower().replace("\u2019", "'")
    s = re.sub(r"\bhalf a second\b", f"0.5{SPOKEN} seconds", s)
    s = re.sub(r"\ba second and a half\b", f"1.5{SPOKEN} seconds", s)
    s = re.sub(r"\ba tenth\b", f"0.1{SPOKEN} seconds", s)
    s = _UNDER_A_SECOND.sub(lambda m: f"{m.group(1)} 1{SPOKEN} second", s)
    s = _A_SECOND.sub(f"1{SPOKEN} second", s)
    s = _DECIMAL.sub(_decimal, s)
    s = re.sub(r"\b(?:a|one)\s+hundred\b", f"100{SPOKEN}", s)
    s = _SECOND_ORD.sub(lambda m: f"{m.group('pre')} 2nd{SPOKEN}", s)
    s = _ORDS.sub(lambda m: f"{(_VAL[m.group('t')] if m.group('t') else 0) + _ORD[m.group('o')]}th{SPOKEN}", s)
    s = _TENS_UNITS.sub(_num_words, s)
    s = _SMALL.sub(lambda m: f"{_VAL[m.group('w')]}{SPOKEN}", s)
    return s


# -- the figures of the plan as shown -------------------------------------------------------------

def _f(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _car(v) -> str | None:
    if isinstance(v, bool) or v is None:
        return None
    s = str(v).strip().lstrip("#").strip()
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    return s or None


def _ctx_kind(key) -> str | None:
    """The kind of figure a race-picture number is, by its key."""
    k = key.lower() if isinstance(key, str) else ""
    if k in ("number", "fastest_number", "leader_number", "car") or k.endswith("_number"):
        return "car"
    if k in ("place", "class_place") or k.endswith("_place"):
        return "place"
    if "laps" in k:                                  # laps_left_fuel, margin_laps: laps, not a lap
        return "laps"
    if "ratio" in k:
        return "ratio"
    if "temp" in k:
        return "temp"
    if k.endswith("_pct") or k == "pct" or any(w in k for w in ("energy", "wear", "tread")):
        return "pct"                                 # energy_per_lap, wear_per_lap: percent a lap
    if k.endswith("_l") or "fuel" in k:
        return "litres"                              # fuel_per_lap: litres a lap
    if "sets" in k or k == "new_tyres_left":
        return "sets"
    if k.endswith("_s") or "_s_" in k or k in ("s", "seconds", "gap", "int"):
        return "secs"                                # fade_s_per_lap, gain_s_per_lap: seconds a lap
    if k in ("lap", "l", "stop_laps") or k.endswith("_lap"):
        return "lap_no"
    if k.endswith("_min") or k == "minutes":
        return "mins"
    if k in ("st", "stops", "pit_stops"):
        return "stops"
    return None


def _walk(obj, key, out: dict, depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if depth == 0 and k in NOT_SHOWN:
                continue
            _walk(v, k, out, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _walk(v, key, out, depth + 1)
    else:
        kind = _ctx_kind(key)
        if kind == "car":
            c = _car(obj)
            if c:
                out["car"].add(c)
            return
        v = _f(obj)
        if v is None:
            return
        out["all"].add(abs(v))
        if kind == "secs":
            out["secs"].add(abs(v))
            if key == "time_left_s":
                out["mins"].add(v / 60.0)
            if 30.0 <= v <= 900.0:
                out["laptime"].add(v)
        elif kind is not None:
            out[kind].add(abs(v) if kind != "lap_no" else v)


def _bag() -> dict:
    return {k: set() for k in KINDS + ("all",)}


def facts(plan: dict, context=None) -> dict:
    """The figures Claude's words may give for Ask Bernie's plan `plan` as shown (bernie.validate's,
    with Claude's choices and the app's own sums for them), and from the race picture `context` (the
    payload Claude was sent: Engineer.ask_payload), each kind apart."""
    a = plan.get("ask") or {}
    stops = [s for s in plan.get("stops") or [] if isinstance(s, dict)]
    p = _bag()

    def put(kind, *vals):
        for v in vals:
            x = _f(v)
            if x is not None:
                p[kind].add(abs(x) if kind != "lap_no" else x)
                p["all"].add(abs(x))
    r = a.get("rejoin") or {}
    if isinstance(r.get("place"), int):
        lo = r.get("lo") if isinstance(r.get("lo"), int) else r["place"]
        hi = r.get("hi") if isinstance(r.get("hi"), int) else r["place"]
        put("place", r["place"], *range(min(lo, hi), max(lo, hi) + 1))
    cars = {}
    for side in ("ahead", "behind"):
        s = r.get(side) or {}
        c = _car(s.get("car"))
        if c:
            cars[side] = c
            p["car"].add(c)
            if c.isdigit():
                p["all"].add(float(c))
        put("secs", s.get("gap_s"))
    c = a.get("compare") or {}
    delta = _f(c.get("delta_s"))
    put("secs", a.get("stop_s"), a.get("stand_s"), a.get("lane_s"), a.get("repair_s"), delta)
    put("secs", *[s.get("est_stop_s") for s in stops[1:]])
    put("litres", a.get("fuel_l"), a.get("fuel_after_l"), a.get("space_l"), a.get("capacity_l"))
    put("litres", *[s.get(k) for s in stops for k in ("add_l", "fuel_after_l")])
    put("pct", a.get("energy_to_pct"), plan.get("min_tread_pct"), 100.0)
    put("pct", *[s.get("energy_to_pct") for s in stops])
    put("ratio", a.get("fuel_ratio"), *[s.get("fuel_ratio") for s in stops])
    laps = [s.get("lap") for s in stops if isinstance(s.get("lap"), int)]
    box = a.get("box_lap")
    put("lap_no", box, a.get("next_stop_lap"), a.get("last_stop_lap"), *laps)
    if isinstance(box, int):
        put("lap_no", box - 1)                      # the lap in progress when it was worked out
    put("laps", a.get("energy_laps"), *[s.get("energy_laps") for s in stops])
    marks = sorted(set(laps + ([a["last_stop_lap"]] if isinstance(a.get("last_stop_lap"), int) else [])))
    put("laps", *[b - x for x, b in zip(marks, marks[1:])])
    n_after = a.get("stops_after") if isinstance(a.get("stops_after"), int) else None
    put("stops", n_after)
    ctx = _bag()
    if isinstance(context, dict):
        _walk(context, None, ctx)
    race = context.get("race") if isinstance(context, dict) else None
    me = (race or {}).get("player") if isinstance(race, dict) else None
    now = None
    if isinstance(me, dict):
        now = me.get("class_place") if a.get("multi") else me.get("place")
    corners = frozenset(w for w in WHEELS if w in (a.get("corners") or ()))
    kind = a.get("compound") if len(corners) == 4 and a.get("compound") in ("dry", "inter", "wet") else None
    if kind is None:
        kind = _category(a.get("tyre_name"))
    return {"plan": p, "ctx": ctx, "ahead": cars.get("ahead"), "behind": cars.get("behind"), "delta": delta,
            "compare": (c.get("name") or "").lower() or None, "stops_after": n_after, "changed": corners,
            "kind": kind, "place_now": now if isinstance(now, int) and not isinstance(now, bool) else None,
            "lo": r.get("lo") if isinstance(r.get("lo"), int) else r.get("place"),
            "hi": r.get("hi") if isinstance(r.get("hi"), int) else r.get("place")}


def _category(name) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    low = name.strip().lower()
    if "inter" in low:
        return "inter"
    if "wet" in low or "rain" in low:
        return "wet"
    return "dry"


# -- the figures in a sentence ----------------------------------------------------------------------

_N = rf"(?<![\d.])(?P<n>\d+(?:\.\d+)?){SPOKEN}?"
_I = rf"(?<![\d.])(?P<n>\d{{1,3}}){SPOKEN}?"
_ORD_SUFFIX = rf"(?:st|nd|rd|th){SPOKEN}?"
_NOT_A_PLACE_AFTER = r"(?!\s*(?:lap|stop|stint|sector|corner|set|tyre|tire|time|half|gear|turn|chicane|of|and)\b)"
# (kind, pattern, exact): in this order, a span taken once only. "ignore": a figure that is none of these.
PATTERNS = [
    ("laptime", re.compile(r"(?<![\d.:])(?P<m>\d):(?P<n>[0-5]\d(?:\.\d+)?)\b"), False),
    ("ignore", re.compile(rf"(?<![\d.])\d+{SPOKEN}?\s*-?\s*stops?\s+(?:race|strategy|plan|run|game)\b"
                          rf"|(?<![\d.])\d+{SPOKEN}?-stop(?:per)?\b|\d+\s*(?:mph|kph|km/h)\b"
                          rf"|\b(?:turns?|sectors?|corners?)\s*\d+{SPOKEN}?\b|\b[st]\d\b"), True),
    # ("Box next lap, last stop.": a bare "last stop" too, said as the call's own, at the clause's end.)
    ("laststop", re.compile(r"\b(?:the|our|this)\s+(?:last|final)\s+stop\b|"
                            r"(?:^|[,;:]\s*)(?:last|final)\s+stop(?=\s*(?:[.,;!?]|$))"), True),
    ("place", re.compile(r"\bp(?P<n>\d{1,2})\b(?!\s*(?:cars?|class|prototypes?|traffic|field|runners?)\b)"), True),
    ("place", re.compile(rf"(?<![\d.])(?P<n>\d{{1,2}}){_ORD_SUFFIX}\s+(?:place|position|spot)\b"), True),
    ("place", re.compile(r"\b(?:position|place)\s+(?P<n>\d{1,2})" + SPOKEN + r"?\b"), True),
    ("place", re.compile(r"\b(?:in|to|into|rejoin(?:s|ing)?(?:\s+in)?|out\s+in|(?:comes?|coming|came)\s+out|"
                         r"emerg(?:e|es|ing)(?:\s+in)?|back\s+to|up\s+to|down\s+to|"
                         r"drop(?:s|ping)?\s+to|fall(?:s|ing)?\s+to|finish(?:es|ing)?(?:\s+in)?|stay(?:s|ing)?"
                         r"(?:\s+in)?|hold(?:s|ing)?)\s+(?P<n>\d{1,2})" + _ORD_SUFFIX + r"\b" + _NOT_A_PLACE_AFTER),
     True),
    ("car", re.compile(r"#\s?(?P<n>\d{1,3})\b"), True),
    ("car", re.compile(r"\b(?:car|number|no\.)\s+#?(?P<n>\d{1,3})" + SPOKEN + r"?\b"
                       r"(?!\s*(?:laps?|seconds?|secs?|s\b|%|percent|litres?|liters?|l\b))"), True),
    ("stops", re.compile(rf"(?:(?<![\d.])(?P<n>\d{{1,3}}){SPOKEN}?|\b(?P<no>no))\s+(?:more|further|other)\s+stops?\b"),
     True),
    ("stops", re.compile(rf"{_I}\s+stops?\s+(?:left|to go|remaining)\b"), True),
    ("sets", re.compile(rf"{_N}\s+(?:new\s+|fresh\s+|more\s+)?sets?\b"), True),
    ("tyres", re.compile(rf"(?<![\d.])(?P<n>[1-4]){SPOKEN}?\s+(?:new\s+|fresh\s+)?"
                         r"(?:tyres?|tires?|corners?|wheels?|mediums|wets|inters|softs|hards|slicks)\b"), True),
    # (A full stop after the lap ends the sentence: "We stop again on lap 30." is lap 30.)
    ("lap_no", re.compile(rf"\blap\s+{_I}(?!\d|\.\d|\s*(?:laps?|seconds?|s\b))"), True),
    ("laps", re.compile(rf"{_N}\s*(?:-\s*)?(?:more\s+|extra\s+|further\s+|full\s+|racing\s+|green\s+)?laps?\b"), False),
    ("litres", re.compile(rf"{_N}\s*(?:l|litres?|liters?|ltrs?)\b"), False),
    ("pct", re.compile(rf"{_N}\s*(?:%|percent\b|per\s+cent\b)"), False),
    ("tenths", re.compile(rf"{_N}\s+tenths?\b"), False),
    ("secs", re.compile(rf"{_N}\s*(?:s|secs?|seconds?)\b"), False),
    ("mins", re.compile(rf"{_N}\s*(?:mins?|minutes?)\b"), False),
    ("hours", re.compile(rf"{_N}\s*(?:hours?|hrs?)\b"), False),
    ("temp", re.compile(rf"{_N}\s*(?:°\s*c?|degrees?\b|deg\b|c\b)"), False),
    ("ratio", re.compile(r"\bratio\s+(?:of\s+|to\s+|at\s+|is\s+)?(?<![\d.])(?P<n>\d*\.\d+|\d+)" + SPOKEN + "?"), False),
]
_BARE = re.compile(rf"(?<![\w.#:{SPOKEN}])(?P<n>\d+(?:\.\d+)?)(?![\w%:°{SPOKEN}]|\.\d)")
_MODE = re.compile(r"(?P<w>about|around|roughly|approximately|approx\.?|nearly|almost|some|circa|~|close to|"
                   r"just over|just under|over|under|less than|more than|below|above|within|up to|at least|at most)"
                   r"\s*$")
_UNDER = ("just under", "under", "less than", "below", "within", "up to", "at most")
_OVER = ("just over", "over", "more than", "above", "at least")

# A sentence about the rejoin or the stop itself: its places and seconds are the plan's own.
REJOIN = re.compile(r"\b(?:rejoin\w*|re-join\w*|comes? out|coming out|out (?:in|at|ahead|behind|between|just|"
                    r"right|clear|on)|emerg\w*|after (?:the|this|our) stop|drop(?:s|ping)? to|fall(?:s|ing)? to|"
                    r"end(?:s|ing)? up|exit(?:s|ing)? the pits?|(?:the|this|our) stop|stop time|stationary|"
                    r"in the box|stand time)\b")
QUICK = re.compile(r"\b(?:quicker|faster|saves?|saving|gains?|gaining|better)\b")
SLOW = re.compile(r"\b(?:slower|loses?|losing|costs?|costing|worse)\b")
PLAN_WORD = re.compile(r"\bplan\b|\bthan\s+(?:the\s+)?(?:current|locked|race)\b")
STAY_HEAD = re.compile(r"\b(?:stay(?:ing)?\s+out|don'?t\s+(?:box|pit|stop)|do\s+not\s+(?:box|pit|stop)|no\s+stop|"
                       r"skip\s+(?:the|this)\s+stop|extend\s+(?:the\s+)?stint)\b")
STAY_SAID = re.compile(r"^\W*(?:stay out|don'?t (?:box|pit)|do not (?:box|pit)|no stop)\b|"
                       r"\b(?:should|must|better(?: to)?|best(?: to)?|need to|have to)\s+"
                       r"(?:stay out|not (?:box|pit|stop))\b")
PIT_VERB = re.compile(r"\bpit(?:s|ting)?\b(?!\s+(?:lane|stop|stops|window|wall|exit|entry|limiter|crew|road|box)\b)")
GAIN = re.compile(r"\bgain(?:s|ing)?\s+(?:\S+\s+){0,2}?(?:places?|positions?|spots?)\b|\bmov(?:e|es|ing) up\b")
LOSE = re.compile(r"\blos(?:e|es|ing)\s+(?:\S+\s+){0,2}?(?:places?|positions?|spots?)\b|"
                  r"\bdrop(?:s|ping)?\s+(?:\S+\s+){0,2}?(?:places?|positions?|spots?)\b|\bmov(?:e|es|ing) down\b")
# Up to four words between a car and its side, never another car, another side or a new clause.
_BETWEEN = r"(?:\s+(?!ahead\b|behind\b|front\b)[^\s#,;]+){0,4}?"
_CAR_WORD = re.compile(r"\b(?:car|number)\s+#?(\d{1,3})" + SPOKEN + r"?\b")
_SIDES = [  # (pattern, the side the car is on)
    (re.compile(r"\b(?:ahead of|in front of|clear of|past)\s+(?:the\s+)?#(\d{1,3})\b"), "behind"),
    (re.compile(r"\bbehind\s+(?:the\s+)?#(\d{1,3})\b"), "ahead"),
    (re.compile(rf"#(\d{{1,3}})\b{_BETWEEN}\s+(?:ahead|in front)\b(?!\s+of\s+(?:the\s+)?#)"), "ahead"),
    (re.compile(rf"#(\d{{1,3}})\b{_BETWEEN}\s+behind\b(?!\s+(?:the\s+)?#)"), "behind"),
]


def _tol(text: str) -> float:
    """How far a figure as written may be from the app's: half its last digit ("2.4": 0.05, "54": 0.5),
    5 for a round ten from 20 ("50 litres" for 54), 2.5 for a round five from 10."""
    if "." in text:
        return 0.5 * 10 ** -len(text.split(".", 1)[1]) + 1e-9
    v = int(text)
    if v >= 20 and v % 10 == 0:
        return 5.0
    if v >= 10 and v % 5 == 0:
        return 2.5
    return 0.5 + 1e-9


def _fits(v: float, text: str, allowed, mode: str | None, exact: bool) -> bool:
    if exact:
        return any(abs(v - a) < 1e-6 for a in allowed)
    t = _tol(text)
    for a in allowed:
        if mode == "under":
            # "Under 30 seconds" is a figure a little under 30, never any at all below it (a 0.5 s
            # gap): at least half of it, as rounded.
            if 0.5 * v - t <= a <= v + t:
                return True
        elif mode == "over":
            if a >= v - t:
                return True
        else:
            room = max(t, 0.1 * max(abs(v), abs(a)), 1.0) if mode == "about" else t
            if abs(v - a) <= room:
                return True
    return False


def _mode(norm: str, at: int) -> str | None:
    m = _MODE.search(norm[max(0, at - 16):at])
    if not m:
        return None
    w = m.group("w")
    return "under" if w in _UNDER else "over" if w in _OVER else "about"


def _overlaps(span, taken) -> bool:
    return any(span[0] < b and a < span[1] for a, b in taken)


# A number that is part of a name, after a capital word inside the sentence ("the Porsche 963", "the
# Alpine 36"), is no figure: it is marked as a word. Never after a word that gives a figure ("Lap 12",
# "Car 12", "P", "Turn 5") or at the start of the sentence.
_NAME_NUM = re.compile(r"(?<=[\w,;:)] )(?P<w>[A-Z][\w-]*)\s+(?P<n>\d{1,4})\b"
                       r"(?![.:]\d|\s*(?:%|s\b|secs?\b|seconds?\b|laps?\b|"
                       r"litres?\b|liters?\b|l\b|percent\b|minutes?\b|mins?\b|tenths?\b|more\b|stops?\b|new\b|tyres?\b|"
                       r"sets?\b|places?\b|positions?\b))")
_NOT_NAMES = frozenset((
    "lap", "laps", "car", "cars", "number", "no", "position", "place", "turn", "turns", "sector", "box", "stop",
    "stint", "plan", "fuel", "energy", "ratio", "rejoin", "rejoins", "out", "p", "front", "rear", "left", "right",
    "fl", "fr", "rl", "rr", "tyres", "tyre", "set", "sets", "class", "about", "around", "under", "over", "only",
    "just", "some", "nearly", "almost", "roughly", "cover", "add", "fill", "take", "keep", "lose", "gain", "save",
    "drop", "fall", "stay", "and", "the", "a", "an", "to", "in", "at", "on", "for", "with", "than", "by", "of",
    "from", "after", "before", "until", "we", "you", "it", "is", "plus", "then", "another", "all", "both", "two",
    "mediums", "wets", "inters", "softs", "hards", "slicks", "litres", "seconds", "percent", "corner", "corners"))


def _names(text: str) -> str:
    return _NAME_NUM.sub(lambda m: m.group(0) if m.group("w").lower() in _NOT_NAMES
                         else f"{m.group('w')} n{m.group('n')}", text)


def problems(text: str, f: dict, *, headline: bool = False) -> list[str]:
    """What in `text` (Claude's headline, or one sentence of its reason) is not the plan as shown by
    the figures `f` (facts), in short words ("place P4 not in the plan"); [] when all of it is."""
    if not isinstance(text, str) or not text.strip():
        return []
    norm = spoken(_names(text))
    strict = headline or bool(REJOIN.search(norm)) or bool(PLAN_WORD.search(norm) and (QUICK.search(norm)
                                                                                      or SLOW.search(norm)))
    plan, ctx = f["plan"], f["ctx"]

    def allowed(kind: str) -> set:
        if kind == "car":
            return plan["car"] | ctx["car"]
        if strict and kind in ("place", "secs"):
            return plan[kind]
        return plan[kind] | ctx[kind]
    out, taken = [], []
    for kind, rx, exact in PATTERNS:
        for m in rx.finditer(norm):
            if _overlaps(m.span(), taken):
                continue
            taken.append(m.span())
            if kind in ("ignore", "tyres"):
                continue
            if kind == "laststop":
                # "This is the last stop." (never "since the last stop", "at our last stop": one made)
                made = re.search(r"\b(?:since|after|from|at|before|in|on|than)\s+$",
                                 norm[max(0, m.start() - 8):m.start()])
                if not made and f["stops_after"]:
                    out.append(f"the last stop, the plan has {f['stops_after']} more")
                continue
            said = (m.group("n") or "").replace(SPOKEN, "")
            if kind == "stops":
                n = 0 if m.groupdict().get("no") else int(said)
                if f["stops_after"] is not None and n != f["stops_after"]:
                    out.append(f"{n} more stops, the plan has {f['stops_after']}")
                continue
            if kind == "car":
                if said.lstrip("0") not in {c.lstrip("0") for c in allowed("car")}:
                    out.append(f"car #{said} not in the plan")
                continue
            v = float(said)
            k = kind
            if kind == "laptime":
                v, k = int(m.group("m")) * 60 + v, "laptime"
            elif kind == "tenths":
                v, said, k = v / 10.0, f"{v / 10.0:.1f}", "secs"
            elif kind == "hours":
                v, said, k = v * 60.0, f"{v * 60.0:g}", "mins"
            mode = _mode(norm, m.start())
            if kind == "ratio" and v >= 10:
                continue                             # "ratio 1 to 3"? not a fuel ratio figure
            if not _fits(v, said, allowed(k), mode, exact):
                shown = f"P{said}" if k == "place" else said
                out.append(f"{LABEL[k]} {shown} not in the plan")
    for m in _BARE.finditer(norm):
        if _overlaps(m.span(), taken):
            continue
        said = m.group("n")
        pool = plan["all"] | {float(c) for c in plan["car"] | ctx["car"] if c.isdigit()}
        if not headline:
            pool |= ctx["all"]
        if not _fits(float(said), said, pool, _mode(norm, m.start()), False):
            out.append(f"number {said} not in the plan")
    out += _directions(norm, f, headline=headline, strict=strict)
    out += _tyres(norm, f, headline=headline)
    return out


def _directions(norm: str, f: dict, *, headline: bool, strict: bool) -> list[str]:
    out = []
    if headline and STAY_HEAD.search(norm) or not headline and STAY_SAID.search(norm):
        out.append("stay out, the plan boxes")
    if headline and PIT_VERB.search(norm):
        out.append('"Pit", the call says "Box"')
    if strict:
        cars = _CAR_WORD.sub(lambda m: f"#{m.group(1)}", norm)
        for rx, side in _SIDES:
            for m in rx.finditer(cars):
                c = m.group(1).lstrip("0")
                other = "behind" if side == "ahead" else "ahead"
                if f.get(other) and c == f[other].lstrip("0"):
                    out.append(f"#{c} {side}, the plan has it {other}")
        lo, hi, now = f.get("lo"), f.get("hi"), f.get("place_now")
        if isinstance(lo, int) and isinstance(hi, int) and now is not None:
            gain, lose = GAIN.search(norm), LOSE.search(norm)
            if gain and not lose and lo >= now:
                out.append(f"places gained, the plan rejoins P{lo} from P{now}")
            if lose and not gain and hi <= now:
                out.append(f"places lost, the plan rejoins P{hi} from P{now}")
    d = f.get("delta")
    names_it = PLAN_WORD.search(norm) or (f.get("compare") and f["compare"] in norm)
    if d is not None and abs(d) >= COMPARE_SAME_S and names_it:
        quick, slow = QUICK.search(norm), SLOW.search(norm)
        if quick and not slow and d > 0:
            out.append("quicker, the plan is slower than the plan in force")
        if slow and not quick and d < 0:
            out.append("slower, the plan is quicker than the plan in force")
    return out


# -- the tyres in a sentence -----------------------------------------------------------------------

_TYRE = r"(?:tyres?|tires?|wheels?|corners?|pair|axle|end|side|hand side|mediums?|wets?|inters?|softs?|hards?|slicks?)"
_CORNERS = [  # single corners first: "front left" is not the left side
    (re.compile(r"\b(?:front[\s-]left|left[\s-]front|fl)\b"), frozenset(("FL",))),
    (re.compile(r"\b(?:front[\s-]right|right[\s-]front|fr)\b"), frozenset(("FR",))),
    (re.compile(r"\b(?:rear[\s-]left|left[\s-]rear|rl)\b"), frozenset(("RL",))),
    (re.compile(r"\b(?:rear[\s-]right|right[\s-]rear|rr)\b"), frozenset(("RR",))),
    (re.compile(r"\b(?:all\s+(?:4|four)|(?:4|four)" + SPOKEN + r"?\s+(?:new\s+|fresh\s+)?" + _TYRE + r"|all\s+new|"
                r"(?:new|fresh|full)\s+set|(?:4|four)" + SPOKEN + r"?\s+new)\b"), ALL),
    # "New tyres", "fresh Mediums": all four only when the clause names no corner, side or count of its
    # own ("two new Mediums", "fresh tyres on the left side": _tyres).
    (re.compile(r"\b(?:new|fresh)\s+(?:tyres?|tires?|rubber|mediums|wets|inters|softs|hards|slicks)\b"), "ANY"),
    (re.compile(r"\bfronts\b|\bfront\s+" + _TYRE + r"\b"), FRONT),
    (re.compile(r"\brears\b|\brear\s+" + _TYRE + r"\b"), REAR),
    (re.compile(r"\blefts\b|\bleft[\s-]" + _TYRE + r"\b"), LEFT),
    (re.compile(r"\brights\b|\bright[\s-]" + _TYRE + r"\b"), RIGHT),
]
_KEEP_ALL = re.compile(r"\bkeep(?:ing)?\s+(?:these|the|our|those|current|same)?\s*(?:tyres?|tires?|set|rubber)\b|"
                       r"\bno\s+(?:new\s+)?(?:tyres?|tires?)\b|\bno\s+tyre\s+change\b|\bsame\s+(?:tyres?|tires?|set)\b|"
                       r"\bdouble[\s-]stint\w*\b|\b(?:tyres?|tires?)\s+stay\s+on\b")
_KEEP_V = re.compile(r"\b(?:keep|keeping|kept|save|saving|leave|leaving|stay|staying|no|not|without|skip)\b")
_CHANGE_V = re.compile(r"\b(?:change|changing|changed|new|fresh|fit|fitting|swap|swapping|replace|replacing|take|"
                       r"taking|bolt|put|switch|switching|go|going)\b")
_FUTURE = re.compile(r"\b(?:later|next stop|second stop|final stop|last stop|if|when|unless|in case|may|might|could|"
                     r"would|forecast|at the flag|by the flag|at the end|next time)\b")
_CLAUSES = re.compile(r"[,;:.!?]|\band\b|\bbut\b|\bthen\b|\bwhile\b")
_COMPOUND = re.compile(r"\b(?P<w>hypersofts?|ultrasofts?|supersofts?|softs?|mediums?|hards?|slicks?|drys?|"
                       r"inters?|intermediates?|wets?|rain)(?P<t>\s+(?:tyres?|tires?|compound|rubber))?\b")


def _compound_kind(m: re.Match) -> str | None:
    w, tyre = m.group("w"), bool(m.group("t"))
    if w.startswith("inter"):
        return "inter" if (tyre or w.endswith("s") or w.startswith("intermediates")) else None
    if w.startswith(("wet", "rain")):
        return "wet" if (tyre or w == "wets") else None
    if w in ("slicks", "drys"):
        return "dry"
    # A dry compound is a tyre only as one: "Mediums", "medium tyres", never "a medium fuel load".
    return "dry" if (tyre or w.endswith("s")) else None


def _tyres(norm: str, f: dict, *, headline: bool) -> list[str]:
    out = []
    changed, kind = f.get("changed"), f.get("kind")
    # "The lefts rather than all four": what follows "rather than" or "instead of" is what is not done.
    for clause in _CLAUSES.split(_RATHER.sub(", not ", norm)):
        if not clause.strip() or _FUTURE.search(clause):
            continue
        taken = []
        claims = []                                  # (corners, "change" | "keep" | "not all")
        for m in _KEEP_ALL.finditer(clause):
            taken.append(m.span())
            claims.append((ALL, "keep"))
        for rx, set_ in _CORNERS:
            for m in rx.finditer(clause):
                if _overlaps(m.span(), taken):
                    continue
                taken.append(m.span())
                if _CONDITION.match(clause[m.end():]):
                    continue                         # "FR 24% left", "the front left at 30%": how it is
                any_ = set_ == "ANY"
                if any_:
                    # "Two new Mediums", "fresh tyres on the left side": the corners are said apart.
                    if _SIDE_WORD.search(clause) or _COUNT.search(clause):
                        continue
                    set_ = ALL
                before = clause[:m.start()]
                verb = _last_verb(before)
                if verb is None:                     # "all four go on", "fresh Mediums", "the rears stay on"
                    after = clause[m.end():].lstrip(SPOKEN)
                    if _AFTER_CHANGE.match(after) or (set_ is ALL and _CHANGE_V.search(m.group(0))):
                        verb = "change"
                    elif _AFTER_KEEP.match(after):
                        verb = "keep"
                # Said as not done: "Changing all four is not needed", "no need for all four", "new
                # fronts aren't needed". Not all four is no claim on which corners are; any other
                # corners not changed are kept.
                negated = bool(_NEG.search(before[-24:]) or _NEG.search(clause[m.end():m.end() + 24])) \
                    and (verb == "change" or bool(_NEED.search(clause)))
                if set_ is ALL and not any_ and (negated or _NOT_ALL.search(before[-12:])):
                    claims.append((ALL, "not all"))
                    continue
                if negated and verb != "keep":
                    verb = "keep"
                if verb == "keep":
                    claims.append((set_, "keep"))
                elif verb == "change" or headline:
                    claims.append((set_, "change"))
        for set_, what in claims:
            if changed is None:
                break
            if what == "change" and not set_ <= changed:
                out.append(f"{_said(set_)} changed, the plan changes {_said(changed)}")
            if what == "keep" and set_ & changed:
                out.append(f"{_said(set_)} kept, the plan changes {_said(changed)}")
            if what == "not all" and changed == ALL:
                out.append("not all four, the plan changes all four")
        for m in _COUNT.finditer(clause):
            verb = _last_verb(clause[:m.start()])
            if changed is not None and (verb == "change" or headline and verb != "keep") \
                    and int(m.group("n")) != len(changed):
                out.append(f"{m.group('n')} tyres changed, the plan changes {len(changed)}")
        if kind:
            for m in _COMPOUND.finditer(clause):
                k = _compound_kind(m)
                if k is None or k == kind:
                    continue
                if headline or _last_verb(clause[:m.start()]) or _STAY_ON.search(clause[:m.start()]):
                    out.append(f"{m.group('w')}, the plan has {_KIND_WORDS[kind]}")
    return out


_KIND_WORDS = {"dry": "dry tyres", "inter": "inters", "wet": "wets"}
_CONDITION = re.compile(rf"\s*(?:tyres?\s+|tires?\s+)?(?:is\s+|are\s+|at\s+|on\s+|has\s+|have\s+|down to\s+)?"
                        rf"(?:about\s+|around\s+|only\s+|just\s+)?\d")
_COUNT = re.compile(rf"(?<![\d.])(?P<n>[1-3]){SPOKEN}?\s+(?:new\s+|fresh\s+)?(?:tyres?|tires?|corners?|wheels?|"
                    r"mediums|wets|inters|softs|hards|slicks)\b")
_STAY_ON = re.compile(r"\b(?:stay(?:ing)? on|onto|on to)\b")
_SIDE_WORD = re.compile(r"\b(?:left|right|front|rear|lefts|rights|fronts|rears|fl|fr|rl|rr)\b")
_RATHER = re.compile(r"\b(?:rather than|instead of)\b")
_NEG = re.compile(r"\b(?:not|never|no need|unnecessary)\b|n't\b")
_NEED = re.compile(r"\b(?:need|needs|needed|necessary|unnecessary|required|worth)\b")
_NOT_ALL = re.compile(r"\b(?:not|no|without)\s+(?:the\s+)?$")
_AFTER_CHANGE = re.compile(r"\s+(?:go(?:es)? on|come(?:s)? off|(?:are|is|get|gets) (?:changed|replaced)|"
                           r"changed|replaced)\b")
_AFTER_KEEP = re.compile(r"\s+(?:stay(?:s)? on|stay(?:s)?|remain(?:s)?|(?:are|is) kept|kept)\b")


def _last_verb(before: str) -> str | None:
    """The last word before a tyre in its clause that says what is done with it: "keep" ("keep the
    rears", "no rears"), "change" ("new fronts", "fit wets") or None."""
    k = [m.start() for m in _KEEP_V.finditer(before)]
    c = [m.start() for m in _CHANGE_V.finditer(before)]
    if not k and not c:
        return None
    return "keep" if (k and (not c or k[-1] > c[-1])) else "change"


def _said(corners) -> str:
    s = frozenset(corners or ())
    names = {ALL: "all four", FRONT: "the fronts", REAR: "the rears", LEFT: "the lefts", RIGHT: "the rights",
             frozenset(): "none"}
    if s in names:
        return names[s]
    return " and ".join({"FL": "front left", "FR": "front right", "RL": "rear left", "RR": "rear right"}[w]
                        for w in WHEELS if w in s)


# -- the reason, sentence by sentence ---------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")


def sentences(text) -> list[str]:
    """`text` cut into its sentences (at a full stop, a question or an exclamation mark and a space:
    "0.81" and "#12." stay whole)."""
    if not isinstance(text, str) or not text.strip():
        return []
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()]


def keep_sentences(text, f: dict) -> tuple[str | None, list[dict]]:
    """Claude's reason with every sentence that fails (problems) dropped: (the sentences kept, joined,
    or None when none is; the sentences dropped, each {"words", "why"})."""
    kept, dropped = [], []
    for s in sentences(text):
        bad = problems(s, f)
        if bad:
            dropped.append({"words": s, "why": "; ".join(bad)})
        else:
            kept.append(s)
    return (" ".join(kept) or None), dropped
