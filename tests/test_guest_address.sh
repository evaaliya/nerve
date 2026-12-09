#!/bin/bash
# The guest address and the build mode come from variables:
# QNX_SSH_HOST, QNX_SSH_PORT, QNX_SSH_USER, QNX_SSH_KEY and QNX_BUILD.
# No guest is used: make -n only prints the commands. 192.0.2.10 is an
# address reserved for documentation; nothing is sent to it.
set -u

root=$(cd "$(dirname "$0")/.." && pwd)
# A parent make (make test) passes its flags and command-line variables
# down through MAKEFLAGS; the sub-makes here must start clean.
unset MAKEFLAGS MFLAGS MAKELEVEL
unset QNX_SSH_HOST QNX_SSH_PORT QNX_SSH_USER QNX_SSH_KEY QNX_BUILD
failures=0

pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; failures=$((failures + 1)); }

# has NAME TEXT WORD: TEXT contains WORD (fixed string).
has() {
    if printf '%s\n' "$2" | grep -qF -- "$3"; then pass "$1"; else fail "$1 (no '$3')"; fi
}
# lacks NAME TEXT WORD: TEXT does not contain WORD (fixed string).
lacks() {
    if printf '%s\n' "$2" | grep -qF -- "$3"; then fail "$1 (found '$3')"; else pass "$1"; fi
}

# The run folder name comes from the clock (RUN_STAMP) and may itself
# contain 2222 (22:22:22); a fixed name keeps the output clock-free.
mk() { make --no-print-directory -n -C "$root" RUN_STAMP=fixed "$@" 2>&1; }

set_vars=(QNX_SSH_HOST=192.0.2.10 QNX_SSH_PORT=22 QNX_SSH_USER=qnxuser)

# a) upload with a set address.
out=$(mk upload "${set_vars[@]}")
has "upload: scp uses the set port" "$out" "scp -P 22 "
has "upload: copies to the set user and host" "$out" "qnxuser@192.0.2.10:/tmp/"
lacks "upload: no localhost" "$out" "localhost"
lacks "upload: no port 2222" "$out" "2222"

# b) run-laser with a set address.
out=$(mk run-laser "${set_vars[@]}")
has "run-laser: ssh uses the set port" "$out" "ssh -p 22 "
has "run-laser: ssh goes to the set user and host" "$out" "qnxuser@192.0.2.10"
lacks "run-laser: no localhost" "$out" "localhost"
lacks "run-laser: no port 2222" "$out" "2222"

# c) no variables: the Mac QEMU guest, as before.
out=$(mk upload)
has "default upload: port 2222" "$out" "scp -P 2222 "
has "default upload: root@localhost" "$out" "root@localhost:/tmp/"

# d) build mode.
out=$(mk default QNX_BUILD=native)
has "native build runs build.sh" "$out" "./build.sh"
lacks "native build does not use docker" "$out" "docker"
out=$(mk default QNX_BUILD=docker)
has "docker build runs in the qnx-build container" "$out" "docker exec qnx-build"
out=$(mk default)
has "default build is docker" "$out" "docker exec qnx-build"

# A bare make (no target) runs the build, not only the report tool.
out=$(mk)
has "bare make builds in the qnx-build container" "$out" "docker exec qnx-build"
has "bare make runs build.sh" "$out" "build.sh"
out=$(mk QNX_BUILD=native)
has "bare native make runs build.sh" "$out" "./build.sh"
lacks "bare native make does not use docker" "$out" "docker"

# e) any other build mode stops with a clear line.
out=$(QNX_BUILD=other make --no-print-directory -n -C "$root" RUN_STAMP=fixed default 2>&1)
status=$?
if [ "$status" -ne 0 ]; then pass "QNX_BUILD=other fails"; else fail "QNX_BUILD=other fails (exit 0)"; fi
has "QNX_BUILD=other names the allowed values" "$out" "QNX_BUILD must be docker or native"

# f) host scripts (the qnx-*.sh scripts run on the guest and are left out):
# 2222 only on lines that name QNX_SSH_PORT, and no root@localhost at all.
host_scripts=()
for f in "$root"/scripts/*.sh "$root"/scripts/*.py "$root"/scripts/*.rb; do
    case "$(basename "$f")" in qnx-*.sh) continue ;; esac
    host_scripts+=("$f")
done
stray=$(grep -n "2222" "${host_scripts[@]}" | grep -v "QNX_SSH_PORT")
if [ -z "$stray" ]; then pass "host scripts: 2222 only as the QNX_SSH_PORT default"; else fail "host scripts: stray 2222"; echo "$stray"; fi
stray=$(grep -n "root@localhost" "${host_scripts[@]}")
if [ -z "$stray" ]; then pass "host scripts: no root@localhost"; else fail "host scripts: root@localhost"; echo "$stray"; fi

if [ "$failures" -ne 0 ]; then
    echo "$failures test(s) failed"
    exit 1
fi
echo "guest address: all tests passed"
