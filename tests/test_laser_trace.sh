#!/bin/bash
# LASER_TRACE=1 adds the QNX kernel trace to make run-laser; without it
# the run commands are the same as before. No guest is used: make -n only
# prints the commands.
set -u

root=$(cd "$(dirname "$0")/.." && pwd)
# A parent make (make test) passes its flags and command-line variables
# down through MAKEFLAGS; the sub-makes here must start clean.
unset MAKEFLAGS MFLAGS MAKELEVEL LASER_TRACE
failures=0

pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; failures=$((failures + 1)); }
has() {
    if printf '%s\n' "$2" | grep -qF -- "$3"; then pass "$1"; else fail "$1 (no '$3')"; fi
}
lacks() {
    if printf '%s\n' "$2" | grep -qF -- "$3"; then fail "$1 (found '$3')"; else pass "$1"; fi
}

mk() { make --no-print-directory -n -C "$root" RUN_STAMP=fixed "$@" run-laser 2>&1; }

# a) Without LASER_TRACE: no trace word, the guest command as before.
plain=$(mk)
has "no LASER_TRACE: the guest command is the plain laser script" "$plain" "\"/tmp/qnx-laser.sh \$mode \$i\""
lacks "no LASER_TRACE: nothing sent to the guest" "$plain" "LASER_TRACE"
lacks "no LASER_TRACE: no trace copied" "$plain" ".kev"

# b) LASER_TRACE=0 and other values: the same commands as without it.
for v in 0 yes ''; do
    out=$(mk "LASER_TRACE=$v")
    if [ "$out" = "$plain" ]; then pass "LASER_TRACE='$v': same commands as without it"; else fail "LASER_TRACE='$v': the commands differ"; fi
done

# c) LASER_TRACE=1: the guest gets it and the trace goes next to the log.
out=$(mk LASER_TRACE=1)
has "LASER_TRACE=1: sent to the guest" "$out" "\"LASER_TRACE=1 /tmp/qnx-laser.sh \$mode \$i\""
has "LASER_TRACE=1: the trace is copied from the guest" "$out" ":/tmp/laser-trace.kev"
has "LASER_TRACE=1: next to the log as <mode>-NN.kev" "$out" "build/laser/runs/fixed/%s-%02d.kev"
has "LASER_TRACE=1: a missing trace does not stop the series" "$out" "|| echo \"run-laser: no kernel trace for"

# d) Only the trace is added: with the trace parts taken out, the commands
# are those without LASER_TRACE.
stripped=$(printf '%s\n' "$out" | sed -e 's/LASER_TRACE=1 //' -e 's/set -e; kev=.*no kernel trace for \$mode \$i" >&2; \\$/set -e; \\/')
if [ "$stripped" = "$plain" ]; then pass "LASER_TRACE=1 adds only the trace"; else fail "LASER_TRACE=1 changes more than the trace"; diff <(printf '%s\n' "$plain") <(printf '%s\n' "$stripped"); fi

# e) The guest script starts the trace only with LASER_TRACE=1.
grep -q '^trace=${LASER_TRACE:-0}$' "$root/scripts/qnx-laser.sh" && pass "qnx-laser.sh reads LASER_TRACE, default off" || fail "qnx-laser.sh reads LASER_TRACE, default off"
grep -q '\[ "$trace" = 1 \] || return 0' "$root/scripts/qnx-laser.sh" && pass "qnx-laser.sh traces only when LASER_TRACE=1" || fail "qnx-laser.sh traces only when LASER_TRACE=1"

if [ "$failures" -ne 0 ]; then
    echo "$failures test(s) failed"
    exit 1
fi
echo "laser trace: all tests passed"
