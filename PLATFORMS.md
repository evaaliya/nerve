# Platforms

The programs run on a QNX 8.0 aarch64le system. The host (the computer you
build on) reaches it over SSH, copies the programs to `/tmp` and starts them
there. Everything in [README.md](README.md) was run on one set-up only: a Mac
with a QEMU guest. This page lists the steps for other hosts and for a real
board. Those steps follow the QNX documentation linked below; we did not run
them.

## Tested: macOS + QEMU

This is the path in README → "Build and run" → "Prerequisites": QNX SDP 8.0
on the Mac, the programs built in the `qnx-build` Docker container, and a
QNX 8.0 aarch64le guest in QEMU reached at `localhost` port 2222. All the
times in milliseconds in README.md and QNX_EVIDENCE.md were measured in that
guest, which QEMU runs under software emulation on the Mac.

## Linux host or Windows with WSL2 (not tested)

QNX supports these 64-bit development hosts for SDP 8.0: Windows 10 or 11,
Ubuntu Desktop 22.04 or 24.04 LTS, and Red Hat Enterprise Linux 9
([QNX SDP 8.0.4 release notes](https://www.qnx.com/developers/docs/relnotes8.0/com.qnx.doc.release_notes/topic/8.0.4_prod_release_notes/8.0.4_rn.html),
"Development Host Operating Systems").

On Windows, install the Linux version of the SDP inside WSL2 (Ubuntu), as in
the QNX article
[Using QNX SDP 8.0 with WSL2 on Windows](https://qnx.software/en/blog/2026/using-qnx-sdp-with-wsl2-on-windows).
Run every command below inside that WSL2 shell.

1. Install the SDP into `~/qnx800` (or set `QNX_SDP` to where it is). The
   build reads `$QNX_SDP/qnxsdp-env.sh`.
2. Build without Docker, and run the host tests:
   ```sh
   make default QNX_BUILD=native
   make test
   ```
   `make default` builds the QNX programs into `build/`.
   `make test` needs `make`, a C compiler (`cc`), Ruby and Python 3 on the
   host. The Makefile runs Ruby and Python as `/usr/bin/ruby` and
   `/usr/bin/python3`.
3. Start a QNX guest. The SDP tool `mkqnximage` builds and runs an aarch64le
   QEMU image in an empty directory:
   ```sh
   source ~/qnx800/qnxsdp-env.sh
   mkdir -p ~/qnx-guest && cd ~/qnx-guest
   mkqnximage --type=qemu --arch=aarch64le --ssh-ident=$HOME/.ssh/id_ed25519.pub --build --run
   ```
   `--ssh-ident` puts your public key on the image so that `root` can log
   in with the matching private key. Run `mkqnximage --help` for the other
   options.
4. In a second shell, in the same directory, get the guest's address:
   ```sh
   source ~/qnx800/qnxsdp-env.sh
   cd ~/qnx-guest
   mkqnximage --getip
   ```
5. Connect once by hand and check the guest's key. The Makefile and the
   scripts run `ssh` with `BatchMode=yes`, which does not ask about a new
   host key and fails instead:
   ```sh
   ssh -p 22 root@<address>
   ```
   Accept the key only if its fingerprint matches the one in
   `local/ssh-ident` in the image directory (`~/qnx-guest` here):
   ```sh
   ssh-keygen -lf ~/qnx-guest/local/ssh-ident
   ```
6. Back in this repository, copy the programs and run a target with that
   address. The guest listens for SSH on port 22:
   ```sh
   make upload run-laser QNX_SSH_HOST=<address> QNX_SSH_PORT=22 QNX_BUILD=native
   ```

The panel and the telemetry checks read telemetry from port 8000 on the same
address (`QNX_SSH_HOST`). The guest scripts stop `qconn` before telemetry
starts, because `qconn` also listens on port 8000.

## A real board (not tested)

Any aarch64le board that runs QNX 8.0 with an SSH server and a writable
`/tmp` should do. One example is a Raspberry Pi 4 with the QNX Quick Start
Target Image:
[Quick Start Target Image (QSTI) for Raspberry Pi Guide](https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti/intro.html).

1. Build on a Linux or WSL2 host (`make default QNX_BUILD=native`, see the
   section above) or on a Mac with the Docker container (`make default`).
2. Connect once by hand and check the board's host key. The Makefile and
   the scripts run `ssh` with `BatchMode=yes`, which does not ask about a
   new host key and fails instead:
   ```sh
   ssh -p 22 <user>@<board>
   ```
3. Copy the programs to the board and run the targets from README.md with
   the board's address and user:
   ```sh
   make upload QNX_SSH_HOST=<board> QNX_SSH_PORT=22 QNX_SSH_USER=<user>
   make run-laser QNX_SSH_HOST=<board> QNX_SSH_PORT=22 QNX_SSH_USER=<user>
   ```
   Add `QNX_BUILD=native` on a Linux or WSL2 host.

What differs from the tested set-up:

- We ran the programs only as `root`. They use `SCHED_FIFO` priorities and a
  security policy, and both need privileges. Running them as another user
  was not tried.
- A board does not stop as a whole the way the emulated guest does when the
  Mac gives QEMU no CPU time. The checks excuse a late URGENT or COMMAND
  signal only when such guest stops on its path can cover how late it was
  (README → "Known limitations"). On a board there are no such stops, so
  nothing is excused and the checks are stricter.
- No times were measured on a board.
- When a run hangs and the guest does not answer, the time-limit script
  copies the QEMU serial log for the record. A board has no such file, and
  that step is skipped.

## Variables

Set them on the `make` command line or in the environment. The host scripts
under `scripts/` read the same names.

| Variable | Default | What it sets |
|---|---|---|
| `QNX_SSH_HOST` | `localhost` | Address of the QNX guest or board, for SSH, copying and telemetry (port 8000) |
| `QNX_SSH_PORT` | `2222` | SSH port. 2222 is the port QEMU forwards on the Mac; a guest or board reached directly uses 22 |
| `QNX_SSH_USER` | `root` | User to log in as |
| `QNX_SSH_KEY` | `~/.ssh/id_ed25519` | Private key for SSH |
| `QNX_BUILD` | `docker` | `docker` builds in the `qnx-build` container; `native` runs `build.sh` directly. Any other value stops the build |
| `QNX_SDP` | `~/qnx800` | SDP install directory; `build.sh` reads `$QNX_SDP/qnxsdp-env.sh` |
