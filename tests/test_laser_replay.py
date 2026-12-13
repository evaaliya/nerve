"""Tests for the laser procedure replay.

    /usr/bin/python3 tests/test_laser_replay.py
        the log parser and the replay's checks (scripts/laser_replay_model.py)
        on small logs built here and on the three kept runs, and the one-speed
        check; standard library only (make test runs this);
    build/replay/venv/bin/python tests/test_laser_replay.py RRD LOG
        the same, and the written recording read back with Rerun: what the
        viewer shows against its run log (make laser-replay-a-rrd to
        make laser-replay-e-rrd run this with their recording and log),
        and the shake scenes' own conditions on their logs.

The small logs follow the line formats of the sink, source, supervisor
and the laser script; their numbers are made up and chosen so the story
is the kept run's: pulses 1..14, relay B killed, the shutter timer
closes, the eye moves and is steady again, relay B is back, pulses
15..25. Expected values for the kept run are its own numbers, read off
the log by hand (replay/kept-laser/README.md), not by the parser.
"""

import math
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import laser_replay_model as lm  # noqa: E402

KEPT = os.path.join(ROOT, "replay", "kept-laser")
RRD = None
RRD_LOG = None
MS = 1_000_000


def grid(n):
    i = n - 1
    return ((i % 5 - 2) * 400, (2 - i // 5) * 400)


def pulse(n):
    """Start and end (ns) of pulse n in the small logs: 50 ms apart; 15..25
    after relay B is back."""
    if n <= 14:
        a = 1000 * MS + (n - 1) * 50 * MS
    else:
        a = 3001 * MS + (n - 15) * 50 * MS
    return a, a + 20 * MS


def small_log(cut=False):
    """A whole laser run log, short. cut: the timer cuts spot 14."""
    pulses = {n: pulse(n) for n in range(1, 26)}
    if cut:
        pulses[14] = (pulses[14][0], pulses[14][0] + 15 * MS)
    close = pulses[14][1] if cut else 1700 * MS
    sink = [
        "sink: state INIT at 500 ms",
        "sink: state NORMAL at 900 ms",
        "sink: arm at the treatment pose, 30.07 mm from the eye, at rest",
        "sink: laser started: 25 spots, 5 x 5, 400 um apart, pulse 20 ms, pause 30 ms",
    ]
    for n in range(1, 15):
        if n == 14 and cut:
            sink += ["sink: laser shutter closed during spot 14: no word from the eye "
                     "tracker for 30.2 ms (limit 31 ms), closed by the shutter timer",
                     "sink: laser held: no word from the eye tracker"]
            continue
        sink.append("sink: laser spot %02d fired (x %d um, y %d um)" % ((n,) + grid(n)))
    if not cut:
        sink.append("sink: laser held before spot 15: no word from the eye tracker for "
                    "30.1 ms (limit 31 ms), closed by the shutter timer")
    sink += ["sink: state SAFE at 2500 ms", "sink: laser held: network not normal",
             "sink: state RECOVERING at 3000 ms",
             "sink: arm at the treatment pose, 30.07 mm from the eye, at rest",
             "sink: laser resumed at spot 15"]
    sink += ["sink: laser spot %02d fired (x %d um, y %d um)" % ((n,) + grid(n))
             for n in range(15, 26)]
    sink.insert(-10, "sink: state NORMAL at 3040 ms")
    done = pulses[25][1] + MS
    sink += [
        "sink: laser done: 25 spots, %d full, %d cut, none twice, none while the eye "
        "moved; no eye movement reached the sink" % ((24, 1) if cut else (25, 0)),
        "sink: laser pulses limit_ns 31000000 " + " ".join(
            "%02d:%d-%d" % (n, a, b) for n, (a, b) in sorted(pulses.items())),
        "sink: laser allowed limit_ns 31000000 1:%d-%d 2:%d-%d"
        % (1000 * MS, close, 3001 * MS, done),
        "sink: unaccounted 0",
        "sink: shutter timer closes laser_start_ns %d laser_done_ns %d "
        "last_urgent_issued_ns 4000000000 1:%d/%d 2:4030000000/4000000000"
        % (1000 * MS, done, close, close - 30 * MS),
        "sink: arm-track start_ns 0 step_ns 2000000 samples 4 end full brake_ns 0 "
        "brake_by none stop_number 0 touch_ns 0",
        "sink: arm-track-um 0 40000 35000 30073 30073",
    ]
    return ([
        "guest: QNX test",
        "laser: killed relay-b pid 7 600 ms after laser start",
        "laser: killed relay-b at_ms 1690",
        "--- supervisor ---",
        "supervisor: restarted relay-b pid=8",
        "--- source ---",
        "source: person-in event_ns 1800000000 URGENT 5",
        "source: person-out event_ns 2100000000 URGENT 9",
        "--- sink ---",
    ] + sink + [
        "--- laser ---",
        # The script repeats sink lines here; the parser must not count them twice.
        "sink: laser spot 01 fired (x -800 um, y 800 um)",
        "sink: laser resumed at spot 15",
        "laser: ok   sink: unaccounted 0",
    ])


def replace(lines, start, new):
    """Lines with the (sink section) line starting with start replaced."""
    out = list(lines)
    k = [i for i, l in enumerate(out) if l.startswith(start)][0]
    out[k] = new
    return out


def pulses_line(lines, change):
    """Lines with the pulses line rebuilt after change(dict n -> (a, b))."""
    log = lm.parse_lines(lines)
    p = {n: (a, b) for n, a, b in log["pulses"]}
    change(p)
    return replace(lines, "sink: laser pulses ", "sink: laser pulses limit_ns 31000000 " +
                   " ".join("%02d:%d-%d" % (n, a, b) for n, (a, b) in sorted(p.items())))


class ParseSmallLog(unittest.TestCase):
    def test_lines_of_the_run(self):
        log = lm.parse_lines(small_log())
        self.assertEqual(len(log["fired"]), 25)
        self.assertEqual(log["fired"][13], (0, 0))
        self.assertEqual(log["cut"], [])
        self.assertEqual(len(log["pulses"]), 25)
        self.assertEqual(log["pulses"][0], (1, 1000 * MS, 1020 * MS))
        self.assertEqual(log["allowed"][0], (1000 * MS, 1700 * MS))
        self.assertEqual(log["killed_ns"], 1690 * MS)
        self.assertEqual(log["person_in"], [1800 * MS])
        self.assertEqual(log["person_out"], [2100 * MS])
        self.assertEqual(log["restarted"], 1)
        self.assertEqual(log["resumed"], [15])
        self.assertEqual(log["unaccounted"], 0)
        self.assertEqual(log["treat_mm"], "30.07")
        self.assertEqual(log["states"][2], ("SAFE", 2500 * MS))
        self.assertEqual(log["silences"], [{"spot": 15, "age_ms": "30.1", "limit_ms": 31,
                                            "by": "shutter timer", "cut": False}])
        self.assertEqual(log["closes"][0], (1700 * MS, 1670 * MS))
        self.assertEqual(log["track"]["um"], [40000, 35000, 30073, 30073])

    def test_cut_spot(self):
        log = lm.parse_lines(small_log(cut=True))
        self.assertEqual(len(log["fired"]), 24)
        self.assertEqual(log["cut"], [14])
        self.assertTrue(log["silences"][0]["cut"])
        self.assertEqual(log["silences"][0]["age_ms"], "30.2")
        self.assertTrue(lm.check(log))
        # A cut spot has no "fired" line; its place is the grid rule.
        self.assertEqual(lm.grid_xy(14, log["started"]), (400, 0))

    def test_repeated_lines_after_the_sink_section_are_not_counted(self):
        log = lm.parse_lines(small_log())
        self.assertEqual(log["resumed"], [15])
        self.assertEqual(sorted(log["fired"]), list(range(1, 26)))

    def test_no_kill_time_is_none(self):
        lines = [l for l in small_log() if not l.startswith("laser: killed relay-b at_ms")]
        log = lm.parse_lines(lines)
        self.assertIsNone(log["killed_ns"])
        with self.assertRaises(lm.LaserReplayError):
            lm.restart_ns(log)

    def test_restart_is_the_first_state_after_the_kill_that_is_not_safe(self):
        self.assertEqual(lm.restart_ns(lm.parse_lines(small_log())),
                         ("RECOVERING", 3000 * MS))

    def test_silence_close_is_the_timer_close_inside_the_pattern(self):
        s = lm.silence_close(lm.parse_lines(small_log()))
        self.assertEqual((s["close_ns"], s["newest_urgent_ns"]), (1700 * MS, 1670 * MS))

    def test_rest_time_from_the_track(self):
        self.assertEqual(lm.rest_ns(lm.parse_lines(small_log()), 30073), 4 * MS)

    def test_a_spot_fired_twice_fails(self):
        lines = small_log()
        k = lines.index("sink: laser spot 03 fired (x 0 um, y 800 um)")
        lines.insert(k, lines[k])
        with self.assertRaises(lm.LaserReplayError):
            lm.parse_lines(lines)

    def test_missing_line_fails(self):
        lines = [l for l in small_log() if not l.startswith("sink: unaccounted")]
        with self.assertRaises(lm.LaserReplayError):
            lm.parse_lines(lines)


class Checks(unittest.TestCase):
    def check(self, lines):
        return lm.check(lm.parse_lines(lines))

    def fails(self, lines, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            self.check(lines)
        self.assertIn(text, str(e.exception))

    def test_small_log_passes(self):
        self.assertTrue(self.check(small_log()))

    def test_a_pulse_while_the_eye_moved_fails(self):
        # Spot 14 slipped into the eye's move, the laser allowed then too:
        # every other check holds, only this one sees it.
        lines = pulses_line(small_log(), lambda p: p.__setitem__(14, (1810 * MS, 1830 * MS)))
        lines = replace(lines, "sink: laser allowed ",
                        "sink: laser allowed limit_ns 31000000 1:%d-%d 2:%d-%d"
                        % (1000 * MS, 1840 * MS, 3001 * MS, pulse(25)[1] + MS))
        self.fails(lines, "while the eye moved")

    def test_laser_allowed_while_the_eye_moved_fails(self):
        lines = replace(small_log(), "sink: laser allowed ",
                        "sink: laser allowed limit_ns 31000000 1:%d-%d 2:%d-%d"
                        % (1000 * MS, 1900 * MS, 3001 * MS, pulse(25)[1] + MS))
        self.fails(lines, "laser allowed")

    def test_a_pulse_outside_the_allowed_intervals_fails(self):
        lines = pulses_line(small_log(), lambda p: p.__setitem__(14, (1690 * MS, 1710 * MS)))
        self.fails(lines, "not inside an allowed interval")

    def test_unaccounted_fails(self):
        self.fails(replace(small_log(), "sink: unaccounted", "sink: unaccounted 2"),
                   "unaccounted 2")

    def test_a_missing_spot_fails(self):
        lines = [l for l in small_log() if not l.startswith("sink: laser spot 07 ")]
        self.fails(lines, "need each of 1..25 once")

    def test_24_pulses_fail(self):
        lines = pulses_line(small_log(), lambda p: p.pop(25))
        self.fails(lines, "pulse intervals")

    def test_a_spot_off_the_grid_fails(self):
        lines = replace(small_log(), "sink: laser spot 07 ",
                        "sink: laser spot 07 fired (x -400 um, y 0 um)")
        self.fails(lines, "grid rule")

    def test_a_full_spot_with_a_short_pulse_fails(self):
        lines = pulses_line(small_log(), lambda p: p.__setitem__(3, (p[3][0], p[3][0] + 5 * MS)))
        self.fails(lines, "fired in full")

    def test_done_line_must_agree(self):
        self.fails(replace(small_log(), "sink: laser done:",
                           "sink: laser done: 25 spots, 24 full, 1 cut, none twice, none while "
                           "the eye moved; no eye movement reached the sink"), "laser done says")

    def test_eye_never_steady_fails(self):
        lines = [l for l in small_log() if not l.startswith("source: person-out")]
        self.fails(lines, "never steady")


class OneSpeed(unittest.TestCase):
    """Screen time is real time x 15 for every frame, nothing else."""

    def test_the_script_has_one_slowdown_and_it_is_15(self):
        with open(os.path.join(ROOT, "scripts", "laser_replay_rrd.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(re.findall(r"^\w*SLOWDOWN\w* = .*$", text, re.M), ["SLOWDOWN = 15"])
        self.assertNotIn("VideoClock", text)

    def test_frames_at_15_times_pass(self):
        frames = [(t, 15 * t) for t in (-100 * MS, 0, 7, 1162 * MS, 1583 * MS)]
        self.assertEqual(lm.check_one_speed(frames, 15), 5)

    def test_a_frame_at_another_factor_fails(self):
        for slow in (14, 16, 50, 3):
            frames = [(t, 15 * t) for t in range(0, 10 * MS, MS)]
            frames.insert(4, (4 * MS + 1, slow * (4 * MS + 1)))
            with self.assertRaises(lm.LaserReplayError) as e:
                lm.check_one_speed(frames, 15)
            self.assertIn("not 15 x", str(e.exception))

    def test_a_frame_shifted_by_a_skip_fails(self):
        # Same factor, but a skip moved it: 15 x (t - 1 ms).
        frames = [(0, 0), (5 * MS, 15 * (5 * MS - MS))]
        with self.assertRaises(lm.LaserReplayError):
            lm.check_one_speed(frames, 15)

    def test_no_frames_fails(self):
        with self.assertRaises(lm.LaserReplayError):
            lm.check_one_speed([], 15)


class KeptRun(unittest.TestCase):
    """The run kept for the video (replay/kept-laser/README.md)."""

    @classmethod
    def setUpClass(cls):
        cls.log = lm.parse_log(os.path.join(KEPT, "kill-move-01.txt"))

    def test_passes_the_checks(self):
        self.assertTrue(lm.check(self.log))

    def test_the_run_as_its_log_says(self):
        log = self.log
        self.assertEqual(len(log["fired"]), 24)
        self.assertEqual(log["cut"], [14])
        self.assertEqual(log["laser_start_ns"], 38295542000)
        self.assertEqual(log["laser_done_ns"], 41531046992)
        self.assertEqual(log["killed_ns"], 38986 * MS)
        self.assertEqual(lm.moves_of(log), [(39112274992, 39437394992)])
        self.assertEqual(lm.restart_ns(log), ("RECOVERING", 40997 * MS))
        s = lm.silence_close(log)
        self.assertEqual((s["spot"], s["age_ms"], s["close_ns"]), (14, "30.2", 38988008992))
        # The cut pulse ends where the timer closed the shutter.
        self.assertEqual(log["pulses"][13], (14, 38971206992, 38988008992))
        self.assertEqual(log["resumed"], [15])
        self.assertEqual(log["treat_mm"], "30.07")

    def test_fault_marks_bracket_the_kill(self):
        f = lm.parse_faults(os.path.join(KEPT, "late-faults.txt"))
        self.assertEqual(f, {"kill-relay-b": (38963 * MS, 41739 * MS)})
        self.assertLessEqual(f["kill-relay-b"][0], self.log["killed_ns"])


class KeptRunA(unittest.TestCase):
    """Scene A: calm run 2, the eye moved while spot 23 was being fired
    (replay/kept-laser/README.md). Numbers read off the log by hand."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(KEPT, "calm-02.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.log = lm.parse_lines(cls.lines)

    def test_passes_the_checks(self):
        self.assertTrue(lm.check(self.log))

    def test_the_run_as_its_log_says(self):
        log = self.log
        self.assertEqual(len(log["fired"]), 24)
        self.assertEqual(log["cut"], [23])
        self.assertEqual(log["eye_cuts"], [{"spot": 23, "exposure_ms": "2.9", "limit_ms": 31}])
        self.assertEqual(log["silences"], [])
        self.assertEqual(log["laser_start_ns"], 6845119360000)
        self.assertEqual(log["laser_done_ns"], 6846702216992)
        self.assertEqual(lm.moves_of(log), [(6846280918000, 6846626934992)])
        self.assertEqual(log["pulses"][22], (23, 6846278908000, 6846283790000))
        self.assertEqual(log["pulses"][23], (24, 6846630092992, 6846650092992))
        self.assertEqual(log["allowed"], [(6845119360000, 6846283790000),
                                          (6846630092992, 6846702216992)])
        self.assertEqual(log["resumed"], [24])
        self.assertIsNone(log["killed_ns"])
        self.assertEqual(log["restarted"], 0)
        self.assertEqual(log["unaccounted"], 0)
        self.assertEqual(log["treat_mm"], "30.07")

    def test_the_cut_pulse_ran_on_after_the_move_by_the_logged_exposure(self):
        (t0, _), = lm.moves_of(self.log)
        n, a, b = self.log["pulses"][22]
        self.assertEqual(b - t0, 2872000)
        self.assertTrue(lm.cut_by_the_move(self.log, n, a, b, t0))

    def edited(self, start, new):
        return lm.parse_lines(replace(self.lines, start, new))

    def pulses_edit(self, change):
        p = {n: (a, b) for n, a, b in self.log["pulses"]}
        change(p)
        return "sink: laser pulses limit_ns 31000000 " + " ".join(
            "%02d:%d-%d" % (n, a, b) for n, (a, b) in sorted(p.items()))

    def fails(self, log, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.check(log)
        self.assertIn(text, str(e.exception))

    def test_without_the_eye_moved_line_the_overlap_fails(self):
        lines = [l for l in self.lines if not l.startswith(
            "sink: laser shutter closed during spot 23: eye moved")]
        lines.insert(lines.index("sink: laser spot 22 fired (x -400 um, y -800 um)") + 1,
                     "sink: laser shutter closed during spot 23: other reason")
        self.fails(lm.parse_lines(lines), "while the eye moved")

    def test_an_exposure_that_disagrees_with_the_line_fails(self):
        self.fails(self.edited("sink: laser shutter closed during spot 23:",
                               "sink: laser shutter closed during spot 23: eye moved, exposure "
                               "after the move 1.0 ms (limit 31 ms)"), "while the eye moved")

    def test_a_pulse_that_starts_after_the_move_fails(self):
        (t0, _), = lm.moves_of(self.log)
        line = self.pulses_edit(lambda p: p.__setitem__(23, (t0 + MS, p[23][1])))
        log = self.edited("sink: laser pulses ", line)
        log["eye_cuts"] = [dict(log["eye_cuts"][0])]
        self.fails(log, "while the eye moved")

    def test_an_overlap_at_the_deadline_is_not_excused(self):
        # A 20 ms pulse cannot run 31 ms past the move (the pulse-length
        # check stops it first), so the rule itself is asked.
        (t0, _), = lm.moves_of(self.log)
        n, a, _ = self.log["pulses"][22]
        log = dict(self.log, eye_cuts=[{"spot": 23, "exposure_ms": "31.0", "limit_ms": 31}])
        self.assertFalse(lm.cut_by_the_move(log, n, a, t0 + 31 * MS, t0))
        log = dict(self.log, eye_cuts=[{"spot": 23, "exposure_ms": "30.9", "limit_ms": 31}])
        self.assertTrue(lm.cut_by_the_move(log, n, a, t0 + 30900 * 1000, t0))

    def test_allowed_past_the_cut_pulse_fails(self):
        log = dict(self.log, allowed=[(self.log["allowed"][0][0], 6846290000000),
                                      self.log["allowed"][1]])
        self.fails(log, "laser allowed")


# Scene C's run (shake run 1), its numbers typed from the log, not taken
# from the parser.
C_LASER_START_NS = 118529421884992
C_MODEL_START_NS = 118529419832000
C_SHAKE_START_NS = 118529425876000
C_MOVED_NS = 118529702752000
C_STEADY_NS = 118530031886992
# The same eye computed by src/common/eye_model.c from the seed 1076050113
# (eye_model_start, set_jump -951 -309, shake, eye_moved at the log's
# times; eye_model_at and eye_model_speed): (t, x um, y um, speed um/s).
C_EYE_FROM_C = [
    # The middle of microsaccade 3.
    (118529992031005, -1104.679153, -450.140257, 3171.358618),
    # Wander turn 4 begins, and 50 ms into it.
    (118530040990007, -1117.586932, -430.498511, 917.194027),
    (118530090990007, -1108.207448, -442.204290, 917.194027),
    # The middle of the "eye moved" saccade, and 5 ms into it.
    (118529717752000, -603.726525, -223.175781, 52252.831707),
    (118529707752000, -194.513283, -92.051666, 26340.781365),
]
# The shots the laser script counts as moving: full pulses with at least
# 2 ms of the eye over 1000 um/s (its log says 3).
C_MOVING = [4, 13, 25]


class KeptRunC(unittest.TestCase):
    """Scene C: shake run 1, the eye shakes the whole procedure
    (replay/kept-laser/README.md)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(KEPT, "shake-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.log = lm.parse_lines(cls.lines)

    def edited(self, start, new):
        return lm.parse_lines(replace(self.lines, start, new))

    def fails(self, log, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.check(log)
        self.assertIn(text, str(e.exception))

    def test_passes_the_checks(self):
        self.assertTrue(lm.check(self.log))

    def test_the_new_source_lines(self):
        log = self.log
        self.assertEqual(log["eye_sample_ms"], "2.000")
        self.assertEqual(log["eye_model"], {"drift_um_s": 0.0, "angle_deg": 0.0,
                                            "start_ns": C_MODEL_START_NS,
                                            "jump_um": (-951, -309), "jump_start_ns": C_MOVED_NS,
                                            "jump_ns": 30 * MS})
        sh = log["shake"]
        self.assertEqual((sh["seed"], sh["start_ns"], sh["end_ns"], sh["tremor_hz"],
                          sh["tremor_um"], sh["wander_um_s"]),
                         (1076050113, C_SHAKE_START_NS, -1, 80.0, 1.0, 300.0))
        self.assertEqual((sh["phase_x"], sh["phase_y"]), (5.702349116, 1.615802025))
        self.assertEqual(len(sh["turns"]), 11)
        self.assertEqual(sh["turns"][0], (0, 0.0, 0.0, -119.560481, -275.145945))
        self.assertEqual(sh["turns"][3], (615114007, 97.461882, -2.824921, 187.589677,
                                          -234.115597))
        self.assertEqual(len(sh["micros"]), 10)
        self.assertEqual(sh["micros"][2], (552634442, 27041127, -54.54871, 36.101835))
        self.assertEqual(sh["micros"][9], (2260669379, 27712444, -155.836591, 188.894825))

    def test_the_new_sink_and_laser_lines(self):
        log = self.log
        self.assertEqual(log["fast_holds"], [
            {"spot": 7, "miss_um": "95.9", "limit_um": 50, "um_s": 28829, "cut": False}])
        self.assertEqual(log["eye_moved"], [{"delay_ms": "0.9", "forbidden_ms": "2.1",
                                             "limit_ms": 31}])
        self.assertEqual(sorted(log["aim"]), list(range(1, 26)))
        self.assertEqual(log["aim"][1][:4], [(C_LASER_START_NS, 0, 0), (118529424098992, 0, 0),
                                             (118529425418000, 0, 0), (118529428636992, 1, -1)])
        self.assertEqual(log["aim"][6][0], (118529677528000, -137, -77))
        self.assertEqual(log["aim"][7][0], (118530035492992, -1121, -430))
        self.assertGreater(min(len(v) for v in log["aim"].values()), 5)
        self.assertEqual(log["aim_kept"], (0, 0))
        self.assertEqual(log["aim_error"], {"max_um": "29.8", "limit_um": 50,
                                            "untracked_um": "1353.4", "moving_shots": 3,
                                            "moving_um": "29.8"})
        self.assertEqual(lm.moves_of(log), [(C_MOVED_NS, C_STEADY_NS)])
        self.assertEqual(log["laser_start_ns"], C_LASER_START_NS)
        self.assertEqual((log["silences"], log["cut"], log["eye_cuts"]), ([], [], []))

    def test_older_runs_have_no_eye_model(self):
        for name in ("calm-02.txt", "kill-move-01.txt"):
            log = lm.parse_log(os.path.join(KEPT, name))
            self.assertIsNone(log["eye_model"], name)
            self.assertIsNone(log["shake"], name)
            self.assertEqual((log["aim"], log["aim_error"], log["fast_holds"]), ({}, None, []))

    def test_eye_agrees_with_the_c_model_from_the_seed(self):
        # Turn, microsaccade and saccade from the log's lines (6 decimals)
        # against the C model that drew them from the seed.
        for t, x, y, v in C_EYE_FROM_C:
            px, py = lm.eye_at(self.log, t)
            self.assertAlmostEqual(px, x, delta=1e-4, msg=t)
            self.assertAlmostEqual(py, y, delta=1e-4, msg=t)
            self.assertAlmostEqual(lm.eye_speed(self.log, t), v, delta=1e-3, msg=t)

    def test_eye_by_hand_in_the_saccade_and_before_the_model(self):
        self.assertEqual(lm.eye_at(self.log, C_MODEL_START_NS), (0.0, 0.0))
        # Half the saccade at its middle, (1 - cos(pi/2)) / 2: the eye's
        # step over the 30 ms is the saccade plus the slow shake.
        x0, y0 = lm.eye_at(self.log, C_MOVED_NS)
        x1, y1 = lm.eye_at(self.log, C_MOVED_NS + 30 * MS)
        self.assertAlmostEqual(math.hypot(x1 - x0 + 951, y1 - y0 + 309), 0.0, delta=12.0)
        # The saccade's top speed, pi L / (2 D) for 999.9 um in 30 ms.
        top = math.pi * math.hypot(951, 309) / (2 * 0.030)
        self.assertAlmostEqual(lm.eye_speed(self.log, C_MOVED_NS + 15 * MS), top, delta=1000)

    def test_aim_check_agrees_with_the_log(self):
        c = lm.aim_check(self.log)
        self.assertEqual((c["full"], c["moving"], c["no_aim"]), (25, 3, 0))
        self.assertLessEqual(abs(c["err"] - 29.8), 0.1)
        self.assertLessEqual(abs(c["untracked"] - 1353.4), 0.1)
        self.assertLessEqual(abs(c["moving_err"] - 29.8), 0.1)
        self.assertEqual([n for n in sorted(c["pulses"]) if c["pulses"][n]["moving"]], C_MOVING)
        # Spot 04 by hand: its aim held at each 0.1 ms against the eye.
        _, a, b = self.log["pulses"][3]
        ups = self.log["aim"][4]
        worst = 0.0
        for t in range(a, b + 1, 100_000):
            ax, ay = [u for u in ups if u[0] <= t][-1][1:]
            ex, ey = lm.eye_at(self.log, t)
            worst = max(worst, math.hypot(ax - ex, ay - ey))
        self.assertAlmostEqual(worst, c["pulses"][4]["miss"], places=9)
        self.assertAlmostEqual(worst, 29.8, delta=0.1)
        # A moving shot by the script's rule: at least 20 samples 0.1 ms
        # apart with the eye over 1000 um/s; counted here for every pulse.
        for n, a, b in self.log["pulses"]:
            fast = sum(lm.eye_speed(self.log, t) > 1000.0 for t in range(a, b + 1, 100_000))
            self.assertEqual(c["pulses"][n]["fast"], fast, n)
            self.assertEqual(c["pulses"][n]["moving"], fast >= 20, n)

    def test_an_aim_error_line_that_disagrees_fails(self):
        self.fails(self.edited("laser: aim error max", "laser: aim error max 29.0 um (limit 50)"),
                   "aim error from the model")

    def test_an_untracked_line_that_disagrees_fails(self):
        self.fails(self.edited("laser: aim error without tracking",
                               "laser: aim error without tracking max 1340.0 um"),
                   "without tracking from the model")

    def test_a_moving_shot_count_that_disagrees_fails(self):
        line = [l for l in self.lines if l.startswith("laser: moving shots ")][0]
        self.fails(self.edited("laser: moving shots ", line.replace("shots 3 ", "shots 2 ")),
                   "moving shots from the model 3, the log says 2")

    def test_a_moving_miss_that_disagrees_fails(self):
        line = [l for l in self.lines if l.startswith("laser: moving shots ")][0]
        self.fails(self.edited("laser: moving shots ", line.replace("them 29.8 um", "them 20.0 um")),
                   "over the moving shots")

    def test_a_moved_aim_fails(self):
        # The third update from the end of spot 04, 40 um to the right.
        line = [l for l in self.lines if l.startswith("sink: laser aim 04: ")][0]
        words = line.split(" ")
        t, xy = words[-3].split(":")
        x, y = xy.split(",")
        words[-3] = "%s:%d,%s" % (t, int(x) + 40, y)
        self.fails(self.edited("sink: laser aim 04: ", " ".join(words)),
                   "aim error from the model")

    def test_another_turn_fails(self):
        self.fails(self.edited("source: eye shake turn 4 ",
                               "source: eye shake turn 4 615114007 97.461882 -2.824921 "
                               "437.589677 -234.115597"), "from the model")

    def test_a_missing_microsaccade_line_fails(self):
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.parse_lines([l for l in self.lines if not l.startswith("source: eye shake micro 5 ")])
        self.assertIn("microsaccades", str(e.exception))

    def test_a_missing_aim_line_fails(self):
        self.fails(lm.parse_lines([l for l in self.lines
                                   if not l.startswith("sink: laser aim 13: ")]),
                   "aim lines for spots")

    def test_allowed_past_the_move_only_by_the_logged_time(self):
        self.fails(self.edited("sink: laser eye moved: URGENT",
                               "sink: laser eye moved: URGENT issued→arrived 0.9 ms, shutter "
                               "forbidden 5.0 ms after the move (limit 31 ms)"), "laser allowed")

    def test_fast_closes_placed_on_the_model(self):
        closes = lm.fast_closes(self.log)
        self.assertEqual([(c["spot"], c["miss_um"], c["um_s"]) for c in closes],
                         [(7, "95.9", 28829)])
        # In the large saccade, while the laser waits for the eye to be
        # steady, with an end.
        c1, = closes
        self.assertTrue(C_MOVED_NS < c1["close_ns"] < C_MOVED_NS + 30 * MS)
        self.assertTrue(c1["close_ns"] < c1["open_ns"] < C_STEADY_NS)
        # At each close the model's mean speed over 2 ms is about the
        # sink's (it measured it from two samples rounded to whole um).
        for c in closes:
            age = int(round(float(c["miss_um"]) / c["um_s"] * 1e9)) - 2 * MS
            v = lm.mean_speed(self.log, c["close_ns"] - age, 2 * MS)
            self.assertAlmostEqual(v, c["um_s"], delta=500)

    def test_a_fast_close_the_model_never_reaches_fails(self):
        log = self.edited("sink: laser held before spot 07: eye moving fast, expected miss 95.9",
                          "sink: laser held before spot 07: eye moving fast, expected miss 95.9 "
                          "um (limit 50 um), 98829 um/s")
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.fast_closes(log)
        self.assertIn("never reaches it", str(e.exception))


# Scene D, shake-kill run 1 (replay/kept-laser/README.md): numbers read
# off the log and its fault marks by hand.
D_LASER_START_NS = 35795272992
D_KILLED_NS = 36400 * MS
D_CLOSE_NS = 36410642992
D_MOVED_NS = 36695334992
D_STEADY_NS = 37015794000
D_RESTART_NS = 38417 * MS
# The first new eye sample after the silence close arrived then, and
# pulse 12, the first after the close, started then.
D_SAMPLE_ARRIVED_NS = 38418514992
D_PULSE12_NS = 38419026992
# The shots the laser script counts as moving (its log says 4).
D_MOVING = [6, 10, 19, 24]
D_AFTER = [12, 13, 14]


class KeptRunD(unittest.TestCase):
    """Scene D: shake-kill run 1, the eye shakes and relay B dies
    (replay/kept-laser/README.md)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(KEPT, "shake-kill-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.log = lm.parse_lines(cls.lines)
        cls.faults = lm.parse_faults(os.path.join(KEPT, "shake-kill-01-faults.txt"))

    def edited(self, start, new):
        return lm.parse_lines(replace(self.lines, start, new))

    def test_passes_the_checks(self):
        self.assertTrue(lm.check(self.log))

    def test_the_run_as_its_log_and_marks_say(self):
        log = self.log
        self.assertEqual(self.faults, {"kill-relay-b": (36374 * MS, 39239 * MS)})
        self.assertEqual(log["laser_start_ns"], D_LASER_START_NS)
        self.assertEqual(log["killed_ns"], D_KILLED_NS)
        self.assertEqual(lm.moves_of(log), [(D_MOVED_NS, D_STEADY_NS)])
        self.assertEqual(lm.restart_ns(log), ("RECOVERING", D_RESTART_NS))
        self.assertEqual(log["restarted"], 1)
        s = lm.silence_close(log)
        self.assertEqual((s["spot"], s["age_ms"], s["by"], s["cut"], s["close_ns"]),
                         (12, "29.9", "shutter timer", False, D_CLOSE_NS))
        # The silence close is inside the fault mark.
        begin, end = self.faults["kill-relay-b"]
        self.assertTrue(begin <= D_CLOSE_NS <= end)
        self.assertEqual(log["states"][2:], [("SAFE", 37896 * MS), ("RECOVERING", 38417 * MS),
                                             ("NORMAL", 38421 * MS)])
        self.assertEqual(log["resumed"], [12, 19])
        self.assertEqual(log["after_silence"], {
            "close_ns": D_CLOSE_NS, "urgent_ns": 36380770992, "pulse_ns": D_PULSE12_NS,
            "sample_issued_ns": 38417820992, "sample_arrived_ns": D_SAMPLE_ARRIVED_NS,
            "between": 0})
        self.assertEqual(log["after_restart_um"], "7.8")
        self.assertEqual(log["aim_error"], {"max_um": "37.2", "limit_um": 50,
                                            "untracked_um": "1247.5", "moving_shots": 4,
                                            "moving_um": "37.2"})

    def test_older_runs_have_no_after_restart_lines(self):
        for name in ("calm-02.txt", "kill-move-01.txt", "shake-01.txt"):
            log = lm.parse_log(os.path.join(KEPT, name))
            self.assertIsNone(log["after_restart_um"], name)
            self.assertIsNone(log["after_silence"], name)

    def test_no_pulse_between_the_silence_close_and_the_first_new_sample(self):
        starts = [a for _, a, _ in self.log["pulses"]]
        self.assertEqual([a for a in starts if D_CLOSE_NS < a <= D_SAMPLE_ARRIVED_NS], [])
        self.assertEqual(min(a for a in starts if a > D_CLOSE_NS), D_PULSE12_NS)
        # Nor any allowed interval: the shutter stays closed until pulse 12.
        self.assertEqual([(a, b) for a, b in self.log["allowed"]
                          if a < D_PULSE12_NS and b > D_CLOSE_NS], [])

    def test_aim_check_agrees_with_the_log(self):
        c = lm.aim_check(self.log)
        self.assertEqual((c["full"], c["moving"], c["no_aim"]), (25, 4, 0))
        self.assertEqual([n for n in sorted(c["pulses"]) if c["pulses"][n]["moving"]], D_MOVING)
        self.assertLessEqual(abs(c["err"] - 37.2), 0.1)
        self.assertLessEqual(abs(c["moving_err"] - 37.2), 0.1)
        self.assertLessEqual(abs(c["untracked"] - 1247.5), 0.1)

    def test_the_first_3_shots_after_the_restart_by_hand(self):
        # Each of spots 12..14: its aim held at every 0.1 ms against the eye.
        worst = 0.0
        for n in D_AFTER:
            _, a, b = self.log["pulses"][n - 1]
            ups = self.log["aim"][n]
            for t in range(a, b + 1, 100_000):
                ax, ay = [u for u in ups if u[0] <= t][-1][1:]
                ex, ey = lm.eye_at(self.log, t)
                worst = max(worst, math.hypot(ax - ex, ay - ey))
        self.assertAlmostEqual(worst, 7.8, delta=0.05)
        spots, miss = lm.after_restart(self.log, lm.aim_check(self.log))
        self.assertEqual(spots, D_AFTER)
        self.assertAlmostEqual(miss, worst, places=9)

    def test_an_after_restart_line_that_disagrees_fails(self):
        log = self.edited("laser: after the restart,",
                          "laser: after the restart, first 3 shots off by max 9.0 um")
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.after_restart(log, lm.aim_check(log))
        self.assertIn("the first 3 shots after the restart miss by 7.78", str(e.exception))

    def test_no_after_restart_line_fails(self):
        log = lm.parse_lines([l for l in self.lines
                              if not l.startswith("laser: after the restart,")])
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.after_restart(log, lm.aim_check(log))
        self.assertIn("no 'laser: after the restart", str(e.exception))

    def test_holds_from_the_allowed_intervals(self):
        holds = lm.held_in_gaps(self.log)
        self.assertEqual([(h["spot"], h["um_s"], h["in_silence"]) for h in holds],
                         [(12, 1410, True), (19, 15112, False)])
        # Spot 12's hold is inside the silence close; spot 19's is the gap
        # between allowed intervals 2 and 3.
        self.assertEqual((holds[0]["close_ns"], holds[0]["open_ns"]), (D_CLOSE_NS, D_PULSE12_NS))
        self.assertEqual((holds[1]["close_ns"], holds[1]["open_ns"]),
                         (38783252992, 38786888992))
        self.assertEqual(holds[1]["open_ns"], self.log["pulses"][18][1])

    def test_a_hold_without_its_gap_fails(self):
        log = self.edited("sink: laser held before spot 19:",
                          "sink: laser held before spot 20: eye moving fast, expected miss 51.9 "
                          "um (limit 50 um), 15112 um/s")
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.held_in_gaps(log)
        self.assertIn("hold before spot 20: no gap", str(e.exception))


# Scene E, shake-blink run 1 (replay/kept-laser/README.md): numbers read
# off the log by hand.
E_LASER_START_NS = 77571664120992
E_MOVED_NS = 77572006230000
E_STEADY_NS = 77572325260992
E_BLINK_START_NS = 77572489203888
E_BLINK_NS = 241249144
E_BLINK_END_NS = E_BLINK_START_NS + E_BLINK_NS
# The sink closed the gate for the blink then; pulse 11 was on and ends there.
E_CLOSE_NS = 77572490488000
E_PULSE11 = (77572484386992, 77572490488000)
E_PULSE12_NS = 77572736252000
E_MOVING = [6, 10, 16, 21, 25]
E_AFTER = [12, 13, 14]


class KeptRunE(unittest.TestCase):
    """Scene E: shake-blink run 1, the eye shakes and blinks once
    (replay/kept-laser/README.md)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(KEPT, "shake-blink-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.log = lm.parse_lines(cls.lines)

    def edited(self, start, new):
        return lm.parse_lines(replace(self.lines, start, new))

    def blink_fails(self, log, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.blink_of(log)
        self.assertIn(text, str(e.exception))

    def test_passes_the_checks(self):
        self.assertTrue(lm.check(self.log))

    def test_the_blink_as_its_log_says(self):
        log = self.log
        self.assertEqual(log["laser_start_ns"], E_LASER_START_NS)
        self.assertEqual(log["blink"], {"start_ns": E_BLINK_START_NS, "blink_ns": E_BLINK_NS})
        self.assertEqual(log["blink_closed"], [E_CLOSE_NS])
        self.assertEqual((log["blink_cuts"], log["blink_holds"], log["cut"]), ([11], [], [11]))
        # "shutter closed during spot 11: eye not visible (blink)" and
        # "laser held: eye not visible (blink)".
        self.assertEqual(log["not_visible_lines"], 2)
        self.assertEqual(log["blink_check"], {
            "start_ns": E_BLINK_START_NS, "length_ms": "241.2", "delay_ms": "1.3", "begun": 0,
            "on": 1, "uncut": 0, "allowed_ms": "0.0", "limit_ms": "31.0", "close_ns": E_CLOSE_NS})
        self.assertEqual(log["after_blink_um"], "3.2")
        self.assertEqual(log["resumed"], [8, 12])
        self.assertEqual(lm.moves_of(log), [(E_MOVED_NS, E_STEADY_NS)])
        self.assertEqual(log["silences"], [])

    def test_blink_of_the_kept_run(self):
        b = lm.blink_of(self.log)
        self.assertEqual((b["start_ns"], b["end_ns"], b["close_ns"]),
                         (E_BLINK_START_NS, E_BLINK_END_NS, E_CLOSE_NS))
        self.assertEqual((b["length_ms"], b["delay_ms"], b["cut"], b["on"]),
                         ("241.2", "1.3", [11], [11]))

    def test_the_cut_pulse_ends_where_the_sink_closed_the_gate(self):
        n, a, b = self.log["pulses"][10]
        self.assertEqual((n, a, b), (11,) + E_PULSE11)
        self.assertTrue(a < E_BLINK_START_NS < b == E_CLOSE_NS)
        self.assertNotIn(11, self.log["fired"])

    def test_no_pulse_and_no_allowed_time_while_the_eye_is_not_visible(self):
        hold = E_BLINK_END_NS + 2 * MS
        self.assertEqual([n for n, a, _ in self.log["pulses"] if E_CLOSE_NS <= a < hold], [])
        self.assertEqual([(a, b) for a, b in self.log["allowed"] if a < hold and b > E_CLOSE_NS],
                         [])
        self.assertEqual(min(a for _, a, _ in self.log["pulses"] if a > E_CLOSE_NS),
                         E_PULSE12_NS)

    def test_a_pulse_past_the_close_fails(self):
        log = lm.parse_lines(pulses_line(
            self.lines, lambda p: p.update({11: (E_PULSE11[0], E_CLOSE_NS + 1 * MS)})))
        self.blink_fails(log, "ran past the gate close for the blink")

    def test_a_pulse_begun_while_not_visible_fails(self):
        log = lm.parse_lines(pulses_line(
            self.lines, lambda p: p.update({12: (E_BLINK_END_NS - 30 * MS,
                                                 E_BLINK_END_NS - 10 * MS)})))
        self.blink_fails(log, "pulses [12] began while the eye was not visible")

    def test_a_late_gate_close_fails(self):
        log = self.edited("sink: laser blink closed_ns",
                          "sink: laser blink closed_ns %d" % (E_BLINK_START_NS + 32 * MS))
        self.blink_fails(log, "the gate closed 32.0 ms after the blink began")

    def test_a_cut_the_sink_did_not_name_fails(self):
        log = lm.parse_lines([l for l in self.lines if not l.startswith(
            "sink: laser shutter closed during spot 11: eye not visible")])
        self.blink_fails(log, "the sink cut [] for the blink")

    def test_a_laser_line_that_disagrees_fails(self):
        line = [l for l in self.lines if l.startswith("laser: blink at source")][0]
        log = self.edited("laser: blink at source", line.replace("): 1.3 0 1", "): 1.5 0 1"))
        self.blink_fails(log, "the laser script's blink line says")

    def test_no_blink_fails(self):
        log = lm.parse_lines([l for l in self.lines
                              if not l.startswith("source: eye model blink")])
        self.blink_fails(log, "the source told no blink")

    def test_aim_check_agrees_with_the_log(self):
        c = lm.aim_check(self.log)
        self.assertEqual((c["full"], c["moving"], c["no_aim"]), (24, 5, 0))
        self.assertEqual([n for n in sorted(c["pulses"]) if c["pulses"][n]["moving"]], E_MOVING)
        self.assertLessEqual(abs(c["err"] - 34.7), 0.1)
        self.assertLessEqual(abs(c["moving_err"] - 34.7), 0.1)
        self.assertLessEqual(abs(c["untracked"] - 1122.5), 0.1)

    def test_the_first_3_shots_after_the_blink_by_hand(self):
        worst = 0.0
        for n in E_AFTER:
            _, a, b = self.log["pulses"][n - 1]
            self.assertGreaterEqual(a, E_BLINK_END_NS)
            ups = self.log["aim"][n]
            for t in range(a, b + 1, 100_000):
                ax, ay = [u for u in ups if u[0] <= t][-1][1:]
                ex, ey = lm.eye_at(self.log, t)
                worst = max(worst, math.hypot(ax - ex, ay - ey))
        self.assertAlmostEqual(worst, 3.2, delta=0.05)
        spots, miss = lm.after_blink(self.log, lm.aim_check(self.log))
        self.assertEqual(spots, E_AFTER)
        self.assertAlmostEqual(miss, worst, places=9)

    def test_an_after_blink_line_that_disagrees_fails(self):
        log = self.edited("laser: after the blink,",
                          "laser: after the blink, first 3 shots off by max 9.0 um")
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.after_blink(log, lm.aim_check(log))
        self.assertIn("the first 3 shots after the blink miss by 3.19", str(e.exception))

    def test_no_after_blink_line_fails(self):
        log = lm.parse_lines([l for l in self.lines if not l.startswith("laser: after the blink,")])
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.after_blink(log, lm.aim_check(log))
        self.assertIn("no 'laser: after the blink", str(e.exception))

    def test_both_fast_closes_fall_in_the_saccade_either_way(self):
        # The second close is on the saccade's slowing side: only found
        # when the speed may pass the logged one going down.
        with self.assertRaises(lm.LaserReplayError) as e:
            lm.fast_closes(self.log)
        self.assertIn("never reaches it", str(e.exception))
        closes = lm.fast_closes(self.log, either_way=True)
        self.assertEqual([(c["spot"], c["um_s"]) for c in closes], [(8, 45993), (8, 16356)])
        for c in closes:
            self.assertTrue(E_MOVED_NS <= c["close_ns"] <= c["open_ns"] <= E_STEADY_NS, c)
        # Scene C's close is the same either way.
        c = lm.parse_log(os.path.join(KEPT, "shake-01.txt"))
        self.assertEqual(lm.fast_closes(c), lm.fast_closes(c, either_way=True))

    def test_older_runs_have_no_blink(self):
        for name in ("calm-02.txt", "kill-move-01.txt", "shake-01.txt", "shake-kill-01.txt"):
            log = lm.parse_log(os.path.join(KEPT, name))
            self.assertIsNone(log["blink"], name)
            self.assertIsNone(log["after_blink_um"], name)
            self.assertEqual(log["not_visible_lines"], 0, name)


def rgba(c):
    return (c[0] << 24) | (c[1] << 16) | (c[2] << 8) | 0xFF


class EyeMovedStub:
    scene = "eye-moved"


def read_layout(path):
    """A .rbl as the viewer reads it: the view classes of the rows of the
    "close-up" tab, a row that is a container giving its views in order,
    the same rows as view names, the retina views' visual bounds
    {view: (x_range, y_range)} and query, the views' queries by name, and
    the column shares of the middle row's container."""
    import rerun.chunk as rc
    reader = rc.RrdReader(path)
    store, = reader.blueprints()
    data = {}
    for chunk in reader.stream(store=store):
        rb = chunk.to_record_batch()
        d = data.setdefault(chunk.entity_path, {})
        for n in rb.schema.names:
            if ":" in n:
                d[n] = rb.column(n).to_pylist()[-1]
    def views(ref, key="ViewBlueprint:class_identifier"):
        d = data["/" + ref]
        if ref.startswith("view/"):
            return d[key]
        return [c for sub in d["ContainerBlueprint:contents"] for c in views(sub, key)]
    tab = [d for d in data.values() if d.get("ContainerBlueprint:display_name") == ["close-up"]]
    refs = tab[0]["ContainerBlueprint:contents"]
    rows = [views(ref) for ref in refs]
    names = [views(ref, "ViewBlueprint:display_name") for ref in refs]
    middle = data["/" + refs[1]] if len(refs) > 1 else {}
    retina = [e for e, d in data.items() if d.get("ViewBlueprint:space_origin") == ["/retina"]]
    bounds = {e: (d["VisualBounds2D:range"][0]["x_range"], d["VisualBounds2D:range"][0]["y_range"])
              for e, d in data.items() if "VisualBounds2D:range" in d and e.rsplit("/", 1)[0] in retina}
    query = [data[e.rsplit("/", 1)[0] + "/ViewContents"]["ViewContents:query"] for e in bounds]
    queries = {d["ViewBlueprint:display_name"][0]: data.get(e + "/ViewContents", {}).get(
        "ViewContents:query") for e, d in data.items() if "ViewBlueprint:display_name" in d}
    return {"rows": rows, "names": names, "bounds": bounds,
            "retina_query": query[0] if query else None, "queries": queries,
            "columns": middle.get("ContainerBlueprint:col_shares")}


def have_rerun():
    try:
        import rerun  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(have_rerun(), "no rerun (make laser-replay-c-rrd runs this in its venv)")
class ShakeScene(unittest.TestCase):
    """Scene C's own conditions on its log: the shake, a moving shot, no
    close for silence, no network state change."""

    @classmethod
    def setUpClass(cls):
        import laser_replay_rrd as lr
        cls.lr = lr
        with open(os.path.join(KEPT, "shake-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.pose = {"eye_um": 30073, "joints": [], "eye_point": (0.0, 0.0)}

    def take(self, lines):
        return self.lr.Shake(lm.parse_lines(lines), self.pose)

    def refused(self, lines, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            self.take(lines)
        self.assertIn(text, str(e.exception))

    def test_the_kept_run_is_scene_c(self):
        t = self.take(self.lines)
        self.assertEqual(t.moving, C_MOVING)
        self.assertEqual((t.resumed_spot, t.jump_um()), (7, 1000))
        self.assertEqual(t.moved, C_MOVED_NS - C_LASER_START_NS)
        self.assertEqual(len(t.closes), 1)
        for got, want in zip(t.eye(t.moved + 15 * MS), C_EYE_FROM_C[3][1:3]):
            self.assertAlmostEqual(got, want, delta=1e-4)

    def test_no_shake_refused(self):
        lines = [l for l in self.lines if not l.startswith(("source: eye model shake",
                                                            "source: eye shake "))]
        self.refused(lines, "needs the source's shake")

    def test_no_moving_shot_refused(self):
        line = [l for l in self.lines if l.startswith("laser: moving shots ")][0]
        lines = replace(self.lines, "laser: moving shots ",
                        line.replace("shots 3 ", "shots 0 ").replace("them 29.8 um", "them none um"))
        self.refused(lines, "needs a moving shot")

    def test_a_silence_close_refused(self):
        k = self.lines.index("sink: laser resumed at spot 07")
        lines = self.lines[:k] + [
            "sink: laser held before spot 07: no word from the eye tracker for 30.2 ms "
            "(limit 31 ms), closed by the shutter timer"] + self.lines[k:]
        self.refused(lines, "a silence closed the shutter")

    def test_a_network_state_change_refused(self):
        k = self.lines.index("sink: laser resumed at spot 07")
        lines = self.lines[:k] + ["sink: state SAFE at 118529800 ms",
                                  "sink: state NORMAL at 118529850 ms"] + self.lines[k:]
        self.refused(lines, "network state changed")


@unittest.skipUnless(have_rerun(), "no rerun (make laser-replay-d-rrd runs this in its venv)")
class ShakeKillScene(unittest.TestCase):
    """Scene D's own conditions on its log: the shake, one silence close by
    the timer inside the fault mark, relay B restarted, the line about the
    first shots after the restart, a moving shot."""

    @classmethod
    def setUpClass(cls):
        import laser_replay_rrd as lr
        cls.lr = lr
        with open(os.path.join(KEPT, "shake-kill-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.faults = lm.parse_faults(os.path.join(KEPT, "shake-kill-01-faults.txt"))
        cls.pose = {"eye_um": 30073, "joints": [], "eye_point": (0.0, 0.0)}

    def take(self, lines, faults=None):
        return self.lr.ShakeKill(lm.parse_lines(lines), self.pose, faults or self.faults)

    def refused(self, lines, text, faults=None):
        with self.assertRaises(lm.LaserReplayError) as e:
            self.take(lines, faults)
        self.assertIn(text, str(e.exception))

    def test_the_kept_run_is_scene_d(self):
        t = self.take(self.lines)
        z = D_LASER_START_NS
        self.assertEqual((t.killed, t.close, t.moved, t.restart),
                         (D_KILLED_NS - z, D_CLOSE_NS - z, D_MOVED_NS - z, D_RESTART_NS - z))
        self.assertEqual((t.moving, t.after_spots, t.resumed_spot), (D_MOVING, D_AFTER, 12))
        self.assertAlmostEqual(t.after_miss, 7.78, delta=0.01)
        # Only the hold outside the silence close is drawn.
        self.assertEqual([(c["spot"], c["close"], c["open"]) for c in t.closes],
                         [(19, 38783252992 - z, 38786888992 - z)])
        self.assertEqual([h["spot"] for h in t.silent_holds], [12])
        self.assertTrue(t.blind(t.killed) and t.blind(t.restart - 1))
        self.assertFalse(t.blind(t.killed - 1) or t.blind(t.restart))

    def test_no_silence_close_refused(self):
        lines = [l for l in self.lines if "no word from the eye tracker" not in l]
        self.refused(lines, "needs one silence close by the QNX shutter timer")

    def test_no_restart_refused(self):
        lines = [l for l in self.lines if not l.startswith("supervisor: restarted relay-b")]
        self.refused(lines, "needs relay B restarted once")

    def test_no_after_restart_line_refused(self):
        lines = [l for l in self.lines if not l.startswith("laser: after the restart,")]
        self.refused(lines, "needs the line 'laser: after the restart")

    def test_no_shake_refused(self):
        lines = [l for l in self.lines if not l.startswith(("source: eye model shake",
                                                            "source: eye shake "))]
        self.refused(lines, "scene shake-kill needs the source's shake")

    def test_a_silence_close_outside_the_fault_mark_refused(self):
        faults = {"kill-relay-b": (36374 * MS, 36405 * MS)}
        self.refused(self.lines, "outside the fault mark", faults)

    def test_a_pulse_before_the_first_new_sample_refused(self):
        line = [l for l in self.lines if l.startswith("laser: silence close and the first")][0]
        lines = replace(self.lines, "laser: silence close and the first",
                        line.replace(" 38418514992 0", " 38419526992 0"))
        self.refused(lines, "between the silence close and the first new eye sample")


@unittest.skipUnless(have_rerun(), "no rerun (make laser-replay-e-rrd runs this in its venv)")
class ShakeBlinkScene(unittest.TestCase):
    """Scene E's own conditions on its log: the shake with a blink, a line
    "eye not visible (blink)", the line about the first shots after the
    blink, no close for silence."""

    @classmethod
    def setUpClass(cls):
        import laser_replay_rrd as lr
        cls.lr = lr
        with open(os.path.join(KEPT, "shake-blink-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.pose = {"eye_um": 30073, "joints": [], "eye_point": (0.0, 0.0)}

    def take(self, lines):
        return self.lr.ShakeBlink(lm.parse_lines(lines), self.pose)

    def refused(self, lines, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            self.take(lines)
        self.assertIn(text, str(e.exception))

    def test_the_kept_run_is_scene_e(self):
        t = self.take(self.lines)
        z = E_LASER_START_NS
        self.assertEqual((t.blink_start, t.blink_end, t.blink_close),
                         (E_BLINK_START_NS - z, E_BLINK_END_NS - z, E_CLOSE_NS - z))
        self.assertEqual((t.moving, t.after_spots, t.blink_cut, t.resumed_spot),
                         (E_MOVING, E_AFTER, [11], 8))
        self.assertEqual(t.blink_resumed, E_PULSE12_NS - z)
        self.assertAlmostEqual(t.after_miss, 3.19, delta=0.01)
        self.assertEqual([c["spot"] for c in t.closes], [8, 8])

    def test_the_lid_is_closed_exactly_in_the_blink(self):
        """Down in the first third of the blink, closed at its middle, up
        in the last half: closing is faster than opening."""
        t = self.take(self.lines)
        s, e = t.blink_start, t.blink_end
        d = float(e - s)
        self.assertEqual((t.lid(s - 1), t.lid(s), t.lid(e), t.lid(e + MS)), (0.0, 0.0, 0.0, 0.0))
        self.assertAlmostEqual(t.lid(s + d / 6), 0.5, delta=1e-6)
        self.assertAlmostEqual(t.lid(e - d / 4), 0.5, delta=1e-6)
        for k in range(0, 101):
            u = s + d / 3 + (d / 2 - d / 3) * k / 100.0
            self.assertEqual(t.lid(u), 1.0, u)
        self.assertLess(t.lid(s + d / 3 - MS), 1.0)
        self.assertLess(t.lid(s + d / 2 + MS), 1.0)
        self.assertTrue(t.not_visible(s) and t.not_visible(e - 1))
        self.assertFalse(t.not_visible(s - 1) or t.not_visible(e))

    def test_no_blink_refused(self):
        lines = [l for l in self.lines if not l.startswith("source: eye model blink")]
        self.refused(lines, "scene shake-blink needs the source's shake with a blink")

    def test_no_shake_refused(self):
        lines = [l for l in self.lines if not l.startswith(("source: eye model shake",
                                                            "source: eye shake "))]
        self.refused(lines, "scene shake-blink needs the source's shake with a blink")

    def test_no_not_visible_line_refused(self):
        lines = [l for l in self.lines if "eye not visible (blink)" not in l]
        self.refused(lines, "needs a line 'eye not visible (blink)'")

    def test_no_after_blink_line_refused(self):
        lines = [l for l in self.lines if not l.startswith("laser: after the blink,")]
        self.refused(lines, "needs the line 'laser: after the blink")

    def test_a_silence_close_refused(self):
        k = self.lines.index("sink: laser resumed at spot 12")
        lines = self.lines[:k] + [
            "sink: laser held before spot 12: no word from the eye tracker for 30.2 ms "
            "(limit 31 ms), closed by the shutter timer"] + self.lines[k:]
        self.refused(lines, "scene shake-blink: a silence closed the shutter")

    def test_a_third_resume_refused(self):
        k = self.lines.index("sink: laser resumed at spot 12")
        lines = self.lines[:k + 1] + ["sink: laser resumed at spot 13"] + self.lines[k + 1:]
        self.refused(lines, "laser resumed 3 times")

    def test_resumed_after_the_blink_not_at_the_first_shot_refused(self):
        lines = replace(self.lines, "sink: laser resumed at spot 12", "sink: laser resumed at spot 13")
        self.refused(lines, "resumed at spot 13 after the blink, the first full pulse after it is "
                            "spot 12")


@unittest.skipUnless(RRD or (len(sys.argv) > 2 and not sys.argv[1].startswith("-")),
                     "no .rrd and log given (make laser-replay-a-rrd / -b-rrd check them)")
class Recording(unittest.TestCase):
    """The written .rrd read back (rerun.chunk.RrdReader): what the viewer
    shows, against its run log. Scene D when the log has the shaking eye
    and relay B killed, scene C when it has the shaking eye alone, scene A
    when it has a spot cut by the eye's move, else scene B."""

    @classmethod
    def setUpClass(cls):
        import rerun.chunk as rc
        import laser_replay_rrd as lr
        cls.lr = lr
        cls.log = lm.parse_log(RRD_LOG)
        # Scenes C and D have the shaking eye; D also has relay B killed.
        cls.shake = cls.log["shake"] is not None
        cls.scene_d = cls.shake and cls.log["killed_ns"] is not None
        # Scene E: the shaking eye with a blink.
        cls.scene_e = cls.shake and cls.log["blink"] is not None
        cls.scene_c = cls.shake and not cls.scene_d and not cls.scene_e
        cls.scene_a = bool(cls.log["eye_cuts"]) and not cls.shake
        cls.zero = cls.log["laser_start_ns"]
        cls.rows = {}
        for chunk in rc.RrdReader(RRD).stream():
            rb = chunk.to_record_batch()
            names = rb.schema.names
            if "replay" not in names and "video" not in names:
                continue
            if "replay" not in names or "video" not in names:
                raise AssertionError("%s: logged without both timelines" % chunk.entity_path)
            cols = [n for n in names if ":" in n]
            data = {n: rb.column(n).to_pylist() for n in cols}
            for i, (r, v) in enumerate(zip(rb.column("replay").cast("int64").to_pylist(),
                                           rb.column("video").cast("int64").to_pylist())):
                cls.rows.setdefault(chunk.entity_path, []).append(
                    (r, v, {n: data[n][i] for n in cols}))
        for k in cls.rows:
            cls.rows[k].sort(key=lambda x: x[0])

    def rel(self, ns):
        return ns - self.zero

    def pulses(self):
        return [(n, a - self.zero, b - self.zero) for n, a, b in self.log["pulses"]]

    def move(self):
        (moved, steady), = lm.moves_of(self.log)
        return moved - self.zero, steady - self.zero

    def at(self, entity, t):
        """The value shown at real time t (latest at)."""
        rows = [r for r in self.rows[entity] if r[0] <= t]
        return rows[-1][2]

    def test_every_frame_is_at_15_times_its_real_time(self):
        self.assertEqual(self.lr.SLOWDOWN, 15)
        n = 0
        for entity, rows in self.rows.items():
            for r, v, _ in rows:
                self.assertEqual(v, 15 * r, (entity, r))
                n += 1
        self.assertGreater(n, 3000)

    def test_the_camera_does_not_move(self):
        self.assertNotIn("/laser/scene/camera", self.rows)

    def test_spot_colours_follow_the_pulses(self):
        cut = set(self.log["cut"])
        rows = self.rows["/laser/scene/eye/spots"]
        self.assertEqual(len(rows), 51)
        for t, _, d in rows:
            want = []
            for n, a, b in self.pulses():
                if t < a:
                    want.append(self.lr.SPOT_WAITING)
                elif t < b:
                    want.append(self.lr.SPOT_FIRING)
                else:
                    want.append(self.lr.SPOT_CUT if n in cut else self.lr.SPOT_FULL)
            self.assertEqual(d["Points3D:colors"], [rgba(c) for c in want], t)
        last = rows[-1][2]["Points3D:colors"]
        self.assertEqual(sum(c == rgba(self.lr.SPOT_FULL) for c in last), self.log["done"]["full"])
        self.assertEqual(sum(c == rgba(self.lr.SPOT_CUT) for c in last), self.log["done"]["cut"])

    def test_beam_only_during_a_pulse(self):
        for n, a, b in self.pulses():
            for t in (a, (a + b) // 2, b - 1):
                self.assertEqual(len(self.at("/laser/scene/beam", t)["LineStrips3D:strips"]),
                                 1, (n, t))
            self.assertEqual(self.at("/laser/scene/beam", b)["LineStrips3D:strips"], [], n)
        for t, _, d in self.rows["/laser/scene/beam"]:
            on = any(a <= t < b for _, a, b in self.pulses())
            self.assertEqual(len(d["LineStrips3D:strips"]), 1 if on else 0, t)

    def test_no_beam_while_the_eye_is_drawn_away(self):
        """Except the pulse the sink cut because of the move, until it was cut."""
        if self.shake:
            self.skipTest("scenes C and D turn the eye by the model; no drawn move")
        moved, steady = self.move()
        cut_end = None
        if self.log["eye_cuts"]:
            n = self.log["eye_cuts"][0]["spot"]
            cut_end = self.pulses()[n - 1][2]
            self.assertLess(cut_end - moved, 31 * MS)
        rows = self.rows["/laser/scene/eye"]
        away = [r[0] for r in rows if any(abs(x) > 1e-9 for x in r[2]["Transform3D:translation"][0])]
        self.assertTrue(away)
        self.assertGreaterEqual(min(away), moved)
        self.assertLess(max(away), steady)
        self.assertIn(steady, [r[0] for r in rows])
        shift = max(sum(x * x for x in r[2]["Transform3D:translation"][0]) ** 0.5 for r in rows)
        self.assertAlmostEqual(shift, 3.0, places=3)
        for t, _, d in self.rows["/laser/scene/beam"]:
            if moved <= t < steady and d["LineStrips3D:strips"]:
                self.assertIsNotNone(cut_end, t)
                self.assertLess(t, cut_end)

    def test_contour_and_arrow_while_the_eye_is_away(self):
        if self.shake:
            self.skipTest("scenes C and D: their contour has its own test")
        moved, steady = self.move()
        for t, _, d in self.rows["/laser/scene/moved"]:
            self.assertEqual(bool(d["Arrows3D:vectors"]), moved <= t < steady, t)
        for t, _, d in self.rows["/laser/scene/eye/alert"]:
            self.assertEqual(bool(d["LineStrips3D:strips"]), moved <= t < steady, t)

    def test_relay_b_dead_from_the_kill_to_the_restart(self):
        rows = self.rows["/chain/nodes"]
        if self.scene_a or self.scene_c or self.scene_e:
            for t, _, d in rows:
                self.assertEqual(d["Boxes2D:labels"][2], "relay B", t)
                if self.scene_c or self.scene_e:
                    # Scene C shows the path too; nothing changes on it.
                    self.assertEqual(d["Boxes2D:labels"][3], "sink · NORMAL", t)
            self.assertTrue(rows)
            return
        killed = self.rel(self.log["killed_ns"])
        restart = self.rel(lm.restart_ns(self.log)[1])
        for t, _, d in rows:
            dead = d["Boxes2D:labels"][2] == "relay B · killed"
            self.assertEqual(dead, killed <= t < restart, t)
            self.assertEqual(d["Boxes2D:colors"][2] == rgba(self.lr.DEAD_COLOR), dead, t)

    def test_shutter_indicator_is_the_allowed_intervals(self):
        allowed = [(self.rel(a), self.rel(b)) for a, b in self.log["allowed"]]
        for t, _, d in self.rows["/laser/scene/shutter"]:
            on = any(a <= t < b for a, b in allowed)
            self.assertEqual(d["Points3D:labels"], ["laser allowed" if on else "shutter closed"],
                             t)

    def test_clock_says_slowed_down_15_times_and_the_real_time(self):
        rows = self.rows["/clock"]
        self.assertGreater(len(rows), 3000)
        for t, _, d in rows:
            self.assertEqual(d["TextDocument:text"][0],
                             "# Slowed down 15× · %+.1f ms from laser start (real time)"
                             % (t / 1e6), t)
        times = [t for t, _, _ in rows]
        self.assertEqual(times, sorted(set(times)))
        self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), self.lr.FRAME_NS)

    def captions(self):
        return [d["TextDocument:text"][0] for _, _, d in self.rows["/caption"]]

    def test_captions_carry_the_logs_numbers(self):
        text = " ".join(self.captions())
        d = self.log["done"]
        if self.scene_c:
            for c in ("the eye shakes all the time: tremor, drift, microsaccades; eye position "
                      "every 2 ms; the aim follows every sample",
                      "spot 04 fired while the eye moved 12484 µm/s: miss 29.8 µm (limit 50)",
                      "spot 13 fired while the eye moved 3411 µm/s: miss 5.5 µm (limit 50)",
                      "spot 25 fired while the eye moved 4059 µm/s: miss 4.4 µm (limit 50)",
                      "eye too fast: expected miss 95.9 µm over 50, shutter closed",
                      "saccade 1000 µm in 30 ms", "resumed at spot 07",
                      "done: 25 spots, 25 full, 0 cut, none during the large saccade · moving "
                      "shots 3, miss max 29.8 µm · without tracking 1353.4 µm"):
                self.assertIn("# " + c, text)
            # Each moving shot's caption at the start of its pulse, each
            # close's at its placed time.
            caps = dict((c, t) for t, c in self.take().captions())
            for n in C_MOVING:
                key = [c for c in caps if c.startswith("spot %02d fired while" % n)][0]
                self.assertEqual(caps[key], self.pulses()[n - 1][1])
            return
        if self.scene_d:
            for c in ("the eye shakes all the time: tremor, drift, microsaccades; eye position "
                      "every 2 ms; the aim follows every sample",
                      "relay B killed",
                      "no word from the eye tracker for 29.9 ms: the QNX timer closed the shutter",
                      "saccade 1001 µm while the sink is blind",
                      "relay B restarted",
                      "first shots after the restart: off by max 7.8 µm (limit 50)",
                      "spot 06 fired while the eye moved 7930 µm/s: miss 17.5 µm (limit 50)",
                      "spot 10 fired while the eye moved 14245 µm/s: miss 37.2 µm (limit 50)",
                      "spot 19 fired while the eye moved 9725 µm/s: miss 10.5 µm (limit 50)",
                      "spot 24 fired while the eye moved 7100 µm/s: miss 14.1 µm (limit 50)",
                      "eye too fast: expected miss 51.9 µm over 50, shutter closed",
                      "done: 25 spots, 25 full, 0 cut, none during the large saccade · moving "
                      "shots 4, off by max 37.2 µm"):
                self.assertIn("# " + c, text)
            # Each at its time from the log.
            caps = dict((c, t) for t, c in self.take().captions())
            self.assertEqual(caps["relay B killed"], self.rel(D_KILLED_NS))
            self.assertEqual(caps["relay B restarted"], self.rel(D_RESTART_NS))
            self.assertEqual(caps["saccade 1001 µm while the sink is blind"], self.rel(D_MOVED_NS))
            self.assertEqual(caps["first shots after the restart: off by max 7.8 µm (limit 50)"],
                             self.pulses()[13][2])
            return
        if self.scene_e:
            for c in ("the eye shakes all the time: tremor, drift, microsaccades; eye position "
                      "every 2 ms; the aim follows every sample",
                      "saccade 1000 µm in 30 ms", "eye steady after the saccade",
                      "resumed at spot 08",
                      "eye too fast: expected miss 119.0 µm over 50, shutter closed",
                      "eye too fast: expected miss 53.7 µm over 50, shutter closed",
                      "blink: the eyelid hides the eye for 241.2 ms",
                      "the tracker reports the eye not visible: shutter closed 1.3 ms after the "
                      "blink began",
                      "eye visible again: aiming at its new position",
                      "first shots after the blink: off by max 3.2 µm (limit 50)",
                      "spot 06 fired while the eye moved 3847 µm/s: miss 9.0 µm (limit 50)",
                      "spot 25 fired while the eye moved 13770 µm/s: miss 34.7 µm (limit 50)",
                      "done: 25 spots, 24 full, 1 cut, none during the large saccade · moving "
                      "shots 5, off by max 34.7 µm"):
                self.assertIn("# " + c, text)
            # The cut is named at the same moment, as the second line under
            # the gate close.
            self.assertIn("· spot 11 cut by the blink, not fired again", text)
            # Each at its time from the log.
            caps = dict((c, t) for t, c in self.take().captions())
            self.assertEqual(caps["blink: the eyelid hides the eye for 241.2 ms"],
                             self.rel(E_BLINK_START_NS))
            self.assertEqual(caps["spot 11 cut by the blink, not fired again"],
                             self.rel(E_CLOSE_NS))
            self.assertEqual(caps["eye visible again: aiming at its new position"],
                             self.rel(E_BLINK_END_NS))
            self.assertEqual(caps["first shots after the blink: off by max 3.2 µm (limit 50)"],
                             self.pulses()[13][2])
            for n in E_MOVING:
                key = [c for c in caps if c.startswith("spot %02d fired while" % n)][0]
                self.assertEqual(caps[key], self.pulses()[n - 1][1])
            return
        self.assertIn("laser start: 25 spots, 20 ms each", text)
        self.assertIn("done: 25 spots, %d full, %d cut, none while the eye moved"
                      % (d["full"], d["cut"]), text)
        if self.scene_a:
            for c in ("eye moved", "shutter closed 2.9 ms after the move (spot 23 cut short)",
                      "eye steady", "resumed at spot 24"):
                self.assertIn("# " + c, text)
        else:
            for c in ("relay B killed",
                      "no word from the eye tracker for 30.2 ms → shutter closed by the QNX timer",
                      "eye moved — the message is lost with relay B (shutter already closed)",
                      "relay B restarted by the supervisor; network RECOVERING",
                      "network SAFE", "network NORMAL", "resumed at spot 15"):
                self.assertIn("# " + c, text)

    def test_the_waiting_line_stays_the_whole_wait(self):
        if self.scene_a:
            n = self.log["eye_cuts"][0]["spot"]
            line, a = "## waiting for the eye to be steady", self.pulses()[n - 1][2]
            b = self.move()[1]
        elif self.scene_c or self.scene_e:
            line = "## waiting for the eye to be steady"
            a, b = self.move()
        else:
            line = "## relay B down: the laser waits for the network"
            a, b = self.rel(self.log["killed_ns"]), self.rel(lm.restart_ns(self.log)[1])
        for t, _, d in self.rows["/caption"]:
            self.assertEqual(line in d["TextDocument:text"][0], a <= t < b, t)

    def test_screen_time_of_the_procedure_is_15_times_real(self):
        rows = self.rows["/clock"]
        done = self.rel(self.log["laser_done_ns"])
        start = [v for t, v, _ in rows if t == 0][0]
        end = [v for t, v, _ in rows if t == done][0]
        self.assertEqual(start, 0)
        self.assertEqual(end, 15 * done)

    # Scene C. The retina panel's y is logged negated (y up on screen).

    def shake_only(self):
        if not self.shake:
            self.skipTest("scenes C and D only")

    def d_only(self):
        if not self.scene_d:
            self.skipTest("scene D only")

    def e_only(self):
        if not self.scene_e:
            self.skipTest("scene E only")

    def moving(self):
        return D_MOVING if self.scene_d else E_MOVING if self.scene_e else C_MOVING

    def take(self):
        if not hasattr(self, "_take"):
            pose = {"eye_um": 30073, "joints": [], "eye_point": (0.0, 0.0)}
            if self.scene_d:
                faults = lm.parse_faults(RRD_LOG[:-len(".txt")] + "-faults.txt")
                type(self)._take = self.lr.ShakeKill(self.log, pose, faults)
            elif self.scene_e:
                type(self)._take = self.lr.ShakeBlink(self.log, pose)
            else:
                type(self)._take = self.lr.Shake(self.log, pose)
        return self._take

    def eye_c(self, t):
        return lm.eye_at(self.log, t + self.zero)

    def placed(self, t, points):
        """points under /retina/eye as the 2D view shows them at t: plus
        the eye's transform, y back up."""
        dx, dy, _ = self.at("/retina/eye", t)["Transform3D:translation"][0]
        return [(x + dx, -(y + dy)) for x, y in points]

    def spot(self, n):
        return self.log["fired"].get(n) or lm.grid_xy(n, self.log["started"])

    def aim(self, n, t):
        """Spot n's aim held at real t, straight from the log's aim line."""
        held = [(x, y) for ts, x, y in self.log["aim"][n] if ts <= t + self.zero]
        return held[-1]

    def frame_times(self):
        times = [r[0] for r in self.rows["/retina/eye"]]
        jump = self.rel(self.log["eye_model"]["jump_start_ns"])
        want = [times[0], 0, jump, jump + 15 * MS, jump + 30 * MS, times[-1]]
        want += [a for _, a, _ in self.pulses()] + times[::400]
        return [t for t in want if t in times]

    def test_c_one_scale_for_the_whole_take(self):
        self.shake_only()
        rows = self.rows["/retina/eye"]
        self.assertGreater(len(rows), 3000)
        for t, _, d in rows:
            x, y, _ = d["Transform3D:translation"][0]
            ex, ey = self.eye_c(t)
            self.assertAlmostEqual(x, ex, delta=0.01, msg=t)
            self.assertAlmostEqual(-y, ey, delta=0.01, msg=t)
        times = [r[0] for r in rows]
        self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), self.lr.FRAME_NS)

    def test_c_rings_sit_at_spot_plus_eye(self):
        self.shake_only()
        r = float(self.log["aim_error"]["limit_um"])
        checked = 0
        for t in self.frame_times():
            strips = self.at("/retina/eye/rings", t)["LineStrips2D:strips"]
            self.assertEqual(len(strips), 25, t)
            ex, ey = self.eye_c(t)
            for n, strip in enumerate(strips, 1):
                pts = self.placed(t, strip[:-1])
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                sx, sy = self.spot(n)
                self.assertAlmostEqual(cx, sx + ex, delta=0.01, msg=(t, n))
                self.assertAlmostEqual(cy, sy + ey, delta=0.01, msg=(t, n))
                self.assertAlmostEqual(math.hypot(pts[0][0] - cx, pts[0][1] - cy), r, delta=0.01)
                checked += 1
        self.assertGreaterEqual(checked, 25 * 35)

    def test_c_ring_colours_and_the_moving_shots(self):
        self.shake_only()
        cut = set(self.log["cut"])
        for t, _, d in self.rows["/retina/eye/rings"]:
            want = []
            for n, a, b in self.pulses():
                if t < a:
                    want.append(self.lr.SPOT_WAITING)
                elif n in self.moving():
                    want.append(self.lr.MOVING_COLOR)
                elif t < b:
                    want.append(self.lr.SPOT_FIRING)
                else:
                    want.append(self.lr.SPOT_CUT if n in cut else self.lr.SPOT_FULL)
            self.assertEqual(d["LineStrips2D:colors"], [rgba(c) for c in want], t)
        last = self.rows["/retina/eye/moving"][-1][2]["Points2D:labels"]
        c = lm.aim_check(self.log)
        if self.scene_d:
            # The first 3 after the restart say how far off they were.
            want = {n: "miss %.1f µm" % c["pulses"][n]["miss"] for n in D_MOVING}
            want.update({n: "%.1f µm off target" % c["pulses"][n]["miss"] for n in D_AFTER})
            self.assertEqual(last, [want[n] for n in sorted(want)])
            self.assertEqual(last[2:5], ["7.8 µm off target", "2.3 µm off target",
                                         "2.4 µm off target"])
            return
        if self.scene_e:
            # The ring of the pulse the blink cut, and the first 3 after it.
            want = {n: "miss %.1f µm" % c["pulses"][n]["miss"] for n in E_MOVING}
            want[11] = "cut by the blink"
            want.update({n: "%.1f µm off target" % c["pulses"][n]["miss"] for n in E_AFTER})
            self.assertEqual(last, [want[n] for n in sorted(want)])
            self.assertEqual(last[2:6], ["cut by the blink", "3.2 µm off target",
                                         "2.5 µm off target", "2.2 µm off target"])
            colors = self.rows["/retina/eye/moving"][-1][2]["Points2D:colors"]
            self.assertEqual(colors[2], rgba(self.lr.SPOT_CUT))
            # The label of spot 11 appears when its pulse starts.
            for t, _, d in self.rows["/retina/eye/moving"]:
                self.assertEqual("cut by the blink" in d["Points2D:labels"],
                                 t >= self.rel(E_PULSE11[0]), t)
            return
        self.assertEqual(last, ["miss %.1f µm" % c["pulses"][n]["miss"] for n in C_MOVING])
        self.assertEqual(last[0], "miss 29.8 µm")

    def test_c_each_trail_is_where_the_beam_went_on_the_retina(self):
        """spot + aim(t) - eye(t) every 0.1 ms of the pulse, growing during
        the pulse and riding with the retina after it."""
        self.shake_only()
        for n, a, b in self.pulses():
            entity = "/retina/eye/trails/%02d" % n
            rows = self.rows[entity]
            self.assertGreaterEqual(rows[0][0], a, n)
            self.assertEqual(rows[-1][0], b, n)
            pts = rows[-1][2]["LineStrips2D:strips"][0]
            # 201 points for a full pulse of 20 ms; fewer for a cut one.
            self.assertEqual(len(pts), (b - a) // 100_000 + 1, n)
            sx, sy = self.spot(n)
            for k in (0, 50, 100, 150, 200):
                if k >= len(pts):
                    continue
                t = a + k * 100_000
                ax, ay = self.aim(n, t)
                ex, ey = self.eye_c(t)
                self.assertAlmostEqual(pts[k][0], sx + ax - ex, delta=0.01, msg=(n, k))
                self.assertAlmostEqual(-pts[k][1], sy + ay - ey, delta=0.01, msg=(n, k))
            # Half way through the pulse the trail is half drawn.
            mid = [r for r in rows if r[0] <= a + 10 * MS][-1]
            self.assertEqual(len(mid[2]["LineStrips2D:strips"][0]),
                             (mid[0] - a) // 100_000 + 1, n)
        if not self.scene_c:
            return
        # Spot 04's trail stays inside its ring: the miss is under 50 um.
        pts = self.rows["/retina/eye/trails/04"][-1][2]["LineStrips2D:strips"][0]
        sx, sy = self.spot(4)
        far = max(math.hypot(x - sx, -y - sy) for x, y in pts)
        self.assertAlmostEqual(far, 29.8, delta=0.1)

    def test_c_each_cross_appears_at_its_spot(self):
        self.shake_only()
        for n, a, _ in self.pulses():
            strips = self.at("/retina/eye/untracked", a)["LineStrips2D:strips"]
            self.assertEqual(len(strips), 2 * n, n)
            pts = self.placed(a, strips[-1] + strips[-2])
            sx, sy = self.spot(n)
            self.assertAlmostEqual(sum(p[0] for p in pts) / 4, sx, delta=0.01, msg=n)
            self.assertAlmostEqual(sum(p[1] for p in pts) / 4, sy, delta=0.01, msg=n)

    def test_c_the_eye_turns_by_the_model_five_times_larger(self):
        self.shake_only()
        self.assertEqual((self.lr.EYE_DRAW_GAIN, self.lr.EYE_UM_PER_DEG), (5, 290.0))
        rows = self.rows["/laser/scene/eye"]
        self.assertGreater(len(rows), 3000)
        big = 0
        for t, _, d in rows:
            # The angle from the trace and the skew part (precise also for
            # small angles in the stored float32 matrix).
            m = d["Transform3D:mat3x3"][0]
            skew = math.hypot(m[5] - m[7], m[6] - m[2], m[1] - m[3]) / 2
            angle = math.degrees(math.atan2(skew, (m[0] + m[4] + m[8] - 1) / 2))
            ex, ey = self.eye_c(t)
            self.assertAlmostEqual(angle, math.hypot(ex, ey) / 290.0 * 5, delta=1e-3, msg=t)
            # Scene E's eye turns less (its largest offset is 1122 um).
            big += angle > (15 if self.scene_e else 20)
        self.assertGreater(big, 100)

    def test_c_contour_blue_for_a_moving_shot_red_for_a_fast_close(self):
        self.shake_only()
        take = self.take()
        moving = [(a, b) for n, a, b in self.pulses() if n in self.moving()]
        for t, _, d in self.rows["/laser/scene/contour"]:
            fast = any(c["close"] <= t < c["open"] for c in take.closes)
            on = any(a <= t < b for a, b in moving)
            strips = d["LineStrips3D:strips"]
            if fast:
                self.assertEqual(d["LineStrips3D:colors"], [rgba(self.lr.ALERT_COLOR)], t)
            elif on:
                self.assertEqual(d["LineStrips3D:colors"], [rgba(self.lr.MOVING_COLOR)], t)
            self.assertEqual(bool(strips), fast or on, t)
        for t, _, d in self.rows["/laser/scene/contour_label"]:
            on = any(a <= t < b for a, b in moving)
            fast = any(c["close"] <= t < c["open"] for c in take.closes)
            if on and not fast:
                self.assertEqual(d["Points3D:labels"], ["firing while the eye moves"], t)

    def test_c_legend_texts(self):
        self.shake_only()
        want = ["target (circle = allowed miss 50 µm)", "laser burn: where the beam hit",
                "× without tracking: where it would hit",
                "blue: fired during a fast twitch, still on target"]
        import rerun.chunk as rc
        for layout in ("full", "both"):
            labels = [chunk.to_record_batch().column("Points2D:labels").to_pylist()[-1]
                      for chunk in rc.RrdReader(RRD).stream()
                      if chunk.entity_path == "/retina/%s/legend/text" % layout]
            self.assertEqual(labels, [want], layout)

    def test_c_speed_line_red_only_while_closed_for_the_expected_miss(self):
        self.shake_only()
        take = self.take()
        for layout in ("full", "both"):
            red = 0
            for t, _, d in self.rows["/retina/%s/speed" % layout]:
                v = lm.eye_speed(self.log, t + self.zero)
                fast = any(c["close"] <= t < c["open"] for c in take.closes)
                text = "eye speed now %.0f µm/s" % v + ("\nexpected miss over 50 µm" if fast else "")
                self.assertEqual(d["Points2D:labels"], [text], t)
                self.assertEqual(d["Points2D:colors"][0] == rgba(self.lr.ALERT_COLOR), fast, t)
                red += fast
            self.assertGreater(red, 20 if self.scene_c else 3, layout)

    # Scene C opened full size: the layouts in the .rbl files next to the
    # .rrd, read back as the viewer gets them.

    def layout(self, panel):
        if panel == "both":
            return read_layout(os.path.splitext(RRD)[0] + ".rbl")
        return read_layout(self.lr.panel_rbl(RRD, panel))

    def retina_view(self, panel="retina"):
        """(x0, x1, y0, y1) um, y up, of the retina view in the layout of
        --panel retina (full screen) or both."""
        bounds = self.layout(panel)["bounds"]
        self.assertEqual(len(bounds), 1)
        (xr, yr), = bounds.values()
        return xr[0], xr[1], -yr[1], -yr[0]

    def frame_line(self):
        """(x0, x1, y0, y1) um, y up, of the frame drawn around the data (static)."""
        import rerun.chunk as rc
        strips = [chunk.to_record_batch().column("LineStrips2D:strips").to_pylist()[-1]
                  for chunk in rc.RrdReader(RRD).stream()
                  if chunk.entity_path == "/retina/axes/frame"]
        pts = strips[-1][0]
        xs, ys = [p[0] for p in pts], [-p[1] for p in pts]
        return min(xs), max(xs), min(ys), max(ys)

    def test_c_the_view_holds_every_ring_and_cross_of_the_take(self):
        self.shake_only()
        for panel in ("retina", "both"):
            self.holds_the_take(panel)

    def holds_the_take(self, panel):
        vx0, vx1, vy0, vy1 = self.retina_view(panel)
        rings = self.rows["/retina/eye/rings"][0][2]["LineStrips2D:strips"]
        rx = [p[0] for s in rings for p in s]
        ry = [p[1] for s in rings for p in s]
        checked = 0
        for t, _, d in self.rows["/retina/eye"]:
            dx, dy, _ = d["Transform3D:translation"][0]
            xs = [min(rx) + dx, max(rx) + dx]
            ys = [-(min(ry) + dy), -(max(ry) + dy)]
            for s in self.at("/retina/eye/untracked", t)["LineStrips2D:strips"]:
                xs += [p[0] + dx for p in s]
                ys += [-(p[1] + dy) for p in s]
            self.assertGreaterEqual(min(xs), vx0, (panel, t))
            self.assertLessEqual(max(xs), vx1, (panel, t))
            self.assertGreaterEqual(min(ys), vy0, (panel, t))
            self.assertLessEqual(max(ys), vy1, (panel, t))
            checked += 1
        self.assertGreater(checked, 3000)

    def test_c_the_view_has_the_shape_of_the_full_screen_panel(self):
        self.shake_only()
        # Measured on a 2880x1800 screenshot of --panel retina, the viewer
        # full screen: the retina view between the caption and the clock.
        measured = 2880 / 1016
        vx0, vx1, vy0, vy1 = self.retina_view()
        self.assertAlmostEqual((vx1 - vx0) / (vy1 - vy0), measured, delta=0.05)

    def test_c_no_room_kept_above_the_data(self):
        self.shake_only()
        fx0, fx1, fy0, fy1 = self.frame_line()
        for panel, layout in (("retina", "full"), ("both", "both")):
            vx0, vx1, vy0, vy1 = self.retina_view(panel)
            pw, ph = self.lr.RETINA_PANEL_PX[layout]
            px = (vx1 - vx0) / pw
            self.assertAlmostEqual(px, (vy1 - vy0) / ph, delta=1e-6)
            above = vy1 - fy1
            below = (fy0 - self.lr.AXIS_BOTTOM_PX * px) - vy0
            # Height to spare is split evenly; none of it is kept above.
            self.assertGreaterEqual(above, -0.01, panel)
            self.assertAlmostEqual(above, below, delta=0.01, msg=panel)
            # The width to spare is on the right, at least the legend's room.
            self.assertAlmostEqual(fx0 - vx0, self.lr.AXIS_LEFT_PX * px, delta=0.01, msg=panel)
            self.assertGreaterEqual(vx1 - fx1, self.lr.LEGEND_PX * px - 0.01, panel)

    def test_c_one_panel_layouts(self):
        self.shake_only()
        import replay_view
        retina = "retina, µm (laser head's view)"
        spots = "the 25 spots, seen from the laser head (eye rotation drawn 5× larger)"
        right = [spots, "signal path"]
        want = {"retina": [retina], "spots": right, "both": [retina] + right}
        self.assertEqual(self.lr.ONE_PANEL, ("retina", "spots"))
        for panel, names in want.items():
            self.assertTrue(os.path.exists(replay_view.blueprint_file(RRD, panel)), panel)
            lay = read_layout(replay_view.blueprint_file(RRD, panel))
            caption, middle, clock = lay["rows"]
            self.assertEqual((caption, clock), (["TextDocument"], ["TextDocument"]), panel)
            self.assertEqual(lay["names"][1], names, panel)
            # No side view of the eye and the tool in scene C.
            self.assertNotIn("laser head and eye", lay["queries"], panel)
            if spots in names:
                # The contours are in the spots view; nothing left out.
                # Scene E adds the eyelid (test_e_the_lid_is_in_the_spots_view).
                self.assertEqual(lay["queries"][spots],
                                 ["$origin/eye/**", "$origin/beam", "$origin/contour",
                                  "$origin/contour_label"] +
                                 (["$origin/lid/**"] if self.scene_e else []), panel)
            if panel == "both":
                self.assertEqual(lay["columns"], [60.0, 40.0])
            # The retina view shows its own layout's labels, not the other's.
            other = {"retina": "both", "both": "full"}.get(panel)
            if other:
                self.assertEqual(lay["retina_query"], ["$origin/**", "- $origin/%s/**" % other])
        with self.assertRaises(lm.LaserReplayError):
            self.lr.blueprint(EyeMovedStub(), [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], "retina")

    def test_c_the_caption_keeps_two_lines(self):
        self.shake_only()
        # "Replay of a recorded run ..." is in LASER.md; the ×5 note is in
        # the spots view's title (test_c_one_panel_layouts).
        for _, _, d in self.rows["/caption"]:
            self.assertNotIn("Replay of a recorded run", d["TextDocument:text"][0])


    # Scene D.

    def test_d_relay_b_red_and_the_sink_state_from_the_log(self):
        self.d_only()
        killed, restart = self.rel(D_KILLED_NS), self.rel(D_RESTART_NS)
        rows = self.rows["/chain/nodes"]
        times = [t for t, _, _ in rows]
        self.assertIn(killed, times)
        self.assertIn(restart, times)
        seen = []
        for t, _, d in rows:
            dead = killed <= t < restart
            self.assertEqual(d["Boxes2D:labels"][2], "relay B · killed" if dead else "relay B", t)
            self.assertEqual(d["Boxes2D:colors"][2] == rgba(self.lr.DEAD_COLOR), dead, t)
            state = [s for s, ts in self.log["states"] if ts <= t + self.zero][-1]
            self.assertEqual(d["Boxes2D:labels"][3], "sink · %s" % state, t)
            self.assertEqual(d["Boxes2D:colors"][3], rgba(self.lr.STATE_COLOR[state]), t)
            if not seen or seen[-1] != state:
                seen.append(state)
        self.assertEqual(seen, ["NORMAL", "SAFE", "RECOVERING", "NORMAL"])

    def test_d_no_shot_between_the_silence_close_and_the_first_new_sample(self):
        self.d_only()
        close, arrived = self.rel(D_CLOSE_NS), self.rel(D_SAMPLE_ARRIVED_NS)
        beam = [t for t, _, d in self.rows["/laser/scene/beam"]
                if close <= t <= arrived and d["LineStrips3D:strips"]]
        self.assertEqual(beam, [])
        self.assertEqual([n for n, a, _ in self.pulses() if close < a <= arrived], [])
        for t, _, d in self.rows["/laser/scene/shutter"]:
            if close <= t < self.rel(D_PULSE12_NS):
                self.assertEqual(d["Points3D:labels"], ["shutter closed"], t)

    def test_d_sink_is_blind_only_while_relay_b_is_dead(self):
        self.d_only()
        killed, restart = self.rel(D_KILLED_NS), self.rel(D_RESTART_NS)
        for layout in ("full", "both"):
            rows = self.rows["/retina/%s/blind" % layout]
            times = [t for t, _, _ in rows]
            self.assertIn(killed, times)
            self.assertIn(restart, times)
            shown = 0
            for t, _, d in rows:
                blind = killed <= t < restart
                self.assertEqual(d["Points2D:labels"],
                                 ["sink is blind: relay B dead"] if blind else [], (layout, t))
                if blind:
                    self.assertEqual(d["Points2D:colors"], [rgba(self.lr.ALERT_COLOR)])
                shown += blind
            self.assertGreater(shown, 3000, layout)

    def test_d_the_eye_moves_on_while_the_sink_is_blind(self):
        self.d_only()
        moved, steady = self.rel(D_MOVED_NS), self.rel(D_STEADY_NS)
        a = self.at("/retina/eye", moved)["Transform3D:translation"][0]
        b = self.at("/retina/eye", steady)["Transform3D:translation"][0]
        self.assertGreater(math.hypot(b[0] - a[0], b[1] - a[1]), 900.0)
        # No pulse from the kill to the restart.
        self.assertEqual([n for n, s, e in self.pulses()
                          if self.rel(D_KILLED_NS) <= e and s < self.rel(D_RESTART_NS)], [])


    # Scene E.

    def lid_geometry(self):
        """The eye, the direction to it and the spots view's camera, as the
        recording was built (the sink's arm model)."""
        if not hasattr(type(self), "_lid_geometry"):
            lr = self.lr
            pose = lr.treat_pose(os.path.join(ROOT, "build", "replay", "arm-replay-pose"))
            pts = lr.rp.arm_points(pose["joints"])
            eye = lr.rp.mm(pose["eye_point"])
            toward = [eye[0] - pts[3][0], eye[1] - pts[3][1], 0.0]
            type(self)._lid_geometry = (eye, toward, lr.spots_camera(eye, toward)[0])
        return self._lid_geometry

    def lid_edge_at(self, t):
        """The upper lid's edge (theta, degrees) shown at real time t, from
        the middle of the lashes, or None when no lid is shown."""
        import numpy as np
        strips = self.at("/laser/scene/lid/lashes", t)["LineStrips3D:strips"]
        if not strips:
            return None
        eye, toward, _ = self.lid_geometry()
        centre = np.array(eye) + self.lr.rp.unit(toward) * self.lr.rp.EYE_RADIUS_MM
        return self.lr.lid_angles(centre, toward, strips[0][len(strips[0]) // 2])[0]

    def test_e_the_lid_comes_down_in_the_blink_by_the_model(self):
        """No lid outside the log's blink; inside it the upper edge is where
        the closing (a third of the blink) and the opening (a half) put it."""
        self.e_only()
        lr = self.lr
        s, e = self.rel(E_BLINK_START_NS), self.rel(E_BLINK_END_NS)
        d = float(e - s)
        rows = self.rows["/laser/scene/lid/lashes"]
        times = [t for t, _, _ in rows]
        for edge in (s, s + int(d) // 3, s + int(d) // 2, e):
            self.assertIn(edge, times)
        for t, _, dd in rows:
            on = s <= t < e
            self.assertEqual(bool(dd["LineStrips3D:strips"]), on, t)
            for part in ("upper", "lower"):
                n = len(self.at("/laser/scene/lid/" + part, t)["Mesh3D:vertex_positions"] or [])
                self.assertEqual(n > 0, on, (part, t))
            if on:
                closed = min(1.0, (t - s) / (d / 3), (e - t) / (d / 2))
                self.assertAlmostEqual(self.lid_edge_at(t), lr.lid_edges(closed)[0], delta=1e-3,
                                       msg=t)
        # Closing is shorter than opening.
        shut = [t for t in times if s <= t < e and
                abs(self.lid_edge_at(t) - lr.LID_MEET_DEG) < 1e-3]
        self.assertTrue(shut)
        self.assertLess(shut[0] - s, e - shut[-1])
        self.assertAlmostEqual((shut[0] - s) / d, 1 / 3, delta=0.01)
        self.assertAlmostEqual((e - shut[-1]) / d, 1 / 2, delta=0.01)

    def covered(self, t, p):
        """The lids shown at t hide point p from the spots view's camera.
        Each lid is read back from the recording: the sphere its vertices
        lie on and the theta and phi they span; the ray from the camera to
        p must meet that sphere before p, inside one lid's span."""
        import numpy as np
        lr = self.lr
        eye, toward, cam = self.lid_geometry()
        centre = np.array(eye) + lr.rp.unit(toward) * lr.rp.EYE_RADIUS_MM
        for part in ("upper", "lower"):
            verts = self.at("/laser/scene/lid/" + part, t)["Mesh3D:vertex_positions"] or []
            if not verts:
                continue
            angles = [lr.lid_angles(centre, toward, q) for q in verts]
            r = float(np.mean([np.linalg.norm(np.asarray(q) - centre) for q in verts]))
            v = np.asarray(p) - cam
            f = cam - centre
            a, b, c = v.dot(v), 2 * f.dot(v), f.dot(f) - r * r
            disc = b * b - 4 * a * c
            if disc < 0:
                continue
            k = (-b - math.sqrt(disc)) / (2 * a)
            if not 0.0 < k < 1.0:
                continue
            th, ph = lr.lid_angles(centre, toward, cam + k * v)
            if (min(x for x, _ in angles) <= th <= max(x for x, _ in angles) and
                    abs(ph) <= max(abs(y) for _, y in angles)):
                return True
        return False

    def test_e_the_closed_lid_hides_the_pupil_and_the_spots(self):
        """While the lid is closed (the log's blink, from a third to a
        half) the pupil and every spot of the turned eye are hidden; outside
        the blink nothing hides the pupil."""
        self.e_only()
        import numpy as np
        lr = self.lr
        eye, toward, _ = self.lid_geometry()
        spots = lr.spot_points(self.take(), eye, toward)
        centre = np.array(eye) + lr.rp.unit(toward) * lr.rp.EYE_RADIUS_MM
        s, e = self.rel(E_BLINK_START_NS), self.rel(E_BLINK_END_NS)
        d = e - s
        checked = 0
        for t, _, _ in self.rows["/laser/scene/lid/lashes"][::10]:
            ex, ey = self.eye_c(t)
            rot = lr.eye_rotation(toward, ex, ey)
            pupil = rot @ (np.array(eye) - centre) + centre
            if s + d / 3 <= t <= s + d / 2:
                self.assertTrue(self.covered(t, pupil), t)
                for n in range(1, 26):
                    self.assertTrue(self.covered(t, rot @ (np.array(spots[n]) - centre) + centre),
                                    (t, n))
                checked += 1
            elif not s <= t < e:
                self.assertFalse(self.covered(t, pupil), t)
        self.assertGreater(checked, 5)

    def test_e_no_shot_while_the_eye_is_not_visible(self):
        self.e_only()
        close, hold = self.rel(E_CLOSE_NS), self.rel(E_BLINK_END_NS) + 2 * MS
        beam = [t for t, _, d in self.rows["/laser/scene/beam"]
                if close <= t < hold and d["LineStrips3D:strips"]]
        self.assertEqual(beam, [])
        self.assertEqual([n for n, a, _ in self.pulses() if close <= a < hold], [])
        # The cut pulse's trail ends at the close.
        self.assertEqual(self.rows["/retina/eye/trails/11"][-1][0], close)

    def test_e_eye_not_visible_in_the_legend_only_in_the_blink(self):
        self.e_only()
        s, e = self.rel(E_BLINK_START_NS), self.rel(E_BLINK_END_NS)
        for layout in ("full", "both"):
            rows = self.rows["/retina/%s/blink" % layout]
            times = [t for t, _, _ in rows]
            self.assertIn(s, times)
            self.assertIn(e, times)
            shown = 0
            for t, _, d in rows:
                hidden = s <= t < e
                self.assertEqual(d["Points2D:labels"],
                                 ["eye not visible (blink)"] if hidden else [], (layout, t))
                if hidden:
                    self.assertEqual(d["Points2D:colors"], [rgba(self.lr.ALERT_COLOR)])
                shown += hidden
            self.assertGreater(shown, 400, layout)

    def test_e_the_eye_moves_on_under_the_lid(self):
        self.e_only()
        s, e = self.rel(E_BLINK_START_NS), self.rel(E_BLINK_END_NS)
        # Every frame under the lid is the model eye of that moment.
        rows = [(t, d) for t, _, d in self.rows["/retina/eye"] if s <= t < e]
        self.assertGreater(len(rows), 400)
        for t, d in rows:
            x, y, _ = d["Transform3D:translation"][0]
            ex, ey = self.eye_c(t)
            self.assertAlmostEqual(x, ex, delta=0.01, msg=t)
            self.assertAlmostEqual(-y, ey, delta=0.01, msg=t)
        ex0, ey0 = self.eye_c(s)
        ex1, ey1 = self.eye_c(e)
        self.assertGreater(math.hypot(ex1 - ex0, ey1 - ey0), 20.0)

    def test_e_the_lid_is_in_the_spots_view(self):
        self.e_only()
        spots = "the 25 spots, seen from the laser head (eye rotation drawn 5× larger)"
        for panel in ("spots", "both"):
            self.assertEqual(self.layout(panel)["queries"][spots],
                             ["$origin/eye/**", "$origin/beam", "$origin/contour",
                              "$origin/contour_label", "$origin/lid/**"], panel)


if __name__ == "__main__":
    if len(sys.argv) > 2 and not sys.argv[1].startswith("-"):
        RRD = os.path.abspath(sys.argv.pop(1))
        RRD_LOG = os.path.abspath(sys.argv.pop(1))
    unittest.main(verbosity=1)
