"""Replay data for the laser procedure video, without Rerun (standard library only).

Reads one kept run log of the laser procedure (replay/kept-laser/), takes
the lines the replay needs, and checks them before anything is drawn:
every spot 1..25 accounted for once (fired in full, or cut by the
shutter); 25 pulse intervals; every pulse inside an interval in which the
laser was allowed to fire; no pulse and no allowed interval between the
moment the eye moved and the moment it was steady again (the source's
own event times, one guest clock with the sink's); "unaccounted 0".
One exception, and only when the sink says so: the pulse that was
running when the eye moved and that the sink cut with "eye moved" may
reach past the move, by the exposure the sink logged and less than the
URGENT deadline; the allowed interval it was in ends where it ends.
scripts/laser_replay_rrd.py turns the result into a .rrd.

Time: integer ns of the guest's CLOCK_MONOTONIC as the journal prints
them; the replay's zero is "laser start" (the start of the first pulse).
Some lines carry whole ms of the same clock only ("sink: state X at N ms",
"laser: killed relay-b at_ms N"); they are used as N * 1e6 ns.
"""

import re

SPOTS = 25


class LaserReplayError(Exception):
    """The journal does not hold what the replay shows; nothing is drawn."""


def sections(lines):
    """{header: [lines]} by the "--- name ---" headers of a run log; the
    lines before the first header are under ""."""
    out = {"": []}
    name = ""
    for line in lines:
        m = re.match(r"^--- (.+) ---$", line)
        if m:
            name = m.group(1)
            out.setdefault(name, [])
            continue
        out[name].append(line)
    return out


def _one(lines, pattern, what):
    found = [m for m in (re.match(pattern, l) for l in lines) if m]
    if len(found) != 1:
        raise LaserReplayError("%d lines of %s, need 1" % (len(found), what))
    return found[0]


def _intervals(text):
    """"01:a-b 02:c-d" -> [(1, a, b), (2, c, d)]."""
    return [(int(n), int(a), int(b))
            for n, a, b in re.findall(r"\b(\d+):(\d+)-(\d+)\b", text)]


def parse_lines(lines):
    """The lines of a laser run log the replay needs."""
    sec = sections(lines)
    sink = sec.get("sink", [])
    source = sec.get("source", [])
    supervisor = sec.get("supervisor", [])
    top = sec[""]
    if not sink:
        raise LaserReplayError("no sink section in the log")
    log = {}

    m = _one(sink, r"^sink: laser started: (\d+) spots, (\d+) x (\d+), (\d+) um apart, "
                   r"pulse (\d+) ms, pause (\d+) ms$", "laser started")
    log["started"] = {"spots": int(m.group(1)), "grid": int(m.group(2)),
                      "spacing_um": int(m.group(4)), "pulse_ms": int(m.group(5)),
                      "pause_ms": int(m.group(6))}

    log["fired"] = {}
    log["cut"] = []
    log["eye_cuts"] = []
    log["silences"] = []
    log["resumed"] = []
    for line in sink:
        m = re.match(r"^sink: laser spot (\d+) fired \(x (-?\d+) um, y (-?\d+) um\)$", line)
        if m:
            n = int(m.group(1))
            if n in log["fired"]:
                raise LaserReplayError("spot %02d fired twice" % n)
            log["fired"][n] = (int(m.group(2)), int(m.group(3)))
            continue
        m = re.match(r"^sink: laser shutter closed during spot (\d+): (.*)$", line)
        if m:
            log["cut"].append(int(m.group(1)))
        m = re.match(r"^sink: laser shutter closed during spot (\d+): eye moved, exposure "
                     r"after the move ([0-9.]+) ms \(limit (\d+) ms\)$", line)
        if m:
            log["eye_cuts"].append({"spot": int(m.group(1)), "exposure_ms": m.group(2),
                                    "limit_ms": int(m.group(3))})
            continue
        m = re.match(r"^sink: laser (?:held before|shutter closed during) spot (\d+): "
                     r"no word from the eye tracker for ([0-9.]+) ms \(limit (\d+) ms\), "
                     r"closed by the (shutter timer|model step)$", line)
        if m:
            log["silences"].append({"spot": int(m.group(1)), "age_ms": m.group(2),
                                    "limit_ms": int(m.group(3)), "by": m.group(4),
                                    "cut": "during" in line})
            continue
        m = re.match(r"^sink: laser resumed at spot (\d+)$", line)
        if m:
            log["resumed"].append(int(m.group(1)))

    m = _one(sink, r"^sink: laser pulses limit_ns (\d+) (.*)$", "laser pulses")
    log["limit_ns"] = int(m.group(1))
    log["pulses"] = _intervals(m.group(2))
    m = _one(sink, r"^sink: laser allowed limit_ns (\d+) (.*)$", "laser allowed")
    log["allowed"] = [(a, b) for _, a, b in _intervals(m.group(2))]
    m = _one(sink, r"^sink: shutter timer closes laser_start_ns (\d+) laser_done_ns (\d+) "
                   r"last_urgent_issued_ns (\d+) ?(.*)$", "shutter timer closes")
    log["laser_start_ns"] = int(m.group(1))
    log["laser_done_ns"] = int(m.group(2))
    log["closes"] = [(int(c), int(i))
                     for c, i in re.findall(r"\b\d+:(\d+)/(\d+)\b", m.group(4))]
    m = _one(sink, r"^sink: laser done: (\d+) spots, (\d+) full, (\d+) cut, (.*)$", "laser done")
    log["done"] = {"spots": int(m.group(1)), "full": int(m.group(2)),
                   "cut": int(m.group(3)), "text": m.group(4)}
    m = _one(sink, r"^sink: unaccounted (\d+)$", "unaccounted")
    log["unaccounted"] = int(m.group(1))
    log["states"] = [(s, int(ms) * 1_000_000) for s, ms in
                     (re.match(r"^sink: state (\w+) at (\d+) ms$", l).groups()
                      for l in sink if re.match(r"^sink: state \w+ at \d+ ms$", l))]

    m = _one(sink, r"^sink: arm-track start_ns (\d+) step_ns (\d+) samples (\d+) ", "arm-track")
    track = {"start_ns": int(m.group(1)), "step_ns": int(m.group(2)),
             "samples": int(m.group(3)), "um": []}
    for line in sink:
        m = re.match(r"^sink: arm-track-um (\d+) (.*)$", line)
        if m:
            if int(m.group(1)) != len(track["um"]):
                raise LaserReplayError("arm-track-um line at %s, expected %d"
                                       % (m.group(1), len(track["um"])))
            track["um"].extend(int(v) for v in m.group(2).split())
    if len(track["um"]) != track["samples"]:
        raise LaserReplayError("arm-track has %d samples, the line says %d"
                               % (len(track["um"]), track["samples"]))
    log["track"] = track
    # The arm comes to rest there once before the pattern, and again
    # after a stop; the replay draws the first.
    rests = [m for m in (re.match(r"^sink: arm at the treatment pose, ([0-9.]+) mm from "
                                  r"the eye, at rest$", l) for l in sink) if m]
    if not rests:
        raise LaserReplayError("no 'arm at the treatment pose' line")
    log["treat_mm"] = rests[0].group(1)

    def events(name):
        return [int(m.group(1)) for m in
                (re.match(r"^source: %s event_ns (\d+) " % name, l) for l in source) if m]

    log["person_in"] = events("person-in")
    log["person_out"] = events("person-out")

    kills = [int(m.group(1)) for m in
             (re.match(r"^laser: killed relay-b at_ms (\d+)$", l) for l in top) if m]
    log["killed_ns"] = kills[0] * 1_000_000 if len(kills) == 1 else None
    log["restarted"] = sum(1 for l in supervisor
                           if l.startswith("supervisor: restarted relay-b "))
    return log


def parse_log(path):
    with open(path, encoding="utf-8") as f:
        return parse_lines(f.read().splitlines())


def parse_faults(path):
    """The fault marks of the run (qnx-late-check.sh fault-begin/fault-end,
    guest CLOCK_MONOTONIC ms): {name: (begin_ns, end_ns)}. The begin mark
    is read just before relay B is killed."""
    marks = {}
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            m = re.match(r"^(begin|end) (\S+) (\d+)$", line)
            if not m:
                raise LaserReplayError("fault mark line: %r" % line)
            marks.setdefault(m.group(2), {})[m.group(1)] = int(m.group(3)) * 1_000_000
    out = {}
    for name, be in marks.items():
        if set(be) != {"begin", "end"} or be["begin"] > be["end"]:
            raise LaserReplayError("fault %s marks: %s" % (name, be))
        out[name] = (be["begin"], be["end"])
    return out


def grid_xy(n, started):
    """Spot n (1-based) of the pattern: rows from the top, left to right,
    spacing_um apart, centred on the eye point. The rule the fired lines
    follow; check() tests it on every fired spot before the replay uses it
    for a cut spot (a cut spot has no "fired" line with its place)."""
    g = started["grid"]
    mid = (g - 1) // 2
    i = n - 1
    return ((i % g - mid) * started["spacing_um"], (mid - i // g) * started["spacing_um"])


def check(log):
    """The replay's own checks; raises LaserReplayError on the first that fails."""
    st = log["started"]
    if st["spots"] != SPOTS or st["grid"] * st["grid"] != SPOTS:
        raise LaserReplayError("the pattern is %d spots, %d x %d; the replay draws %d"
                               % (st["spots"], st["grid"], st["grid"], SPOTS))
    fired, cut = set(log["fired"]), set(log["cut"])
    if len(cut) != len(log["cut"]):
        raise LaserReplayError("a spot was cut twice: %s" % log["cut"])
    if fired & cut:
        raise LaserReplayError("spots both fired and cut: %s" % sorted(fired & cut))
    if fired | cut != set(range(1, SPOTS + 1)) or len(fired) + len(cut) != SPOTS:
        raise LaserReplayError("spots fired %d and cut %d, need each of 1..%d once"
                               % (len(fired), len(cut), SPOTS))
    if (log["done"]["full"], log["done"]["cut"]) != (len(fired), len(cut)):
        raise LaserReplayError("laser done says %d full, %d cut; the lines give %d, %d"
                               % (log["done"]["full"], log["done"]["cut"], len(fired), len(cut)))
    for n, xy in log["fired"].items():
        if grid_xy(n, st) != xy:
            raise LaserReplayError("spot %02d at %s, the grid rule gives %s"
                                   % (n, xy, grid_xy(n, st)))

    pulses = log["pulses"]
    if [p[0] for p in pulses] != list(range(1, SPOTS + 1)):
        raise LaserReplayError("%d pulse intervals, need %d in spot order"
                               % (len(pulses), SPOTS))
    pulse_ns = st["pulse_ms"] * 1_000_000
    for n, a, b in pulses:
        length = b - a
        if n in fired and length != pulse_ns:
            raise LaserReplayError("spot %02d fired in full, its pulse is %d ns" % (n, length))
        if n in cut and not 0 < length < pulse_ns:
            raise LaserReplayError("spot %02d cut, its pulse is %d ns" % (n, length))
        if not any(lo <= a and b <= hi for lo, hi in log["allowed"]):
            raise LaserReplayError("pulse %02d (%d-%d) is not inside an allowed interval"
                                   % (n, a, b))
    if pulses[0][1] != log["laser_start_ns"]:
        raise LaserReplayError("the first pulse starts at %d, laser start is %d"
                               % (pulses[0][1], log["laser_start_ns"]))

    moves = moves_of(log)
    if not moves:
        raise LaserReplayError("the source told no eye movement")
    for t0, t1 in moves:
        cut_end = None
        for n, a, b in pulses:
            if a < t1 and t0 < b:
                if not cut_by_the_move(log, n, a, b, t0):
                    raise LaserReplayError("pulse %02d (%d-%d) while the eye moved (%d-%d)"
                                           % (n, a, b, t0, t1))
                cut_end = b
        for a, b in log["allowed"]:
            if a < t1 and t0 < b and not (a < t0 and b == cut_end):
                raise LaserReplayError("laser allowed (%d-%d) while the eye moved (%d-%d)"
                                       % (a, b, t0, t1))
    if log["unaccounted"] != 0:
        raise LaserReplayError("unaccounted %d, need 0" % log["unaccounted"])
    return True


def cut_by_the_move(log, n, a, b, t0):
    """Pulse n (a-b) was running when the eye moved at t0, the sink cut it
    with "eye moved", and it ran on after t0 by the exposure the sink
    logged (to its 0.1 ms) and less than the URGENT deadline."""
    for c in log["eye_cuts"]:
        if c["spot"] == n and a < t0 < b:
            after = b - t0
            return ("%.1f" % (after / 1e6) == c["exposure_ms"] and
                    after < c["limit_ms"] * 1_000_000 and after < log["limit_ns"])
    return False


def moves_of(log):
    """[(eye moved, eye steady)] from the source's event times."""
    out = []
    for t0 in log["person_in"]:
        later = [t for t in log["person_out"] if t > t0]
        if not later:
            raise LaserReplayError("eye moved at %d and never steady" % t0)
        out.append((t0, min(later)))
    return out


def rest_ns(log, treat_um):
    """When the arm came to rest at the treatment pose: the first sample of
    the track from which the distance stays treat_um."""
    tr = log["track"]
    um = tr["um"]
    i = len(um)
    while i > 0 and um[i - 1] == treat_um:
        i -= 1
    if i == len(um):
        raise LaserReplayError("the track does not end at %d um" % treat_um)
    return tr["start_ns"] + i * tr["step_ns"]


def restart_ns(log):
    """relay B back: the supervisor's restart line has no time, so the
    first sink state after the kill that is not SAFE (RECOVERING)."""
    if log["killed_ns"] is None:
        raise LaserReplayError("no 'laser: killed relay-b at_ms' line")
    if log["restarted"] != 1:
        raise LaserReplayError("relay-b restarted %d times, need 1" % log["restarted"])
    after = [(s, t) for s, t in log["states"] if t > log["killed_ns"] and s != "SAFE"]
    if not after:
        raise LaserReplayError("no sink state after the kill")
    return after[0]


def silence_close(log):
    """The one shutter-timer close inside the pattern and its line."""
    inside = [(c, i) for c, i in log["closes"]
              if log["laser_start_ns"] <= c <= log["laser_done_ns"]]
    if len(inside) != 1 or len(log["silences"]) != 1:
        raise LaserReplayError("%d timer closes inside the pattern and %d silence lines, need 1"
                               % (len(inside), len(log["silences"])))
    s = dict(log["silences"][0])
    if s["by"] != "shutter timer":
        raise LaserReplayError("the silence was closed by the %s" % s["by"])
    s["close_ns"], s["newest_urgent_ns"] = inside[0]
    return s


def check_one_speed(frames, slowdown):
    """frames: (real ns, screen ns) of every frame logged. Each must be on
    screen at exactly slowdown times its real time: one speed for the
    whole take, no other factor and no skip."""
    if not frames:
        raise LaserReplayError("no frames logged")
    for t, v in frames:
        if v != slowdown * t:
            raise LaserReplayError("frame at %d ns real is at %d ns on screen, not %d x"
                                   % (t, v, slowdown))
    return len(frames)
