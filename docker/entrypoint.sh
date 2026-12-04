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
rm -rf "${probe}"
trap - EXIT

# Remove anything a previous container run left behind on a persistent mount.
find "${WORKSPACE}" -mindepth 1 -delete

log "sandbox ready (uid $(id -u), workspace ${WORKSPACE}); starting: $*"
exec "$@"
