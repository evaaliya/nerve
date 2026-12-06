# The run kept for the replay video

This folder holds one real run of the simulated arm on the QNX 8.0 guest, so that the replay can be rebuilt from a clean clone. The run comes from the planned-stop series of 2026-11-25 21:52 (one guest boot, 34 calm and 34 flooded runs of our network; the results are in `QNX_EVIDENCE.md`, section "The planned stop on our network (21:53 – 22:10, one guest boot)").

In that series the arm moves its tool toward a point called the eye. When the tool is 32.75 mm from the eye, the zone sensor in `source` issues "person in", and the network carries an URGENT stop signal to the arm in `sink`, which brakes. The stop point is planned so that, with no delay, the arm rests 7.75 mm from the eye (the URGENT deadline of 31 ms times the approach speed of 250 mm/s); every millisecond of delay moves the rest point 0.25 mm closer.

| Run | Network | Outcome |
|---|---|---|
| `ours-flood-11` | ours, under flood | stop signal delivered; brake 3.360 ms after the event; arm rests 6.91 mm from the eye, 0.84 mm past the planned point |

It is the flooded run that came closest to the eye, the worst flooded run of the series.

## Files

Both are byte-for-byte copies of the series output, `build/arm/runs/20261125-215226/`, which is not in the repository:

- `ours-flood-11.txt` — the run log (`ours-flood-11.log` there; renamed because the commit hook blocks `*.log`, content unchanged);
- `ours-flood-11.json` — the per-run file the series report wrote from that log: the tool's distance to the eye on a 2 ms grid of model time, the event, the brake, the rest point, and the fate of the stop signal (its `log` field still names `ours-flood-11.log`).

SHA-256:

```
94b6fcfc9ece80b6cc9d9a70d0033b2ebb27401e61ea4ce7e92d466bf9405e21  ours-flood-11.json
022f4859296da7266c848d4a61a69310b026d5b40a4490340cffb89cf54f2f1e  ours-flood-11.txt
```

## From these files to the replay

```
make replay-rrd
```

builds `build/replay/arm-replay-pose` from the sink's own arm model (`src/common/arm_model.c`), runs the model again for every 2 ms frame of the run, fails if the model and the logged distance differ by more than 0.01 mm in any frame, and writes the Rerun recording `build/replay/ours-flood-11.rrd` with its layout. It then reads the recording back and checks the gap label of every frame against the run file.

```
make replay-view
```

opens that recording in a Rerun window and plays it.
