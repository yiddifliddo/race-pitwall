"""The pit menu's fuel in a car without virtual energy: what it is set to against what the next
stop needs.

Le Mans Ultimate's cars with virtual energy (the GT3) set their fuel with the energy target and the
FUEL RATIO (engineer._fuel_ratio). A car without virtual energy (LMP2, LMP3 and the like) has a
FUEL item instead, whose settings read "45L/4 laps": the litres the tank is filled to at the stop,
and the laps the game says they last. With the game's relative fuel strategy a setting starts with
"+" ("+30L/3 laps"): the litres to ADD. The game may show gallons ("12.0gal/4 laps"). The reading of
the setting is lmu_source.parse_pit_fuel (the forms are the ones CrewChief V4 reads; MIT licence,
thanks to its authors; the code here is the app's own).

iRacing (no virtual energy) gives its pit menu's fuel as PitSvFuel, the litres to ADD, which go in
only when the fuel box is ticked (PitSvFlags' FuelFill bit): iracing_source.pit_menu_fuel reads it
into the same form, a "+" setting with no menu steps and "ticked" ("+30L"; "+0L, fuel not ticked"
when it is not, so nothing goes in). The check is the same; with fuel not ticked the advice and the
call say so ("Pit menu fuel not ticked. Set plus 42 litres."). The menu's amount is free, so the
setting to make is the litres needed, rounded up to a whole litre.

This module turns the setting and the stop counted down to (its lap and the litres it takes,
`add_l`) into the player block's `menu_fuel_*` fields: the setting, the setting the stop needs (the
first one in the menu that puts in enough), and "low", "high" or "ok". The Main page shows them, the
Pit screen warns when it is low, and the voice says it once a stint from three laps before the stop
("Pit menu fuel too low. Set 52 litres, 5 laps.": pitcalls.py). Read only: the app never sets the
pit menu. NOT YET SEEN LIVE in a car of ours without virtual energy.
"""
from __future__ import annotations

import math

GALLON_L = 3.785411784                       # a US gallon, in litres
HIGH_L = 2.0                                 # this much more fuel than the stop needs: said on Main as "high"
NEAR_L = 0.25                                # a setting this little under what the stop needs is near enough

FIELDS = ("menu_fuel_mode", "menu_fuel_set", "menu_fuel_set_l", "menu_fuel_add", "menu_fuel_unit",
          "menu_fuel_need_l", "menu_fuel_rec", "menu_fuel_rec_l", "menu_fuel_rec_shown", "menu_fuel_rec_laps",
          "menu_fuel_status", "menu_fuel_short_l", "menu_fuel_extra_l", "menu_fuel_capped", "menu_fuel_advice",
          "menu_fuel_ticked")


def _num(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _litres(shown: float) -> str:
    """A litres figure as the menu shows it: whole litres as they are ("52"), a part litre to a
    tenth ("52.5"), never rounded to another setting."""
    return f"{shown:.0f}" if abs(shown - round(shown)) < 1e-6 else f"{shown:.1f}"


def setting_text(shown: float, unit: str | None, laps: int | None, add: bool) -> str:
    """A setting as the game's menu writes it: "52L/5 laps", "+30L/3 laps", "13.8gal/5 laps",
    "52L" with no laps given ("52.5L/5 laps" for a menu in part litres)."""
    figure = f"{shown:.1f}gal" if unit == "gal" else f"{_litres(shown)}L"
    return ("+" if add else "") + figure + (f"/{laps} laps" if laps is not None else "")


def laps_to_stop(stop_lap, current_lap, lap_frac) -> float | None:
    """The laps from where the car is to the line at the end of `stop_lap` (the stop is made there):
    the rest of this lap and every lap after it up to the stop's. None when not known."""
    stop_lap, current_lap, lap_frac = _num(stop_lap), _num(current_lap), _num(lap_frac)
    if stop_lap is None or current_lap is None:
        return None
    return max(0.0, stop_lap - current_lap + 1.0 - min(1.0, max(0.0, lap_frac or 0.0)))


def menu_fuel_state(menu, take, *, fuel_l, fuel_per_lap, capacity_l, to_stop_laps, has_energy: bool,
                    checked: bool = True) -> dict:
    """The player block's `menu_fuel_*` fields (every one of FIELDS, None when it does not apply).

    `menu`: lmu_source.parse_pit_fuel's reading (extra["pit_menu_fuel"]); `take`: the next stop as
    the screens show it (its `add_l`, the litres it puts in, or `full_tank`); `fuel_l` in the tank now;
    `fuel_per_lap`; `to_stop_laps`: laps to the stop (laps_to_stop). `has_energy`: the car has virtual
    energy, so the energy target and the fuel ratio set its fuel and this is off. `checked`: False in
    the pits, after the flag or with no stop to come, so only the setting is given.

    The litres the menu should show: the tank after the stop (the fuel there when the car arrives, at
    this burn, plus what the stop puts in), or with a "+" setting the litres to add. The setting to
    make is the first the menu offers that is at least that; when none is, the top of the menu
    (`menu_fuel_capped`). "low": the setting is below it (`menu_fuel_short_l`: the litres the stop
    would put in too few); "high": it puts in HIGH_L or more beyond what the stop needs
    (`menu_fuel_extra_l`); else "ok"."""
    out = dict.fromkeys(FIELDS)
    out["menu_fuel_mode"] = False
    set_l = _num((menu or {}).get("set_l")) if isinstance(menu, dict) else None
    if has_energy or set_l is None:
        return out
    add = bool(menu.get("add"))
    unit = menu.get("unit") if menu.get("unit") in ("L", "gal") else "L"
    shown = _num(menu.get("shown"))
    laps = menu.get("laps") if isinstance(menu.get("laps"), int) and not isinstance(menu.get("laps"), bool) else None
    # iRacing's fuel box (pit_menu_fuel's "ticked"): False, nothing goes in; None for a menu without one.
    ticked = menu.get("ticked") if isinstance(menu.get("ticked"), bool) else None
    out["menu_fuel_ticked"] = ticked
    out.update(menu_fuel_mode=True, menu_fuel_set_l=round(set_l, 1), menu_fuel_add=add, menu_fuel_unit=unit,
               menu_fuel_set=(menu.get("text") if isinstance(menu.get("text"), str) and menu["text"]
                              else setting_text(shown if shown is not None else set_l, unit, laps, add)))
    fuel_l, fpl, to_stop = _num(fuel_l), _num(fuel_per_lap), _num(to_stop_laps)
    cap = _num(capacity_l)
    cap = cap if cap is not None and cap > 0 else None
    if (not checked or not take or take.get("fuel_unknown") or fuel_l is None or not fpl or fpl <= 0
            or to_stop is None):
        return out
    arrive = max(0.0, fuel_l - fpl * max(0.0, to_stop))           # in the tank as the car comes in
    if cap is not None:
        arrive = min(arrive, cap)
    want = max(0.0, _num(take.get("add_l")) or 0.0)               # what the stop puts in
    if take.get("full_tank") and want > 0 and cap is not None:
        want = cap - arrive
    if cap is not None:
        want = min(want, max(0.0, cap - arrive))
    put = set_l if add else max(0.0, set_l - arrive)              # what the menu as set puts in
    if cap is not None:
        put = min(put, max(0.0, cap - arrive))
    steps = sorted((s for s in menu.get("steps") or []
                    if isinstance(s, (list, tuple)) and len(s) == 3 and _num(s[0]) is not None
                    and _num(s[1]) is not None), key=lambda s: s[0])
    if round(want, 1) <= 0:
        # No fuel at this stop: any setting that puts none in will do. Already the lowest the menu
        # offers, there is nothing lower to set: never "high" then.
        lowest = bool(steps) and set_l <= steps[0][0] + 0.05
        if put >= HIGH_L and not lowest:
            out.update(menu_fuel_status="high", menu_fuel_extra_l=round(put, 1),
                       menu_fuel_advice=f"The pit menu puts in about {put:.0f} L, and this stop needs no fuel.")
        else:
            out["menu_fuel_status"] = "ok"
        return out
    need = want if add else arrive + want                         # the figure the menu should show
    out["menu_fuel_need_l"] = round(need, 1)
    capped = False
    if steps:
        rec = next((s for s in steps if s[0] >= need - NEAR_L), None)
        if rec is None:
            rec, capped = steps[-1], True
        rec_l, rec_shown = float(rec[0]), float(rec[1])
        rec_laps = rec[2] if isinstance(rec[2], int) and not isinstance(rec[2], bool) else None
    else:                                                         # the settings not known: the figure itself
        if unit == "gal":
            rec_shown = math.ceil(need / GALLON_L * 10.0 - 1e-6) / 10.0
            rec_l = round(rec_shown * GALLON_L, 1)
        else:
            rec_shown = rec_l = float(math.ceil(need - 0.05))
        rec_laps = None
    out.update(menu_fuel_rec_l=round(rec_l, 1), menu_fuel_rec_shown=rec_shown, menu_fuel_rec_laps=rec_laps,
               menu_fuel_rec=setting_text(rec_shown, unit, rec_laps, add), menu_fuel_capped=capped)
    rec_text = out["menu_fuel_rec"]
    short, extra = want - put, put - want
    if set_l + 0.05 < rec_l:
        out.update(menu_fuel_status="low", menu_fuel_short_l=round(max(0.0, short), 1))
        out["menu_fuel_advice"] = (f"Fuel is not ticked in the pit menu: no fuel goes in. Tick it and set {rec_text}."
                                   if ticked is False else
                                   f"The pit menu puts in {max(1, round(short)):.0f} L too little. Set {rec_text}."
                                   if not capped else
                                   f"The pit menu puts in {max(1, round(short)):.0f} L too little. Set the top, {rec_text}"
                                   f" (still {max(1, round(need - rec_l)):.0f} L short).")
    elif capped and need - rec_l >= 0.5:
        out.update(menu_fuel_status="ok", menu_fuel_short_l=round(max(0.0, short), 1),
                   menu_fuel_advice=f"Even the top of the pit menu, {rec_text}, is {need - rec_l:.0f} L short.")
    elif extra >= HIGH_L:
        out.update(menu_fuel_status="high", menu_fuel_extra_l=round(extra, 1),
                   menu_fuel_advice=f"About {extra:.0f} L more fuel than needed. {rec_text} is enough.")
    else:
        out["menu_fuel_status"] = "ok"
    return out


def words(player: dict) -> str | None:
    """The warning as said: "Pit menu fuel too low. Set 52 litres, 5 laps." (the litres, then the
    laps, as the menu shows them), "Set plus 30 litres, 3 laps." with a "+" setting, "Set 13.8
    gallons, 5 laps." when the menu shows gallons; iRacing's with its fuel box not ticked "Pit menu
    fuel not ticked. Set plus 42 litres.". None unless the setting is low."""
    if player.get("menu_fuel_status") != "low" or _num(player.get("menu_fuel_rec_shown")) is None:
        return None
    shown = float(player["menu_fuel_rec_shown"])
    if player.get("menu_fuel_unit") == "gal":
        figure = f"{shown:.1f} gallons"
    else:
        n = _litres(shown)
        figure = f"{n} {'litre' if n == '1' else 'litres'}"
    laps = player.get("menu_fuel_rec_laps")
    lap_words = (f", {laps} {'lap' if laps == 1 else 'laps'}"
                 if isinstance(laps, int) and not isinstance(laps, bool) and laps > 0 else "")
    head = "Pit menu fuel not ticked." if player.get("menu_fuel_ticked") is False else "Pit menu fuel too low."
    return f"{head} Set {'plus ' if player.get('menu_fuel_add') else ''}{figure}{lap_words}."
