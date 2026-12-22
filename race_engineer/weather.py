"""The weather and the track's wetness, from any source, and what they mean for the tyres.

Every reader (Le Mans Ultimate, iRacing, the simulator) fills one `Weather` on its Snapshot;
`WeatherTracker` (one per Engineer) turns the stream of readings into what the screens and the
calls need: the rain switching on and off (with holds, because showers flicker), the trend
(getting wetter, drying, steady) and the time-weighted conditions of each lap for the lap log.

There is no forecast here, on purpose. Le Mans Ultimate's web API does carry a forecast, but
with no time for any of its points and only a chance of rain; iRacing publishes none. The app
reacts to what is happening and says so; it never predicts rain.

Every threshold below is a reasoned guess, named so it can be tuned from the per-lap condition
logs once real rain has been driven in. Not yet checked against rain in either game.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

# -- one reading -----------------------------------------------------------------------------


@dataclass
class Weather:
    """One reading of the weather, from any source. None = the source does not say."""
    rain: float | None = None           # 0..1 (LMU mRaining; iRacing Precipitation, normalised; sim)
    wetness: float | None = None        # 0..1, average over the track
    wetness_min: float | None = None    # LMU mMinPathWetness (the simulator gives it too; iRacing None)
    wetness_max: float | None = None
    words: str | None = None            # the game's own word for the track (iRacing TrackWetness), else None
    track_temp_c: float | None = None
    air_temp_c: float | None = None
    wind_ms: float | None = None        # wind speed, m/s (shown in mph)
    clouds: float | None = None         # 0..1 (LMU mDarkCloud, iRacing Skies / 3)
    declared_wet: bool | None = None    # iRacing WeatherDeclaredWet; None elsewhere
    source: str = ""                    # "lmu" | "iracing" | "sim"


def finite(v) -> float | None:
    """A float, or None for None, NaN, infinity or something that is not a number."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def unit(v) -> float | None:
    """Clamped to 0..1; None when not a number."""
    f = finite(v)
    return None if f is None else min(1.0, max(0.0, f))


# -- tyre compounds --------------------------------------------------------------------------

CATS = ("dry", "inter", "wet")
# Spoken and screen words for a kind of tyre: "Box for wets", "Box for inters". The dry kind is said
# by the car's own dry compound whenever that is known ("Box for Mediums": kind_word); "slicks" only
# when it is not.
CAT_WORDS = {"dry": "slicks", "inter": "inters", "wet": "wets"}


def tyre_plural(name: str) -> str:
    """A compound's name as the tyres are called, each word with a capital: "Medium" -> "Mediums",
    "Wet" -> "Wets", "Dry" -> "Dry Tyres", "Rain" -> "Rain Tyres" (not "Rains")."""
    words = " ".join(w[:1].upper() + w[1:] for w in str(name).split())
    if words.lower().endswith("s"):
        return words
    return words + " Tyres" if words.lower().endswith(("y", "rain")) else words + "s"


def kind_word(cat: str | None, dry_name: str | None = None) -> str:
    """A kind of tyre as the crossover's calls say it: "wets", "inters", and the dry kind by the
    car's own dry compound (`dry_name`, the game's name: "Medium" -> "Mediums", as a GT3 in Le Mans
    Ultimate has them), "slicks" only when the car's dry compound is not known. "tyres" for none."""
    if cat == "dry":
        n = str(dry_name or "").strip()
        if n and "/" not in n and compound_category(n) == "dry":
            return tyre_plural(n)
    return CAT_WORDS.get(cat or "", cat or "tyres")


def first_up(words: str) -> str:
    """The first letter a capital, the rest as it is ("wets" -> "Wets", "Dry Tyres" stays)."""
    return words[:1].upper() + words[1:]


def compound_category(name) -> str:
    """The kind of tyre a game's compound name is: "dry", "inter", "wet" or "unknown".

    Names are stripped first (Le Mans Ultimate's pit-menu text ends in a space: "New Wet ").
    A car with different compounds front and rear ("Medium / Wet", as the LMU reader writes it)
    is "unknown" unless both are the same kind. No intermediate tyre was found in either game,
    but one is understood if a car ever lists it.
    """
    if name is None:
        return "unknown"
    n = str(name).strip()
    if not n or n.upper() in ("N/A", "-", "NONE"):
        return "unknown"
    if "/" in n:
        kinds = {compound_category(part) for part in n.split("/")}
        return kinds.pop() if len(kinds) == 1 else "unknown"
    low = n.lower()
    if "inter" in low:
        return "inter"
    if "wet" in low or "rain" in low:
        return "wet"
    return "dry"                         # Soft, Medium, Hard, Dry, Slick ...


# -- words -----------------------------------------------------------------------------------

# Wetness words, the same for every game. They are iRacing's own names (irsdk_TrackWetness), so
# both games read alike: (upper limit, words).
WET_WORDS = [(0.05, "Dry"), (0.15, "Mostly dry"), (0.30, "Very lightly wet"), (0.45, "Lightly wet"),
             (0.65, "Moderately wet"), (0.85, "Very wet"), (1.01, "Extremely wet")]
# iRacing's TrackWetness enum -> wetness 0..1 (within each word's span above). 0 = unknown.
# "Mostly dry" is 0.07, not the middle of its span: the dry band and a dry lap end at 0.10
# (BANDS, TRACK_WET_FROM), and a mostly dry track counts as dry there (dry reference, dry seeding).
IRACING_WETNESS = {1: 0.0, 2: 0.07, 3: 0.22, 4: 0.37, 5: 0.55, 6: 0.75, 7: 0.92}
IRACING_WET_WORDS = {i + 1: words for i, (_limit, words) in enumerate(WET_WORDS)}
RAIN_WORDS = [(0.02, None), (0.15, "Drizzle"), (0.45, "Light rain"), (0.75, "Rain"), (1.01, "Heavy rain")]
# Wetness bands, for matching earlier sessions' laps and for the tyre-wear key.
BANDS = [(0.10, "dry"), (0.35, "damp"), (0.65, "wet"), (1.01, "very wet")]
TRACK_WET_FROM = 0.10                # a lap with mean wetness at or above this is a wet-track lap


def _pick(table, v):
    if v is None:
        return None
    for limit, words in table:
        if v < limit:
            return words
    return table[-1][1]


def wet_words(w: float | None) -> str | None:
    return _pick(WET_WORDS, w)


def rain_words(r: float | None) -> str | None:
    return _pick(RAIN_WORDS, r)


def band(w: float | None) -> str:
    return _pick(BANDS, 0.0 if w is None else w)


def norm_precip(v, percent: bool = False) -> float | None:
    """iRacing's Precipitation, to 0..1. Its unit is '%', and whether the value runs 0..1 or 0..100
    is NOT YET SEEN LIVE. 0..1 is taken as the scale (iRacing's other '%' variables, LapDistPct,
    FuelLevelPct, RelativeHumidity, run 0..1), so 0.3 is 30 %; a value above 1 can only be a
    percentage. `percent`: a value above 1 has been seen this session, so the whole session is read
    as 0..100 (light rain of 0.5 % is then 0.005, not 50 %): iracing_source keeps that flag."""
    f = finite(v)
    if f is None:
        return None
    if percent or f > 1.0:
        f /= 100.0
    return min(1.0, max(0.0, f))


MS_TO_MPH = 2.236936

# -- the tracker -----------------------------------------------------------------------------

HISTORY_S = 600.0          # samples kept for the trend and the screen's sparkline
SAMPLE_S = 5.0             # at most one sample this often
SPARK_STEP_S = 15.0        # the sparkline sent to the pages: one point per 15 s (40 points)
TREND_WINDOW_S = 180.0     # the trend: a straight line through the last 3 minutes of wetness
TREND_MIN_SAMPLES = 6
TREND_MIN_SPAN_S = 90.0
# About 0.06 in 3 minutes: the size of one iRacing wetness step, the smallest change both games show.
TREND_ON = 0.02            # wetness per minute
TREND_OFF = 0.01           # a trend once set holds until the slope falls below this
RAIN_ON = 0.05             # rain at or above this for RAIN_HOLD_S: raining (a few drops do not wet the track)
RAIN_HOLD_S = 20.0
RAIN_OFF = 0.02            # below this for RAIN_OFF_HOLD_S: stopped (showers flicker)
RAIN_OFF_HOLD_S = 45.0
DRYING_HOLD_S = 60.0       # "drying" once the trend has said so this long, with no rain
DRYING_MIN_WETNESS = 0.05
DRY_LINE_MIN = 0.10        # a dry line: the driest part of the track below this...
DRY_LINE_SPREAD = 0.30     # ... and this much drier than the wettest


class WeatherTracker:
    """The weather over time, as the Engineer needs it. `update` every poll; `state` for the pages.

    The interface the crossover (part 2) uses: `now`, `trend`, `raining`, `drying`, `episodes`,
    `state()` and `lap_conditions()`.
    """

    def __init__(self):
        self.now: Weather | None = None
        self.seen = False                       # a reading has been seen this session
        self.samples: deque[tuple[float, float | None, float | None]] = deque()   # (t, wetness, rain)
        self.trend: str | None = None           # "wetter" | "drying" | "steady" | None (not enough data)
        self.slope: float | None = None         # wetness per minute
        self.raining = False
        self.drying = False
        self.episodes = {"rain": 0, "rain_stop": 0, "drying": 0}
        self.rain_started_at: float | None = None   # session time the rain began, while it rains
        self._rain_cond: float | None = None    # since when the rain has been past the on (or off) level
        self._dry_cond: float | None = None
        self._first = True
        self._t: float | None = None
        self._lap = self._new_lap()
        self._last_lap: dict = self._empty_conditions()

    # -- feeding ----------------------------------------------------------------------------
    def update(self, now_s: float, w: Weather | None, lap_done=None) -> None:
        """One reading. `lap_done`: the player has just completed a lap (the Engineer's _mark_lap):
        the lap's conditions are closed and kept for lap_conditions()."""
        dt = 0.0 if self._t is None else max(0.0, now_s - self._t)
        if self.now is not None:
            self._accumulate(dt)                 # the time since the last reading, at the last reading's values
        if lap_done:
            self._last_lap = self._close_lap()
            self._lap = self._new_lap()
        self._t = now_s
        self.now = w
        if w is None:
            return
        self.seen = True
        if self._lap["temp_line"] is None:
            self._lap["temp_line"] = (w.track_temp_c, w.air_temp_c)
        if w.wetness is not None:
            self._lap["min"] = w.wetness if self._lap["min"] is None else min(self._lap["min"], w.wetness)
            self._lap["max"] = w.wetness if self._lap["max"] is None else max(self._lap["max"], w.wetness)
        if not self.samples or now_s - self.samples[-1][0] >= SAMPLE_S or now_s < self.samples[-1][0]:
            if self.samples and now_s < self.samples[-1][0]:
                self.samples.clear()             # the clock went back: a restart
            self.samples.append((now_s, w.wetness, w.rain))
            while self.samples and now_s - self.samples[0][0] > HISTORY_S:
                self.samples.popleft()
        self._update_trend()
        self._update_rain(now_s, w)
        self._update_drying(now_s, w)
        self._first = False

    def _rain_value(self, w: Weather) -> float | None:
        if w.rain is not None:
            return w.rain
        if w.declared_wet:                       # iRacing: declared wet and no rain figure (a fallback)
            return 1.0
        return None

    def _update_rain(self, now_s: float, w: Weather) -> None:
        r = self._rain_value(w)
        if r is None:
            return
        if self._first and r >= RAIN_ON:
            # Already raining when the app joined: that is the weather, not the rain starting.
            self.raining, self.rain_started_at, self._rain_cond = True, now_s, None
            return
        if not self.raining:
            if r >= RAIN_ON:
                self._rain_cond = now_s if self._rain_cond is None else self._rain_cond
                if now_s - self._rain_cond >= RAIN_HOLD_S:
                    self.raining, self.rain_started_at, self._rain_cond = True, self._rain_cond, None
                    self.episodes["rain"] += 1
            else:
                self._rain_cond = None
        else:
            if r < RAIN_OFF:
                self._rain_cond = now_s if self._rain_cond is None else self._rain_cond
                if now_s - self._rain_cond >= RAIN_OFF_HOLD_S:
                    self.raining, self.rain_started_at, self._rain_cond = False, None, None
                    self.episodes["rain_stop"] += 1
            else:
                self._rain_cond = None

    def _update_trend(self) -> None:
        pts = [(t, v) for t, v, _r in self.samples if v is not None]
        if pts:
            last = pts[-1][0]
            pts = [(t, v) for t, v in pts if last - t <= TREND_WINDOW_S]
        if len(pts) < TREND_MIN_SAMPLES or pts[-1][0] - pts[0][0] < TREND_MIN_SPAN_S:
            self.slope, self.trend = None, None
            return
        n = len(pts)
        mt = sum(t for t, _ in pts) / n
        mv = sum(v for _, v in pts) / n
        den = sum((t - mt) ** 2 for t, _ in pts)
        slope = 0.0 if den <= 0 else sum((t - mt) * (v - mv) for t, v in pts) / den * 60.0
        self.slope = slope
        if self.trend == "wetter":
            self.trend = "wetter" if slope >= TREND_OFF else "drying" if slope <= -TREND_ON else "steady"
        elif self.trend == "drying":
            self.trend = "drying" if slope <= -TREND_OFF else "wetter" if slope >= TREND_ON else "steady"
        else:
            self.trend = "wetter" if slope >= TREND_ON else "drying" if slope <= -TREND_ON else "steady"

    def _update_drying(self, now_s: float, w: Weather) -> None:
        wet = w.wetness
        if self.drying:
            if self.trend != "drying" or self.raining:
                self.drying, self._dry_cond = False, None
            return
        if self.trend == "drying" and wet is not None and wet >= DRYING_MIN_WETNESS and not self.raining:
            self._dry_cond = now_s if self._dry_cond is None else self._dry_cond
            if now_s - self._dry_cond >= DRYING_HOLD_S:
                self.drying, self._dry_cond = True, None
                self.episodes["drying"] += 1
        else:
            self._dry_cond = None

    # -- each lap's conditions ----------------------------------------------------------------
    @staticmethod
    def _new_lap() -> dict:
        return {"t": 0.0, "rain": 0.0, "rain_t": 0.0, "wet": 0.0, "wet_t": 0.0, "min": None, "max": None,
                "temp_line": None}

    @staticmethod
    def _empty_conditions() -> dict:
        return {"rain": None, "wetness": None, "wetness_min": None, "wetness_max": None,
                "track_temp_c": None, "air_temp_c": None}

    def _accumulate(self, dt: float) -> None:
        w, lap = self.now, self._lap
        if dt <= 0 or w is None:
            return
        if w.rain is not None:
            lap["rain"] += w.rain * dt
            lap["rain_t"] += dt
        if w.wetness is not None:
            lap["wet"] += w.wetness * dt
            lap["wet_t"] += dt

    def _means(self) -> tuple[float | None, float | None]:
        lap, w = self._lap, self.now
        rain = lap["rain"] / lap["rain_t"] if lap["rain_t"] > 0 else (w.rain if w else None)
        wet = lap["wet"] / lap["wet_t"] if lap["wet_t"] > 0 else (w.wetness if w else None)
        return rain, wet

    def _close_lap(self) -> dict:
        if not self.seen:
            return self._empty_conditions()
        rain, wet = self._means()
        temps = self._lap["temp_line"] or (None, None)
        return {"rain": _r(rain, 2), "wetness": _r(wet, 2), "wetness_min": _r(self._lap["min"], 2),
                "wetness_max": _r(self._lap["max"], 2), "track_temp_c": _r(temps[0], 1),
                "air_temp_c": _r(temps[1], 1)}

    def lap_conditions(self) -> dict:
        """The lap just completed: time-weighted mean rain and wetness, the driest and wettest
        wetness seen, and the temperatures as the lap began. All None without weather."""
        return dict(self._last_lap)

    def lap_wetness(self) -> float | None:
        """Mean wetness so far on the lap in progress (the tyre-wear key)."""
        return self._means()[1] if self.seen else None

    # -- for the pages ------------------------------------------------------------------------
    def state(self) -> dict | None:
        w = self.now
        if w is None:
            return None
        hist, last = [], None
        for t, wet, rain in self.samples:
            if last is None or t - last >= SPARK_STEP_S - 1e-6:
                hist.append([round(t, 1), _r(wet, 3), _r(rain, 3)])
                last = t
        r = self._rain_value(w)
        dry_line = (w.wetness_min is not None and w.wetness_max is not None and w.wetness_min < DRY_LINE_MIN
                    and w.wetness_max - w.wetness_min >= DRY_LINE_SPREAD)
        return {
            "rain": _r(w.rain, 3), "rain_words": rain_words(r) if self.raining else None,
            "raining": self.raining,
            # How long it has been raining, in seconds (None when it is not).
            "rain_since_s": None if self.rain_started_at is None or self._t is None
            else round(max(0.0, self._t - self.rain_started_at), 1),
            "wetness": _r(w.wetness, 3), "wetness_min": _r(w.wetness_min, 3), "wetness_max": _r(w.wetness_max, 3),
            "wet_words": w.words or wet_words(w.wetness), "words_from": "game" if w.words else "app",
            "band": band(w.wetness) if w.wetness is not None else None,
            "track_temp_c": _r(w.track_temp_c, 1), "air_temp_c": _r(w.air_temp_c, 1),
            "wind_mph": None if w.wind_ms is None else round(w.wind_ms * MS_TO_MPH, 1),
            "clouds": _r(w.clouds, 2), "declared_wet": w.declared_wet,
            "trend": self.trend, "trend_per_min": _r(self.slope, 4),
            "drying": self.drying, "dry_line": dry_line,
            "episodes": dict(self.episodes), "history": hist[-40:],
            "source": w.source,
        }


def _r(v, nd):
    return None if v is None else round(v, nd)
