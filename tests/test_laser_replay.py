"""Tests for the laser procedure replay.

    /usr/bin/python3 tests/test_laser_replay.py
        the log parser and the replay's checks (scripts/laser_replay_model.py)
        on small logs built here and on the three kept runs, and the one-speed
        check; standard library only (make test runs this);
    build/replay/venv/bin/python tests/test_laser_replay.py RRD LOG
        the same, and the written recording read back with Rerun: what the
        viewer shows against its run log (make laser-replay-a-rrd,
        make laser-replay-b-rrd and make laser-replay-c-rrd run this with
        their recording and log), and scene C's own conditions on its log.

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


# Scene C's run, its numbers typed from the log (not taken from the parser).
C_START_NS = 104948337032992
C_JUMP_NS = 104948759928000
C_LASER_START_NS = 104948338826992


def c_eye(t):
    """The model eye of drift-01 at t by hand: 300 um/s at 41 degrees from
    C_START_NS, plus 707, 707 um spread over 300 ms from C_JUMP_NS."""
    s = (t - C_START_NS) / 1e9
    f = min(1.0, max(0.0, (t - C_JUMP_NS) / 300e6))
    a = math.radians(41.0)
    return (300.0 * s * math.cos(a) + f * 707, 300.0 * s * math.sin(a) + f * 707)


class KeptRunC(unittest.TestCase):
    """Scene C: drift run 1, the eye drifts and jumps (replay/kept-laser/README.md)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(KEPT, "drift-01.txt"), encoding="utf-8") as f:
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

    def test_the_new_lines(self):
        log = self.log
        self.assertEqual(log["eye_model"], {"drift_um_s": 300.0, "angle_deg": 41.0,
                                            "start_ns": C_START_NS, "jump_um": (707, 707),
                                            "jump_start_ns": C_JUMP_NS})
        self.assertEqual(log["fast_holds"], [{"spot": 10, "um_s": 3646, "limit_um_s": 2000}])
        self.assertEqual(log["aim_error"], {"max_um": "7.4", "limit_um": 50,
                                            "untracked_um": "1463.2"})
        self.assertEqual(sorted(log["aim"]), list(range(1, 26)))
        self.assertEqual(log["aim"][1], (C_LASER_START_NS, 104948358826992, 0, 0))
        self.assertEqual(log["aim"][9], (104948750584992, 104948761684992, 94, 82))
        self.assertEqual(log["aim"][10], (104949096308000, 104949116308000, 878, 856))
        self.assertEqual(log["aim"][25], (104949864048992, 104949884048992, 1053, 1007))
        self.assertEqual(log["eye_cuts"], [{"spot": 9, "exposure_ms": "1.8", "limit_ms": 31}])
        self.assertEqual(log["laser_start_ns"], C_LASER_START_NS)
        self.assertEqual(log["silences"], [])

    def test_older_runs_have_no_eye_model(self):
        for name in ("calm-02.txt", "kill-move-01.txt"):
            log = lm.parse_log(os.path.join(KEPT, name))
            self.assertIsNone(log["eye_model"], name)
            self.assertEqual((log["aim"], log["aim_error"], log["fast_holds"]), ({}, None, []))

    def test_eye_at_the_start_middle_and_end_of_the_jump(self):
        for t in (C_START_NS, C_START_NS - MS):
            self.assertEqual(lm.eye_at(self.log, t), (0.0, 0.0))
        for t, f in ((C_JUMP_NS, 0.0), (C_JUMP_NS + 150 * MS, 0.5), (C_JUMP_NS + 300 * MS, 1.0),
                     (C_JUMP_NS + 900 * MS, 1.0)):
            x, y = lm.eye_at(self.log, t)
            ex, ey = c_eye(t)
            self.assertAlmostEqual(x, ex, places=9)
            self.assertAlmostEqual(y, ey, places=9)
            # The jump's share: what is left after the drift.
            s = (t - C_START_NS) / 1e9
            self.assertAlmostEqual(x - 300.0 * s * math.cos(math.radians(41.0)), f * 707, places=9)
        # Middle of the jump, by the numbers: 0.572895008 s of drift, half the jump.
        x, y = lm.eye_at(self.log, C_JUMP_NS + 150 * MS)
        self.assertAlmostEqual(x, 483.2108, places=3)
        self.assertAlmostEqual(y, 466.2559, places=3)

    def test_eye_speed_over_the_limit_only_inside_the_jump(self):
        for t, fast in ((C_JUMP_NS - MS, False), (C_JUMP_NS, True),
                        (C_JUMP_NS + 299 * MS, True), (C_JUMP_NS + 300 * MS, False)):
            self.assertEqual(math.hypot(*lm.eye_velocity(self.log, t)) > 2000, fast, t)
        self.assertAlmostEqual(math.hypot(*lm.eye_velocity(self.log, C_JUMP_NS - MS)), 300.0)

    def test_aim_error_from_the_model_agrees_with_the_log(self):
        err, untracked, full = lm.aim_errors(self.log)
        self.assertEqual(full, 24)
        self.assertLessEqual(abs(err - 7.4), 0.1)
        self.assertLessEqual(abs(untracked - 1463.2), 0.1)
        # The same by hand for spot 25, at its ends: aim 1053, 1007.
        a, b = 104949864048992, 104949884048992
        worst = max(math.hypot(1053 - c_eye(t)[0], 1007 - c_eye(t)[1]) for t in (a, b))
        self.assertLessEqual(worst, err)

    def test_an_aim_error_line_that_disagrees_fails(self):
        self.fails(self.edited("laser: aim error max", "laser: aim error max 7.0 um (limit 50)"),
                   "aim error from the model")
        self.fails(self.edited("laser: aim error max", "laser: aim error max 7.6 um (limit 50)"),
                   "aim error from the model")

    def test_an_untracked_line_that_disagrees_fails(self):
        self.fails(self.edited("laser: aim error without tracking",
                               "laser: aim error without tracking max 1400.0 um"),
                   "without tracking from the model")

    def test_a_moved_aim_fails(self):
        line = [l for l in self.lines if l.startswith("sink: laser aim ")][0]
        self.fails(self.edited("sink: laser aim ", line.replace(":1053,1007", ":1073,1007")),
                   "aim error from the model")

    def test_an_aim_line_with_other_pulses_fails(self):
        line = [l for l in self.lines if l.startswith("sink: laser aim ")][0]
        self.fails(self.edited("sink: laser aim ", line.split(" 25:")[0]), "the aim line has")

    def test_a_model_without_the_aim_check_lines_fails(self):
        lines = [l for l in self.lines if not l.startswith("laser: aim error")]
        self.fails(lm.parse_lines(lines), "no 'laser: aim error' lines")

    def test_another_eye_model_fails(self):
        self.fails(self.edited("source: eye model ",
                               "source: eye model drift_um_s 300.000 angle_deg 30.000 start_ns "
                               "104948337032992 jump_um 707 707 jump_start_ns 104948759928000"),
                   "aim error from the model")


def rgba(c):
    return (c[0] << 24) | (c[1] << 16) | (c[2] << 8) | 0xFF


def have_rerun():
    try:
        import rerun  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(have_rerun(), "no rerun (make laser-replay-c-rrd runs this in its venv)")
class DriftScene(unittest.TestCase):
    """Scene C's own conditions on its log: an eye model, one close for
    fast motion, no close for silence, no network state change."""

    @classmethod
    def setUpClass(cls):
        import laser_replay_rrd as lr
        cls.lr = lr
        with open(os.path.join(KEPT, "drift-01.txt"), encoding="utf-8") as f:
            cls.lines = f.read().splitlines()
        cls.pose = {"eye_um": 30073, "joints": [], "eye_point": (0.0, 0.0)}

    def take(self, lines):
        return self.lr.Drift(lm.parse_lines(lines), self.pose)

    def refused(self, lines, text):
        with self.assertRaises(lm.LaserReplayError) as e:
            self.take(lines)
        self.assertIn(text, str(e.exception))

    def test_the_kept_run_is_scene_c(self):
        t = self.take(self.lines)
        self.assertEqual((t.cut_spot, t.resumed_spot, t.jump_um()), (9, 10, 1000))
        self.assertEqual(t.moved, C_JUMP_NS - C_LASER_START_NS)
        self.assertEqual(t.eye_start, C_START_NS - C_LASER_START_NS)
        # Replay time: zero at laser start, the model in guest time.
        for got, want in zip(t.eye(t.moved), c_eye(C_JUMP_NS)):
            self.assertAlmostEqual(got, want, places=9)

    def test_no_eye_model_refused(self):
        lines = [l for l in self.lines if not l.startswith("source: eye model")]
        self.refused(lines, "needs the source's eye model")

    def test_no_fast_close_refused(self):
        lines = [l for l in self.lines if ": eye moving fast, " not in l]
        self.refused(lines, "one 'eye moving fast' close, the log has 0")

    def test_two_fast_closes_refused(self):
        k = [i for i, l in enumerate(self.lines) if ": eye moving fast, " in l][0]
        lines = self.lines[:k + 1] + [self.lines[k]] + self.lines[k + 1:]
        self.refused(lines, "the log has 2")

    def test_a_silence_close_refused(self):
        k = [i for i, l in enumerate(self.lines) if ": eye moving fast, " in l][0]
        lines = self.lines[:k] + [
            "sink: laser held before spot 10: no word from the eye tracker for 30.2 ms "
            "(limit 31 ms), closed by the shutter timer"] + self.lines[k:]
        self.refused(lines, "a silence closed the shutter")

    def test_a_network_state_change_refused(self):
        k = self.lines.index("sink: laser resumed at spot 10")
        lines = self.lines[:k] + ["sink: state SAFE at 104949000 ms",
                                  "sink: state NORMAL at 104949050 ms"] + self.lines[k:]
        self.refused(lines, "network state changed")


@unittest.skipUnless(RRD or (len(sys.argv) > 2 and not sys.argv[1].startswith("-")),
                     "no .rrd and log given (make laser-replay-a-rrd / -b-rrd check them)")
class Recording(unittest.TestCase):
    """The written .rrd read back (rerun.chunk.RrdReader): what the viewer
    shows, against its run log. Scene A when the log has a spot cut by the
    eye's move, else scene B."""

    @classmethod
    def setUpClass(cls):
        import rerun.chunk as rc
        import laser_replay_rrd as lr
        cls.lr = lr
        cls.log = lm.parse_log(RRD_LOG)
        cls.scene_c = cls.log["eye_model"] is not None
        cls.scene_a = bool(cls.log["eye_cuts"]) and not cls.scene_c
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
        moved, steady = self.move()
        for t, _, d in self.rows["/laser/scene/moved"]:
            self.assertEqual(bool(d["Arrows3D:vectors"]), moved <= t < steady, t)
        for t, _, d in self.rows["/laser/scene/eye/alert"]:
            self.assertEqual(bool(d["LineStrips3D:strips"]), moved <= t < steady, t)

    def test_relay_b_dead_from_the_kill_to_the_restart(self):
        rows = self.rows["/chain/nodes"]
        if self.scene_a or self.scene_c:
            for t, _, d in rows:
                self.assertEqual(d["Boxes2D:labels"][2], "relay B", t)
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
        self.assertIn("laser start: 25 spots, 20 ms each", text)
        d = self.log["done"]
        self.assertIn("done: 25 spots, %d full, %d cut, none while the eye moved"
                      % (d["full"], d["cut"]), text)
        if self.scene_c:
            for c in ("laser start: 25 spots, 20 ms each — the eye drifts 300 µm/s; each spot "
                      "is aimed at where the eye will be",
                      "eye jumps 1000 µm: moving 3646 µm/s, over 2000: shutter closed",
                      "eye steady: aiming at the new position", "resumed at spot 10",
                      "done: 25 spots, 24 full, 1 cut, none while the eye moved · aim error "
                      "max 7.4 µm (limit 50) · without tracking 1463.2 µm"):
                self.assertIn("# " + c, text)
        elif self.scene_a:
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
        if self.scene_a or self.scene_c:
            n = self.log["eye_cuts"][0]["spot"]
            line, a = "## waiting for the eye to be steady", self.pulses()[n - 1][2]
            b = self.move()[1]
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

    # Scene C, the retina panel. y is logged negated (y up on screen).

    def c_only(self):
        if not self.scene_c:
            self.skipTest("scene C only")

    def eye_c(self, t):
        return lm.eye_at(self.log, t + self.zero)

    def placed(self, entity, t, points):
        """points of entity as the 2D view shows them at t: plus the eye's
        transform, y back up."""
        dx, dy, _ = self.at("/retina/eye", t)["Transform3D:translation"][0]
        return [(x + dx, -(y + dy)) for x, y in points]

    def frame_times(self):
        times = [r[0] for r in self.rows["/retina/eye"]]
        # Before the eye starts, at the start, inside the jump, after it, the end.
        jump = self.rel(self.log["eye_model"]["jump_start_ns"])
        want = [times[0], self.rel(self.log["eye_model"]["start_ns"]), 0, jump,
                jump + 150 * MS, jump + 300 * MS, times[-1]]
        want += times[::400]
        return [t for t in want if t in times]

    def test_c_the_eye_transform_is_the_model_every_frame(self):
        self.c_only()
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
        self.c_only()
        r = float(self.log["aim_error"]["limit_um"])
        checked = 0
        for t in self.frame_times():
            strips = self.at("/retina/eye/rings", t)["LineStrips2D:strips"]
            self.assertEqual(len(strips), 25, t)
            ex, ey = self.eye_c(t)
            for n, strip in enumerate(strips, 1):
                pts = self.placed("/retina/eye", t, strip[:-1])
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                sx, sy = self.log["fired"].get(n) or lm.grid_xy(n, self.log["started"])
                self.assertAlmostEqual(cx, sx + ex, delta=0.01, msg=(t, n))
                self.assertAlmostEqual(cy, sy + ey, delta=0.01, msg=(t, n))
                self.assertAlmostEqual(math.hypot(pts[0][0] - cx, pts[0][1] - cy), r, delta=0.01)
                checked += 1
        self.assertGreaterEqual(checked, 25 * 7)

    def test_c_ring_colours_follow_the_pulses(self):
        self.c_only()
        cut = set(self.log["cut"])
        for t, _, d in self.rows["/retina/eye/rings"]:
            want = []
            for n, a, b in self.pulses():
                if t < a:
                    want.append(self.lr.SPOT_WAITING)
                elif t < b:
                    want.append(self.lr.SPOT_FIRING)
                else:
                    want.append(self.lr.SPOT_CUT if n in cut else self.lr.SPOT_FULL)
            self.assertEqual(d["LineStrips2D:colors"], [rgba(c) for c in want], t)

    def test_c_each_shot_appears_at_its_aim(self):
        self.c_only()
        for n, a, _ in self.pulses():
            before = self.at("/retina/eye/shots", a - 1)["Points2D:positions"] or []
            now = self.at("/retina/eye/shots", a)["Points2D:positions"]
            self.assertEqual((len(before), len(now)), (n - 1, n), n)
            (x, y), = self.placed("/retina/eye", a, [now[-1]])
            sx, sy = self.log["fired"].get(n) or lm.grid_xy(n, self.log["started"])
            ax, ay = self.log["aim"][n][2:]
            self.assertAlmostEqual(x, sx + ax, delta=0.01, msg=n)
            self.assertAlmostEqual(y, sy + ay, delta=0.01, msg=n)

    def test_c_each_cross_appears_at_its_spot(self):
        self.c_only()
        for n, a, _ in self.pulses():
            strips = self.at("/retina/eye/untracked", a)["LineStrips2D:strips"]
            self.assertEqual(len(strips), 2 * n, n)
            pts = self.placed("/retina/eye", a, strips[-1] + strips[-2])
            cx = sum(p[0] for p in pts) / 4
            cy = sum(p[1] for p in pts) / 4
            sx, sy = self.log["fired"].get(n) or lm.grid_xy(n, self.log["started"])
            self.assertAlmostEqual(cx, sx, delta=0.01, msg=n)
            self.assertAlmostEqual(cy, sy, delta=0.01, msg=n)

    def test_c_the_velocity_arrow_is_red_only_over_the_limit(self):
        self.c_only()
        red = 0
        for t, _, d in self.rows["/retina/velocity"]:
            v = math.hypot(*lm.eye_velocity(self.log, t + self.zero))
            if not d["Arrows2D:vectors"]:
                self.assertEqual(v, 0.0, t)
                continue
            fast = v > self.log["fast_holds"][0]["limit_um_s"]
            self.assertEqual(d["Arrows2D:colors"][0] == rgba(self.lr.ALERT_COLOR), fast, t)
            red += fast
        self.assertGreater(red, 100)
        limit = self.log["fast_holds"][0]["limit_um_s"]
        for t, _, d in self.rows["/retina/speed"]:
            v = math.hypot(*lm.eye_velocity(self.log, t + self.zero))
            fast = v > limit
            self.assertEqual(d["Points2D:labels"], ["arrow: eye speed %.0f µm/s (model)%s"
                                                    % (v, ", over %d" % limit if fast else "")], t)
            self.assertEqual(d["Points2D:colors"][0] == rgba(self.lr.ALERT_COLOR), fast, t)


if __name__ == "__main__":
    if len(sys.argv) > 2 and not sys.argv[1].startswith("-"):
        RRD = os.path.abspath(sys.argv.pop(1))
        RRD_LOG = os.path.abspath(sys.argv.pop(1))
    unittest.main(verbosity=1)
