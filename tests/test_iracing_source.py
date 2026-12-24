"""Checks for the iRacing reader, run against a stand-in for iRacing's shared memory.

The stand-in writes the layout of the public iRacing SDK (header, variable headers,
rotating telemetry rows, session text in iRacing's own YAML style) into a private,
differently named memory mapping, so these tests never touch a running game. They
prove the reader's logic against the SDK as published; they cannot prove the sim
fills the values in the way assumed (see the list to check live in DEVELOPMENT.md).
"""
import json
import math
import mmap
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import iracing_source as ir
from race_engineer.auto_source import WAITING as AUTO_WAITING
from race_engineer.auto_source import AutoSource, iracing_running, lmu_running
from race_engineer.engineer import Engineer
from race_engineer.incidents import IncidentDetector
from race_engineer.model import SourceNotReady
from race_engineer.pitcalls import PitCalls
from race_engineer.server import App
from race_engineer.simulator import Simulator
from race_engineer.strategist import SYSTEM
from race_engineer.tyres import TyreTracker

LENGTH = 6000.0
RADIUS = LENGTH / (2 * math.pi)
WINDOWS = sys.platform == "win32"

# name, irsdk_VarType, count: a cut-down copy of what iRacing publishes, in a made-up order
# (the reader looks every variable up by name).
VARS = [
    ("SessionTime", 5, 1), ("SessionTick", 2, 1), ("SessionNum", 2, 1), ("SessionState", 2, 1),
    ("SessionUniqueID", 2, 1), ("SessionFlags", 3, 1), ("SessionTimeRemain", 5, 1),
    ("SessionLapsRemainEx", 2, 1), ("SessionLapsTotal", 2, 1), ("PlayerCarIdx", 2, 1),
    ("IsReplayPlaying", 1, 1), ("IsOnTrack", 1, 1), ("OnPitRoad", 1, 1), ("PlayerTrackSurface", 2, 1),
    ("FuelLevel", 4, 1), ("Speed", 4, 1), ("YawNorth", 4, 1), ("LapDist", 4, 1), ("LapDistPct", 4, 1),
    ("LapLastLapTime", 4, 1), ("PlayerTireCompound", 2, 1), ("TireSetsAvailable", 2, 1),
    ("LFTiresAvailable", 2, 1), ("RFTiresAvailable", 2, 1), ("LRTiresAvailable", 2, 1), ("RRTiresAvailable", 2, 1),
    *[(f"{w}wear{s}", 4, 1) for w in ("LF", "RF", "LR", "RR") for s in "LMR"],
    ("CarIdxLapCompleted", 2, 64), ("CarIdxLapDistPct", 4, 64), ("CarIdxTrackSurface", 2, 64),
    ("CarIdxOnPitRoad", 1, 64), ("CarIdxPosition", 2, 64), ("CarIdxLastLapTime", 4, 64),
    ("CarIdxBestLapTime", 4, 64), ("CarIdxEstTime", 4, 64), ("CarIdxLap", 2, 64), ("WeekendName", 0, 32),
]
ARRAY_DEFAULTS = {"CarIdxLapCompleted": -1, "CarIdxLapDistPct": -1.0, "CarIdxTrackSurface": -1,
                  "CarIdxLastLapTime": -1.0, "CarIdxBestLapTime": -1.0, "CarIdxEstTime": -1.0}
VAR_UNITS = {"Precipitation": b"%"}             # the unit in a variable's header (iRacing labels it '%')


def _align(n, k=16):
    return (n + k - 1) // k * k


class FakeIracing:
    """Publishes made-up telemetry the way the iRacing SDK lays it out."""

    def __init__(self, name, variables=VARS, num_buf=3, newer_sdk=True, info_len=64 * 1024):
        self.name = name
        self.vars, off = [], 0
        for vname, vtype, count in variables:
            size = ir.VAR_TYPES[vtype][1]
            off = _align(off, size)
            self.vars.append((vname, vtype, off, count))
            off += size * count
        self.buf_len = _align(off)
        self.var_off = 144
        self.info_off = _align(self.var_off + len(self.vars) * 144)
        self.info_len = info_len
        first = _align(self.info_off + info_len)
        self.buf_offs = [first + i * self.buf_len for i in range(num_buf)]
        self.size = self.buf_offs[-1] + self.buf_len
        self.map = mmap.mmap(-1, self.size, tagname=name)
        self.tick, self.info_update, self.status, self.version = 0, 0, 1, 2
        self.newer = newer_sdk
        self.values = {name: [ARRAY_DEFAULTS.get(name, 0)] * count for name, _t, _o, count in self.vars if count > 1}
        for i, (vname, vtype, voff, count) in enumerate(self.vars):
            struct.pack_into("<iii?3x32s64s32s", self.map, self.var_off + 144 * i, vtype, voff, count, False,
                             vname.encode(), b"made up", VAR_UNITS.get(vname, b""))
        for i, boff in enumerate(self.buf_offs):
            struct.pack_into("<iiii", self.map, 48 + 16 * i, 0, boff, 0, 0)
        self.write_header()

    def write_header(self):
        struct.pack_into("<10i", self.map, 0, self.version, self.status, 60, self.info_update, self.info_len,
                         self.info_off, len(self.vars), self.var_off, len(self.buf_offs), self.buf_len)

    def set_info(self, text, encoding="cp1252"):
        data = text.encode(encoding)
        self.map[self.info_off:self.info_off + self.info_len] = data + bytes(self.info_len - len(data))
        self.info_update += 1
        self.write_header()

    def set_car(self, idx, laps=None, pct=None, surface=None, pit=None, pos=None, last=None, best=None, lap=None):
        for name, value in (("CarIdxLapCompleted", laps), ("CarIdxLapDistPct", pct), ("CarIdxTrackSurface", surface),
                            ("CarIdxOnPitRoad", pit), ("CarIdxPosition", pos), ("CarIdxLastLapTime", last),
                            ("CarIdxBestLapTime", best), ("CarIdxLap", lap)):
            if value is not None and name in self.values:
                self.values[name][idx] = value

    def row(self):
        out = bytearray(self.buf_len)
        for vname, vtype, voff, count in self.vars:
            code = ir.VAR_TYPES[vtype][0]
            value = self.values.get(vname, ARRAY_DEFAULTS.get(vname, 0))
            if vtype == 0:
                raw = str(value or "").encode()[:count - 1]
                out[voff:voff + len(raw)] = raw
            elif count == 1:
                struct.pack_into("<" + code, out, voff, value)
            else:
                struct.pack_into(f"<{count}{code}", out, voff, *value)
        return bytes(out)

    def publish(self, **values):
        """Write a new row the way the sim does: into the oldest slot, then mark it complete."""
        self.values.update(values)
        self.tick += 1
        slot = self.tick % len(self.buf_offs)
        entry, off = 48 + 16 * slot, self.buf_offs[slot]
        if self.newer:
            struct.pack_into("<i", self.map, entry + 8, self.tick)       # being written
        self.map[off:off + self.buf_len] = self.row()
        struct.pack_into("<ii", self.map, entry, self.tick, off)         # complete
        struct.pack_into("<i", self.map, 40, self.tick)
        self.write_header()

    def close(self):
        self.map.close()


# -- session text in iRacing's style ---------------------------------------------

def to_yaml(doc):
    out = ["---"]
    for section, body in doc.items():
        out.append(f"{section}:")
        _emit(body, 1, out)
        out.append("")
    out.append("...")
    return "\n".join(out) + "\n"


def _emit(obj, col, out):
    pad = " " * col
    for key, value in obj.items():
        if isinstance(value, dict):
            out.append(f"{pad}{key}:")
            _emit(value, col + 1, out)
        elif isinstance(value, list):
            out.append(f"{pad}{key}:")
            for item in value:
                lines = []
                _emit(item, col + 2, lines)
                lines[0] = pad + "- " + lines[0][col + 2:]
                out.extend(lines)
        elif value is None:
            out.append(f"{pad}{key}:")
        else:
            out.append(f"{pad}{key}: {value}")


def driver(idx, name, number, cls="GT3", screen="Porsche 911 GT3 R (992)", class_id=4011, pace=0, spectator=0,
           team="Team #7: Fast & Co"):
    return {"CarIdx": idx, "UserName": name, "AbbrevName": None, "TeamName": team, "CarNumber": f'"{number}"',
            "CarNumberRaw": number, "CarPath": screen.lower().replace(" ", ""), "CarID": 100 + class_id % 97,
            "CarClassID": class_id, "CarClassShortName": cls, "CarScreenName": screen,
            "CarClassEstLapTime": "110.0000", "CarIsPaceCar": pace, "IsSpectator": spectator, "CarIsAI": 0}


def session_doc(drivers, *, track="Test Ring", config="", length_km="6.00 km", session_type="Race",
                laps="unlimited", time="3600.0000 sec", sectors=(0.0, 0.3, 0.7), player=7, pace=0,
                fuel_max="100.000", fuel_pct="1.000", team=0, sim_mode="full", sub=0, tyres=None):
    return {
        "WeekendInfo": {"TrackName": track.lower(), "TrackID": 524, "TrackLength": length_km,
                        "TrackDisplayName": track, "TrackConfigName": config, "SessionID": 0,
                        "SubSessionID": sub, "TeamRacing": team, "SimMode": sim_mode, "EventType": session_type,
                        "WeekendOptions": {"NumStarters": len(drivers), "TimeOfDay": "2:00 pm",
                                           "Date": "2026-05-15", "IncidentLimit": "unlimited"},
                        "TelemetryOptions": {"TelemetryDiskFile": '""'}},
        "SessionInfo": {"Sessions": [
            {"SessionNum": 0, "SessionLaps": "unlimited", "SessionTime": "1800.0000 sec",
             "SessionType": "Practice", "SessionName": "PRACTICE", "ResultsPositions": None},
            {"SessionNum": 2, "SessionLaps": laps, "SessionTime": time, "SessionType": session_type,
             "SessionName": session_type.upper(), "ResultsPositions": None,
             "ResultsFastestLap": [{"CarIdx": 255, "FastestLap": 0, "FastestTime": "-1.0000"}]}]},
        "DriverInfo": {"DriverCarIdx": player, "PaceCarIdx": pace, "DriverCarFuelMaxLtr": fuel_max,
                       "DriverCarMaxFuelPct": fuel_pct, "DriverCarEstLapTime": "110.0000",
                       "DriverSetupName": "Test Ring\\26S4\\race.sto",
                       "DriverTires": tyres or [{"TireIndex": 0, "TireCompoundType": "Hard"},
                                                {"TireIndex": 1, "TireCompoundType": "Wet"}],
                       "Drivers": drivers},
        "SplitTimeInfo": {"Sectors": [{"SectorNum": i, "SectorStartPct": f"{s:.6f}"} for i, s in enumerate(sectors)]},
        "CarSetup": {"UpdateCount": 3, "Tires": {"LeftFront": {"ColdPressure": "152 kPa"}}},
    }


REAL_STYLE = """---
WeekendInfo:
 TrackName: spa 2024 gp
 TrackID: 524
 TrackLength: 6.93 km
 TrackDisplayName: Circuit de Spa-Francorchamps
 TrackConfigName: Grand Prix Pits
 TrackPitSpeedLimit: 60.00 kph
 SubSessionID: 0
 EventType: Race
 WeekendOptions:
  NumStarters: 20
  TimeOfDay: 2:00 pm
  Date: 2024-05-15
  IncidentLimit: unlimited
 TelemetryOptions:
  TelemetryDiskFile: ""

SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionLaps: unlimited
   SessionTime: 1800.0000 sec
   SessionType: Practice
   ResultsPositions:
   ResultsFastestLap:
   - CarIdx: 255
     FastestLap: 0
     FastestTime: -1.0000
 - SessionNum: 2
   SessionLaps: 12
   SessionTime: unlimited
   SessionType: Race
   ResultsPositions:
   - Position: 1
     CarIdx: 3
     ReasonOutStr: Running
   - Position: 2
     CarIdx: 1
     ReasonOutStr: Disconnected
   ResultsNumCautionFlags: 0

DriverInfo:
 DriverCarIdx: 1
 PaceCarIdx: 0
 DriverCarFuelMaxLtr: 120.000
 DriverCarMaxFuelPct: 0.450
 DriverSetupName: Spa\\24S2\\race.sto
 Drivers:
 - CarIdx: 0
   UserName: Pace Car
   CarNumber: "0"
   CarIsPaceCar: 1
 - CarIdx: 1
   UserName: Sean O'Brien
   AbbrevName: O'Brien, S
   Initials:
   TeamName: Team #7: Fast & Co
   CarNumber: "007"
   CarNumberRaw: 3007
   CarClassShortName: GT3 Class
   CarClassColor: 0xffda59
   CarDesignStr: ,19,000000,F97D06
   CarIsPaceCar: 0

SplitTimeInfo:
 Sectors:
 - SectorNum: 0
   SectorStartPct: 0.000000
 - SectorNum: 1
   SectorStartPct: 0.316742
 - SectorNum: 2
   SectorStartPct: 0.684201

CarSetup:
 UpdateCount: 2
 TiresAero:
  LeftFront:
   StartingPressure: 152 kPa
...
"""


class SessionTextTests(unittest.TestCase):
    def test_reads_iracing_style_text_with_its_quirks(self):
        info = ir.parse_session_info(REAL_STYLE)
        w = info["WeekendInfo"]
        self.assertEqual(w["TrackDisplayName"], "Circuit de Spa-Francorchamps")
        self.assertEqual(w["WeekendOptions"]["TimeOfDay"], "2:00 pm")          # ':' inside a value
        self.assertEqual(w["WeekendOptions"]["Date"], "2024-05-15")             # stays text
        self.assertEqual(w["TelemetryOptions"]["TelemetryDiskFile"], "")
        sessions = info["SessionInfo"]["Sessions"]
        self.assertEqual([s["SessionNum"] for s in sessions], ["0", "2"])
        self.assertEqual(sessions[0]["ResultsPositions"], "")                   # empty, then a sibling list
        self.assertEqual(sessions[0]["ResultsFastestLap"][0]["FastestTime"], "-1.0000")
        self.assertEqual([r["CarIdx"] for r in sessions[1]["ResultsPositions"]], ["3", "1"])
        self.assertEqual(sessions[1]["ResultsNumCautionFlags"], "0")            # after the list, same item
        d = info["DriverInfo"]
        self.assertEqual(d["DriverSetupName"], "Spa\\24S2\\race.sto")
        me = d["Drivers"][1]
        self.assertEqual(me["UserName"], "Sean O'Brien")
        self.assertEqual(me["AbbrevName"], "O'Brien, S")
        self.assertEqual(me["TeamName"], "Team #7: Fast & Co")                  # '#' is not a comment
        self.assertEqual(me["CarNumber"], "007")                                # quotes off, zeros kept
        self.assertEqual(me["Initials"], "")
        self.assertEqual(me["CarDesignStr"], ",19,000000,F97D06")
        self.assertEqual(ir._num(me["CarClassColor"]), 0xffda59)
        self.assertEqual(info["SplitTimeInfo"]["Sectors"][2]["SectorStartPct"], "0.684201")
        self.assertEqual(info["CarSetup"]["TiresAero"]["LeftFront"]["StartingPressure"], "152 kPa")

    def test_only_the_sections_asked_for_are_read(self):
        info = ir.parse_session_info(REAL_STYLE, ir.SECTIONS)
        self.assertEqual(set(info), {"WeekendInfo", "SessionInfo", "DriverInfo", "SplitTimeInfo"})

    def test_the_stand_ins_own_text_reads_back(self):
        doc = session_doc([driver(0, "Pace Car", 0, pace=1), driver(7, "Test Driver", 42)])
        info = ir.parse_session_info(to_yaml(doc))
        self.assertEqual(info["DriverInfo"]["Drivers"][1]["CarNumber"], "42")
        self.assertEqual(info["DriverInfo"]["DriverTires"][1]["TireCompoundType"], "Wet")
        self.assertEqual(info["SessionInfo"]["Sessions"][1]["ResultsFastestLap"][0]["CarIdx"], "255")

    def test_three_space_indents_and_crlf_line_ends(self):
        text = "WeekendInfo:\r\n   TrackName: a b\r\n   WeekendOptions:\r\n      Skies: Partly Cloudy\r\n   TrackID: 3\r\n"
        info = ir.parse_session_info(text)
        self.assertEqual(info["WeekendInfo"], {"TrackName": "a b", "WeekendOptions": {"Skies": "Partly Cloudy"},
                                               "TrackID": "3"})

    def test_numbers_units_and_sentinels(self):
        self.assertEqual(ir._num("5.43 km"), 5.43)
        self.assertEqual(ir._num("1800.0000 sec"), 1800.0)
        self.assertIsNone(ir._num("unlimited"))
        self.assertIsNone(ir._num(""))
        self.assertEqual(ir.track_length_m({"TrackLength": "6.93 km"}), 6930.0)
        self.assertEqual(ir.track_length_m({"TrackLength": "2.50 mi"}), 2.5 * 1609.344)
        self.assertIsNone(ir.track_length_m({}))

    def test_text_encodings(self):
        raw = "---\nWeekendInfo:\n Encoding: UTF8\n TrackName: Nürburgring\n".encode("utf-8") + b"\0junk"
        self.assertIn("Nürburgring", ir.decode_session_info(raw))
        old = "---\nWeekendInfo:\n UserName: Jörg\n".encode("cp1252") + b"\x81\0"
        self.assertTrue(ir.decode_session_info(old).endswith("Jörg\n "))

    def test_track_name_and_sector_ends(self):
        self.assertEqual(ir.track_name({"TrackDisplayName": "Watkins Glen", "TrackConfigName": "Cup"}), "Watkins Glen Cup")
        self.assertEqual(ir.track_name({"TrackDisplayName": "Okayama", "TrackConfigName": ""}), "Okayama")
        three = {"SplitTimeInfo": {"Sectors": [{"SectorStartPct": "0"}, {"SectorStartPct": "0.41428"},
                                               {"SectorStartPct": "0.771016"}]}}
        self.assertEqual(ir.sector_ends(three), [0.4143, 0.771])
        seven = {"SplitTimeInfo": {"Sectors": [{"SectorStartPct": str(i / 7)} for i in range(7)]}}
        self.assertEqual(ir.sector_ends(seven), [round(2 / 7, 4), round(5 / 7, 4)])
        self.assertIsNone(ir.sector_ends({"SplitTimeInfo": {"Sectors": [{"SectorStartPct": "0"}]}}))

    def test_class_names(self):
        self.assertEqual(ir.class_name("GT3 Class"), "GT3")
        self.assertEqual(ir.class_name("GTP"), "GTP")
        self.assertEqual(ir.class_name("LMP2"), "LMP2")
        self.assertEqual(ir.class_name("", "Porsche 911 GT3 R (992)"), "GT3")
        self.assertEqual(ir.class_name("", "Mazda MX-5 Cup", "74"), "Class 74")
        self.assertEqual(ir.class_name("FIA F4"), "FIA F4")


@unittest.skipUnless(WINDOWS, "iRacing and its shared memory are Windows only")
class IracingSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = FakeIracing(f"RaceEngineerTest_iRacing_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        driver(7, "Test Driver", 42), driver(3, "A Rival", 8, cls="GTP", screen="Porsche 963",
                                                              class_id=4029)]
        self.info()
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3, PlayerTireCompound=0,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend")
        for w, wear in zip(("LF", "RF", "LR", "RR"), (0.95, 0.94, 0.97, 0.96)):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = wear + (0.01 if s != "M" else 0.0)
        self.place(7, 600.0, 3)
        self.place(3, 900.0, 3)
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)

    def info(self, **kw):
        self.game.set_info(to_yaml(session_doc(self.drivers, **kw)))

    def place(self, idx, dist, laps, speed=70.0, pit=False, surface=3, **kw):
        frac = (dist % LENGTH) / LENGTH
        self.game.set_car(idx, laps=laps, pct=frac, surface=surface, pit=pit, **kw)
        if idx == 7:
            a = 2 * math.pi * frac               # anticlockwise round a circle; heading as a compass
            self.game.values.update(LapDist=frac * LENGTH, LapDistPct=frac, Speed=speed, OnPitRoad=pit,
                                    YawNorth=math.atan2(-math.sin(a), math.cos(a)))

    def poll(self, t, **values):
        self.game.publish(SessionTime=t, **values)
        return self.src.poll()

    def car(self, snap, idx):
        return next(c for c in snap.cars if c.id == idx)

    # -- layout and reading ------------------------------------------------------
    def test_waits_when_iracing_is_not_running(self):
        src = ir.IracingSource(cache_dir=None, map_name=self.game.name + "_absent")
        with self.assertRaises(SourceNotReady) as cm:
            src.poll()
        self.assertEqual(str(cm.exception), ir.WAITING)

    def test_waits_while_the_sim_is_not_connected(self):
        self.game.status = 0
        self.game.publish()
        with self.assertRaises(SourceNotReady) as cm:
            self.src.poll()
        self.assertEqual(str(cm.exception), ir.WAITING)

    def test_refuses_a_layout_it_does_not_know(self):
        self.game.version = 3
        self.game.publish()
        with self.assertRaises(SourceNotReady) as cm:
            self.src.poll()
        self.assertIn("layout this reader expects", str(cm.exception))
        self.assertIn("SDK version 3", str(cm.exception))

    def test_refuses_a_variable_outside_its_row(self):
        struct.pack_into("<i", self.game.map, self.game.var_off + 4, self.game.buf_len)   # first variable's offset
        self.game.publish()
        with self.assertRaises(SourceNotReady) as cm:
            self.src.poll()
        self.assertIn("SessionTime", str(cm.exception))

    def test_refuses_when_a_needed_variable_is_missing(self):
        game = FakeIracing(self.game.name + "_nofuel", [v for v in VARS if v[0] != "FuelLevel"])
        self.addCleanup(game.close)
        game.publish()
        with self.assertRaises(SourceNotReady) as cm:
            ir.IracingSource(cache_dir=None, map_name=game.name).poll()
        self.assertIn("no FuelLevel", str(cm.exception))

    def test_reads_the_newest_complete_row(self):
        for t in (100.0, 101.0, 102.0, 103.0):   # four rows into three slots: the oldest is overwritten
            self.game.publish(SessionTime=t)
        frame = self.src.memory.read()
        self.assertEqual((frame.tick, frame.values.get("SessionTime")), (4, 103.0))
        self.assertEqual(frame.values.get("WeekendName"), "Test weekend")
        self.assertEqual(frame.values.get("NotAVariable", "none"), "none")
        self.assertEqual(len(frame.values.get("CarIdxLapCompleted")), 64)

    def test_a_row_being_rewritten_is_not_used(self):
        for t in (100.0, 101.0, 102.0):
            self.game.publish(SessionTime=t)
        newest = 48 + 16 * (3 % 3)
        struct.pack_into("<i", self.game.map, newest + 8, 6)    # the sim has started writing tick 6 there
        frame = self.src.memory.read()
        self.assertEqual(frame.values.get("SessionTime"), 101.0)

    def test_a_copy_torn_by_the_sim_is_read_again(self):
        self.game.publish(SessionTime=100.0)
        mem, game, calls = self.src.memory, self.game, []

        def copy(view, offset, n):
            row = view.read(offset, n)
            if not calls:                        # the sim writes a new row while the first copy is taken
                game.publish(SessionTime=200.0)
                game.publish(SessionTime=201.0)
                game.publish(SessionTime=202.0)
            calls.append(offset)
            return row
        mem._copy = copy
        frame = mem.read()
        self.assertGreater(len(calls), 1)
        self.assertNotEqual(frame.values.get("SessionTime"), 100.0)

    def test_older_sdk_without_the_begin_tick_still_reads(self):
        game = FakeIracing(self.game.name + "_old", newer_sdk=False)
        self.addCleanup(game.close)
        game.set_info(to_yaml(session_doc(self.drivers)))
        game.publish(SessionTime=7.5, PlayerCarIdx=7)
        self.assertEqual(ir.IrsdkMemory(game.name).read().values.get("SessionTime"), 7.5)

    def test_session_text_is_read_again_only_when_it_changes(self):
        self.poll(500.0)
        first = self.src.memory.info
        self.poll(501.0)
        self.assertIs(self.src.memory.info, first)
        self.drivers[1]["UserName"] = "Renamed"
        self.info()
        s = self.poll(502.0)
        self.assertEqual(self.car(s, 7).driver, "Renamed")

    def test_no_new_row_gives_the_same_snapshot_then_says_data_stopped(self):
        s = self.poll(500.0)
        self.assertIs(self.src.poll(), s)
        self.src.stale_after_s = -1.0
        with self.assertRaises(SourceNotReady) as cm:
            self.src.poll()
        self.assertEqual(str(cm.exception), ir.STALLED)

    # -- the snapshot --------------------------------------------------------------
    def test_the_players_car_model_and_tank_are_given_and_never_a_persons_name(self):
        # For the car book (datarun.py): the car's screen name, which is the model, and the tank.
        s = self.poll(500.0)
        self.assertEqual(s.extra["car"], "Porsche 911 GT3 R (992)")
        self.assertAlmostEqual(s.extra["capacity_l"], 100.0)
        self.assertAlmostEqual(s.extra["capacity_l"], s.fuel_capacity_l)
        self.assertNotIn("Test Driver", str(s.extra["car"]))

    def test_snapshot_fields(self):
        self.game.set_car(7, last=101.25, best=100.5, pos=2)
        self.game.set_car(3, last=-1.0, best=0.0, pos=1)
        s = self.poll(500.0)
        self.assertEqual((s.track_name, s.track_length_m, s.player_id), ("Test Ring", LENGTH, 7))
        self.assertAlmostEqual(s.elapsed_s, 500.0)
        self.assertAlmostEqual(s.time_left_s, 3100.0)
        self.assertEqual((s.flag, s.yellow_sectors, s.finished), ("green", [False, False, False], False))
        self.assertAlmostEqual(s.fuel_l, 60.0)
        self.assertAlmostEqual(s.fuel_capacity_l, 100.0)
        self.assertIsNone(s.energy_pct)
        self.assertEqual([round(t, 3) for t in s.tyre_tread_pct], [95.0, 94.0, 97.0, 96.0])
        self.assertEqual(s.tyre_compound, "Hard")
        self.assertEqual(s.extra["session"], 10)
        self.assertEqual(s.extra["sector_ends"], [0.3, 0.7])
        self.assertEqual((s.extra["max_laps"], s.extra["player_finished"], s.extra["full_course_yellow"]),
                         (None, False, False))
        self.assertAlmostEqual(s.extra["clock_left_s"], 3100.0)
        self.assertIsNone(s.extra["new_tyres_left"])
        self.assertEqual(sorted(c.id for c in s.cars), [3, 7])                  # no pace car
        me, rival = self.car(s, 7), self.car(s, 3)
        self.assertEqual((me.number, me.driver, me.cls, me.laps, me.in_pit), ("42", "Test Driver", "GT3", 3, False))
        self.assertAlmostEqual(me.lap_frac, 0.1, places=5)
        self.assertAlmostEqual(me.speed_kph, 252.0, places=3)
        self.assertEqual((me.last_lap_s, me.best_lap_s, me.pit_stops), (101.25, 100.5, 0))
        self.assertEqual((rival.number, rival.cls, rival.last_lap_s, rival.best_lap_s), ("8", "GTP", None, None))
        self.assertEqual((rival.place, me.place), (1, 2))                       # further round the same lap
        self.assertEqual((me.x, me.y), (0.0, 0.0))                              # no map yet

    def test_team_race_names_the_team_and_capacity_follows_the_series_limit(self):
        self.info(team=1, fuel_max="120.000", fuel_pct="0.450")
        s = self.poll(500.0)
        self.assertEqual(self.car(s, 7).driver, "Team #7: Fast & Co")
        self.assertAlmostEqual(s.fuel_capacity_l, 54.0)

    def test_team_race_says_who_is_driving_the_team_car(self):
        # The car carries the team's name, so the driver in it now (for driver swaps) comes apart.
        self.info(team=1)
        s = self.poll(500.0)
        self.assertEqual((s.extra["driver_name"], s.extra["team_racing"]), ("Test Driver", True))
        self.info(team=0)
        s = self.poll(501.0)
        self.assertEqual((s.extra["driver_name"], s.extra["team_racing"]), ("Test Driver", False))

    def test_waits_for_the_player_car(self):
        self.game.set_car(7, laps=-1, pct=-1.0, surface=-1)
        with self.assertRaises(SourceNotReady) as cm:
            self.poll(500.0)
        self.assertEqual(str(cm.exception), ir.NO_CAR)
        self.drivers[1]["IsSpectator"] = 1
        self.info()
        self.place(7, 600.0, 3)
        with self.assertRaises(SourceNotReady) as cm:
            self.poll(501.0)
        self.assertEqual(str(cm.exception), ir.NO_CAR)

    def test_waits_for_a_session(self):
        self.game.set_info("---\nWeekendInfo:\n TrackName: x\n...\n")
        with self.assertRaises(SourceNotReady) as cm:
            self.poll(500.0)
        self.assertEqual(str(cm.exception), ir.NO_SESSION)

    def test_cars_not_in_the_world_and_spectators_are_left_out(self):
        self.drivers.append(driver(5, "In The Garage", 55))
        self.drivers.append(driver(6, "Watching", 66, spectator=1))
        self.info()
        self.game.set_car(6, laps=0, pct=0.5, surface=3)
        s = self.poll(500.0)
        self.assertEqual(sorted(c.id for c in s.cars), [3, 7])
        # A car that has raced and then goes to the garage stays, in the pits, with its laps.
        self.place(5, 300.0, 2)
        self.poll(501.0)
        self.game.set_car(5, laps=-1, pct=-1.0, surface=-1)
        s = self.poll(502.0)
        gone = self.car(s, 5)
        self.assertEqual((gone.laps, gone.in_pit, gone.speed_kph, gone.place), (2, True, 0.0, 3))

    def test_lap_time_sentinels_and_negative_positions(self):
        self.game.set_car(3, laps=-1, pct=-1.0, surface=-1)
        s = self.poll(500.0)
        self.assertNotIn(3, [c.id for c in s.cars])
        self.game.set_car(3, laps=-1, pct=0.98, surface=3)                       # on the grid, before the line
        s = self.poll(501.0)
        rival = self.car(s, 3)
        self.assertEqual((rival.laps, rival.lap_frac), (0, 0.0))

    def test_unlimited_time_and_laps_and_a_clock_run_out(self):
        s = self.poll(500.0, SessionTimeRemain=ir.UNLIMITED_TIME, SessionLapsTotal=ir.UNLIMITED_LAPS)
        self.assertEqual((s.time_left_s, s.extra["clock_left_s"], s.extra["max_laps"]), (0.0, None, None))
        s = self.poll(501.0, SessionTimeRemain=-5.59)
        self.assertEqual((s.time_left_s, s.extra["clock_left_s"]), (0.0, None))

    def test_lap_limited_race_estimates_time_left(self):
        self.info(laps="10", time="unlimited")
        self.game.set_car(3, best=100.0)
        self.game.set_car(7, best=110.0)
        self.place(3, 3000.0, 4)
        s = self.poll(500.0, SessionTimeRemain=ir.UNLIMITED_TIME, SessionLapsTotal=10)
        self.assertAlmostEqual(s.time_left_s, 550.0, places=3)
        self.assertEqual((s.extra["max_laps"], s.extra["clock_left_s"]), (10, None))
        state = Engineer(log_dir=None).update(s)
        self.assertEqual(state["player"]["race_laps"], 9)        # the leader is a lap and a half up the road

    def test_full_course_caution_and_local_yellow(self):
        s = self.poll(500.0, SessionFlags=ir.FLAG_YELLOW | 0x4)
        self.assertEqual((s.flag, s.yellow_sectors, s.extra["full_course_yellow"]), ("green", [True, False, False], False))
        self.place(7, 3000.0, 3)
        s = self.poll(501.0, SessionFlags=ir.FLAG_YELLOW_WAVING)
        self.assertEqual(s.yellow_sectors, [False, True, False])
        for bit in (ir.FLAG_CAUTION, ir.FLAG_CAUTION_WAVING):
            s = self.poll(502.0, SessionFlags=bit | ir.FLAG_YELLOW)
            self.assertEqual((s.flag, s.yellow_sectors, s.extra["full_course_yellow"]), ("yellow", [True] * 3, True))

    def test_chequered_flag_and_the_players_finish(self):
        self.place(3, LENGTH - 50.0, 9)
        self.place(7, 5400.0, 9)
        self.poll(3640.0, SessionTimeRemain=0.0)
        self.place(3, 50.0, 10)                  # the leader has just crossed the line under the flag
        self.place(7, 5500.0, 9)
        s = self.poll(3650.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=-50.0)
        self.assertEqual((s.finished, s.flag, s.extra["player_finished"]), (True, "finish", False))
        self.assertEqual(self.car(s, 3).place, 1)
        self.place(7, 60.0, 10)
        s = self.poll(3660.0)
        self.assertTrue(s.extra["player_finished"])
        self.place(3, 500.0, 10, pit=True)       # the winner pits on the slowing-down lap: still the winner
        self.place(7, 900.0, 10)
        s = self.poll(3700.0)
        self.assertEqual((self.car(s, 3).place, self.car(s, 7).place), (1, 2))

    def test_the_chequered_flag_at_the_players_finish(self):
        # state["chequered"] (engineer.py): at the player's own crossing, not the leader's.
        eng = Engineer(log_dir=None)
        self.place(3, LENGTH - 50.0, 9)
        self.place(7, 5400.0, 9)
        self.assertIsNone(eng.update(self.poll(3640.0, SessionTimeRemain=0.0))["chequered"])
        self.place(3, 50.0, 10)                  # the leader crosses the line under the flag
        self.place(7, 5500.0, 9)
        st = eng.update(self.poll(3650.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=-50.0))
        self.assertTrue(st["session"]["finished"])
        self.assertIsNone(st["chequered"])
        self.place(7, 60.0, 10)                  # now the player
        st = eng.update(self.poll(3660.0))
        self.assertTrue(st["player"]["finished"])
        cid = st["chequered"]["id"]
        self.place(7, 300.0, 10)
        self.assertEqual(eng.update(self.poll(3662.0))["chequered"]["id"], cid)   # once: the same finish

    def test_no_chequered_flag_for_a_car_that_never_crosses_the_line(self):
        # Retired, parked or in the garage when the leader takes the flag: at the cool-down iRacing
        # calls every car finished, and that is not the player's finish (extra["player_took_flag"]).
        eng = Engineer(log_dir=None)
        self.place(3, LENGTH - 50.0, 9)
        self.place(7, 5400.0, 8)
        s = self.poll(3640.0, SessionTimeRemain=0.0)
        self.assertIsNone(s.extra["player_took_flag"])                         # no flag yet: not said
        self.assertIsNone(eng.update(s)["chequered"])
        self.place(3, 50.0, 10)                  # the leader crosses the line under the flag
        s = self.poll(3650.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=-50.0)
        self.assertIs(s.extra["player_took_flag"], False)
        self.assertIsNone(eng.update(s)["chequered"])
        s = self.poll(3760.0, SessionState=ir.STATE_COOLDOWN)                  # the player never crosses
        self.assertEqual((s.extra["player_finished"], s.extra["player_took_flag"]), (True, False))
        st = eng.update(s)
        self.assertTrue(st["player"]["finished"])
        self.assertFalse(eng._final["early"])                                  # not caught as stopped early
        self.assertIsNone(st["chequered"])

    def test_the_player_over_the_line_is_said_to_have_taken_the_flag(self):
        self.place(7, 5400.0, 9)
        self.poll(3640.0, SessionTimeRemain=0.0)
        self.place(7, 5500.0, 9)
        self.assertIs(self.poll(3650.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED).extra["player_took_flag"], False)
        self.place(7, 60.0, 10)
        self.assertIs(self.poll(3660.0).extra["player_took_flag"], True)
        self.assertIs(self.poll(3760.0, SessionState=ir.STATE_COOLDOWN).extra["player_took_flag"], True)
        # Outside a race: not said at all.
        self.info(session_type="Practice")
        src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        self.game.publish(SessionTime=3770.0)
        self.assertIsNone(src.poll().extra["player_took_flag"])

    def test_no_chequered_flag_for_a_finish_before_the_app_started(self):
        # The app and the reader start with the flag out and the player already over the line: the
        # game calls the car finished only at the cool-down, and that is not a finish seen happen.
        self.place(3, 900.0, 10)
        self.place(7, 300.0, 10)
        src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        eng = Engineer(log_dir=None)
        self.game.publish(SessionTime=3700.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=-100.0)
        self.assertIsNone(eng.update(src.poll())["chequered"])
        self.game.publish(SessionTime=3760.0, SessionState=ir.STATE_COOLDOWN)
        st = eng.update(src.poll())
        self.assertTrue(st["player"]["finished"])
        self.assertIsNone(st["chequered"])

    def test_no_chequered_flag_outside_a_race(self):
        self.info(session_type="Practice")
        src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        eng = Engineer(log_dir=None)
        self.place(7, 5400.0, 9)
        self.game.publish(SessionTime=3640.0, SessionTimeRemain=10.0)
        eng.update(src.poll())
        self.place(7, 60.0, 10)
        self.game.publish(SessionTime=3660.0, SessionState=5, SessionFlags=ir.FLAG_CHECKERED, SessionTimeRemain=-10.0)
        st = eng.update(src.poll())
        self.assertEqual(st["session"]["kind"], "Practice")
        self.assertFalse(st["session"]["finished"])  # over the line as the flag came out: that update still counts
        self.place(7, 300.0, 10)
        self.game.publish(SessionTime=3662.0)
        st = eng.update(src.poll())
        self.assertTrue(st["session"]["finished"])
        self.assertIsNone(st["chequered"])

    def test_before_the_green_and_in_practice_places_are_iracings_own(self):
        self.info(session_type="Practice")
        self.game.values["SessionNum"] = 0
        self.game.set_car(7, pos=1)
        self.game.set_car(3, pos=0)              # no time yet
        s = self.poll(500.0)
        self.assertEqual((self.car(s, 7).place, self.car(s, 3).place), (1, 2))
        self.assertEqual(s.extra["session"], 1)
        self.assertFalse(s.extra["no_racing"])

    def test_no_racing_until_after_the_green(self):
        s = self.poll(30.0, SessionState=3)      # parade laps
        self.assertTrue(s.extra["no_racing"])
        s = self.poll(40.0, SessionState=4)
        self.assertTrue(s.extra["no_racing"])
        s = self.poll(56.0)
        self.assertFalse(s.extra["no_racing"])

    def test_a_replay_is_not_live(self):
        self.poll(500.0)
        first = self.src.session_id
        with self.assertRaises(SourceNotReady) as cm:
            self.poll(200.0, IsReplayPlaying=True)
        self.assertEqual(str(cm.exception), ir.REPLAY)
        s = self.poll(501.0, IsReplayPlaying=False)   # back to live: the same session
        self.assertEqual(self.src.session_id, first)
        self.assertAlmostEqual(s.elapsed_s, 501.0)
        self.info(sim_mode="replay")
        with self.assertRaises(SourceNotReady) as cm:
            self.poll(502.0)
        self.assertEqual(str(cm.exception), ir.REPLAY)

    def test_new_session_gets_a_new_id(self):
        self.poll(500.0)
        first = self.src.session_id
        self.poll(501.0)
        self.assertEqual(self.src.session_id, first)
        self.poll(5.0)                           # the clock went back: a restart
        second = self.src.session_id
        self.assertNotEqual(second, first)
        self.poll(6.0, SessionUniqueID=2)
        third = self.src.session_id
        self.assertNotEqual(third, second)
        self.info(session_type="Practice")
        self.poll(7.0, SessionNum=0)
        self.assertNotEqual(self.src.session_id, third)

    def test_lap_count_and_lap_time_arriving_late(self):
        self.game.set_car(7, last=100.0)
        self.place(7, LENGTH - 70.0, 3)
        self.poll(1000.0)
        self.place(7, 70.0, 4)                   # over the line; the game's lap time is not there yet
        s = self.poll(1002.0)
        me = self.car(s, 7)
        self.assertEqual(me.laps, 4)
        self.assertAlmostEqual(me.lap_start_s, 1001.0, places=4)
        self.assertIsNone(me.last_lap_s)         # the lap before was not seen from its start
        self.game.set_car(7, last=101.5)
        s = self.poll(1002.2)
        self.assertEqual(self.car(s, 7).last_lap_s, 101.5)

    def drive(self, t, start, metres, laps, step=14.0, dt=0.2, others=True):
        """The player goes `metres` round at 70 m/s; the rival half a lap away. Returns (t, last snapshot)."""
        snap, dist = None, start
        while dist < start + metres:
            lap = laps + int(dist // LENGTH)
            self.place(7, dist, lap)
            if others:
                self.place(3, dist + LENGTH / 2, laps + int((dist + LENGTH / 2) // LENGTH))
            snap = self.poll(t)
            dist += step
            t += dt
        return t, snap

    def test_own_lap_and_sector_times_add_up(self):
        t, _ = self.drive(1000.0, LENGTH - 140.0, 200.0, 3)      # over the line once
        t, s = self.drive(t, LENGTH + 70.0, LENGTH, 3)            # a whole lap and over the line again
        me, rival = self.car(s, 7), self.car(s, 3)
        self.assertEqual(me.laps, 5)
        self.assertAlmostEqual(rival.speed_kph, 252.0, delta=1.0)  # from how fast its lap distance grows
        self.assertIsNone(rival.last_sectors)                     # the player's sectors only
        lap = LENGTH / 70.0
        self.assertAlmostEqual(me.last_lap_s, lap, delta=0.01)    # the reader's own until the game's comes
        s1, s2, s3 = me.last_sectors
        self.assertAlmostEqual(s1, 0.3 * lap, delta=0.01)
        self.assertAlmostEqual(s2, 0.4 * lap, delta=0.01)
        self.assertAlmostEqual(s1 + s2 + s3, me.last_lap_s, places=6)
        self.game.set_car(7, last=85.9)
        s = self.poll(t)
        me = self.car(s, 7)
        self.assertAlmostEqual(me.last_lap_s, 85.9, places=5)     # the game's own (a 4-byte float)
        self.assertAlmostEqual(sum(me.last_sectors), me.last_lap_s, places=6)

    def test_a_lap_off_the_track_does_not_count_for_pace(self):
        # iRacing gives no flag for it: the reader infers it from PlayerTrackSurface (OffTrack, 0).
        t, _ = self.drive(1000.0, LENGTH - 140.0, 200.0, 3)      # over the line: lap 5 begins
        t, s = self.drive(t, LENGTH + 70.0, 2000.0, 3)
        self.assertEqual((self.car(s, 7).laps, self.car(s, 7).lap_counts, self.car(s, 7).last_lap_counts),
                         (4, None, None))
        self.game.values["PlayerTrackSurface"] = ir.SURF_OFF_TRACK
        t, s = self.drive(t, LENGTH + 2070.0, 28.0, 3)          # two updates with all four wheels off
        self.assertIs(self.car(s, 7).lap_counts, False)
        self.game.values["PlayerTrackSurface"] = ir.SURF_ON_TRACK
        t, s = self.drive(t, LENGTH + 2100.0, 500.0, 3)
        self.assertIs(self.car(s, 7).lap_counts, False)         # back on: the lap is still off
        t, s = self.drive(t, LENGTH + 2600.0, LENGTH - 2550.0, 3)   # over the line
        me = self.car(s, 7)
        self.assertEqual((me.laps, me.lap_counts, me.last_lap_counts), (5, None, False))
        t, s = self.drive(t, 2 * LENGTH + 50.0, LENGTH, 3)        # a whole lap on the track
        me = self.car(s, 7)
        self.assertEqual((me.laps, me.last_lap_counts), (6, None))
        # In the pit lane an off reading is not judged (a pit lap is no pace lap anyway).
        self.game.values["PlayerTrackSurface"] = ir.SURF_OFF_TRACK
        self.place(7, 3 * LENGTH + 100.0, 6, pit=True)
        s = self.poll(t + 1.0)
        self.assertIsNone(self.car(s, 7).lap_counts)

    def test_another_cars_lap_off_the_track_needs_two_readings(self):
        # Its position comes over the network: one odd reading is not an off, two in a row are.
        t = 1000.0
        self.place(3, 900.0, 3)
        self.poll(t)
        self.place(3, 1000.0, 3, surface=ir.SURF_OFF_TRACK)
        s = self.poll(t + 0.2)
        self.place(3, 1100.0, 3)
        s = self.poll(t + 0.4)
        self.assertIsNone(self.car(s, 3).lap_counts)
        for k, dist in enumerate((1200.0, 1300.0)):
            self.place(3, dist, 3, surface=ir.SURF_OFF_TRACK)
            s = self.poll(t + 0.6 + 0.2 * k)
        self.assertIs(self.car(s, 3).lap_counts, False)
        self.place(3, 50.0, 4)                                    # over the line
        s = self.poll(t + 2.0)
        self.assertEqual((self.car(s, 3).lap_counts, self.car(s, 3).last_lap_counts), (None, False))

    def test_est_time_gives_each_cars_share_of_the_lap(self):
        self.place(7, 0.32 * LENGTH, 3)
        self.place(3, 0.15 * LENGTH, 3)
        s = self.poll(1000.0)
        self.assertIsNone(self.car(s, 7).est_frac)                # not published (-1): none
        est = self.game.values["CarIdxEstTime"]
        est[7], est[3] = 33.0, 16.5                               # of a 110 s class lap (CarClassEstLapTime)
        s = self.poll(1000.2)
        self.assertAlmostEqual(self.car(s, 7).est_frac, 0.3, places=4)
        self.assertAlmostEqual(self.car(s, 3).est_frac, 0.15, places=4)
        est[3] = 100.0                                            # 91% of the lap's time at 15% of its distance
        s = self.poll(1000.4)
        self.assertIsNone(self.car(s, 3).est_frac)
        est[3] = 200.0                                            # more than a lap
        self.assertIsNone(self.car(self.poll(1000.6), 3).est_frac)
        self.assertIsNone(ir.est_fraction(33.0, None, 0.3))       # no class lap
        self.assertIsNone(ir.est_fraction(33.0, 110.0, 0.3, in_world=False))
        self.assertAlmostEqual(ir.est_fraction(111.0, 110.0, 0.99), 0.9999)   # a little over: at the line

    def roll(self, t, dist, until, step=14.0, dt=0.2):
        """The player alone at 70 m/s from `dist` (metres since the start of lap 4) to `until`.
        Returns (t, dist, last snapshot): pass them on to carry on from there."""
        snap = None
        while dist < until:
            self.place(7, dist, 3 + int(dist // LENGTH))
            snap = self.poll(t)
            dist += step
            t += dt
        return t, dist, snap

    def test_sectors_of_the_lap_in_progress_as_each_is_done(self):
        # The split points are at 30% and 70% of the lap; the car runs at 70 m/s.
        lap = LENGTH / 70.0
        t, d, s = self.roll(1000.0, LENGTH - 140.0, LENGTH + 100.0)   # over the line: the lap is timed
        me = self.car(s, 7)
        start = me.lap_start_s
        self.assertEqual(me.laps, 4)
        self.assertIsNone(me.cur_sectors)                         # nothing done yet on this lap
        t, d, s = self.roll(t, d, LENGTH * 1.3 + 20.0)
        me = self.car(s, 7)
        self.assertEqual(len(me.cur_sectors), 1)
        self.assertAlmostEqual(me.cur_sectors[0], 0.3 * lap, delta=0.01)
        t, d, s = self.roll(t, d, LENGTH * 1.7 + 20.0)
        me = self.car(s, 7)
        self.assertEqual(len(me.cur_sectors), 2)
        self.assertAlmostEqual(me.cur_sectors[1], 0.4 * lap, delta=0.01)
        self.assertLessEqual(sum(me.cur_sectors), s.elapsed_s - start)
        done = me.cur_sectors
        t, d, s = self.roll(t, d, LENGTH * 2 + 100.0)             # over the line
        me = self.car(s, 7)
        self.assertEqual(me.laps, 5)
        self.assertIsNone(me.cur_sectors)                         # a new lap: none done yet
        self.assertEqual(me.last_sectors[:2], done)               # the same times, with sector 3 now
        self.assertAlmostEqual(me.last_sectors[2], 0.3 * lap, delta=0.01)

    def test_a_missed_sample_over_a_split_point_is_timed_between_the_two(self):
        t, d, s = self.roll(1000.0, LENGTH - 140.0, LENGTH + 0.25 * LENGTH)
        start = self.car(s, 7).lap_start_s
        self.assertIsNone(self.car(s, 7).cur_sectors)
        last_seen, where = t - 0.2, d - 14.0
        self.place(7, 1.45 * LENGTH, 4)                           # some 17 s of samples lost
        s = self.poll(last_seen + (1.45 * LENGTH - where) / 70.0)
        self.assertAlmostEqual(self.car(s, 7).cur_sectors[0], 0.3 * LENGTH / 70.0, delta=0.01)
        self.assertAlmostEqual(start + self.car(s, 7).cur_sectors[0], last_seen + (1.3 * LENGTH - where) / 70.0,
                               delta=0.01)

    def test_a_missed_sample_over_the_line_and_a_split_point(self):
        # Last seen just before the line, next seen past the first split point on the new lap:
        # the crossing of the line and of the split are both placed between the two samples.
        t, d, s = self.roll(1000.0, LENGTH - 140.0, 2 * LENGTH - 70.0)   # all of lap 5 but the last second
        last_seen = t - 0.2
        self.assertEqual(self.car(s, 7).laps, 4)
        self.place(7, 2.35 * LENGTH, 5)                           # 31 s later: past the first split
        s = self.poll(last_seen + (2.35 * LENGTH - (d - 14.0)) / 70.0)
        me = self.car(s, 7)
        self.assertEqual(me.laps, 5)
        self.assertAlmostEqual(me.lap_start_s, last_seen + (2 * LENGTH - (d - 14.0)) / 70.0, delta=0.01)
        self.assertAlmostEqual(me.cur_sectors[0], 0.3 * LENGTH / 70.0, delta=0.01)
        self.assertAlmostEqual(me.last_lap_s, LENGTH / 70.0, delta=0.01)

    def test_lap_count_up_before_the_position_wraps_times_no_splits(self):
        # The count goes up while LapDistPct still reads just short of the line, for two samples:
        # the car is at the start of the new lap, and no split point is passed between them.
        t, d, s = self.roll(1000.0, LENGTH - 140.0, 2 * LENGTH - 50.0)   # lap 4 timed, nearly done
        self.assertEqual(self.car(s, 7).laps, 4)
        for pct in (0.995, 0.998):
            self.place(7, (1 + pct) * LENGTH, 5)
            s = self.poll(t)
            t += 0.2
            me = self.car(s, 7)
            self.assertEqual(me.laps, 5)
            self.assertLess(me.lap_frac, 0.5)
            self.assertIsNone(me.cur_sectors)
        t, d, s = self.roll(t, 2 * LENGTH + 14.0, 3 * LENGTH + 100.0)   # over the line, then all of lap 6
        me = self.car(s, 7)
        self.assertEqual(me.laps, 6)
        lap = LENGTH / 70.0
        self.assertAlmostEqual(me.last_lap_s, lap, delta=0.5)             # the lap is still timed
        self.assertAlmostEqual(me.last_sectors[1], 0.4 * lap, delta=0.01)

    def test_pit_stops_are_counted_on_the_way_in(self):
        self.poll(500.0)
        self.place(3, 950.0, 3, pit=True)
        s = self.poll(501.0)
        self.assertEqual((self.car(s, 3).pit_stops, self.car(s, 3).in_pit), (1, True))
        self.place(3, 960.0, 3, pit=True, surface=1, speed=0.0)
        self.poll(502.0)
        self.place(3, 1000.0, 3, pit=False)
        s = self.poll(503.0)
        self.assertEqual((self.car(s, 3).pit_stops, self.car(s, 3).in_pit), (1, False))
        self.place(3, 1100.0, 3, pit=True)
        self.assertEqual(self.car(self.poll(504.0), 3).pit_stops, 2)

    def test_tread_and_tyres_left(self):
        for w in ("LF", "RF", "LR", "RR"):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = 0.0
        self.assertIsNone(self.poll(500.0).tyre_tread_pct)        # nothing measured yet
        self.game.values.update(LFwearL=0.80, LFwearM=0.70, LFwearR=0.75, RFwearL=0.9, RFwearM=0.9, RFwearR=0.9,
                                LRwearL=1.0, LRwearM=1.0, LRwearR=1.0, RRwearL=0.5, RRwearM=0.6, RRwearR=0.6,
                                LFTiresAvailable=6, RFTiresAvailable=5, LRTiresAvailable=7, RRTiresAvailable=7)
        s = self.poll(501.0)
        self.assertEqual([round(x, 3) for x in s.tyre_tread_pct], [70.0, 90.0, 100.0, 50.0])
        self.assertEqual(s.extra["new_tyres_left"], 20)
        self.game.values.update(LFTiresAvailable=255, TireSetsAvailable=3)
        self.assertIsNone(self.poll(502.0).extra["new_tyres_left"])

    def test_flat_tread_between_stops_gives_no_wear_rate_not_a_wrong_one(self):
        # iRacing measures wear in the pit stall only: tread stays put for lap after lap. The
        # tyre tracker must then give no rate at all (so no tyre warning), never a made-up one.
        tyres = TyreTracker(allocation_sets=4)
        for lap in range(3, 12):
            for k in range(20):
                tyres.update(lap, k / 20, [95.0, 94.0, 97.0, 96.0], in_pit=False)
        self.assertEqual(tyres.per_lap, [None] * 4)
        self.assertIsNone(tyres.worst())
        for k in range(10):                                       # the stop: measured, then a new set
            tyres.update(12, 0.98, [60.0, 58.0, 70.0, 68.0], in_pit=True)
        tyres.update(12, 0.99, [100.0] * 4, in_pit=True)
        for lap in range(13, 20):
            for k in range(20):
                tyres.update(lap, k / 20, [100.0] * 4, in_pit=False)
        self.assertEqual(tyres.per_lap, [None] * 4)
        self.assertEqual(tyres.sets_used, 2)
        self.assertEqual(tyres.state()["failed"], [])

    def test_records_the_map_from_the_players_lap_then_reuses_it(self):
        t, _ = self.drive(100.0, LENGTH - 300.0, 400.0, 2)
        self.assertFalse(self.src.track_extra()["complete"])
        self.assertEqual(self.src.track_outline(), [])
        rev = self.src.outline_rev
        t, s = self.drive(t, 100.0, LENGTH - 100.0, 3)            # the whole lap: drawn a while after the line
        self.assertFalse(self.src.track_extra()["complete"])
        t, s = self.drive(t, LENGTH, 14.0 * 5 * (ir.MAP_PIT_MARGIN_S + 1.0), 3)
        extra = self.src.track_extra()
        self.assertTrue(extra["complete"])
        self.assertGreater(self.src.outline_rev, rev)
        self.assertEqual(extra["sector_ends"], [0.3, 0.7])
        rows = self.src.track_outline()
        self.assertEqual(len(rows), 500)
        self.assertEqual(rows, sorted(rows, key=lambda r: r[2]))
        # Dead reckoned from the line: the circle comes out round, the line at the origin, centre (-R, 0).
        for x, y, frac in rows[::20]:
            self.assertAlmostEqual(math.hypot(x + RADIUS, y), RADIUS, delta=3.0)
            a = 2 * math.pi * frac
            self.assertAlmostEqual(x, RADIUS * math.cos(a) - RADIUS, delta=4.0)
            self.assertAlmostEqual(y, RADIUS * math.sin(a), delta=4.0)
        rival = self.car(self.poll(t), 3)                         # every car is drawn on the map
        a = 2 * math.pi * rival.lap_frac
        self.assertAlmostEqual(rival.x, RADIUS * math.cos(a) - RADIUS, delta=4.0)
        saved = json.loads((Path(self.tmp.name) / "iracing-test-ring.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["name"], saved["length_m"], saved["sector_ends"]), ("Test Ring", LENGTH, [0.3, 0.7]))
        self.assertEqual(len(saved["outline"]), len(rows))
        again = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        again.poll()
        self.assertTrue(again.track_extra()["complete"])          # the map is there at once next time
        self.assertEqual(again.track_outline(), rows)

    def test_a_lap_with_a_trip_through_the_pits_does_not_make_the_map(self):
        t, _ = self.drive(100.0, LENGTH - 300.0, 400.0, 2)
        t, _ = self.drive(t, 100.0, 2000.0, 3)
        self.place(7, 2200.0, 3, pit=True)
        self.poll(t)
        t, _ = self.drive(t + 0.2, 2300.0, LENGTH - 2200.0, 3)
        self.assertFalse(self.src.track_extra()["complete"])

    PIT_OFFSET = 40.0                                             # the pit lane and its roads: 40 m inside the track

    def gps_session(self, clean_laps, cache_dir, laps0=0):
        """The player out of the pit stall (0.90 of the lap) and down pit road (to 0.96), along the pit exit
        road over the line (off pit road, on the track surface, still 40 m off the racing line) and onto the
        track at 0.10; `clean_laps` whole laps; then onto the pit entry road at 0.93, over the line, onto
        pit road at 0.03 and stopped. `laps0` laps done before it (above 0: a stop in mid-session, so the
        out-lap's crossing of the line is seen). Positions from Lat/Lon. Returns the reader."""
        game = FakeIracing(self.game.name + f"_pits{clean_laps}_{laps0}", VARS + [("Lat", 5, 1), ("Lon", 5, 1)])
        self.addCleanup(game.close)
        game.set_info(to_yaml(session_doc(self.drivers)))
        game.values.update(self.game.values)
        src = ir.IracingSource(cache_dir=cache_dir, map_name=game.name)
        lat0, lon0, t = 50.0, 6.0, 10.0

        def at(dist, offset, speed, pit=False, stall=False):
            nonlocal t
            frac = (dist % LENGTH) / LENGTH
            a = 2 * math.pi * frac
            x, y = (RADIUS - offset) * math.cos(a), (RADIUS - offset) * math.sin(a)
            game.set_car(7, laps=laps0 + int(dist // LENGTH), pct=frac, surface=1 if stall else 3, pit=pit)
            game.publish(SessionTime=t, LapDist=frac * LENGTH, LapDistPct=frac, YawNorth=0.0, Speed=speed,
                         OnPitRoad=pit, PlayerTrackSurface=1 if stall else 3,
                         Lat=lat0 + math.degrees(y / ir.EARTH_R),
                         Lon=lon0 + math.degrees(x / (ir.EARTH_R * math.cos(math.radians(lat0)))))
            src.poll()
            t += 0.2

        dist = 0.90 * LENGTH
        for _ in range(10):
            at(dist, self.PIT_OFFSET, 0.0, pit=True, stall=True)
        while dist < 0.96 * LENGTH:
            at(dist, self.PIT_OFFSET, 16.0, pit=True)
            dist += 3.2
        join, end = (1.08 * LENGTH, 1.10 * LENGTH), (clean_laps + 1.93) * LENGTH
        while dist < end:
            off = self.PIT_OFFSET if dist < join[0] else self.PIT_OFFSET * max(0.0, join[1] - dist) / (join[1] - join[0])
            at(dist, off, 50.0)
            dist += 10.0
        lane, stop = end + 0.10 * LENGTH, end + 0.13 * LENGTH
        while dist < stop:
            pit = dist >= lane
            at(dist, self.PIT_OFFSET * min(1.0, (dist - end) / (0.02 * LENGTH)), 16.0 if pit else 50.0, pit=pit)
            dist += 3.2 if pit else 10.0
        for _ in range(200):
            at(stop, self.PIT_OFFSET, 0.0, pit=True)
        return src

    def assert_on_the_racing_line(self, rows):
        self.assertTrue(rows)
        for x, y, frac in rows:                                   # the line at the origin, centre (-R, 0)
            self.assertAlmostEqual(math.hypot(x + RADIUS, y), RADIUS, delta=1.0, msg=f"a point off the track at {frac}")

    def test_the_map_never_takes_the_pit_exit_or_entry_road(self):
        # The lap begun on the pit exit road just after leaving pit road, and the lap that ran onto the pit
        # entry road before the line: neither is drawn, though each was off pit road at the line.
        src = self.gps_session(1, None)
        self.assertFalse(src.track_extra()["complete"])
        self.assertEqual(src.track_outline(), [])
        src = self.gps_session(1, None, laps0=5)                 # a stop in mid-session: the out-lap seen whole
        self.assertFalse(src.track_extra()["complete"])
        self.assertEqual(src.track_outline(), [])
        src = self.gps_session(2, self.tmp.name)                 # one whole lap clear of the pits: drawn
        self.assertTrue(src.track_extra()["complete"])
        self.assert_on_the_racing_line(src.track_outline())
        saved = json.loads((Path(self.tmp.name) / "iracing-test-ring.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["outline_v"], ir.OUTLINE_V)

    def test_an_old_map_is_shown_until_a_clean_lap_draws_it_again(self):
        old = [[round(RADIUS * math.cos(2 * math.pi * i / 100) - RADIUS - (self.PIT_OFFSET if i < 5 else 0.0), 1),
                round(RADIUS * math.sin(2 * math.pi * i / 100), 1), round(i / 100, 4)] for i in range(100)]
        lane = {"entry_frac": [0.93], "note": "kept"}
        f = Path(self.tmp.name) / "iracing-test-ring.json"
        f.write_text(json.dumps({"name": "Test Ring", "length_m": LENGTH, "sector_ends": [0.3, 0.7],
                                 "outline": old, "pit_lane": lane}), encoding="utf-8")
        self.poll(100.0)
        self.assertTrue(self.src.track_extra()["complete"])      # shown meanwhile
        self.assertEqual(self.src.track_outline(), old)
        self.assertTrue(self.src._outline.redrawing)
        src = self.gps_session(2, self.tmp.name)
        self.assertFalse(src._outline.redrawing)
        rows = src.track_outline()
        self.assertEqual(len(rows), 500)
        self.assert_on_the_racing_line(rows)
        saved = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual((saved["outline_v"], saved["pit_lane"], len(saved["outline"])), (ir.OUTLINE_V, lane, 500))
        again = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)
        self.game.publish(SessionTime=200.0)
        again.poll()
        self.assertFalse(again._outline.redrawing)               # drawn the new way: kept for good
        self.assertEqual(again.track_outline(), rows)

    def test_the_map_from_lat_lon_when_the_sim_gives_them(self):
        game = FakeIracing(self.game.name + "_gps", VARS + [("Lat", 5, 1), ("Lon", 5, 1)])
        self.addCleanup(game.close)
        game.set_info(to_yaml(session_doc(self.drivers)))
        game.values.update(self.game.values)
        src = ir.IracingSource(cache_dir=None, map_name=game.name)
        lat0, lon0, t = 50.0, 6.0, 10.0
        for i in range(int(1.6 * LENGTH / 14.0)):
            dist = LENGTH - 300.0 + 14.0 * i
            frac = (dist % LENGTH) / LENGTH
            a = 2 * math.pi * frac
            x, y = RADIUS * math.cos(a), RADIUS * math.sin(a)
            game.set_car(7, laps=3 + int(dist // LENGTH), pct=frac, surface=3)
            game.publish(SessionTime=t, LapDist=frac * LENGTH, LapDistPct=frac, YawNorth=0.0,
                         Lat=lat0 + math.degrees(y / ir.EARTH_R),
                         Lon=lon0 + math.degrees(x / (ir.EARTH_R * math.cos(math.radians(lat0)))))
            src.poll()
            t += 0.2
        rows = src.track_outline()
        self.assertTrue(src.track_extra()["complete"])
        for x, y, frac in rows[::25]:
            self.assertAlmostEqual(math.hypot(x + RADIUS, y), RADIUS, delta=1.0)

    def test_engineer_measures_fuel_from_live_laps(self):
        eng = Engineer(log_dir=None)
        t = 100.0
        for lap in range(3, 7):
            dist = 0.0
            while dist < LENGTH:
                self.place(7, dist, lap)
                self.game.values["FuelLevel"] = 60.0 - 3.0 * ((lap - 3) + dist / LENGTH)
                state = eng.update(self.poll(t))
                dist += 50.0
                t += 0.8
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertIsNone(state["player"]["energy_per_lap"])
        self.assertEqual(state["player"]["cls"], "GT3")
        self.assertTrue(state["plans"])

    def test_a_rolling_start_is_not_a_field_of_incidents(self):
        det = IncidentDetector()
        for i in range(30):                      # parade laps, crawling round together
            self.place(7, 1000.0 + 5.0 * i, 0, speed=5.0)
            self.place(3, 1100.0 + 5.0 * i, 0, speed=5.0)
            s = self.poll(30.0 + i, SessionState=3)
            self.assertTrue(s.extra["no_racing"])
            det.update(s)
        self.assertEqual(det.incidents, [])

    def test_the_raw_value_printout_runs(self):
        import contextlib
        import io
        self.game.publish(SessionTime=500.0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ir._report(self.game.name, polls=1)
            ir._report(self.game.name + "_absent", polls=1)
        text = out.getvalue()
        self.assertIn("Test Ring 6000 m", text)
        self.assertIn("used and missing: ['Lat', 'Lon']", text)
        self.assertIn("app sees: fuel 60.00 / 100.0 L", text)
        self.assertIn(ir.WAITING, text)

    def test_app_waits_for_the_game_then_follows_it(self):
        name = self.game.name + "_late"
        app = App(lambda: ir.IracingSource(cache_dir=self.tmp.name, map_name=name), log_dir=None, use_claude=False)
        self.assertEqual(json.loads(app.state_json)["waiting"], ir.WAITING)
        self.game.publish(SessionTime=500.0)
        app = App(lambda: ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name), log_dir=None,
                  use_claude=False)
        self.assertIsNone(app.waiting)
        track = json.loads(app.track_json)
        self.assertEqual((track["name"], track["length_m"], track["complete"], track["sector_ends"]),
                         ("Test Ring", 6000, False, [0.3, 0.7]))
        self.assertIsInstance(track["rev"], int)
        self.assertFalse(app.speaker.on)                         # never a sound from the tests

    # -- found in review ---------------------------------------------------------
    def test_before_the_green_the_clock_is_the_whole_session(self):
        # iRacing sends SessionTimeRemain = -1 until the race is running: that is "not started
        # yet", not "run out".
        s = self.poll(30.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertAlmostEqual(s.time_left_s, 3600.0)
        self.assertAlmostEqual(s.extra["clock_left_s"], 3600.0)
        s = self.poll(40.0, SessionState=4, SessionTimeRemain=3599.0)
        self.assertAlmostEqual(s.time_left_s, 3599.0)
        s = self.poll(41.0, SessionState=4, SessionTimeRemain=-1.0)      # once racing, below 0 is run out
        self.assertEqual((s.time_left_s, s.extra["clock_left_s"]), (0.0, None))
        self.info(time="unlimited")
        s = self.poll(42.0, SessionState=3, SessionTimeRemain=-1.0)
        self.assertEqual((s.time_left_s, s.extra["clock_left_s"]), (0.0, None))

    def test_broken_numbers_never_reach_the_screen(self):
        good = self.poll(500.0)
        for bad in (math.nan, math.inf):                         # a row with a broken clock: keep the last one
            self.game.publish(SessionTime=bad)
            self.assertIs(self.src.poll(), good)
        s = self.poll(501.0)
        self.assertAlmostEqual(s.elapsed_s, 501.0)
        self.game.set_car(3, best=math.inf)
        self.game.set_car(7, best=math.inf)
        s = self.poll(502.0, FuelLevel=math.nan)
        self.assertEqual((self.car(s, 3).best_lap_s, self.car(s, 7).best_lap_s), (None, None))
        self.assertAlmostEqual(s.fuel_l, 60.0)                   # the last good reading, not an empty tank
        state = Engineer(log_dir=None).update(s)
        json.dumps(state, allow_nan=False)                       # what the page can parse

    def test_a_broken_lap_distance_does_not_stop_the_reader(self):
        self.info(length_km="")                                  # no track length: worked out from LapDist
        self.place(7, 3000.0, 3)
        for bad in (math.nan, math.inf):
            with self.assertRaises(SourceNotReady) as cm:
                self.poll(500.0, LapDist=bad)
            self.assertEqual(str(cm.exception), ir.NO_SESSION)
        s = self.poll(501.0, LapDist=3000.0)
        self.assertAlmostEqual(s.track_length_m, LENGTH)

    def test_lap_distance_past_the_line_before_the_lap_count(self):
        self.place(7, 3000.0, 3)                                 # the player half a lap behind
        t = 500.0
        for dist in (5962.0, 5976.0, 5990.0):
            self.place(3, dist, 3)
            s = self.poll(t)
            t += 0.2
        self.assertEqual(self.car(s, 3).place, 1)
        self.place(3, 6004.0, 3)                                 # over the line; the count has not gone up yet
        s = self.poll(t)
        rival = self.car(s, 3)
        self.assertEqual((rival.place, rival.laps), (1, 3))
        self.assertGreater(rival.lap_frac, 0.99)
        self.assertAlmostEqual(rival.speed_kph, 252.0, delta=5.0)
        self.place(3, 6018.0, 4)                                 # the count catches up
        s = self.poll(t + 0.2)
        rival = self.car(s, 3)
        self.assertEqual((rival.place, rival.laps), (1, 4))
        self.assertAlmostEqual(rival.speed_kph, 252.0, delta=5.0)
        # If the count never comes, the car is not held at the line for long.
        self.place(3, 2 * LENGTH - 10.0, 4)
        self.poll(t + 0.4)
        self.place(3, 2 * LENGTH + 4.0, 4)
        self.assertGreater(self.car(self.poll(t + 0.6), 3).lap_frac, 0.99)
        self.place(3, 2 * LENGTH + 100.0, 4)
        s = self.poll(t + 0.6 + ir.LAP_TIME_WAIT_S + 0.1)
        self.assertAlmostEqual(self.car(s, 3).lap_frac, 100.0 / LENGTH, places=4)

    def test_the_clock_never_goes_back_within_a_session(self):
        self.poll(1.0)
        self.poll(4.0)
        s = self.poll(0.2)
        self.assertGreaterEqual(s.elapsed_s, 4.0)
        s = self.poll(4.5)
        self.assertAlmostEqual(s.elapsed_s, 4.5)

    def test_iracing_maps_are_kept_apart_from_le_mans_ultimate_maps(self):
        lmu_map = {"name": "Test Ring", "length_m": LENGTH, "sector_ends": [0.4, 0.6],
                   "outline": [[float(i), 0.0, i / 100] for i in range(100)]}
        lmu_file = Path(self.tmp.name) / "test-ring.json"
        lmu_file.write_text(json.dumps(lmu_map), encoding="utf-8")
        self.poll(500.0)
        self.assertFalse(self.src.track_extra()["complete"])     # not Le Mans Ultimate's map
        self.assertEqual(json.loads(lmu_file.read_text(encoding="utf-8")), lmu_map)

    def test_no_weather_variables_no_weather(self):
        s = self.poll(500.0)
        self.assertIsNone(s.weather)
        self.assertEqual(s.extra["game"], "iracing")
        self.assertEqual(s.extra["compounds_available"], ["Hard", "Wet"])
        self.assertNotIn("pit_menu_tyres", s.extra)                  # not published: not known
        self.assertEqual([(c.compound, c.compound_from) for c in s.cars], [(None, None)] * len(s.cars))


# The weather and tyre variables, added to the cut-down copy (irsdk_VarType: 1 bool, 2 int, 4 float).
WEATHER_VARS = [("TrackWetness", 2, 1), ("Precipitation", 4, 1), ("WeatherDeclaredWet", 1, 1), ("Skies", 2, 1),
                ("TrackTempCrew", 4, 1), ("TrackTemp", 4, 1), ("AirTemp", 4, 1), ("WindVel", 4, 1),
                ("CarIdxTireCompound", 2, 64), ("PitSvTireCompound", 2, 1), ("PitSvFlags", 3, 1)]


@unittest.skipUnless(WINDOWS, "iRacing and its shared memory are Windows only")
class IracingWeatherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = FakeIracing(f"RaceEngineerTest_iRacingWx_{os.getpid()}_{id(self)}", variables=VARS + WEATHER_VARS)
        self.addCleanup(self.game.close)
        # The player (Porsche GT3), a car of the same model, one of another model in the class, and one
        # of another class.
        self.drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1),
                        driver(7, "Test Driver", 42), driver(5, "Same Model", 5),
                        driver(3, "A Rival", 8, cls="GTP", screen="Porsche 963", class_id=4029),
                        driver(4, "Class Rival", 9, screen="Ferrari 296 GT3")]
        self.game.set_info(to_yaml(session_doc(self.drivers)))
        self.game.values.update(
            SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
            SessionTimeRemain=3100.0, SessionLapsTotal=32767, SessionLapsRemainEx=32767, PlayerCarIdx=7,
            IsOnTrack=True, FuelLevel=60.0, Speed=70.0, PlayerTrackSurface=3, PlayerTireCompound=1,
            TireSetsAvailable=255, LFTiresAvailable=255, RFTiresAvailable=255, LRTiresAvailable=255,
            RRTiresAvailable=255, WeekendName="Test weekend",
            TrackWetness=5, Precipitation=0.4, WeatherDeclaredWet=True, Skies=3, TrackTempCrew=21.5,
            TrackTemp=99.0, AirTemp=16.0, WindVel=4.0, PitSvTireCompound=0, PitSvFlags=0x1F)
        for idx, laps, frac in ((7, 3, 0.1), (5, 3, 0.2), (3, 3, 0.15), (4, 3, 0.25)):
            self.game.set_car(idx, laps=laps, pct=frac, surface=3, pit=False)
        self.game.values["CarIdxTireCompound"][7] = 1
        self.game.values["CarIdxTireCompound"][5] = 1
        self.game.values["CarIdxTireCompound"][3] = 0
        self.game.values["CarIdxTireCompound"][4] = 0
        self.game.values["LapDistPct"] = 0.1
        self.src = ir.IracingSource(cache_dir=self.tmp.name, map_name=self.game.name)

    def poll(self, t, **values):
        self.game.publish(SessionTime=t, **values)
        return self.src.poll()

    def test_weather_variables(self):
        s = self.poll(500.0)
        w = s.weather
        self.assertEqual((w.wetness, w.words, w.declared_wet), (0.55, "Moderately wet", True))   # irsdk 5
        self.assertAlmostEqual(w.rain, 0.4, places=6)
        self.assertEqual((w.track_temp_c, w.air_temp_c, w.wind_ms, w.clouds, w.source), (21.5, 16.0, 4.0, 1.0, "iracing"))
        self.assertIsNone(w.wetness_min)                                  # iRacing gives no spread
        state = Engineer(log_dir=None).update(s)
        self.assertEqual((state["weather"]["wet_words"], state["weather"]["words_from"]), ("Moderately wet", "game"))
        self.assertEqual(state["weather"]["wind_mph"], 8.9)
        self.assertTrue(state["weather"]["raining"])                      # already raining when the app joined
        s = self.poll(501.0, Precipitation=55.0, TrackWetness=0, TrackTempCrew=float("nan"))   # a percentage; unknown
        self.assertEqual((s.weather.wetness, s.weather.words), (None, None))
        self.assertAlmostEqual(s.weather.rain, 0.55, places=6)
        self.assertEqual(s.weather.track_temp_c, 99.0)                    # the crew figure missing: TrackTemp

    def test_every_cars_compound_through_the_players_tyre_list(self):
        s = self.poll(500.0)
        cars = {c.id: c for c in s.cars}
        self.assertEqual((cars[7].compound, cars[7].compound_from), ("Wet", "game"))
        self.assertEqual((cars[5].compound, cars[5].compound_from), ("Wet", "game"))     # the same model
        self.assertEqual((cars[4].compound, cars[4].compound_from), ("Hard", "mapped"))  # another model: a guess
        # Another class: its tyre list is not the player's (a Hypercar's 0 may be a Medium), so no
        # compound: worked out at its stops instead.
        self.assertEqual((cars[3].compound, cars[3].compound_from), (None, None))
        self.assertEqual(s.tyre_compound, "Wet")
        self.assertEqual((s.extra["compounds_available"], s.extra["pit_menu_tyres"]), (["Hard", "Wet"], "Hard"))
        self.game.values["CarIdxTireCompound"][4] = -1
        s = self.poll(501.0, PitSvTireCompound=1)
        self.assertIsNone(next(c for c in s.cars if c.id == 4).compound)
        self.assertEqual(s.extra["pit_menu_tyres"], "Wet")
        state = Engineer(log_dir=None).update(s)
        rows = {r["id"]: r for r in state["cars"]}
        self.assertEqual((rows[7]["compound"], rows[5]["compound"]), ("wet", "wet"))
        self.assertEqual(state["compounds"]["pit_menu_cat"], "wet")
        # No tyre change ticked in the pit menu (PitSvFlags: fuel only): no new tyres, as LMU's "No
        # Change", so the app knows the menu is not set to wets.
        s = self.poll(502.0, PitSvFlags=0x10)
        self.assertIn("pit_menu_tyres", s.extra)
        self.assertIsNone(s.extra["pit_menu_tyres"])

    def test_the_raw_value_printout_shows_the_weather(self):
        import contextlib
        import io
        self.poll(500.0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ir._report(map_name=self.game.name, polls=1)
        text = out.getvalue()
        self.assertIn("weather and compound vars missing: []", text)
        self.assertIn("TrackWetness 5", text)
        self.assertIn("CarIdxTireCompound", text)
        # Precipitation's unit from its header, and the scale it is read on, settle 0..1 or 0..100 live.
        self.assertIn("(unit '%', read as 0..1)", text)
        self.assertIn("PitSvFlags 31", text)

    def test_precipitation_is_0_to_1_until_a_percentage_is_seen(self):
        self.assertAlmostEqual(self.poll(500.0, Precipitation=0.5).weather.rain, 0.5, places=6)   # 50 %
        self.assertAlmostEqual(self.poll(501.0, Precipitation=40.0).weather.rain, 0.4, places=6)  # a percentage ...
        # ... so the session runs 0..100: half a percent is light rain, not 50 %.
        self.assertAlmostEqual(self.poll(502.0, Precipitation=0.5).weather.rain, 0.005, places=6)


# -- a whole simulated race, read back through the stand-in ---------------------------

def heading(track, frac):
    """Compass heading of the simulator's track at this lap fraction (0 = north, pi/2 = east)."""
    ax, ay = track.xy(frac)
    bx, by = track.xy(frac + 0.0005)
    return math.atan2(bx - ax, by - ay)


class SimulatorAsIracing:
    """Writes each simulator snapshot into the stand-in as iRacing would present it.

    What iRacing does differently, and so is copied here: no virtual energy; car index 0
    is the pace car; laps completed start at -1 on the grid; the game's last lap time
    arrives two updates after the lap count; tyre wear is only measured in the pits; the
    white flag on the last lap (shown at the leader's crossing with less time left than its
    last lap, as iRacing decides it on a predicted lap, or once the clock has run out).
    """
    LAG = 2

    def __init__(self, sim, game):
        self.sim, self.game = sim, game
        self.length = sim.track.length
        self.lap_times = {c.id: deque([-1.0] * self.LAG, maxlen=self.LAG + 1) for c in sim.cars}
        drivers = [driver(0, "Pace Car", 0, cls="", screen="Safety Car", class_id=11, pace=1)]
        cls_names = {"Hypercar": ("GTP", 4029), "LMP2": ("LMP2", 2523), "LMGT3": ("GT3", 4011)}
        for c in sim.cars:
            name, cid = cls_names[c.cls]
            drivers.append(driver(c.id + 1, c.driver, c.number, cls=name, screen=c.cls, class_id=cid))
        p = sim.player
        game.set_info(to_yaml(session_doc(
            drivers, track=sim.track.name, length_km=f"{self.length / 1000:.3f} km", time=f"{sim.duration:.4f} sec",
            sectors=(0.0, 1 / 3, 2 / 3), player=p.id + 1, fuel_max=f"{p.tank:.3f}")))
        game.values.update(SessionNum=2, SessionUniqueID=1, PlayerCarIdx=p.id + 1, IsOnTrack=True,
                           SessionLapsTotal=ir.UNLIMITED_LAPS, PlayerTrackSurface=3)
        self.wear(p.tread)
        self.white, self.lead_laps = False, None

    def wear(self, tread):
        for w, pct in zip(("LF", "RF", "LR", "RR"), tread):
            for s in "LMR":
                self.game.values[f"{w}wear{s}"] = pct / 100.0

    def publish(self, snap):
        g, sim = self.game, self.sim
        for car, c in zip(sim.cars, snap.cars):
            stall = c.in_pit and c.speed_kph == 0.0
            times = self.lap_times[c.id]
            times.append(c.last_lap_s or -1.0)
            g.set_car(c.id + 1, laps=car.laps, pct=c.lap_frac, surface=1 if stall else 3, pit=c.in_pit,
                      pos=c.place, last=times[0], best=c.best_lap_s or -1.0)
        me = next(c for c in snap.cars if c.id == snap.player_id)
        if me.in_pit:
            self.wear(snap.tyre_tread_pct)       # measured in the pits only
        lead = min(snap.cars, key=lambda c: c.place)
        if not self.white and not snap.finished:
            crossed = self.lead_laps is not None and lead.laps > self.lead_laps
            self.white = snap.time_left_s <= 0 or bool(
                crossed and lead.last_lap_s and snap.time_left_s < lead.last_lap_s)
        self.lead_laps = lead.laps
        flags = ir.FLAG_CHECKERED if snap.finished else 0x4 | (ir.FLAG_YELLOW if any(snap.yellow_sectors) else 0) \
            | (ir.FLAG_WHITE if self.white else 0)
        g.publish(SessionTime=snap.elapsed_s, SessionTimeRemain=snap.time_left_s, SessionState=5 if snap.finished else 4,
                  SessionFlags=flags, FuelLevel=snap.fuel_l, Speed=me.speed_kph / 3.6, OnPitRoad=me.in_pit,
                  LapDist=me.lap_frac * self.length, LapDistPct=me.lap_frac,
                  YawNorth=heading(sim.track, me.lap_frac))


@unittest.skipUnless(WINDOWS, "iRacing and its shared memory are Windows only")
class SimulatedRaceTests(unittest.TestCase):
    def test_a_simulated_race_read_as_iracing_gives_the_same_stops_and_calls(self):
        sim = Simulator(race_minutes=60, seed=5)
        sim.player.energy = sim.player.eburn = None              # iRacing has no virtual energy
        game = FakeIracing(f"RaceEngineerTest_iRacingRace_{os.getpid()}")
        self.addCleanup(game.close)
        writer = SimulatorAsIracing(sim, game)
        src = ir.IracingSource(cache_dir=None, map_name=game.name)
        runs = {k: {"eng": Engineer(log_dir=None, tyre_sets=4), "calls": PitCalls(), "said": [], "pitted": [],
                    "was": False} for k in ("sim", "iracing")}
        while not sim.finished:
            sim.step(0.5)
            snap = sim.snapshot()
            writer.publish(snap)
            for key, s in (("sim", snap), ("iracing", src.poll())):
                run = runs[key]
                state = run["eng"].update(s)
                p = state["player"]
                if p["lap"] >= 3 and state["guide"] is None and state["plans"]:
                    run["eng"].select_plan(state["plans"][0]["id"])     # the driver locks the first plan
                run["said"] += [(p["lap"], words) for words in run["calls"].update(state)]
                if p["in_pit"] and not run["was"]:
                    run["pitted"].append(p["lap"])
                run["was"] = p["in_pit"]
                if not s.finished:
                    run["state"] = state         # the last update before the flag
            sim.follow(runs["sim"]["eng"].orders)                       # the simulated driver obeys the sim stream
        a, b = runs["sim"], runs["iracing"]
        self.assertTrue(a["pitted"])
        self.assertEqual(b["pitted"], a["pitted"])
        boxed = [lap for lap, words in a["said"] if words.startswith("Box this lap.")]
        self.assertEqual(boxed, a["pitted"])
        # The same calls on the same laps. Intended difference: with iRacing the app never has a tyre wear
        # rate (wear is measured in the pits only), so a plan says nothing about tyres ("Keep These
        # Tyres." / "All New Mediums.") and no tyre warning can come. Everything else is word for word.
        def no_tyres(words):
            return re.sub(r" (Keep These Tyres|All New \w+)\.", "", words)
        # Also intended: with no tyre wear rate the app does not know whether a stop changes tyres, so no
        # undercut or cover is worked out with iRacing ("#45 has boxed. Cover: box this lap." in the sim).
        info = ("Gap ", "Fastest sector")
        # And: a local yellow ahead ("Yellow in sector two.", yellows.py) is said only where every yellow
        # is local (the sim, Le Mans Ultimate), never with iRacing's cautions and pace car.
        yellow = ("Yellow in ",)
        uc_call = re.compile(r"^#\d+ has boxed\. Cover: |^(Undercut|Cover) on #\d+ off: ")
        # And so the stop is not as long: the sim's plan changes tyres (18 s more standing), iRacing's
        # says nothing of them. Where the car comes out ("Rejoin P5 in class", "Rejoin P4 in class") rests
        # on how long the stop is, so the places may differ by that: the rejoin calls are compared word for
        # word but for the places, and each place with iRacing is no worse than the sim's and within two.
        def no_place(words):
            return re.sub(r"P\d+", "P_", words) if words.startswith("Rejoin") else words
        pit_a = [(lap, no_place(w)) for lap, w in a["said"]
                 if not w.startswith(info + yellow) and not uc_call.match(w)]
        self.assertFalse([w for _lap, w in b["said"] if w.startswith(yellow)])
        pit_b = [(lap, no_place(w)) for lap, w in b["said"] if not w.startswith(info)]
        self.assertEqual(pit_b, [(lap, no_tyres(w)) for lap, w in pit_a])
        places_a = [[int(x) for x in re.findall(r"P(\d+)", w)] for _lap, w in a["said"] if w.startswith("Rejoin")]
        places_b = [[int(x) for x in re.findall(r"P(\d+)", w)] for _lap, w in b["said"] if w.startswith("Rejoin")]
        self.assertTrue(places_a)
        self.assertEqual(len(places_b), len(places_a))
        for pa, pb in zip(places_a, places_b):
            self.assertEqual(len(pa), len(pb), (places_a, places_b))
            for x, y in zip(pa, pb):
                self.assertTrue(x - 2 <= y <= x, (places_a, places_b))
        self.assertTrue(any(re.search(r"Tyres|All New ", w) for _lap, w in a["said"]))   # the difference is there
        self.assertFalse(any(re.search(r"yre|All New ", w) for _lap, w in b["said"]))
        # The gap and sector calls come from the reader's own timing, so tenths and hundredths can
        # differ from the simulator's: the gaps on the same laps, within 0.5 s; the session's best
        # sectors (timed by the reader from the split points) within 0.05 s.
        gaps_a = {lap: w for lap, w in a["said"] if w.startswith("Gap ")}
        gaps_b = {lap: w for lap, w in b["said"] if w.startswith("Gap ")}
        self.assertGreater(len(gaps_a), 15)
        self.assertEqual(sorted(gaps_b), sorted(gaps_a))
        for lap, words in gaps_a.items():
            nums_a = [float(x) for x in re.findall(r"\d+\.\d", words)]
            nums_b = [float(x) for x in re.findall(r"\d+\.\d", gaps_b[lap])]
            self.assertEqual(len(nums_a), len(nums_b), lap)
            for x, y in zip(nums_a, nums_b):
                self.assertAlmostEqual(x, y, delta=0.5, msg=lap)
        self.assertTrue(any(w.startswith("Fastest sector") for _lap, w in b["said"]))
        for x, y in zip(a["state"]["player"]["best_sectors"], b["state"]["player"]["best_sectors"]):
            self.assertAlmostEqual(x, y, delta=0.05)
        # Compared on the last update before the flag: the simulator then stops every car at once, where
        # iRacing (and so the reader) still has the player cross the line to finish.
        pa, pb = a["state"]["player"], b["state"]["player"]
        self.assertAlmostEqual(pb["fuel_per_lap"], pa["fuel_per_lap"], delta=0.02)
        self.assertEqual((pb["race_laps"], pb["laps_done"], pb["place"]), (pa["race_laps"], pa["laps_done"], pa["place"]))
        self.assertIsNone(b["state"]["tyres"]["wear_per_lap"][0])
        self.assertTrue(src.track_extra()["complete"])                  # the map was recorded on the way
        rows = src.track_outline()
        track = sim.track
        x0, y0 = track.xy(0.0)
        for x, y, frac in rows[::40]:                                   # and it is the simulator's track
            tx, ty = track.xy(frac)
            self.assertAlmostEqual(x, tx - x0, delta=15.0)
            self.assertAlmostEqual(y, ty - y0, delta=15.0)


# -- picking the game ------------------------------------------------------------------

class FakeSource:
    def __init__(self, name):
        self.name, self.session_id, self.outline_rev, self.ready = name, 1, 0, True

    def poll(self):
        if not self.ready:
            raise SourceNotReady(f"{self.name} not ready")
        return self.name

    def track_outline(self):
        return [[0, 0, 0.0]]


class AutoSourceTests(unittest.TestCase):
    def setUp(self):
        self.running = {"lmu": False, "iracing": False}
        self.made = {}

        def game(name):
            def make():
                self.made[name] = FakeSource(name)
                return self.made[name]
            return name, lambda: self.running[name], make
        self.auto = AutoSource([game("lmu"), game("iracing")])

    def test_waits_for_either_game(self):
        with self.assertRaises(SourceNotReady) as cm:
            self.auto.poll()
        self.assertEqual(str(cm.exception), AUTO_WAITING)
        self.assertEqual(self.auto.track_outline(), [])
        self.assertEqual(self.made, {})

    def test_uses_the_game_that_is_running_and_switches(self):
        self.running["iracing"] = True
        self.assertEqual(self.auto.poll(), "iracing")
        self.assertEqual(self.auto.session_id, ("iracing", 1))
        rev = self.auto.outline_rev
        self.assertIsInstance(rev, int)
        self.running.update(iracing=False, lmu=True)
        self.assertEqual(self.auto.poll(), "lmu")
        self.assertEqual(self.auto.session_id, ("lmu", 1))                 # a new session in the app
        self.assertNotEqual(self.auto.outline_rev, rev)
        self.running["iracing"] = True                                     # both: stay with the one in use
        self.made["lmu"].ready = False                                     # ...unless it has nothing to show
        self.assertEqual(self.auto.poll(), "iracing")
        self.running.update(iracing=False, lmu=False)
        with self.assertRaises(SourceNotReady) as cm:
            self.auto.poll()
        self.assertEqual(str(cm.exception), AUTO_WAITING)

    def test_a_game_with_nothing_to_show_says_so_when_the_other_is_not_running(self):
        self.running["lmu"] = True
        self.auto.poll()
        self.made["lmu"].ready = False
        with self.assertRaises(SourceNotReady) as cm:
            self.auto.poll()
        self.assertEqual(str(cm.exception), "lmu not ready")

    def test_stays_put_when_neither_game_has_anything_to_show(self):
        self.running.update(lmu=True, iracing=True)
        self.assertEqual(self.auto.poll(), "lmu")
        self.made["lmu"].ready = False
        self.assertEqual(self.auto.poll(), "iracing")                      # both readers made now
        self.made["iracing"].ready = False                                 # e.g. a replay in iRacing
        for _ in range(4):                                                 # one steady message, no flicker
            with self.assertRaises(SourceNotReady) as cm:
                self.auto.poll()
            self.assertEqual(str(cm.exception), "iracing not ready")
            self.assertEqual(self.auto.name, "iracing")
        self.made["lmu"].ready = True
        self.assertEqual(self.auto.poll(), "lmu")

    @unittest.skipUnless(WINDOWS, "shared memory checks are Windows only")
    def test_checks_each_games_shared_memory(self):
        name = f"RaceEngineerTest_auto_{os.getpid()}"
        self.assertFalse(lmu_running(name))
        self.assertFalse(iracing_running(name))
        game = FakeIracing(name)
        self.addCleanup(game.close)
        self.assertTrue(lmu_running(name))                                 # a mapping by that name exists
        self.assertTrue(iracing_running(name))
        game.status = 0
        game.write_header()
        self.assertFalse(iracing_running(name))                            # there, but the sim is not connected

    @unittest.skipUnless(WINDOWS, "shared memory checks are Windows only")
    def test_reads_the_iracing_stand_in_then_le_mans_ultimate(self):
        import test_lmu_source as lmu_test
        from race_engineer.lmu_source import LmuSource
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ir_name, lmu_name = f"RaceEngineerTest_autoIR_{os.getpid()}", f"RaceEngineerTest_autoLMU_{os.getpid()}"
        auto = AutoSource([
            ("lmu", lambda: lmu_running(lmu_name),
             lambda: LmuSource(cache_dir=tmp.name, map_name=lmu_name, web_api_port=None)),
            ("iracing", lambda: iracing_running(ir_name), lambda: ir.IracingSource(cache_dir=tmp.name, map_name=ir_name))])
        with self.assertRaises(SourceNotReady):
            auto.poll()
        game = FakeIracing(ir_name)
        self.addCleanup(game.close)
        game.set_info(to_yaml(session_doc([driver(7, "Test Driver", 42)])))
        game.set_car(7, laps=1, pct=0.5, surface=3)
        game.publish(SessionTime=10.0, SessionNum=2, SessionState=4, PlayerCarIdx=7, FuelLevel=20.0)
        s = auto.poll()
        self.assertEqual((s.track_name, auto.session_id[0]), ("Test Ring", "iracing"))
        game.status = 0
        game.publish()
        lmu = lmu_test.FakeGame(lmu_name)
        self.addCleanup(lmu.close)
        _v, tele = lmu.add_car(7, b"Test Driver", b"Car #7", b"GT3", 1, player=True)
        tele.mFuel, tele.mFuelCapacity = 50.0, 100.0
        lmu.publish(100.0)
        s = auto.poll()
        self.assertEqual(auto.session_id[0], "lmu")
        self.assertAlmostEqual(s.fuel_l, 50.0)


class WiringTests(unittest.TestCase):
    def test_run_offers_every_source(self):
        out = subprocess.run([sys.executable, str(ROOT / "run.py"), "--help"], capture_output=True, text=True,
                             cwd=str(ROOT), timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("{sim,lmu,iracing,auto}", out.stdout)

    def test_claude_is_not_told_the_wrong_game(self):
        self.assertNotIn("Le Mans Ultimate", SYSTEM)


if __name__ == "__main__":
    unittest.main()
