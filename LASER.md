# The retinal laser procedure

Every millisecond and micrometre in this file was measured on the emulated QNX 8.0 guest (QEMU, software emulation on a Mac); none was measured on target hardware. The one exception is "Error budget from published hardware data" at the end, which estimates a real system from published device values and measures nothing. The short overview is in [README.md](README.md), "The laser procedure".

## What the procedure does now

Besides stopping short of the eye, the simulated arm can do a job there: retinal laser treatment on a fixed pattern, the way pattern lasers with eye tracking work. `arm treat` brings the arm to a treatment pose 30 mm from the eye, where it holds the laser head still. A scanner inside the head places 25 spots (5 × 5, 400 µm apart), each one a 20 ms pulse with 30 ms between pulses, so the arm does not move between spots.

The eye under the laser never holds still: it trembles, drifts and makes small quick jumps (microsaccades) all the time, and now and then a large saccade. The source simulates that eye and sends its position every 2 ms. The sink moves the aim with the eye, also in the middle of a pulse, and fires during the eye's motion. It closes the shutter only when it could not keep the aim on its spot: when the expected miss is over 50 µm.

When no word about the eye comes, a QNX timer in the sink closes the shutter 29 ms after the newest URGENT was issued, before the 31 ms URGENT deadline. A spot whose pulse was cut is not fired again, because a double dose is worse than a missed spot. When the shutter may open again, the procedure goes on with the next spot.

What the emulator can and cannot show: the logic is checked in full, and it does not depend on the machine. No spot is fired twice, none while the eye moves, every signal is accounted for, and the shutter closes when a relay dies. The absolute milliseconds, and the timer's margin to the deadline, depend on the machine. They include the emulator and the load of the Mac, and they must be measured again on the target hardware.

In the series of 2026-12-10 the 8 shake runs fired 25 shots while the eye was in mid-twitch, every one within 50 µm of its spot (the worst 45.4 µm). Without tracking, the same pattern would have missed by up to 1.5 mm (1476.8 µm).

## The eye model

The source simulates the eye: positions are in µm on the retina, x and y, as an offset from where the eye was at "laser start" (about 0.29 mm on the retina per degree of eye rotation, the standard schematic eye). `eye shake <seed>` adds three motions, every number of them taken from the seed, so a run can be computed again outside the source:

- a tremor: a sine of 80 Hz and 1 µm on each axis;
- a wandering drift: 300 µm/s (about 1°/s), turning to a new random direction every 100–300 ms;
- microsaccades: one starts 150–350 ms after the one before (about 4 a second), 50–250 µm long, 15–30 ms, in a random direction.

"eye moved" is a large saccade: the vector set by `eye jump`, over 30 ms (1000 µm tops at about 52 µm/ms). Every saccade moves smoothly: L × (1 − cos(π·s/D)) / 2 at time s of its duration D, so its top speed π·L / (2·D) comes at its middle, 2.6–26 µm/ms for the microsaccades. `eye drift` (a constant drift) still works.

### Blinks

A blink closes the lid over the eye for a fraction of a second. The tracker cannot see the eye then, and the laser must not fire. `eye shake <seed> blink` lays out the same shake as `eye shake <seed>` plus one blink from the same seed: it starts 300–1000 ms after the command and lasts 200–320 ms, the range between two measurements of spontaneous blinks (about 200 ms, Schuhmann et al. 2024; about 320 ms from the lid going down to it being up again, Nakamura et al. 2008; README.md, "Sources"). `eye blink <ms>` starts a blink of 1–2000 ms at once. Under the lid the eye goes on moving by the same formulas. Every eye sample issued during the blink carries a flag that says the eye is not visible (`SIGNAL_ARM_EYE_HIDDEN`) and no position. The source prints the blink when it stops: `source: eye model blink start_ns S blink_ns D`.

### The eye position every 2 ms, and the aim

While the laser is asked for, the source issues an extra URGENT with the eye position every 2 ms, from its own periodic QNX timer (`timer_create`, high resolution with `TIMER_TOLERANCE`). The guest's clock tick is 1 ms (`ClockPeriod()`). These are ordinary URGENT signals: numbered, passed along the chain, closed and accounted for like the others, and the URGENT schedule every 20 ms does not change. With them, a run carries about ten times as many URGENT. In calm and flood (2 runs each, 2026-12-10 00:06) the median from issue to arrival stayed at 0.5–0.7 ms and no URGENT was late.

The sink keeps the two newest positions and predicts the eye at their speed. The aim is the spot plus that prediction, set again by the receive thread as soon as a position arrives and by the model on every 2 ms step, also during a pulse; the scanner holds the last aim until the next update.

## The gate and the shutter timer

### The gate

The sink opens the shutter only while all of these hold:

- the head rests in place at the treatment pose;
- the network state lets the arm move;
- the eye has not made the large saccade ("eye moved");
- an URGENT issued within the last 31 ms showed the eye;
- the eye is visible: the newest eye sample did not say "not visible", and since the last one that did, two visible samples have come;
- the expected miss is at most 50 µm.

"eye moved" closes the shutter at the moment its URGENT arrives. The fourth condition matters when a relay dies: the network state changes only about 1.5 s later (see "How it got here" below).

A sample that says "not visible" closes the gate at the moment it arrives and cuts a pulse that is on (`sink: laser shutter closed during spot NN: eye not visible (blink)`, or `sink: laser held before spot NN: eye not visible (blink)` in a pause, then `sink: laser blink closed_ns T`). The sink drops the positions it held, because the eye moved under the lid; the speed and the aim are then made again from the two fresh positions only. The cut spot is not fired again.

The expected miss is the eye's speed times the age of the newest position plus 2 ms (the wait for the next one), and the shutter closes when it is over 50 µm. It counts as if the prediction did not help until the next position, so it errs on the safe side. With a position about 1 ms old that is about 16 µm/ms: the slower microsaccades are fired through, the faster ones and the large saccade close the shutter (`eye moving fast`, with the expected miss). The aim must stay within 50 µm of the eye: a quarter of a 200 µm spot and an eighth of the 400 µm spacing.

### The shutter timer

On a silent link a timer closes the shutter, not the arm model's 2 ms step, because a step can come late on a busy or emulated machine. The sink keeps one absolute `CLOCK_MONOTONIC` timer (`timer_create` with a pulse). For each newer URGENT, the receive thread re-arms it to that URGENT's issue time plus 31 ms, minus a lead of two clock ticks (2 ms). When it fires, a thread at URGENT priority closes the shutter if no newer URGENT has come.

A tolerance below the tick, set with `TIMER_TOLERANCE` before the timer is first armed, makes it a high-resolution timer, so its expiry is not aligned to the tick. On the emulated guest it still fires up to about 1.3 ms late, and the lead covers that. A pulse begins only if the timer is not due before the next step, so the timer does not cut a pulse that has just begun. The model step closes the shutter only if the timer has not.

## Modes and checks

Commands on `/dev/signal-source`: `arm treat`, `laser start`, and `eye moved` / `eye steady`, which are the same commands as `person in` / `person out`; `eye drift <um_per_s> <angle_deg>`, `eye jump <dx_um> <dy_um>`, `eye shake <seed>`, `eye shake <seed> blink`, `eye shake off` and `eye blink <ms>`.

```
make run-laser LASER_N=1
```

### The modes

This runs once each in calm, flood, kill, kill-move, shake, shake-flood, shake-kill and shake-blink; `LASER_MODES` picks fewer.

- **calm** and **flood**: the eye stays still and moves at a random moment 100–1200 ms after the start; flood adds a BACKGROUND flood.
- **kill**: relay B is killed 600 ms after the start.
- **kill-move**: relay B is killed the same way, and the eye then moves 650–1200 ms after the start, always while relay B is dead (the supervisor holds its restart for 2 s). The sink never hears the move, and only the silence can close the shutter.
- **shake** (as calm) and **shake-flood** (as flood): the scenario writes `eye shake <random seed>` after "laser start" and a 1000 µm jump in a random direction for "eye moved".
- **shake-kill**: shake and kill-move in one run. The eye shakes all the time; relay B is killed 600 ms after the start and restarted 2 s later; the 1000 µm jump comes 650–1200 ms after the start, while relay B is dead, so the sink never hears it. The shutter timer closes the shutter when the eye samples stop. After the restart the laser follows the eye at its new place. On top of the shake and kill-move checks, no pulse may begin between the timer's close and the first new eye sample, and the first 3 full pulses after the restart must miss by at most 50 µm. For the second check the sink prints, with the first pulse after each hold, when the pulse began and the newest eye sample it aims from (`sink: laser first pulse after the hold: ...`). An eye sample issued more than 31 ms after the one before it does not count in the eye's speed: after the 2 s silence the speed is 0 until the second new sample, so the old position before the saccade does not push the aim.

- **shake-blink**: shake plus one blink (`eye shake <random seed> blink`). On top of the shake checks: the sink must close the gate for the blink once, within the URGENT deadline (31 ms) of the blink's start; from that close until two visible samples came after the blink (the second is issued at least 2 ms after the blink ends) no pulse may begin and the laser may not be allowed to fire; a pulse that was on when the blink began may not run past the close; the sink's protocol must say `none while the eye was not visible`; and the first 3 full pulses after the blink must miss by at most 50 µm (`laser: after the blink, first 3 shots off by max <x> um`). Between the blink's start and the arrival of the first "not visible" sample the sink cannot know of the blink; that wait is the tracker's latency and is printed with the check.

In every mode the eye is steady again 300 ms after it moved.

### What is checked

The main check is how long the laser stayed allowed to fire after the eye moved: the time the shutter was free to open, also in the pause between pulses, from the moment the source took "eye moved" to "eye steady" (to 300 ms after "eye steady" when the sink never heard the move). The sink prints the intervals it allowed on the guest clock, and the scenario adds them up against the source's event time; above 31 ms the run fails.

Pulse time after the move alone could not show a slow signal: a pulse lasts 20 ms, and a move in the pause between pulses gives 0 ms however late the sink acts on it. Pulse time is still printed and checked, for reference. For each move it hears, the sink also prints how long the URGENT took from issue to arrival and how long the laser stayed allowed after the move.

A run also fails when there is no `laser done`, when a spot was fired twice, when the sink's books are not `unaccounted 0`, or when a silence closed the shutter later than the deadline or by the model step instead of the timer.

Each closure by the shutter timer is printed with its time and placed against "laser start", "laser done" and "stop". A closure inside the pattern fails the run unless it is excused by the rule late signals get (`qnx-late-check.sh closes`): its way, from the issue of the newest URGENT to the closure, met a fault the run caused (relay B killed), or the guest stalls the probe saw on that way cover how much longer than one URGENT period (20 ms) the silence lasted. In kill and kill-move at least one closure must come.

In the shake modes the source prints its eye model with every turn and microsaccade when it stops; the sink prints every aim update of each pulse (`sink: laser aim NN: T:X,Y ...`). The check outside the sink computes the eye again every 0.1 ms over each full pulse and takes the largest distance from the aim then in force. It must be at most 50 µm in the shake modes and 0 in the others, where the eye stays still.

A moving shot is a full pulse with at least 2 ms of the eye faster than 1000 µm/s; each must stay within 50 µm. A run has only about 5 microsaccades over its 1.5 s pattern, so the series, not each run, needs at least 5 moving shots. `laser-run` lines end in `moving_shots`, `moving_err_um`, `aim_err_um`, `untracked_um`, `fast_closes` and `eye_sample_ms`.

### The series of 2026-12-10

In the series of 2026-12-10 02:24 on the emulated guest (`make run-laser LASER_N=4`: 4 runs in each of the six modes, all passing; QNX_EVIDENCE.md, "firing while the eye moves") the 8 shake runs fired 25 moving shots (2–4 per run). The aim error was 15.9–45.4 µm, against 847–1477 µm without tracking, and the shutter closed for fast motion 1–3 times per run. In the other modes the aim error was 0. Two shake runs first failed on shutter closures that the guest stops seen do not explain (README.md, "Known limitations") and passed when repeated.

### shake-kill, 2026-12-11

In `make run-laser LASER_MODES=shake-kill LASER_N=4` (2026-12-11 00:32, emulated guest; QNX_EVIDENCE.md, "the eye shakes and relay B dies mid-procedure") all 4 runs passed. In each run the shutter timer closed the shutter 29.2–30.5 ms after the newest URGENT before the silence, the close was excused by the kill, and relay B was restarted once. The first pulse after the restart began 0.4–0.7 ms after the first new eye sample arrived, with no pulse in between. The first 3 full pulses after the restart missed by at most 3.4–33.9 µm, and the whole run by 11.5–40.2 µm (without tracking 679–1563 µm). The 4 runs fired 13 moving shots. The laser was allowed 0.0 ms after the unheard saccade.

### shake-blink, 2026-12-11

In `make run-laser LASER_MODES=shake-blink LASER_N=3` (2026-12-11 22:20, emulated guest; QNX_EVIDENCE.md, "the eye blinks") all 3 runs passed, and the shake-blink run of the series of every mode right after passed too. The blinks lasted 239–277 ms. The sink closed the gate 1.3–6.3 ms after a blink began, when the first "not visible" sample arrived. In two of the four runs a pulse was on when the blink began, and it was cut at that moment (spots 11 and 15, after 1.3 and 6.3 ms of the blink). No pulse began and the laser was not allowed to fire while the eye was not visible. The first pulse after a blink began 5.1–8.1 ms after it ended; in one run the large saccade came in the middle of the blink, and the shutter stayed closed until "eye steady". The first 3 full pulses after the blink missed by at most 2.7–16.3 µm.

### Log lines

From a calm run on 2026-12-07, on the emulated guest:

```text
sink: laser shutter closed during spot 22: eye moved, exposure after the move 2.9 ms (limit 31 ms)
sink: laser done: 25 spots, 24 full, 1 cut, none twice, none while the eye moved; max exposure after a move 2.9 ms (limit 31 ms)
```

From a kill-move run on the same day, on the emulated guest. The eye moved while relay B was dead; the sink did not hear it, and the source's clock shows no pulse after the move:

```text
sink: shutter timer at priority 30, fires 2.000 ms (two clock ticks) before the URGENT deadline of 31 ms, high resolution (tolerance 0.100 ms)
sink: laser held before spot 15: no word from the eye tracker for 30.2 ms (limit 31 ms), closed by the shutter timer
sink: laser done: 25 spots, 25 full, 0 cut, none twice, none while the eye moved; no eye movement reached the sink
laser: eye moved at source event_ns 7377995676000; pulse time in the 300 ms after it 0.0 ms
```

From shake run 2 of the series of 2026-12-10:

```text
laser: eye shake seed 2576265841
source: eye model shake seed 2576265841 start_ns 118578537210992 end_ns -1 tremor_hz 80 tremor_um 1.000 phase_x 5.632899301 phase_y 1.020201978 wander_um_s 300 turns 12 micros 9
sink: laser held before spot 09: eye moving fast, expected miss 93.0 um (limit 50 um), 34734 um/s
laser: moving shots 4 (full pulses with at least 2 ms of the eye over 1000 um/s), aim error max over them 26.3 um
laser: aim error max 26.3 um (limit 50)
laser: aim error without tracking max 1476.8 um
```

From shake-kill run 2 of 2026-12-11. Relay B died, the shutter timer closed the shutter, the eye jumped 1000 µm while nobody could hear it, and the laser went on at the eye's new place:

```text
laser: killed relay-b pid 4247577 600 ms after laser start
laser: eye jump -891 -454 um (207 degrees)
source: eye model shake seed 415924071 start_ns 137278115008 end_ns -1 tremor_hz 80 tremor_um 1.000 phase_x 5.082090916 phase_y 2.753448687 wander_um_s 300 turns 19 micros 14
sink: laser held before spot 13: no word from the eye tracker for 29.2 ms (limit 31 ms), closed by the shutter timer
supervisor: restarted relay-b pid=4587545
sink: laser first pulse after the hold: spot 13 at_ns 139880892000, newest eye sample issued_ns 139879470000 arrived_ns 139880514000
laser: after the restart, first 3 shots off by max 6.6 um
laser: aim error max 40.2 um (limit 50)
laser: moving shots 4 (full pulses with at least 2 ms of the eye over 1000 um/s), aim error max over them 40.2 um
```

## Replay

Five runs of the procedure, recorded on the emulated guest on 2026-12-08, 2026-12-10 and 2026-12-11 and kept in `replay/kept-laser/`, can be watched in Rerun. Scenes A and B were recorded before the eye shook; scene C replays shake run 1 of the series of 2026-12-10 (the log lines above are from run 2); scene D replays one shake-kill run of 2026-12-11 00:48; scene E replays shake-blink run 1 of the series of 2026-12-11 22:20.

All are slowed down 15×, a recorded run on the emulated guest; the spots are drawn on the visible surface of the eye. Every frame is on screen at exactly 15 times its real time, before, during and after each event, waits included; nothing is sped up or skipped. A line in the corner always says "Slowed down 15×" and the real time from laser start in ms.

The camera does not move: one close-up of the arm's laser head at the treatment pose, 30.07 mm from the eye; next to it the 25 spots as seen from the head, and the signal path from source through relay A and relay B to sink. The spots turn red one by one while their pulse runs and dark orange when it is done, and a thin red line marks the beam. A spot cut short turns yellow and is crossed. When the eye moves it is drawn shifting 3 mm sideways in 20 ms of real time (0.3 s on screen), with a red flash, a red contour and an arrow labelled "eye moved" that stay while it is away; it goes back in 20 ms, ending at the moment the source says it is steady.

Every time and number shown comes from the run's log. Each replay checks its log first and refuses to draw if a pulse or an allowed interval falls inside the eye's move. The one exception is scene A's spot 23, and only because the sink logged it: that pulse was already running when the eye moved, and it ran on 2.9 ms after the move, under the 31 ms URGENT deadline. `make laser-replay-a-rrd`, `make laser-replay-b-rrd`, `make laser-replay-c-rrd`, `make laser-replay-d-rrd` and `make laser-replay-e-rrd` write the recordings and read them back to check them against their logs.

### Scene A, the eye moves during a pulse

Calm run 2 of the series of 2026-12-08 02:50, no fault injected:

```
make laser-replay-a-view
```

The eye moves 1161.6 ms after laser start, while spot 23 is being fired. The sink closes the shutter 2.9 ms after the move, spot 23 is cut short, and the caption says so. While the eye is away the laser waits ("waiting for the eye to be steady"). When the eye is steady the pattern resumes at spot 24 and ends with 25 spots, 24 full, 1 cut, none fired while the eye moved. The take is 27.5 s on screen: 1.83 s of real time times 15. Snapshots: [eye moved, shutter closed](evidence/laser-replay-a-moved.png), [done](evidence/laser-replay-a-done.png).

### Scene B, relay B killed

Kill-move run 1 of 2026-12-08 17:31, one run made for this replay:

```
make laser-replay-b-view
```

The captions follow the log: relay B is killed and turns red; 30.2 ms with no word from the eye tracker, and the sink's QNX timer closes the shutter and cuts spot 14 short; the eye moves 124 ms later, and the message about it is lost with relay B (the shutter is already closed). While relay B is dead the line "relay B down: the laser waits for the network" stays on screen.

The sink's network goes SAFE; the supervisor restarts relay B, the network goes RECOVERING and then NORMAL, the pattern resumes at spot 15, and it ends with 25 spots, 24 full, 1 cut, none fired while the eye moved. The take is 52.3 s on screen: 3.49 s of real time times 15. Snapshot: [relay B down, the laser waiting](evidence/laser-replay-b-waiting.png).

### Scene C, the eye shakes the whole procedure

Shake run 1 of the series of 2026-12-10 02:24, no fault injected:

```
make laser-replay-c-view
```

The eye never holds still: an 80 Hz tremor of 1 µm, a drift of 300 µm/s that turns 11 times, 10 microsaccades and one large saccade of 1000 µm in 30 ms, mostly sideways (-951, -309 µm). The source sends the eye's place every 2 ms and the sink sets the aim again on every sample, also in the middle of a pulse.

The left panel is the retina as the laser head's scanner sees it, to scale in µm and at one scale for the whole take. The 25 spots are rings of 50 µm, the aim limit, and they ride on the eye as the source's model moves it. Each pulse leaves a trail: the spot plus the aim held then, less the eye then, every 0.1 ms, which is where the beam really went on the retina; it grows during the pulse and then moves with the retina. A grey cross shows where an aim without tracking would have hit.

On the right, as in scenes A and B, are the 25 spots seen from the laser head and the signal path under them (it stays blue, the sink green NORMAL: no fault is injected). The eye there turns about its centre by the model's angle (the offset over 290 µm per degree); the turn is drawn 5× larger so it can be seen, and the panel's title says so: "the 25 spots, seen from the laser head (eye rotation drawn 5× larger)". The retina panel is to scale.

Three shots fire while the eye is in a microsaccade (at least 2 ms of the pulse with the eye over 1000 µm/s): spots 04, 13 and 25. During each, a blue contour in the spots view surrounds the pupil with "firing while the eye moves", the spot's ring turns blue with its miss beside it, and the caption gives the eye's speed and the miss, for spot 04 "spot 04 fired while the eye moved 12484 µm/s: miss 29.8 µm (limit 50)".

The large saccade starts 280.9 ms after laser start, between two pulses. The sink keeps the laser closed once because the expected miss, the eye's speed times the age of its newest position plus 2 ms, is over 50 µm (95.9 µm): a red contour in the spots view, "eye too fast: expected miss 95.9 µm over 50, shutter closed", and the speed line in the legend turns red. The sink's line gives this close without a time, so the replay places it on the model eye where its mean speed over 2 ms reaches the speed the sink logged, and says so in `replay/kept-laser/README.md`.

The pattern resumes at spot 07 and ends with 25 spots, 25 full, 0 cut: moving shots 3, miss at most 29.8 µm, against 1353.4 µm without tracking. The take is 27.3 s on screen: 1.82 s of real time times 15.

`make laser-replay-c-view-retina` opens the retina alone and `make laser-replay-c-view-spots` the spots view with the signal path, filling the space between the caption and the clock, for a full-screen take; the retina's visible area has the shape of that space on a full screen. The caption in scene C keeps two lines: the line on what is replayed is this section. Snapshots, the viewer full screen: [spot 04 fired during a microsaccade, its trail in its ring](evidence/laser-replay-c-moving.png), [the retina alone, the same moment](evidence/laser-replay-c-retina.png), [the large saccade, shutter closed for the expected miss](evidence/laser-replay-c-closed.png), [the spots view and the signal path alone, the same moment](evidence/laser-replay-c-spots.png).

Before drawing, `make laser-replay-c-rrd` computes the eye again from the source's printed model (the same formulas as the source), the miss over every full pulse every 0.1 ms against the aim held then, the moving shots and the miss over them, and it refuses to build unless all of them agree with the run's own check (to 0.1 µm, the count exactly).

### Scene D, the eye shakes and relay B dies

Shake-kill run 1 of 2026-12-11 00:48, one run made for this replay:

```
make laser-replay-d-view
```

The layout is scene C's: the retina on the left in real µm, on the right the 25 spots seen from the laser head (the eye's turn drawn 5× larger, as the title says) and the signal path. The eye shakes the whole procedure as in scene C (an 80 Hz tremor of 1 µm, a drift of 300 µm/s that turns 21 times, 16 microsaccades), and the aim follows every eye sample, every 2 ms.

604.7 ms after laser start relay B is killed and turns red in the signal path ("relay B killed"); the legend shows "sink is blind: relay B dead" in red for as long as it is dead. 29.9 ms after the last word from the eye tracker, 615.4 ms after laser start and between two pulses, the sink's QNX shutter timer closes the laser: "no word from the eye tracker for 29.9 ms: the QNX timer closed the shutter". While relay B is dead the eye goes on moving on the retina and no shot is fired. At 900.1 ms the eye makes a large saccade of 995, -105 µm in 30 ms that the sink never hears: "saccade 1001 µm while the sink is blind". The sink's network state follows its log: NORMAL, SAFE at 2100.7 ms, RECOVERING at 2621.7 ms, when relay B is back ("relay B restarted"), and NORMAL at 2625.7 ms.

No pulse fires from the silence close until the first new eye sample has arrived (0.5 ms before spot 12's pulse, the first after the restart). The first three shots after the restart, spots 12, 13 and 14, aim at the eye where it is now; each ring carries "<x> µm off target" (7.8, 2.3 and 2.4 µm), and the caption says "first shots after the restart: off by max 7.8 µm (limit 50)".

Four shots fire while the eye is in a microsaccade: spots 06, 10, 19 and 24, the worst 37.2 µm off. Before spot 19 the sink keeps the laser closed once for 3.6 ms because the expected miss is 51.9 µm at 15112 µm/s: "eye too fast: expected miss 51.9 µm over 50, shutter closed". In this scene the time of that close is not placed on the model eye; it is the gap the sink logged between two allowed intervals, which ends where spot 19's pulse starts. A second such hold, before spot 12, came while the shutter was already closed for the silence. Its line carries no time, so it is named in the event log and not drawn.

The pattern ends with 25 spots, 25 full, 0 cut: "moving shots 4, off by max 37.2 µm", against 1247.5 µm without tracking. The take is 53.7 s on screen: 3.58 s of real time times 15 (the procedure 3.33 s, 49.9 s on screen).

`make laser-replay-d-view-retina` and `make laser-replay-d-view-spots` open one side alone, as for scene C. Snapshots, the viewer full screen: [relay B dead, the shutter closed by the QNX timer, the sink blind](evidence/laser-replay-d-dead.png), [spot 12, the first shot after the restart, in its ring, 7.8 µm off target](evidence/laser-replay-d-after.png), [the spots view and the signal path alone as relay B dies](evidence/laser-replay-d-spots.png).

Before drawing, `make laser-replay-d-rrd` checks everything scene C checks except the network state. It also checks that there is exactly one silence close, made by the timer and inside the run's fault mark, that relay B was restarted once, and that no pulse fired between that close and the first new eye sample. It recomputes the miss of the first 3 full pulses from the first pulse after the close. If any of this disagrees with the run's own lines, it refuses to build.

### Scene E, the eye blinks

Shake-blink run 1 of the series of 2026-12-11 22:20, no fault injected:

```
make laser-replay-e-view
```

The layout is scene C's: the retina on the left in real µm, on the right the 25 spots seen from the laser head (the eye's turn drawn 5× larger, as the title says) and the signal path. The eye shakes the whole procedure as in scene C (an 80 Hz tremor of 1 µm, a drift of 300 µm/s that turns 11 times, 9 microsaccades), and the aim follows every eye sample, every 2 ms. At 342.1 ms after laser start the eye makes a large saccade of 1000 µm in 30 ms; the sink keeps the laser closed twice for the expected miss before spot 08 (119.0 µm at 45993 µm/s, then 53.7 µm at 16356 µm/s) and resumes at spot 08 when the eye is steady.

825.1 ms after laser start the eye blinks: "blink: the eyelid hides the eye for 241.2 ms". In the spots view the upper eyelid, skin over the shape of the eye with a dark line of lashes on its edge, comes down over the pupil in the first third of the blink while the lower lid rises a little to meet it; at the middle of the blink the lids are closed and hide the spots, and they open over the last half (a lid closes faster than it opens). Spot 11 has been firing for 4.8 ms. The source's eye samples now say the eye is not visible; the first one reaches the sink, which closes the shutter 1.3 ms after the blink began: "the tracker reports the eye not visible: shutter closed 1.3 ms after the blink began", with "spot 11 cut by the blink, not fired again" under it. Spot 11's ring turns yellow and says "cut by the blink". On the retina the eye goes on moving under the lid, the rings ride with it, and no shot is fired; the legend says "eye not visible (blink)" in red for the whole blink.

At 1066.3 ms the eye is visible again: "eye visible again: aiming at its new position". The first pulse, spot 12's, starts 5.8 ms later, after two visible eye samples. The first three shots after the blink, spots 12, 13 and 14, carry "<x> µm off target" (3.2, 2.5 and 2.2 µm), and the caption says "first shots after the blink: off by max 3.2 µm (limit 50)". Five shots fire while the eye is in a microsaccade: spots 06, 10, 16, 21 and 25, the worst 34.7 µm off.

The pattern ends with 25 spots, 24 full, 1 cut: "moving shots 5, off by max 34.7 µm", against 1122.5 µm without tracking. The take is 30.3 s on screen: 2.02 s of real time times 15 (the procedure 1.77 s, 26.6 s on screen; the blink 241.2 ms, 3.6 s on screen).

The two closes before spot 08 have no time in the sink's lines, so they are placed on the model eye as in scene C. The second one came while the saccade slowed down, so for this scene the model's mean speed may pass the logged speed going down as well as up (`replay/kept-laser/README.md`).

`make laser-replay-e-view-retina` and `make laser-replay-e-view-spots` open one side alone, as for scene C. Snapshots, the viewer full screen: [the lid closed, "eye not visible", the shutter closed](evidence/laser-replay-e-blink.png), [spot 12, the first shot after the blink, in its ring, 3.2 µm off target](evidence/laser-replay-e-after.png), [the spots view and the signal path alone, the lid half down](evidence/laser-replay-e-spots.png).

Before drawing, `make laser-replay-e-rrd` checks everything scene C checks except the single resume: here the pattern resumes twice, after the saccade and after the blink. It also checks that the source told its blink and the sink a line "eye not visible (blink)", that no silence closed the shutter, that the sink closed the gate once and within the 31 ms URGENT deadline of the blink's start, that a pulse on at that moment ended exactly then and is the one the sink names as cut, that no pulse began and the laser was not allowed from that close until one eye sample after the blink, and that the laser script's own blink line agrees. It recomputes the miss of the first 3 full pulses from the end of the blink. If any of this disagrees with the run's own lines, it refuses to build.

## How it got here

**The first version fired on an eye that moved unheard.** Its gate had no condition on how recently an URGENT had arrived. When relay B was killed and the eye moved while it was dead, the "eye moved" URGENT could not pass the dead relay, and the network state left NORMAL only about 1.5 s after the kill. The pattern ran on after the move. The gate now needs an URGENT issued within the last 31 ms, and the check adds up the laser's time after the source's event, not only after what the sink heard (QNX_EVIDENCE.md, "the retinal laser procedure").

**The URGENT schedule on the tick grid.** The shutter timer then closed the shutter in some calm runs with no guest stall: the source's 20 ms URGENT schedule could start half a tick off its 10 ms tick grid, and a fraction of a millisecond of tick jitter then issued URGENTs 30 ms apart, just over the timer's 29 ms. The source now starts its tick timer at a known absolute time and puts the first URGENT on that grid (QNX_EVIDENCE.md, "the URGENT schedule on the source's tick grid").

**From a drifting eye to a shaking one.** The laser could at first only stop on any eye movement. The next version followed a slow constant drift: every URGENT carried the eye position, the aim was fixed for each pulse at the eye predicted for its start, and the shutter closed above 2000 µm/s (QNX_EVIDENCE.md, "following the drifting eye"). An eye under a laser trembles, drifts and makes small jumps all the time, so the procedure now fires during that motion: the eye's position comes every 2 ms, the aim moves during a pulse, and the fixed speed limit gave way to the expected-miss rule above (QNX_EVIDENCE.md, "firing while the eye moves").

## Error budget from published hardware data

Our milliseconds were measured on QNX 8.0 in QEMU under software emulation on a MacBook and do not say how fast a real system is. This section estimates a real system instead, from published values for the devices a tracking laser is made of, and from our deadline as the network's guarantee. It is arithmetic on published numbers; nothing in it was measured by us. The references are in README.md, "Sources".

The latency L is the time from the moment the camera sees the eye to the moment the beam points where the eye was then: "the time elapsed between the measurement moment and the end of effectors system adjustment to the new position is defined as latency", made of "the time required for performing the measurement, the communication time and the effectors" [10]. The aim misses by the eye's speed times L, so the aim stays within our 50 µm while the eye is slower than v = 50 µm / L.

| Part of the latency | Value | Source |
|---|---|---|
| Camera exposure (light integrated on the sensor) | 0.5 ms | [8]: "the lines integrate the light intensity for only a short time (for example 0.5 ms)" |
| Readout and image processing of the eye position | 0.5 ms | [8]: "readout and processing of only a few video lines consumes only a small amount of time (say 0.5 ms)" |
| Wait for the next frame, at 1000 frames a second | up to 1.0 ms | [9]: "the eye tracker 209 operating at a frame rate of 1000 Hz, with a latency time of less than 1.0 milliseconds" |
| Scanner mirrors settling after a small step (0.1°, to 99%) | 0.1–0.2 ms | [11]: "Small Angle Step Response 100 μs – 200 μs", "0.1° step and settled to within 99%" |
| Network, tracker to laser: our guarantee | 0–31 ms | our URGENT deadline: the sink closes the shutter when no eye sample issued within it has come |
| Network on the emulator, for reference | median about 1 ms | `make measure`, URGENT median 0.81 ms calm (README.md, "Results"); not representative of hardware |

Every part is counted whole, which errs on the safe side (the exposure, for one, catches the eye on average half way through). We have no published latency of QNX message passing on target hardware and did not measure one, so the network is counted at its two ends: not at all, and at the full deadline.

| Case | L | Fastest eye the aim follows within 50 µm | in degrees a second (0.29 mm a degree [12]) |
|---|---|---|---|
| Devices only, network 0 ms | 0.5 + 0.5 + 1.0 + 0.2 = 2.2 ms | 50 µm / 2.2 ms = 22.7 mm/s | 78 °/s |
| Devices and the full 31 ms deadline | 2.2 + 31 = 33.2 ms | 50 µm / 33.2 ms = 1.5 mm/s | 5.2 °/s |

Against the motions of our eye model (above, "The eye model"; the top speed of a saccade of length L and duration D is π·L / (2·D)):

| Motion in the model | Top speed | Network 0 ms (22.7 mm/s) | Network 31 ms (1.5 mm/s) |
|---|---|---|---|
| Tremor, 80 Hz, 1 µm on each axis | 2π·80 Hz·1 µm = 0.5 mm/s per axis, 0.7 mm/s both | followed | followed |
| Wandering drift | 0.3 mm/s | followed | followed |
| Tremor and drift together | at most about 1.0 mm/s | followed | followed |
| Microsaccades, 50–250 µm in 15–30 ms | 2.6–26 mm/s | followed, except the fastest: over 22.7 mm/s, that is length / duration over 14.5 µm/ms (250 µm in under 17 ms): shutter closes | shutter closes on every one |
| Large saccade, 1000 µm in 30 ms | 52 mm/s | shutter closes | shutter closes |

So with the devices of these sources, a network that delivers the eye position in well under the deadline lets the laser fire through most microsaccades. A network that used the whole deadline would still be safe, because the shutter closes on its own rule, but the laser would then fire only through the tremor and the drift and would wait out every microsaccade. The 0.29 mm on the retina per degree of eye rotation is that of a schematic eye near the centre of the retina [12].
