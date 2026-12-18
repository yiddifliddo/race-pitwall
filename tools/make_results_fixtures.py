"""Make the MADE-UP Le Mans Ultimate results files the tests read (tests/fixtures/results_*.xml).

Nothing here comes from a real race: the track, the cars, "Driver NN" and "Team NN" are invented, and
the laps are worked out from a few numbers below. The files have the layout of the game's own results
files (rFactor's DTD line, RaceResults, Race, Stream, Driver with Lap and Swap), so results_xml.py
reads them as it reads the real ones.

    python tools/make_results_fixtures.py        (writes into tests/fixtures)

The race: 14 laps of "Made-up Raceway", 6 cars in two classes. Stops:
  #7  Hyper  the player: lap 6, box BEFORE the line (all the stand in the in-lap), fuel to full, 4 tyres
  #8  Hyper  AI: lap 7, box AFTER the line (the stand in the out-lap), fuel only; lap 11 under a
             full-course yellow (laps 11 and 12 are slow for the whole field)
  #50 GT3    AI: lap 6, two front tyres and fuel
  #51 GT3    AI: lap 8, a driver swap (Swap elements and a DriverChange line), 4 tyres and fuel
  #52 GT3    AI: lap 5, a stop-go penalty served (no fill, no tyres); lap 10 fuel and 4 tyres
  #53 GT3    AI: lap 7, Medium to Soft after contact, fuel
The second file is the same race as an online server that hides fuel (ClientFuelVisible 2): no
fuel, energy or wear, a ServerName, and #53's change of compound still shown.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
START = 1797000000                 # the race session's start (DateTime)
GREEN = 60.0                       # lap 1 starts this long after the session began
LAPS = 14
FCY = (11, 12)                     # every car's laps 11 and 12: x 1.4 (a full-course yellow)

# number, class, model, ref lap, fuel/lap, ve/lap, player, stops {lap: (box, lane, stand, fill to, tyres, extra)}
CARS = [
    ("7", "Hyper", "Made-up Hypercar A", 100.0, 0.07, 0.09, True,
     {6: ("before", 26.0, 33.0, 1.0, "FL FR RL RR", {})}),
    ("8", "Hyper", "Made-up Hypercar B", 100.6, 0.07, 0.09, False,
     {7: ("after", 26.0, 31.0, 1.0, "", {}), 11: ("before", 26.0, 20.0, 0.6, "", {})}),
    ("50", "GT3", "Made-up GT3 C", 110.0, 0.06, 0.08, False,
     {6: ("before", 24.0, 36.0, 1.0, "FL FR", {})}),
    ("51", "GT3", "Made-up GT3 D", 110.4, 0.06, 0.08, False,
     {8: ("after", 24.0, 45.0, 1.0, "FL FR RL RR", {"swap": True})}),
    ("52", "GT3", "Made-up GT3 E", 110.8, 0.06, 0.08, False,
     {5: ("before", 24.0, 10.0, None, "", {"penalty": True}), 10: ("before", 24.0, 52.0, 1.0, "FL FR RL RR", {})}),
    ("53", "GT3", "Made-up GT3 F", 111.2, 0.06, 0.08, False,
     {7: ("before", 24.0, 52.0, 1.0, "FL FR RL RR", {"soft": True})}),
]
WEAR_LAP = (0.012, 0.011, 0.010, 0.013)   # FL FR RL RR, worn a lap (1 = new)


def build(hidden: bool = False) -> tuple[str, dict]:
    stream, drivers, laplog = [], [], []
    stream_items: list[tuple[float, str]] = []
    for idx, (num, cls, model, ref, used, ve_used, player, stops) in enumerate(CARS):
        slot = idx + 1
        name = f"Driver {idx + 1:02d}"
        fuel, ve = 0.9, 0.9
        wear = [1.0, 1.0, 1.0, 1.0]
        comp = "Medium"
        et = GREEN
        laps = []
        carry = 0.0                       # the stand of a box after the line goes into the next lap
        for n in range(1, LAPS + 1):
            t = ref + (8.0 if n == 1 else 0.0) + 0.05 * ((n * 7 + idx) % 5)
            if n in FCY:
                t *= 1.4
            t += carry
            carry = 0.0
            fuel -= used
            ve -= ve_used
            wear = [w - d for w, d in zip(wear, WEAR_LAP)]
            pit = n in stops
            if pit:
                box, lane, stand, fill_to, tyres, extra = stops[n]
                if box == "before":
                    t += lane + stand
                else:
                    t += lane * 0.5
                    carry = lane * 0.5 + stand
                if fill_to is not None:
                    # the fill goes in during the stop: the end-of-lap reading of the lap the stand is in
                    fuel_after = fill_to - (used * (0.3 if box == "before" else 0.0))
                    ve_after = fill_to - (ve_used * (0.3 if box == "before" else 0.0))
                else:
                    fuel_after, ve_after = fuel, ve
                if box == "before":
                    fuel, ve = fuel_after, ve_after
                for k, w in enumerate(("FL", "FR", "RL", "RR")):
                    if w in tyres.split():
                        wear[k] = 1.0 - (0.3 * WEAR_LAP[k] if box == "before" else 0.0)
                if extra.get("soft"):
                    comp_next = "Soft"
                else:
                    comp_next = comp
                if box == "before":
                    comp = comp_next
                laps_pending = (box, fuel_after, ve_after, tyres, comp_next)
            elif n - 1 in stops and stops[n - 1][0] == "after":
                box, lane, stand, fill_to, tyres, extra = stops[n - 1]
                _b, fuel_after, ve_after, tyres_, comp_next = laps_pending
                fuel, ve = fuel_after - used * 0.7, ve_after - ve_used * 0.7
                for k, w in enumerate(("FL", "FR", "RL", "RR")):
                    if w in tyres_.split():
                        wear[k] = 1.0 - 0.7 * WEAR_LAP[k]
                comp = comp_next
            attrs = {"num": n, "p": idx + 1, "et": f"{et:.4f}", "s1": f"{t * 0.3:.4f}", "s2": f"{t * 0.3:.4f}",
                     "s3": f"{t - 0.6 * t:.4f}", "topspeed": "280.00"}
            if not hidden:
                attrs.update({"fuel": f"{max(fuel, 0):.3f}", "fuelUsed": f"{used:.3f}", "ve": f"{max(ve, 0):.3f}",
                              "veUsed": f"{ve_used:.3f}",
                              "twfl": f"{wear[0]:.3f}", "twfr": f"{wear[1]:.3f}", "twrl": f"{wear[2]:.3f}",
                              "twrr": f"{wear[3]:.3f}"})
            attrs.update({"fcompound": f"0,{comp}", "rcompound": f"0,{comp}", "FL": f"0,{comp}", "FR": f"0,{comp}",
                          "RL": f"0,{comp}", "RR": f"0,{comp}"})
            if pit:
                attrs["pit"] = "1"
            text = f"{t:.4f}"
            laps.append(f'<Lap {" ".join(f"{k}={chr(34)}{v}{chr(34)}" for k, v in attrs.items())}>{text}</Lap>')
            if player:
                laplog.append([n, round(t, 3)])
            # The stream's lines, in this car's laps.
            if pit and stops[n][5].get("penalty"):
                stream_items.append((et - 150.0, f'<Penalty Driver="{name}" ID="{slot}" Penalty="Stop/Go" Time="10" '
                                     f'Laps="0" Reason="Speeding In Pitlane" et="{et - 150.0:.1f}">{name} received '
                                     f'Stop/Go penalty, 10s, 0laps for Speeding In Pitlane. Result: penalties=1, '
                                     f'1st=Stop/Go,10s</Penalty>'))
                stream_items.append((et + t - 5.0, f'<Penalty et="{et + t - 5.0:.1f}">{name} served 1st Stop/Go '
                                     f'penalty, result: penalties=0, 1st=Stop/Go,10s</Penalty>'))
            if pit and stops[n][5].get("swap"):
                at = et + t + 10.0
                stream_items.append((at, f'<DriverChange et="{at:.1f}">Slot={slot} Vehicle="{model} #{num}:LM" '
                                     f'Old="{name}" New="Driver {idx + 11:02d}"</DriverChange>'))
            if pit and stops[n][5].get("soft"):
                at = et - 40.0
                stream_items.append((at, f'<Incident et="{at:.1f}">{name}({slot}) reported contact (812.40) with '
                                     f'another vehicle Driver 05({slot - 1})</Incident>'))
            et += t
        swaps = f'<Swap startLap="1" endLap="{LAPS}">{name}</Swap>'
        if any(s[5].get("swap") for s in stops.values()):
            lap = next(k for k, s in stops.items() if s[5].get("swap"))
            swaps = (f'<Swap startLap="1" endLap="{lap}">{name}</Swap>\n'
                     f'<Swap startLap="{lap + 1}" endLap="{LAPS}">Driver {idx + 11:02d}</Swap>')
        control = "PlayerControl,Clutch,AutoBlip" if player else "AIControl"
        drivers.append(f"""<Driver>
<Name>{name}</Name>
<Connected>1</Connected>
<VehFile>MADEUP_{num}.VEH</VehFile>
<VehName>{model} #{num}:LM</VehName>
<Category>Made-up, {cls}</Category>
<CarType>{model}</CarType>
<CarClass>{cls}</CarClass>
<CarNumber>{num}</CarNumber>
<TeamName>Team {idx + 1:02d}</TeamName>
<isPlayer>{1 if player else 0}</isPlayer>
<ServerScored>1</ServerScored>
<GridPos>{idx + 1}</GridPos>
<Position>{idx + 1}</Position>
<ClassGridPos>1</ClassGridPos>
<ClassPosition>1</ClassPosition>
<LapRankIncludingDiscos>{idx + 1}</LapRankIncludingDiscos>
{chr(10).join(laps)}
{swaps}
<BestLapTime>{ref:.4f}</BestLapTime>
<Laps>{LAPS}</Laps>
<Pitstops>{len(stops)}</Pitstops>
<FinishStatus>Finished Normally</FinishStatus>
<ControlAndAids startLap="1" endLap="{LAPS}">{control}</ControlAndAids>
</Driver>""")
    stream_items.append((200.0, '<ChatMessage et="200.0">Driver 03: made-up chat that must be dropped</ChatMessage>'))
    stream_items.append((201.0, '<Score et="201.0">Driver 01(1) lap=1 point=1 t=1.000 et=201.000</Score>'))
    stream.extend(x for _, x in sorted(stream_items))
    online = ("<ServerName>Made-up Server</ServerName>\n<ClientFuelVisible>2</ClientFuelVisible>\n" if hidden else "")
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE rF [
<!ENTITY rFEnt "rFactor Entity">
]>
<rFactorXML version="1.0">
<RaceResults>
<Setting>Race Weekend</Setting>
<PlayerFile>Settings</PlayerFile>
<DateTime>{START - 600}</DateTime>
<TimeString>2026/12/09 12:00:00</TimeString>
{online}<TrackVenue>Made-up Raceway</TrackVenue>
<TrackCourse>Made-up Raceway Grand Prix</TrackCourse>
<TrackEvent>Made-up 30 Minutes</TrackEvent>
<TrackLength>5000.0</TrackLength>
<GameVersion>1.3000</GameVersion>
<Dedicated>0</Dedicated>
<RaceLaps>0</RaceLaps>
<RaceTime>30</RaceTime>
<FuelMult>1</FuelMult>
<TireMult>1</TireMult>
<Race>
<DateTime>{START}</DateTime>
<TimeString>2026/12/09 12:10:00</TimeString>
<Laps>2147483647</Laps>
<Minutes>30</Minutes>
<Stream>
{chr(10).join(stream)}
</Stream>
<FormationAndStart>1</FormationAndStart>
<MostLapsCompleted>{LAPS}</MostLapsCompleted>
{chr(10).join(drivers)}
</Race>
</RaceResults>
</rFactorXML>
"""
    return xml.replace("\n", "\r\n"), {"track": "Made-up Raceway", "session_start": START, "laps": laplog}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    xml, log = build()
    (OUT / "results_race.xml").write_bytes(xml.encode("utf-8"))
    (OUT / "results_race_laps.json").write_text(json.dumps(log, indent=1) + "\n", encoding="utf-8")
    hidden, _ = build(hidden=True)
    (OUT / "results_online_hidden.xml").write_bytes(hidden.encode("utf-8"))
    print(f"Written to {OUT}")


if __name__ == "__main__":
    main()
