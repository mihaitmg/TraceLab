"""Smoke test a running TraceLab container.

Checks the health probe, the bundled frontend (index.html and every asset it
loads), a full WebSocket trace of the 24-node AVL fixture, deterministic heap
addresses across runs (GDB's ASLR switch works under the seccomp profile), a live
leak on its exact line with the exit heap report, a Memcheck audit (aux stacks and
allocation sites), Callgrind profiles (exact recursion costs, then a simulated cache
that tells row-major from column-major traversal, with no sandbox path on the wire, and
no lazy-binding rows under `LD_BIND_NOW=1`),
recording windows (a leak trace and a fast-forward past many journal
laps), and, when a compose file is given, the prebuilt allocator journal shim, the GDB
extension (handshake, read-only to the service user, embedded auto-load scripts never
run), the container hardening and that no gdb/valgrind processes outlive their sessions.

Usage: python scripts/smoke.py [--url http://127.0.0.1:8080] [--compose-file FILE]
(``SMOKE_URL`` / ``SMOKE_COMPOSE_FILE`` work too.)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from websockets.sync.client import connect

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "c"
SECCOMP_PROFILE = Path(__file__).resolve().parents[2] / "docker" / "seccomp" / "tracelab.json"
BUNDLED_PROFILE = "/usr/share/tracelab/seccomp.json"
SHIM_OBJECT = "/usr/lib/tracelab/alloc_journal.o"
SERVICE = "tracelab"
DEBUG_PROCESSES = ("gdb", "valgrind", "memcheck", "callgrind", "target")
CONTAINER_WORKSPACE = "/sandbox/workspace"
SIMULATED_LEVELS = [("I1", 32768, 8), ("D1", 32768, 8), ("LL", 8388608, 16)]
ASSET_RE = re.compile(r'(?:src|href)="(/assets/[^"]+)"')
# The mount flag, not a failed write: /app is root-owned, so the service user's write
# there fails with EACCES even on a writable root filesystem.
READ_ONLY_ROOT_PROBE = "import os; print(int(bool(os.statvfs('/').f_flag & os.ST_RDONLY)))"


class SmokeFailure(AssertionError):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def last_field(result: subprocess.CompletedProcess[str], what: str) -> str:
    """The last word of a command's output, e.g. the value of a ``/proc`` status line."""
    words = result.stdout.split()
    check(
        result.returncode == 0 and bool(words),
        f"{what}: no value (exit {result.returncode}): {result.stderr.strip()}",
    )
    return words[-1]


def check_read_only_rootfs(probe: subprocess.CompletedProcess[str]) -> None:
    check(last_field(probe, "rootfs mount flags") == "1", "root filesystem is writable")


def leftover_processes(ps: subprocess.CompletedProcess[str]) -> list[str]:
    # One ``comm`` per line, and a name may hold a space (``rsync target``).
    return [name for name in ps.stdout.splitlines() if name.startswith(DEBUG_PROCESSES)]


def leftovers_failure(ps: subprocess.CompletedProcess[str], leftovers: list[str]) -> str:
    if leftovers or ps.returncode == 0:
        return f"leftover processes: {leftovers}"
    return f"could not list processes (exit {ps.returncode}): {ps.stderr.strip()}"


def http_json(url: str, payload: dict[str, Any] | None = None) -> Any:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(  # noqa: S310 - URL comes from the operator
        url, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
        return json.load(response)


def http_get(url: str) -> tuple[str, bytes]:
    """``(content type, body)`` of a GET; urllib raises on any non-2xx status."""
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310
        return response.headers.get_content_type(), response.read()


def line_of(fixture: str, text: str) -> int:
    lines = (FIXTURES / fixture).read_text().splitlines()
    return next(n for n, line in enumerate(lines, start=1) if text in line)


def trace(
    base: str,
    fixture: str,
    window: dict[str, Any] | None = None,
    stdin: str | None = None,
) -> list[dict[str, Any]]:
    ws_url = base.replace("http", "ws", 1) + "/ws/trace"
    code = (FIXTURES / fixture).read_text()
    request: dict[str, Any] = {"action": "start", "code": code}
    if window is not None:
        request["window"] = window
    if stdin is not None:
        request["stdin"] = stdin
    messages: list[dict[str, Any]] = []
    with connect(ws_url, max_size=None, open_timeout=10) as ws:
        ws.send(json.dumps(request))
        for raw in ws:
            messages.append(json.loads(raw))
    check(bool(messages), f"{fixture}: no messages")
    check(messages[-1]["event"] == "completed", f"{fixture}: ended with {messages[-1]}")
    return messages


def compose(
    compose_file: str, *args: str, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "compose", "-f", compose_file, *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def step_health(base: str) -> None:
    health = http_json(f"{base}/api/health")
    check(health["status"] == "ok", f"health: {health}")
    print(f"ok  health: v{health['version']}, capacity {health['capacity']}")


def step_frontend(base: str) -> None:
    content_type, body = http_get(f"{base}/")
    html = body.decode()
    check(content_type == "text/html" and '<div id="root">' in html, "frontend: no index.html")
    assets = ASSET_RE.findall(html)
    check(any(a.endswith(".js") for a in assets), f"frontend: no script bundle in {assets}")
    for asset in assets:
        _, payload = http_get(base + asset)
        check(len(payload) > 0, f"frontend: empty asset {asset}")
    print(f"ok  frontend: index.html and {len(assets)} bundled assets")


def step_avl_trace(base: str) -> None:
    started = time.monotonic()
    messages = trace(base, "avl_rotations.c")
    elapsed = time.monotonic() - started
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    check(len(snapshots) > 500, f"avl: only {len(snapshots)} snapshots")
    check(max(len(m["graph"]["nodes"]) for m in snapshots) >= 20, "avl: tree never built")
    print(f"ok  avl trace: {len(snapshots)} steps in {elapsed:.1f}s")


def step_deterministic_addresses(base: str) -> None:
    def node_ids() -> list[str]:
        messages = trace(base, "doubly_list.c")
        return sorted({n["id"] for m in messages for n in m.get("graph", {}).get("nodes", [])})

    first, second = node_ids(), node_ids()
    check(bool(first), "doubly list: no heap nodes")
    check(first == second, f"heap addresses differ between runs: {first} vs {second}")
    print(f"ok  deterministic heap addresses ({len(first)} nodes)")


def step_leak_trace(base: str) -> None:
    fixture = "leak_and_uaf.c"
    lines = (FIXTURES / fixture).read_text().splitlines()
    drop = next(n for n, text in enumerate(lines, start=1) if "kept = NULL;" in text)
    messages = trace(base, fixture)
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    leaks = [(s, w) for s in snapshots for w in s["memory_warnings"] if w["kind"] == "leak"]
    check(len(leaks) == 1, f"leak trace: {len(leaks)} leak warnings")
    snapshot, warning = leaks[0]
    check(warning["line"] == drop, f"leak trace: leak on line {warning['line']}, not {drop}")
    check(snapshot["heap"]["leak_check"] == "complete", f"leak trace: {snapshot['heap']}")
    exit_report: dict[str, Any] | None = messages[-1].get("heap_exit")
    if exit_report is None:
        raise SmokeFailure("leak trace: no exit heap report")
    check(exit_report["lost_bytes"] == 16, f"leak trace: exit report {exit_report}")
    print(f"ok  live leak on line {drop}, {exit_report['lost_bytes']} B lost at exit")


def step_journal_trace(base: str) -> None:
    """The allocator journal tracks libc-owned blocks (``strdup``) inside the image."""
    messages = trace(base, "journal_library_retained.c")
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    tracked = max(s["heap"]["live_blocks"] for s in snapshots)
    check(tracked >= 1, "journal trace: the strdup block is never tracked")
    leaks = [w for s in snapshots for w in s["memory_warnings"] if w["kind"] == "leak"]
    check(not leaks, f"journal trace: {len(leaks)} leak warnings on library-held blocks")
    checks = {s["heap"]["leak_check"] for s in snapshots}
    check(checks == {"complete"}, f"journal trace: leak checks {checks}")
    exit_report: dict[str, Any] | None = messages[-1].get("heap_exit")
    if exit_report is None:
        raise SmokeFailure("journal trace: no exit heap report")
    kept = exit_report["still_reachable_blocks"]
    check(kept == 6 and exit_report["lost_blocks"] == 0, f"journal trace: exit {exit_report}")
    print(f"ok  allocator journal: {tracked} tracked blocks, {kept} held by libc at exit")


def step_window_trace(base: str) -> None:
    """A recording window fast-forwards to its start, keeps the leak on its exact line and
    runs the tail natively to the same exit report."""
    fixture = "leak_and_uaf.c"
    start = line_of(fixture, "struct Cell *gone = malloc")
    stop = line_of(fixture, "pad += 1;")
    drop = line_of(fixture, "kept = NULL;")
    window = {"start": {"line": start, "hit": 1}, "stop": {"line": stop, "hit": 1}}
    messages = trace(base, fixture, window)
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    opening = snapshots[0]["window"]
    check(opening == {"start_line": start, "hit": 1}, f"window trace: opening {opening}")
    check(snapshots[-1]["line"] == stop, f"window trace: last line {snapshots[-1]['line']}")
    leaks = [w["line"] for s in snapshots for w in s["memory_warnings"] if w["kind"] == "leak"]
    check(leaks == [drop], f"window trace: leak lines {leaks}, not [{drop}]")
    outcome = messages[-1].get("window") or {}
    check(
        outcome.get("stop_reached") is True and outcome.get("tail_fast_forwarded") is True,
        f"window trace: outcome {outcome}",
    )
    exit_report: dict[str, Any] | None = messages[-1].get("heap_exit")
    check(
        exit_report is not None and exit_report["lost_bytes"] == 16,
        f"window trace: exit report {exit_report}",
    )
    print(f"ok  recording window: lines {start}-{stop}, {len(snapshots)} steps, leak on {drop}")


def step_window_spill(base: str) -> None:
    """400,000 allocator events before the window at the default journal capacity: six
    full laps spill into GDB and come back one page per lap, each under the command timeout."""
    fixture = "window_spill_heavy.c"
    window = {"start": {"line": line_of(fixture, "struct Pair *first = malloc"), "hit": 1}}
    messages = trace(base, fixture, window, stdin="200000\n")
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    first = snapshots[0]["heap"]
    check(
        (first["total_allocs"], first["total_frees"]) == (200_000, 200_000),
        f"window spill: heap at the opening {first}",
    )
    checks = {s["heap"]["leak_check"] for s in snapshots}
    check(checks == {"complete"}, f"window spill: leak checks {checks}")
    print(f"ok  journal spill: {first['total_allocs']} allocations replayed at the opening")


def step_audit(base: str) -> None:
    code = (FIXTURES / "leak_and_uaf.c").read_text()
    result = http_json(f"{base}/api/audit", {"code": code})
    check(result["status"] == "completed", f"audit: {result['status']} {result.get('detail')}")
    kinds = {e["kind"] for e in result["errors"]}
    check({"InvalidRead", "Leak_DefinitelyLost"} <= kinds, f"audit kinds: {kinds}")
    check(result["leak_summary"]["definitely_lost_bytes"] == 16, "audit: leak bytes")
    check(
        any(aux["stack"] for e in result["errors"] for aux in e["aux"]),
        "audit: no aux note kept its stack",
    )
    check(bool(result["heap_sites"]), "audit: no allocation sites")
    print(f"ok  memcheck audit: {sorted(kinds)}, {len(result['heap_sites'])} allocation sites")


def _profile(base: str, fixture: str, *, simulate_cache: bool, bind_now: bool = True) -> Any:
    payload = {
        "code": (FIXTURES / fixture).read_text(),
        "simulate_cache": simulate_cache,
        "bind_now": bind_now,
    }
    result = http_json(f"{base}/api/profile", payload)
    check(CONTAINER_WORKSPACE not in json.dumps(result), f"profile of {fixture} leaks a path")
    check(result["status"] == "completed", f"profile: {result['status']} {result.get('detail')}")
    check(result["complete"] is True, f"profile of {fixture} is not complete")
    check(result["totals"]["ir"] > 0, f"profile of {fixture}: no instructions counted")
    return result


def step_profile(base: str) -> None:
    ir_only = _profile(base, "profile_recursion.c", simulate_cache=False)
    functions = {f["name"]: f for f in ir_only["functions"]}
    total = ir_only["totals"]["ir"]
    check(ir_only["cache"] is None, "Ir-only profile reports a cache")
    # The image runs natively, so the host's machine is the container's. On arm64,
    # Callgrind counts plain branches as calls: only self costs and totals are exact.
    reliable = platform.machine().lower() not in {"aarch64", "arm64"}
    check(ir_only["call_graph_reliable"] is reliable, "call_graph_reliable does not match")
    if reliable:
        check(functions["fib"]["calls"] == 21891, f"fib calls: {functions['fib']['calls']}")
        check(functions["main"]["inclusive_cost"]["ir"] == total, "main is not the whole profile")
    calls = f"fib x{functions['fib']['calls']}" if reliable else "call graph flagged unreliable"
    over = [f["name"] for f in ir_only["functions"] if f["inclusive_cost"]["ir"] > total]
    check(not over, f"inclusive Ir above the total: {over}")
    check(all(line["file"] == "target.c" for line in ir_only["lines"]), "non-user profile lines")

    cached = _profile(base, "profile_cache_traversal.c", simulate_cache=True)
    cache = cached["cache"]
    check(cache is not None and cache["simulated"] is True, f"cache not simulated: {cache}")
    levels = [(lv["name"], lv["size_bytes"], lv["associativity"]) for lv in cache["levels"]]
    check(levels == SIMULATED_LEVELS, f"simulated geometry: {levels}")
    check("L3 cache found" not in cached["log"], "host cache detection reached the log")
    rows = next(f for f in cached["functions"] if f["name"] == "by_rows")["self_cost"]
    cols = next(f for f in cached["functions"] if f["name"] == "by_cols")["self_cost"]
    check(cols["d1mr"] > 10 * rows["d1mr"], f"D1mr rows {rows['d1mr']} cols {cols['d1mr']}")
    check(cols["dlmr"] > 10 * rows["dlmr"], f"DLmr rows {rows['dlmr']} cols {cols['dlmr']}")

    def resolver_rows(result: Any) -> list[str]:
        return [f["name"] for f in result["functions"] if f["name"].startswith("_dl_fixup")]

    eager = _profile(base, "profile_lazy_binding.c", simulate_cache=False)
    lazy = _profile(base, "profile_lazy_binding.c", simulate_cache=False, bind_now=False)
    check(eager["bind_now"] is True and lazy["bind_now"] is False, "bind_now not echoed")
    check(not resolver_rows(eager), f"LD_BIND_NOW run kept lazy binding: {resolver_rows(eager)}")
    check(bool(resolver_rows(lazy)), "lazy-binding run shows no _dl_fixup")
    print(
        f"ok  callgrind profile: {total:,} Ir ({calls}); LD_BIND_NOW {eager['totals']['ir']:,} Ir "
        f"vs lazy {lazy['totals']['ir']:,} Ir; simulated "
        f"D1mr by_rows {rows['d1mr']:,} vs by_cols {cols['d1mr']:,}, "
        f"DLmr {rows['dlmr']:,} vs {cols['dlmr']:,}"
    )


def step_shim_object(compose_file: str) -> None:
    probe = compose(compose_file, "exec", "-T", SERVICE, "sh", "-c", f"test -s {SHIM_OBJECT}")
    check(probe.returncode == 0, f"allocator journal shim missing at {SHIM_OBJECT}")
    env = compose(compose_file, "exec", "-T", SERVICE, "printenv", "TRACELAB_ALLOC_SHIM_OBJECT")
    check(env.stdout.strip() == SHIM_OBJECT, f"shim not configured: {env.stdout.strip()!r}")
    print(f"ok  allocator journal shim prebuilt at {SHIM_OBJECT}")


EXTENSION_PROBE = """
import os, sys, tempfile
from pathlib import Path
from tracelab.config import Settings
from tracelab.gdb.ext import EXTENSION_PATH, PROTOCOL
from tracelab.gdb.session import GdbSession
from tracelab.sandbox.compiler import compile_c
from tracelab.sandbox.workspace import session_workspace

settings = Settings()
with tempfile.TemporaryDirectory(dir=settings.workspace_root) as scratch:
    marker = Path(scratch) / "autoload-ran"
    os.environ["TRACELAB_TEST_MARKER"] = str(marker)
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(sys.stdin.read(), workdir, settings)
        assert compiled.ok, compiled.diagnostics
        with GdbSession(compiled.binary_path, settings) as session:  # loads + handshakes
            session.start()
            session.run_to_exit()
    print("protocol", PROTOCOL)
    print("writable", os.access(EXTENSION_PATH, os.W_OK))
    print("autoload", marker.exists())
"""


def step_gdb_extension(compose_file: str) -> None:
    """The service's own GDB start: the extension handshakes, its file is read-only to
    the service user, and a binary's embedded ``.debug_gdb_scripts`` never runs."""
    fixture = (FIXTURES / "gdb_autoload_script.c").read_text()
    probe = compose(
        compose_file,
        "exec",
        "-T",
        SERVICE,
        "python",
        "-c",
        EXTENSION_PROBE,
        stdin=fixture,
    )
    check(probe.returncode == 0, f"gdb extension probe failed: {probe.stderr.strip()}")
    facts = dict(line.split(" ", 1) for line in probe.stdout.splitlines() if " " in line)
    check(facts.get("writable") == "False", f"the GDB extension is writable: {facts}")
    check(facts.get("autoload") == "False", f"an embedded GDB script ran: {facts}")
    print(
        f"ok  gdb extension: protocol {facts.get('protocol')}, read-only, "
        "embedded auto-load scripts never run"
    )


def step_hardening(compose_file: str) -> None:
    uid = compose(compose_file, "exec", "-T", SERVICE, "id", "-u")
    check(uid.stdout.strip() == "10001", f"container runs as uid {uid.stdout.strip()!r}")
    rootfs = compose(compose_file, "exec", "-T", SERVICE, "python", "-c", READ_ONLY_ROOT_PROBE)
    check_read_only_rootfs(rootfs)
    caps = compose(compose_file, "exec", "-T", SERVICE, "grep", "^CapEff", "/proc/self/status")
    check(last_field(caps, "CapEff").strip("0") == "", f"effective capabilities: {caps.stdout}")
    nnp = compose(compose_file, "exec", "-T", SERVICE, "grep", "^NoNewPrivs", "/proc/self/status")
    check(last_field(nnp, "NoNewPrivs") == "1", "no-new-privileges is not set")
    seccomp = compose(compose_file, "exec", "-T", SERVICE, "grep", "^Seccomp:", "/proc/self/status")
    check(last_field(seccomp, "Seccomp") == "2", f"no seccomp filter: {seccomp.stdout.strip()}")
    # Docker's default profile refuses this personality; only the TraceLab profile allows it.
    aslr = compose(compose_file, "exec", "-T", SERVICE, "sh", "-c", 'setarch "$(uname -m)" -R true')
    check(aslr.returncode == 0, f"TraceLab seccomp profile not applied: {aslr.stderr.strip()}")
    bundled = compose(compose_file, "exec", "-T", SERVICE, "cat", BUNDLED_PROFILE)
    check(bundled.returncode == 0, f"bundled profile unreadable: {bundled.stderr.strip()}")
    same = json.loads(bundled.stdout) == json.loads(SECCOMP_PROFILE.read_text())
    check(same, f"{BUNDLED_PROFILE} differs from docker/seccomp/tracelab.json")
    print(
        "ok  hardening: uid 10001, read-only rootfs, no capabilities, no-new-privs, "
        "TraceLab seccomp profile"
    )


def step_no_leftovers(compose_file: str) -> None:
    deadline = time.monotonic() + 10
    while True:
        # The image ships no procps; read process names straight from /proc. A process
        # that exits mid-listing fails `cat` for its own file, so a failed run is retried.
        ps = compose(compose_file, "exec", "-T", SERVICE, "sh", "-c", "cat /proc/[0-9]*/comm")
        leftovers = leftover_processes(ps)
        if ps.returncode == 0 and not leftovers:
            print("ok  no gdb/valgrind processes left")
            return
        if time.monotonic() >= deadline:
            raise SmokeFailure(leftovers_failure(ps, leftovers))
        time.sleep(0.5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("SMOKE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--compose-file", default=os.environ.get("SMOKE_COMPOSE_FILE"))
    args = parser.parse_args()
    base = args.url.rstrip("/")
    try:
        step_health(base)
        step_frontend(base)
        step_avl_trace(base)
        step_deterministic_addresses(base)
        step_leak_trace(base)
        step_journal_trace(base)
        step_window_trace(base)
        step_window_spill(base)
        step_audit(base)
        step_profile(base)
        if args.compose_file:
            step_shim_object(args.compose_file)
            step_gdb_extension(args.compose_file)
            step_hardening(args.compose_file)
            step_no_leftovers(args.compose_file)
    except (SmokeFailure, OSError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
