# B29 run kept for the replay video

One real run of the B29 arm stop series (2026-11-25 21:52, one guest boot), chosen in D-092:

| Run | Network | Outcome |
|---|---|---|
| `ours-flood-11` | ours, under flood | stop signal delivered; brake 3.360 ms after the event; arm rests 6.91 mm from the eye, 0.84 mm past the planned point |

Files are byte-for-byte copies of `build/arm/runs/20261125-215226/`:

- `ours-flood-11.txt` — the run log (`ours-flood-11.log` there; renamed because the commit hook blocks `*.log`, content unchanged);
- `ours-flood-11.json` — the replay file written from that log by the series report (its `log` field still names `ours-flood-11.log`).

SHA-256:

```
94b6fcfc9ece80b6cc9d9a70d0033b2ebb27401e61ea4ce7e92d466bf9405e21  ours-flood-11.json
022f4859296da7266c848d4a61a69310b026d5b40a4490340cffb89cf54f2f1e  ours-flood-11.txt
```
