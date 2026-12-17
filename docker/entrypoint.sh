#!/usr/bin/env bash
# Container bootstrap: fail fast on a misconfigured sandbox, then exec the server.
set -euo pipefail

WORKSPACE="${TRACELAB_WORKSPACE_ROOT:-/sandbox/workspace}"

log() { printf '[entrypoint] %s\n' "$*"; }
die() { printf '[entrypoint] FATAL: %s\n' "$*" >&2; exit 1; }

# Crashing user programs must never fill the workspace tmpfs with core files.
ulimit -c 0

for tool in gcc gdb valgrind prlimit; do
    command -v "${tool}" >/dev/null 2>&1 || die "required tool '${tool}' is not installed"
done

[ "$(id -u)" -ne 0 ] || die "refusing to run as root"
[ -d "${WORKSPACE}" ] && [ -w "${WORKSPACE}" ] || die "${WORKSPACE} is missing or not writable by $(id -un)"

# The workspace must allow exec: gcc would succeed but gdb/valgrind would get EACCES.
probe="$(mktemp -d "${WORKSPACE}/.probe-XXXXXX")"
trap 'rm -rf "${probe}"' EXIT
printf 'int main(void) { return 0; }\n' > "${probe}/probe.c"
gcc -o "${probe}/probe" "${probe}/probe.c" || die "gcc cannot build in ${WORKSPACE}"
"${probe}/probe" || die "${WORKSPACE} is mounted noexec; compiled programs cannot run"

# GDB traces through ptrace, which CPU emulation (QEMU, Rosetta) does not provide: an
# amd64 image on an arm64 host, or the reverse, would accept traces and fail every one.
gdb -nx -batch -return-child-result -ex run --args "${probe}/probe" >/dev/null 2>&1 \
    || die "gdb cannot trace programs (ptrace unavailable). This $(uname -m) image is likely running under CPU emulation: build it on this machine (make docker-build) or load an archive built for this host's CPU."

# Every trace loads TraceLab's in-GDB extension, which needs GDB's Python API (GDB >= 13).
gdb -nx -batch -iex 'set auto-load off' \
    -ex 'python import gdb; assert hasattr(gdb, "MICommand")' >/dev/null 2>&1 \
    || die "gdb lacks Python support or gdb.MICommand (GDB >= 13 built with Python is required)"

# Identical addresses across runs need personality(ADDR_NO_RANDOMIZE), which Docker's
# default seccomp profile refuses and docker/seccomp/tracelab.json allows.
setarch "$(uname -m)" --addr-no-randomize true 2>/dev/null \
    || log "warning: cannot disable ASLR, so heap addresses will change between runs; start the container with docker/seccomp/tracelab.json (docker/compose.yaml does)"
rm -rf "${probe}"
trap - EXIT

# Remove anything a previous container run left behind on a persistent mount. A run killed
# before its own cleanup may leave directories it locked (chmod 000): unlock each one before
# find reads it (-execdir ... \; runs before find descends, and keeps paths short), then delete.
find "${WORKSPACE}" -mindepth 1 -type d -execdir chmod u+rwx {} \; 2>/dev/null || true
find "${WORKSPACE}" -mindepth 1 -delete

log "sandbox ready (uid $(id -u), workspace ${WORKSPACE}); starting: $*"
exec "$@"
