"""The next pit stop, and spoken calls for it.

next_stop() boils the engineer's state down to one answer: when is the next stop
and what does the car take. PitCalls decides when that is worth saying out loud,
and Speaker says it through this PC's default speakers or headset.
"""
from __future__ import annotations

import re
import subprocess
import sys
import threading
from decimal import ROUND_HALF_UP, Decimal

WHEEL_WORDS = {"FL": "front left", "FR": "front right", "RL": "rear left", "RR": "rear right"}


def next_stop(state: dict) -> dict:
    """The stop to drive to: the locked plan's if one is locked, else the recommended plan's.

    `save` is there when the plan only works if the driver uses less fuel: the most to use
    a lap, and how much less than now that is. A plan with no stop is not "no stop needed"
    while that is still to be found.
    """
    player = state["player"]
    out = {"source": None, "plan_id": None, "plan_name": None, "phase": "none", "lap": None,
           "laps_until": None, "take": None, "then": [], "stop_count": None, "tyre_risk": None,
           "warning": None, "save": None, "in_pit": bool(player.get("in_pit"))}
    guide = state.get("guide")
    if guide:
        out.update(source="locked", plan_name=guide["name"], phase=guide["phase"], lap=guide["stop_lap"],
                   laps_until=guide["laps_until"], take=guide["take"], then=list(guide["then"]),
                   stop_count=guide["stop_count"], tyre_risk=guide["tyre_risk"], warning=guide["warning"])
        if guide.get("save"):
            out["save"] = {k: guide["save"][k] for k in ("fuel_target", "still_to_find_pct")}
        return out
    plans = state.get("plans") or []
    if not plans:
        # With a burn rate and a race length there is always a plan, unless the car cannot get
        # round to the pits again: then it is "Box now", locked or not.
        session = state.get("session") or {}
        if (not out["in_pit"] and not player.get("finished") and not session.get("finished")
                and player.get("fuel_per_lap") and player.get("laps_to_finish") is not None
                and player.get("status") in ("short", "tight")):
            out.update(phase="box", warning=f"Not enough {player.get('limiting') or 'fuel'} to complete another lap.")
        return out
    wanted = (state.get("call") or {}).get("recommended")
    plan = next((p for p in plans if p["id"] == wanted), plans[0])
    out.update(source="recommended", plan_id=plan["id"], plan_name=plan["name"],
               stop_count=plan["stop_count"], tyre_risk=plan["tyre_risk"])
    if plan.get("save_pct") and player.get("fuel_per_lap"):
        out["save"] = {"fuel_target": round(player["fuel_per_lap"] * (1.0 - plan["save_pct"] / 100.0), 2),
                       "still_to_find_pct": plan["save_pct"]}
    if not plan["stops"]:
        out["phase"] = "done"
        return out
    stop = plan["stops"][0]
    until = max(0, stop["lap"] - player["lap"])
    out.update(phase="pit" if out["in_pit"] else "box" if until <= 0 else "run", lap=stop["lap"],
               laps_until=until, take=stop, then=[s["lap"] for s in plan["stops"][1:]])
    return out


def take_words(take: dict | None) -> str:
    """What the car takes at a stop, as a sentence to say."""
    if not take:
        return ""
    bits = []
    if take.get("energy_to_pct") is not None:
        bits.append(f"Energy to {take['energy_to_pct']:.0f} percent.")
    if take.get("fuel_ratio") is not None:
        # No fuel item in this car's pit menu: the ratio sets the fuel. Windows speech reads
        # "0.95" as "zero point nine five".
        bits.append(f"Fuel ratio {ratio_words(take['fuel_ratio'])}.")
    else:
        litres = _whole(take.get("add_l") or 0.0)
        bits.append("No fuel." if litres <= 0 else f"Fuel, {litres} {'litre' if litres == 1 else 'litres'}.")
    if take.get("new_tyres") is not None:
        bits.append("New tyres." if take["new_tyres"] else "Keep these tyres.")
    return " ".join(bits)


def rejoin_words(take: dict | None, multi_class: bool) -> str:
    """Where the car comes out after the stop, as said after what to take: "Rejoin P14." with
    one class in the race, "Rejoin P5 in class." with more. Empty when it is not known."""
    r = (take or {}).get("rejoin")
    if not r:
        return ""
    return f"Rejoin P{r['class_place']} in class." if multi_class else f"Rejoin P{r['place']}."


def ratio_words(ratio: float) -> str:
    """A fuel ratio as said and as shown: two decimals, as the pit menu has it ("0.95")."""
    return f"{ratio:.2f}"


def _whole(x: float) -> int:
    """Rounded to a whole number as the pages' toFixed(0) does it: halves go up (Python's round()
    and format send 2.5 to 2, and the voice said a litre less than the pit screen)."""
    return int(Decimal(x).quantize(Decimal(1), rounding=ROUND_HALF_UP))


class PitCalls:
    """Turns the state into things worth saying, each of them once.

    A call has to stay true for `settle_s` of session time before it is spoken, so
    a plan that flickers between two laps for a moment says nothing.
    """
    REMIND_FRAC = 0.75           # how far round the in-lap the reminder comes

    def __init__(self, settle_s: float = 2.5):
        self.settle_s = settle_s
        self._said: set = set()
        self._pending: dict = {}             # key -> session time it first became true
        self._was_in_pit: bool | None = None

    def update(self, state: dict) -> list[str]:
        if not state.get("session") or state["session"].get("finished") or state["player"].get("finished"):
            return []                        # nothing to call once the flag is out or the car has finished
        player, stop = state["player"], state.get("next_stop") or {}
        now = state["session"]["elapsed_s"]
        in_pit = bool(player.get("in_pit"))
        if self._was_in_pit and not in_pit:  # back out: the countdown to the next stop starts again
            self._said = {k for k in self._said if k[0] in ("tyres", "failed")}
        self._was_in_pit = in_pit
        if in_pit:
            self._pending.clear()
            return []

        lap = player["lap"]
        me = next((c for c in state.get("cars", []) if c["id"] == player["id"]), None)
        frac = me["frac"] if me else 0.0
        wanted: dict = {}                    # key -> words, for everything that is true right now
        until, take = stop.get("laps_until"), stop.get("take")
        if stop.get("phase") == "box" and until is None:
            wanted[("now", lap)] = "Box now. " + (stop.get("warning") or "")
        elif until is not None and stop.get("phase") in ("run", "box"):
            if until == 3:
                wanted[("three",)] = "Box in 3 laps."
            elif until == 1:
                wanted[("next",)] = "Box next lap."
            elif until <= 0:
                # With where the car comes out: said once, here, and not again with "Box, box".
                multi = len({c.get("cls") for c in state.get("cars", [])}) > 1
                # A driver swap at this stop (team races): said straight after "Box this lap."
                swap = "Driver change." if (take or {}).get("swap_to") else ""
                wanted[("box", lap)] = " ".join(w for w in ("Box this lap.", swap, take_words(take),
                                                            rejoin_words(take, multi)) if w)
                if frac >= self.REMIND_FRAC:
                    wanted[("remind", lap)] = "Box, box. Box this lap."
            # The pit menu's fuel ratio is too low for the coming stint: said once a stint, from
            # three laps out, while there is still time to change it.
            if until <= 3 and player.get("ratio_status") == "low" and player.get("ratio_recommended") is not None:
                wanted[("ratio",)] = f"Fuel ratio too low. Set {ratio_words(player['ratio_recommended'])}."
        tyres = state.get("tyres") or {}
        left = tyres.get("laps_left")
        failed = tyres.get("failed") or []
        if failed:
            which = " and ".join(WHEEL_WORDS.get(w, w) for w in failed)
            gone = "tyre has failed" if len(failed) == 1 else "tyres have failed"
            wanted[("failed", tuple(failed), tyres.get("sets_used"))] = f"The {which} {gone}. Box this lap."
        elif (left is not None and left <= 2.0 and not (until is not None and until <= 0 and take and take.get("new_tyres"))
              and not (player.get("laps_to_finish") is not None and player["laps_to_finish"] < left)):
            # Not when the race ends before the tyres reach the limit (the last lap or two).
            wheel = WHEEL_WORDS.get(tyres.get("worst_wheel"), "one tyre")
            wanted[("tyres", tyres.get("sets_used"))] = f"Tyre warning. The {wheel} is nearly at the wear limit."

        self._pending = {k: self._pending.get(k, now) for k in wanted}
        out = []
        for key, words in wanted.items():
            if key not in self._said and now - self._pending[key] >= self.settle_s:
                self._said.add(key)
                out.append(words.strip())
        return out


class Speaker:
    """Speaks through Windows' own voice on this PC's default sound device.

    One hidden helper process is started the first time something is said and
    fed a line of text per call, so nothing ever waits on the speech.
    """
    SCRIPT = ("Add-Type -AssemblyName System.Speech; "
              "$v = New-Object System.Speech.Synthesis.SpeechSynthesizer; $v.Rate = 1; "
              "while ($null -ne ($line = [Console]::In.ReadLine())) { $v.Speak($line) }")

    def __init__(self, on: bool = True):
        self.on = on
        self.available = sys.platform == "win32"
        self.last: str | None = None
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def say(self, text: str, even_if_off: bool = False) -> bool:
        """Queue one line to be spoken. Returns False if it was not sent."""
        text = re.sub(r"[^A-Za-z0-9.,:%+'-]+", " ", text).strip()   # plain words only reach the helper
        if not text:
            return False
        self.last = text
        if not self.available or not (self.on or even_if_off):
            return False
        with self._lock:
            try:
                if self._proc is None or self._proc.poll() is not None:
                    self._proc = self._start()
                self._proc.stdin.write((text + "\n").encode("ascii", "ignore"))
                self._proc.stdin.flush()
                return True
            except OSError:
                self._proc = None
                return False

    def _start(self) -> subprocess.Popen:
        return subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", self.SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)      # no window: nothing may pop up over the game

    def close(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.stdin.close()
                except OSError:
                    pass
            self._proc = None

    def status(self) -> dict:
        return {"on": self.on, "available": self.available, "last": self.last}
