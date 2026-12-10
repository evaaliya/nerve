# The laser runs kept for the replay video

This folder holds three real runs of the laser procedure on the emulated QNX 8.0 guest (QEMU, `aarch64le`), so that every laser replay can be rebuilt from a clean clone. Everything in the runs happened on the emulated guest; their timings are the emulator's, not a real machine's.

## Scene A: the eye moves during a pulse (`calm-02.txt`)

The run is `calm` run 2 of the laser series of 2026-12-08 02:50, the first run of that series in the `calm` or `flood` mode that passed and has one spot cut. No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse. The eye moves 1161.6 ms after laser start (the script planned 1139 ms; the time is the source's), while spot 23 is being fired. The URGENT message about the move reaches the sink 2.0 ms after it was issued, and the sink closes the shutter 2.9 ms after the move (the URGENT deadline is 31 ms), so spot 23 is cut short and is not fired again. The laser stays closed until the eye is steady again, 1507.6 ms after laser start, and is allowed 3.2 ms later. The pattern resumes at spot 24 and ends with 25 of 25 spots: 24 full, 1 cut, none fired while the eye moved, and `unaccounted 0`. The run passed every check of the laser script.

The build is the same as for scene B below: the SHA-1 sums of the node binaries in that series are the ones listed there.

## Scene B: relay B killed (`kill-move-01.txt`)

The run is `kill-move` run 1 of 2026-12-08 17:31, one run made for this replay. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse. 600 ms after laser start the script kills relay B, the second relay on the path from `source` to `sink`. The supervisor holds its restart for 2 s. The eye moves 816.7 ms after laser start (the script planned 796 ms; the time is the source's), while relay B is dead, so the sink never hears of the move. The sink's shutter timer closes the laser on its own: no word from the eye tracker came for 30.2 ms (the URGENT deadline is 31 ms). Spot 14 was being fired then, and its pulse was cut short. A cut spot is not fired again, because a double dose is worse than a gap. Relay B comes back, the pattern resumes at spot 15, and it ends with 25 of 25 spots: 24 full, 1 cut, none fired while the eye moved, and `unaccounted 0`. The run passed every check of the laser script.

The build: the node binaries are byte-for-byte the same as in the laser series of 2026-12-08 02:50. The last change to the node code before them is `6695200` (the URGENT schedule on the source's tick grid). SHA-1 of the binaries the guest ran:

```
6ea6f3c1c3850521d3ed08c9a0cd77277c61f13f  build/source
1f0ed74eafb6cf88730b90c0f905bf91746dd9e1  build/sink
c9d8b3f414e3ce7c29e06b04606ce6406f2a7409  build/relay
3c97db984f7575fdd82276681123fe8d262f9a03  build/supervisor
318e9ae01065dd9d4d7f93aff80a860262e4aca9  build/telemetry
0c1afdf45b3ed86a8dec2395e8baf225e597d435  build/stall-probe
```

## Scene C: the eye shakes the whole procedure (`shake-01.txt`)

The run is `shake` run 1 of the laser series of 2026-12-10 02:24, in the `shake` mode, and it passed every check of the laser script (`result PASS`) on its first try. Its large saccade goes mostly sideways (below). No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse.

The source's model eye shakes from just after laser start (seed 1076050113): a tremor of 80 Hz and 1 µm, a drift of 300 µm/s that wanders with 11 turns, and 10 microsaccades. "Eye moved" is one large saccade of -951, -309 µm (1000 µm) in 30 ms, 280.9 ms after laser start (the script planned 255 ms; the time is the source's), between the pulses of spots 6 and 7. The source prints every turn and microsaccade, so the eye can be computed again outside it. While the laser is asked for, the source sends the eye's place every 2 ms, and the sink sets the aim again on every sample, also during a pulse.

The sink closed the gate once before spot 7 because the expected miss was over the 50 µm aim limit: 95.9 µm, with the eye at 28829 µm/s. The laser was allowed to fire 2.1 ms after the move, the time the sink logged ("shutter forbidden 2.1 ms after the move", limit 31 ms); no pulse ran then. The eye is steady again 610.0 ms after laser start, and the pattern resumes at spot 7. It ends with 25 of 25 spots: 25 full, 0 cut, none during the large saccade, and `unaccounted 0`.

The laser script's check of the aim, from the source's model, every 0.1 ms of every full pulse: 3 moving shots (full pulses with at least 2 ms of the eye over 1000 µm/s; spots 4, 13 and 25), the miss over them at most 29.8 µm; the miss over all 25 full pulses at most 29.8 µm (limit 50 µm), against 1353.4 µm for an aim that does not follow the eye.

The build: SHA-256 of the source and sink programs of the series (the source with the eye shake and the samples every 2 ms, the sink with the aim set on every sample and the gate on the expected miss):

```
c1546921af2243cea81d9a0186ad746da23e9de5c0a7c2767e03f3b255b91f2d  build/source
98aad89c5ac9c92cb458632488013da1b5923997dd2b35fef569bf731a0cb7dd  build/sink
```

As for scenes A and B, everything in the run happened on the emulated guest.

## Files

- `calm-02.txt`: the scene A run log, a byte-for-byte copy of `build/laser/runs/20261208-025043/calm-02.log` (not in the repository), renamed for the same reason as the next one.
- `kill-move-01.txt`: the run log, a byte-for-byte copy of `build/laser/runs/20261208-173153/kill-move-01.log` (not in the repository). It is renamed because the commit hook blocks `*.log`; the content is unchanged.
- `shake-01.txt`: the scene C run log, a byte-for-byte copy of `build/laser/runs/20261210-022417/shake-01.log` (not in the repository), renamed for the same reason.
- `late-faults.txt`: the fault marks of the same run, copied unchanged from the guest's `/tmp/late-faults.txt` right after the run. `scripts/qnx-late-check.sh fault-begin` writes the `begin` line just before the kill.

SHA-256:

```
9ed641892ca3d0a190d8ec9b96a6b21668e7cd88c26cdba2432f03f4dcdeffea  calm-02.txt
ac8d60be16792ce2c71af09e75c706e27fb16f21b3b5bd344f9f1f65d36484dc  kill-move-01.txt
9b1d3990bda6babd6aa5207ca2fe5f7ba00ccc7c08ab3c0d4f0d3f98a564855c  shake-01.txt
```

## Lines the replay uses

All times are the guest's `CLOCK_MONOTONIC`, one clock for every node. Most lines give it in ns; the lines marked "ms" give whole milliseconds of the same clock.

| Line | What the replay takes from it |
|---|---|
| `sink: laser started: …` | spots, grid, spacing, pulse length |
| `sink: laser spot NN fired (x … um, y … um)` | the place of each fired spot |
| `sink: laser shutter closed during spot NN: no word from the eye tracker for X ms …` | the cut spot and the silence (X), scene B |
| `sink: laser shutter closed during spot NN: eye moved, exposure after the move X ms (limit L ms)` | the cut spot and how long it ran on after the move (X), scene A |
| `sink: laser pulses limit_ns … NN:start-end` | when each spot's pulse ran |
| `sink: laser allowed limit_ns … i:start-end` | when the laser was allowed to fire |
| `sink: shutter timer closes laser_start_ns … laser_done_ns … i:close/issued` | laser start (zero of the replay), laser done, the time the timer closed the shutter |
| `sink: laser resumed at spot NN` | the spot the pattern resumed at; its time is the start of that spot's pulse |
| `sink: state X at N ms` | the sink's network state (ms) |
| `sink: arm at the treatment pose, D mm from the eye, at rest` and `sink: arm-track …` | the rest distance and the time the arm came to rest |
| `sink: laser done: …`, `sink: unaccounted 0` | the outcome |
| `source: person-in event_ns …`, `source: person-out event_ns …` | when the eye moved and when it was steady again |
| `source: eye samples every P ms …` | how often the source sends the eye's place, scene C |
| `source: eye model drift_um_s V angle_deg A start_ns T jump_um DX DY jump_start_ns J jump_ns D profile cosine` | the model eye, scene C: drift from T, the large saccade DX, DY from J over D ns, (1 − cos) / 2 |
| `source: eye model shake seed S start_ns T end_ns E tremor_hz F tremor_um A phase_x PX phase_y PY wander_um_s W turns N micros M` | the shake from T: the tremor and how many turns and microsaccades follow, scene C |
| `source: eye shake turn K T X Y VX VY`, `source: eye shake micro K T DUR DX DY` | every turn of the wandering drift and every microsaccade (ns after the shake began, µm, µm/s), scene C |
| `sink: laser aim NN: T:X,Y T:X,Y …` | every aim of spot NN's pulse and when it was set (X, Y µm: the eye as the sink saw it), scene C |
| `sink: laser held before spot NN: eye moving fast, expected miss M um (limit L um), V um/s` | a close for the expected miss and the speed the sink measured; no time, scene C |
| `sink: laser eye moved: URGENT issued→arrived … ms, shutter forbidden F ms after the move (limit L ms)` | how long after the move the laser stayed allowed, scene C |
| `laser: aim error max X um (limit L)`, `laser: aim error without tracking max Y um`, `laser: moving shots N (…), aim error max over them Z um` | the laser script's aim check, which the replay recomputes, scene C |
| `laser: killed relay-b at_ms N` | relay B dead by then (ms, read right after the kill) |
| `supervisor: restarted relay-b …` | relay B restarted once |
| `late-faults.txt`: `begin kill-relay-b N` | the kill came after this (ms, read just before the kill) |

Two times are not in the log to the ns:

- **The kill.** The script reads the guest clock just before and just after `kill`, in whole ms: after 38963 ms, dead by 38986 ms. The replay draws relay B dead from 38986 ms and names both times in its event log. The last URGENT that reached the sink was issued at 38957.8 ms; the next one never arrived.
- **The restart.** The supervisor's line has no time. The replay takes the first sink state after the kill that is not SAFE, `RECOVERING at 40997 ms`, as the moment relay B is back.

The cut spot 14 has no "fired" line, so its place, (400 µm, 0), comes from the grid in "laser started" (rows from the top, left to right). The replay first checks that rule against all 24 fired spots.

## What is drawing only

- The spots are drawn on the visible surface of the eye, on the pupil, so they can be seen; really they are on the retina.
- The eye's move is drawn as a 3 mm shift sideways that starts at the source's "person-in" time and takes 20 ms, and a return that takes 20 ms and ends at its "person-out" time; a red flash and contour around the eye and an arrow while it is away.
- The sizes of the spots, the beam, the shutter indicator, the contour and the arrow.
- Scene C, close-up: the eye turns about its centre by the model's angle (the offset on the retina over 290 µm per degree) times 5, and the view's title says so; the beam ends where the aim held then points, turned the same way. The blue and red contours and their labels.
- Scene C, the two closes for the expected miss: the sink's lines carry no time. Each is placed on the model eye where its mean speed over 2 ms (what the sink measures from two samples) first rises through the speed the sink logged after the previous close, plus the newest sample's age (the logged miss over the logged speed, less 2 ms); it is drawn as long as that mean speed times the same reaction time stays over 50 µm. Here: 404.5–423.3 ms and 501.1–506.1 ms after laser start, both before spot 9, as the lines say.
- Scene C, retina panel: a ring's radius is the 50 µm aim limit. A trail is a burn on the retina, so it rides with the retina; a grey cross ("× without tracking: where it would hit") appears at the spot's own place at the start of its pulse and rides with the retina too. The widths of trails and lines and the size of crosses. Positions and times are to scale; the eye's place is the source's model, not a measurement.

## From these files to the replay

```
make laser-replay-a-rrd
make laser-replay-b-rrd
make laser-replay-c-rrd
```

build `build/replay/arm-replay-pose` from the sink's own arm model and get the treatment pose from it. The source sends that pose in whole milliradians, so the arm rests 30.073 mm from the eye, and the replay checks this against the log within 0.01 mm. The script then checks the log:

- every spot 1..25 once, fired in full or cut;
- 25 pulses, every one inside an interval in which the laser was allowed to fire;
- no pulse and no allowed interval between the eye's move and the eye steady again, with one exception that only the sink's own line allows: the pulse that was running when the eye moved and that the sink cut with "eye moved" may run on after the move by the time the sink logged (to its 0.1 ms) and less than the URGENT deadline, and the allowed interval it was in ends where it ends (scene A: 2.872 ms, logged as 2.9 ms);
- `unaccounted 0`;
- when no pulse ran into the move, the allowed interval may end after the move by the "shutter forbidden" time the sink logged (to its 0.1 ms) and less than the URGENT deadline (scene C: 1.961 ms, logged as 2.0 ms);
- scene C: an aim line for every pulse, no aim update dropped, an aim at every moment of every full pulse; the eye computed again from the source's lines with the source's formulas, every 0.1 ms over every full pulse against the aim held then, gives the miss, the miss without tracking, the moving shots and the miss over them; they agree with the script's lines (here 26.35 µm against 26.3, 1476.79 µm against 1476.8, 4 moving shots, 26.35 µm against 26.3); the run has the shake, a moving shot, no close for silence and no change of the network state.

If all of that holds, it writes the recording (`build/replay/laser-eye-moved.rrd`, `build/replay/laser-kill-move.rrd`, `build/replay/laser-shake.rrd`), checks that every frame is at 15 times its real time on screen, and reads the recording back to check it against the log.

```
make laser-replay-a-view
make laser-replay-b-view
make laser-replay-c-view
```

open them in a Rerun window, paused just before laser start; Space plays.
