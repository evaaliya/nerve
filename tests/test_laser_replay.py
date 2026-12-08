"""Tests for the laser procedure replay.

    /usr/bin/python3 tests/test_laser_replay.py
        the log parser and the replay's checks (scripts/laser_replay_model.py)
        on small logs built here and on the kept run; standard library only
        (make test runs this);
    build/replay/venv/bin/python tests/test_laser_replay.py build/replay/laser-kill-move.rrd
        the same, and the written recording read back with Rerun: what the
        viewer shows against the run log (make laser-replay-rrd runs this).

The small logs follow the line formats of the sink, source, supervisor
and the laser script; their numbers are made up and chosen so the story
is the kept run's: pulses 1..14, relay B killed, the shutter timer
closes, the eye moves and is steady again, relay B is back, pulses
15..25. Expected values for the kept run are its own numbers, read off
the log by hand (replay/kept-laser/README.md), not by the parser.
"""

import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import laser_replay_model as lm  # noqa: E402

KEPT = os.path.join(ROOT, "replay", "kept-laser")
RRD = None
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


class VideoClockTest(unittest.TestCase):
    def test_segments(self):
        c = lm.VideoClock([(-200, 20), (0, 15), (100, 50)], 300)
        self.assertEqual(c.video_ns(-200), 0)
        self.assertEqual(c.video_ns(0), 4000)
        self.assertEqual(c.video_ns(100), 5500)
        self.assertEqual(c.video_ns(300), 15500)
        self.assertEqual(c.slowdown(99), 15)
        self.assertEqual(c.slowdown(100), 50)
        with self.assertRaises(lm.LaserReplayError):
            c.video_ns(301)
        with self.assertRaises(lm.LaserReplayError):
            lm.VideoClock([(0, 1), (-5, 2)], 10)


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


def rgba(c):
    return (c[0] << 24) | (c[1] << 16) | (c[2] << 8) | 0xFF


@unittest.skipUnless(RRD or (len(sys.argv) > 1 and not sys.argv[1].startswith("-")),
                     "no .rrd given (make laser-replay-rrd checks the recording)")
class Recording(unittest.TestCase):
    """The written .rrd read back (rerun.chunk.RrdReader): what the viewer
    shows, against the run log."""

    @classmethod
    def setUpClass(cls):
        import rerun.chunk as rc
        import laser_replay_rrd as lr
        cls.lr = lr
        cls.log = lm.parse_log(os.path.join(KEPT, "kill-move-01.txt"))
        cls.zero = cls.log["laser_start_ns"]
        cls.rows = {}
        for chunk in rc.RrdReader(RRD).stream():
            rb = chunk.to_record_batch()
            names = rb.schema.names
            if "replay" not in names and "video" not in names:
                continue
            if chunk.entity_path == "/laser/scene/camera":
                # The camera move is staging, on screen time only.
                assert "replay" not in names, "the camera is on the replay timeline"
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

    def pulses(self):
        return [(n, a - self.zero, b - self.zero) for n, a, b in self.log["pulses"]]

    def at(self, entity, t):
        """The value shown at real time t (latest at)."""
        rows = [r for r in self.rows[entity] if r[0] <= t]
        return rows[-1][2]

    def test_spot_colours_follow_the_pulses(self):
        cut = set(self.log["cut"])
        rows = self.rows["/laser/scene/eye/spots"]
        self.assertGreater(len(rows), 50)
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

    def test_beam_only_during_a_pulse(self):
        for n, a, b in self.pulses():
            for t in (a, (a + b) // 2, b - 1):
                self.assertEqual(len(self.at("/laser/scene/beam", t)["LineStrips3D:strips"]),
                                 1, (n, t))
            self.assertEqual(self.at("/laser/scene/beam", b)["LineStrips3D:strips"], [], n)

    def test_no_beam_while_the_eye_is_drawn_moved(self):
        (moved, steady), = lm.moves_of(self.log)
        moved, steady = moved - self.zero, steady - self.zero
        shifted = [r for r in self.rows["/laser/scene/eye"]
                   if any(abs(x) > 0 for x in r[2]["Transform3D:translation"][0])]
        self.assertEqual([r[0] for r in shifted], [moved])
        times = [r[0] for r in self.rows["/laser/scene/eye"]]
        self.assertIn(steady, times)
        for t, _, d in self.rows["/laser/scene/beam"]:
            if moved <= t < steady:
                self.assertEqual(d["LineStrips3D:strips"], [], t)

    def test_relay_b_dead_from_the_kill_to_the_restart(self):
        killed = self.log["killed_ns"] - self.zero
        restart = lm.restart_ns(self.log)[1] - self.zero
        for t, _, d in self.rows["/chain/nodes"]:
            dead = d["Boxes2D:labels"][2] == "relay B · killed"
            self.assertEqual(dead, killed <= t < restart, t)
            self.assertEqual(d["Boxes2D:colors"][2] == rgba(self.lr.DEAD_COLOR), dead, t)

    def test_shutter_indicator_is_the_allowed_intervals(self):
        allowed = [(a - self.zero, b - self.zero) for a, b in self.log["allowed"]]
        for t, _, d in self.rows["/laser/scene/shutter"]:
            on = any(a <= t < b for a, b in allowed)
            self.assertEqual(d["Points3D:labels"], ["laser allowed" if on else "shutter closed"],
                             t)

    def test_clock_is_real_time_and_screen_time_keeps_its_order(self):
        rows = self.rows["/clock"]
        self.assertGreater(len(rows), 1000)
        for t, _, d in rows:
            self.assertTrue(d["TextDocument:text"][0].startswith("# %+.1f ms · " % (t / 1e6)), t)
        video = [v for _, v, _ in rows]
        self.assertEqual(video, sorted(video))
        self.assertEqual(len(set(video)), len(video))

    def test_captions_carry_the_logs_numbers(self):
        text = " ".join(d["TextDocument:text"][0] for _, _, d in self.rows["/caption"])
        self.assertIn("laser start: 25 spots, 20 ms each", text)
        self.assertIn("no word from the eye tracker for 30.2 ms", text)
        self.assertIn("resumed at spot 15", text)
        self.assertIn("done: 25/25, 24 full, 1 cut short", text)

    def test_screen_time_of_the_procedure(self):
        rows = self.rows["/clock"]
        start = [v for t, v, _ in rows if t == 0][0]
        done = [v for t, v, _ in rows if t == self.log["laser_done_ns"] - self.zero][0]
        self.assertTrue(40e9 <= done - start <= 50e9, (done - start) / 1e9)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        RRD = os.path.abspath(sys.argv.pop(1))
    unittest.main(verbosity=1)
