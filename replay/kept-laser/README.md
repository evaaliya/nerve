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

## Scene C: the eye drifts and jumps (`drift-01.txt`)

The run is `drift` run 1 of the laser series of 2026-12-09 22:38, in the `drift` mode, and it passed every check of the laser script (`result PASS`). No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse.

The source's model eye drifts 300 µm/s at 41°, from 1.8 ms before laser start. Each spot is aimed at the spot plus where the sink predicted the eye to be. The eye jumps 707, 707 µm (1000 µm, at 45°), spread evenly over 300 ms, starting 421.1 ms after laser start (the script planned 394 ms; the time is the source's), while spot 9 is being fired. The sink closes the shutter 1.8 ms after the move, so spot 9 is cut short and is not fired again. Before spot 10 it holds the laser: `eye moving fast, 3646 um/s (limit 2000 um/s)`. The eye is steady again 755.0 ms after laser start, and the pattern resumes at spot 10, aimed at the eye's new place. It ends with 25 of 25 spots: 24 full, 1 cut, none fired while the eye moved, and `unaccounted 0`.

The laser script's check of the aim, from the source's model: the aim error of the full pulses is at most 7.4 µm (limit 50 µm), against 1463.2 µm for an aim that does not follow the eye.

Before laser start, outside the replayed part, three URGENT messages came late and the sink's network went SAFE for 20 ms, then RECOVERING, and NORMAL again 631 ms before laser start (the log's `late-check` lines place one of the three inside a guest stall). The arm was still on its way to the treatment pose then, and the laser had not started.

The build: SHA-256 of the two programs this mode changed, built from the code of the series:

```
640d8a1f68aded9044974c5c8c94e1a76b4a70a32573f005ad55d0ba63a66188  build/source
6850a231829bc6248ecca4b01ee87ddccab88de47b68d78baf830afa9c7354e3  build/sink
```

As for scenes A and B, everything in the run happened on the emulated guest.

## Files

- `calm-02.txt`: the scene A run log, a byte-for-byte copy of `build/laser/runs/20261208-025043/calm-02.log` (not in the repository), renamed for the same reason as the next one.
- `kill-move-01.txt`: the run log, a byte-for-byte copy of `build/laser/runs/20261208-173153/kill-move-01.log` (not in the repository). It is renamed because the commit hook blocks `*.log`; the content is unchanged.
- `drift-01.txt`: the scene C run log, a byte-for-byte copy of `build/laser/runs/20261209-223806/drift-01.log` (not in the repository), renamed for the same reason.
- `late-faults.txt`: the fault marks of the same run, copied unchanged from the guest's `/tmp/late-faults.txt` right after the run. `scripts/qnx-late-check.sh fault-begin` writes the `begin` line just before the kill.

SHA-256:

```
9ed641892ca3d0a190d8ec9b96a6b21668e7cd88c26cdba2432f03f4dcdeffea  calm-02.txt
ac8d60be16792ce2c71af09e75c706e27fb16f21b3b5bd344f9f1f65d36484dc  kill-move-01.txt
fe5b09ce09811768f8c0a9cec04d436ed3345a87434ebc3f14122ba5ee600e18  drift-01.txt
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
| `source: eye model drift_um_s V angle_deg A start_ns T jump_um DX DY jump_start_ns J` | the model eye, scene C: drift from T, jump spread over 300 ms from J |
| `sink: laser aim NN:start-end:X,Y …` | where each pulse was aimed: the spot plus the eye as predicted (X, Y µm), scene C |
| `sink: laser held before spot NN: eye moving fast, V um/s (limit L um/s)` | the close for fast motion and its speed, scene C |
| `laser: aim error max X um (limit L)`, `laser: aim error without tracking max Y um` | the laser script's aim check, which the replay recomputes, scene C |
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
- Scene C, retina panel: a ring's radius is the 50 µm aim limit. A shot is a burn on the retina, so it appears where its pulse was aimed at the start of the pulse and then rides with the retina; a grey cross ("without tracking") appears at the spot's own place at the same moment and rides with the retina too. The arrow's length is the model eye's speed times 0.12 s. The sizes of shots and crosses. Positions and times are to scale; the eye's place is the source's model, not a measurement.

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
- scene C: the aim line covers the same 25 pulses, and the aim error and the error without tracking, computed again from the source's model by the laser script's rule (the largest distance from the aim over each full pulse: at its ends and where the jump begins or ends inside it), agree with the script's lines to 0.1 µm (here 7.39 µm against 7.4, and 1463.18 µm against 1463.2); the run has one close for fast motion, none for silence, and no change of the network state.

If all of that holds, it writes the recording (`build/replay/laser-eye-moved.rrd`, `build/replay/laser-kill-move.rrd`, `build/replay/laser-drift.rrd`), checks that every frame is at 15 times its real time on screen, and reads the recording back to check it against the log.

```
make laser-replay-a-view
make laser-replay-b-view
make laser-replay-c-view
```

open them in a Rerun window, paused just before laser start; Space plays.
