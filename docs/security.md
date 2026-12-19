# TraceLab Security Model

TraceLab compiles and runs whatever C program it receives, under a debugger, with the
toolchain installed. Remote code execution is the product, not a bug. Security
therefore means confining that execution: to the container, to bounded resources, and to
a lifetime that ends with the session. This document covers the threat model and every
control in place, explains why the one seccomp deviation is safe, and lists the risks
that remain.

## Contents

1. [Threat model](#1-threat-model)
2. [Defense in depth at a glance](#2-defense-in-depth-at-a-glance)
3. [Container hardening](#3-container-hardening)
4. [Custom seccomp profile](#4-custom-seccomp-profile)
5. [Process isolation with prlimit](#5-process-isolation-with-prlimit)
6. [Deterministic teardown](#6-deterministic-teardown)
7. [Bounded session registry](#7-bounded-session-registry)
8. [API surface](#8-api-surface)
9. [Determinism versus hardening](#9-determinism-versus-hardening)
10. [Residual risks and deployment guidance](#10-residual-risks-and-deployment-guidance)
11. [How the controls are verified](#11-how-the-controls-are-verified)

---

## 1. Threat model

**Adversary.** Anyone who can reach the TraceLab port can submit arbitrary C source and
stdin, over the trace WebSocket or the audit endpoint. Assume the program is written to
misbehave: fork bombs, memory and disk exhaustion, infinite loops, giant output, attempts
to escape the container, attempts to keep processes alive after the session, and attempts
to attack the server process itself. A second adversary is a malicious web page open in
the user's browser that tries to drive a locally running TraceLab (cross-site WebSocket
hijacking).

**Assets, in priority order.**

1. The host: kernel, filesystem, other containers and processes.
2. The availability of the TraceLab service itself.
3. Determinism and correctness of traces: identical addresses on every run, and no
   process from one session interfering with the next.

**Trust boundaries.**

```text
 browser ──HTTP/WS (127.0.0.1)──▶ uvicorn + FastAPI (uid 10001) ──spawn──▶ gcc / gdb / valgrind
                                     trusted code                            trusted binaries
                                                                                  │ exec via prlimit
                                                                                  ▼
                                                                         submitted program
                                                                         UNTRUSTED code
 ════════════════════════ container boundary: seccomp, no capabilities, read-only root ════
                                              host kernel
```

**Out of scope by design.** Concurrent sessions are *not* isolated from each other.
Every session runs as the same unprivileged user inside one container, so the container is
a single trust domain (see [section 10](#10-residual-risks-and-deployment-guidance)).
TraceLab has no user accounts and no authentication; it is a single-user tool that binds
to loopback by default.

## 2. Defense in depth at a glance

| Layer | Control | Stops |
| --- | --- | --- |
| Network exposure | Port published on `127.0.0.1` only; same-origin WebSocket check | Remote access by default; malicious pages driving the debugger |
| API | Body, message, source and stdin size caps; strict request models; start timeout | Oversized payloads, malformed requests, idle sockets |
| Admission | Bounded session registry (default 4) | Unbounded parallel debuggers |
| Process limits | `prlimit` on gcc, gdb, the program and Valgrind | Memory, CPU, file-size, fork and core-dump exhaustion |
| Time budgets | Compile 5 s, trace 60 s (a recording window's native runs included), single step 3 s, audit 8 s, profile 15 s | Infinite loops, hangs, slow compiles |
| Teardown | Process groups, SIGTERM then SIGKILL sweeps, `tini` as PID 1, workspace removal | Zombie or orphaned GDB, Valgrind and program processes; leftover files |
| Filesystem | Read-only root; workspace tmpfs `nosuid,nodev` with a size cap; `/tmp` `noexec` | Tampering with the image, setuid binaries, device nodes, disk exhaustion |
| Privileges | Non-root uid 10001, `cap_drop: ALL`, `no-new-privileges` | Privilege escalation inside the container |
| Kernel attack surface | Docker's default seccomp allow-list plus one `personality` value | Dangerous syscalls (`mount`, `bpf`, `kexec_load`, module loading, …) |
| Container resources | `pids_limit: 512`, 2 GiB memory without swap, 2 CPUs, `nofile` 4096 | Host-level exhaustion when everything else fails |

## 3. Container hardening

The runtime image (`docker/Dockerfile`, target `runtime`) and `docker/compose.yaml`
together form the sandbox. The same settings ship in the portable archive
(`make docker-save`), so an offline install is hardened identically.

### Image

- **Multi-stage build.** The runtime stage contains only the toolchain (`gcc`,
  `libc6-dev`, `gdb`, `valgrind`, `libc6-dbg`), `python3`, `tini`, `util-linux`
  (`prlimit`), the locked virtualenv and the static frontend. No `uv`, `npm`, compilers
  for other languages, tests or dev tools.
- **Non-root user.** `tracelab` (uid/gid 10001) has no home directory (`/nonexistent`) and
  a `nologin` shell; `HOME=/tmp`. The image's `USER` is `tracelab:tracelab`.
- **`tini -g` as PID 1.** It reaps orphaned processes (a crashed GDB's inferior, for
  example) and forwards signals to the whole process group, so container shutdown takes
  every child with it.
- **Single uvicorn worker** with `--ws-max-size 262144`, `--timeout-graceful-shutdown 10`
  and `--no-server-header`; a `HEALTHCHECK` polls `/api/health`.
- **Bundled seccomp profile** at `/usr/share/tracelab/seccomp.json` (label
  `org.tracelab.seccomp-profile`). Seccomp is applied by the Docker daemon, not from
  inside the image; the copy lets an operator recover the exact profile from the image
  alone.
- **Prebuilt allocator journal shim** at `/usr/lib/tracelab/alloc_journal.o`
  (`TRACELAB_ALLOC_SHIM_OBJECT`). It is compiled at image build, natively for the
  image's architecture, from `backend/src/tracelab/sandbox/shim/alloc_journal.c` and
  `alloc_journal_spill.c`, and lives on the read-only rootfs. It adds no package, setuid
  bit or capability. Trace binaries link it with `-Wl,--wrap=malloc,…`; Memcheck audit
  and Callgrind profile binaries never do (`instrument=False`).

### Runtime (`compose.yaml`)

| Setting | Value | Purpose |
| --- | --- | --- |
| `ports` | `127.0.0.1:${TRACELAB_PORT:-8080}:8080` | Never listen on external interfaces |
| `read_only` | `true` | The image (code, venv, toolchain) cannot be modified |
| `tmpfs /sandbox/workspace` | `size=512m,mode=0770,uid=10001,gid=10001,exec,nosuid,nodev` | The only writable location where binaries may run; no setuid, no devices, size-capped |
| `tmpfs /tmp` | `size=64m,mode=1777,noexec,nosuid,nodev` | Scratch space that can never hold an executable |
| `cap_drop` | `ALL` | No capabilities at all: no `CAP_SYS_PTRACE`, `CAP_NET_RAW`, `CAP_CHOWN`, … |
| `security_opt` | `no-new-privileges:true`, `seccomp=./seccomp/tracelab.json` | Block setuid escalation; restrict syscalls |
| `pids_limit` | `512` | Container-wide fork-bomb ceiling |
| `mem_limit` / `memswap_limit` | `${TRACELAB_MEMORY:-2g}` (equal, so no swap) | Memory ceiling for everything in the container |
| `cpus` | `${TRACELAB_CPUS:-2}` | CPU ceiling |
| `ulimits` | `core: 0`, `nofile: 4096` | No core files; bounded descriptors |
| `pull_policy` | `never` | The image is built locally or loaded from the archive, never pulled |
| `environment` | `TRACELAB_MAX_CONCURRENT_SESSIONS: ${TRACELAB_MAX_CONCURRENT_SESSIONS:-4}` | Admission bound (see section 7); `pids_limit` and the task reserve are tuned for 4 |

GDB needs no extra capability: it only traces its own children, which an unprivileged
process may do, and the seccomp profile already permits `ptrace` (section 4). The one
exception is a host that sets Yama `kernel.yama.ptrace_scope` to 2 or 3, which forbids
unprivileged tracing altogether; the entrypoint's GDB probe then refuses to start.

### Entrypoint checks (`docker/entrypoint.sh`)

The entrypoint refuses to start a misconfigured sandbox instead of failing later, trace by
trace:

1. `ulimit -c 0`: crashing programs never write core files to the workspace.
2. `gcc`, `gdb`, `valgrind` and `prlimit` must be installed.
3. **Refuses to run as root.**
4. The workspace must exist and be writable by the service user.
5. A probe program is compiled and executed in the workspace: a `noexec` mount would let
   `gcc` succeed and then fail every trace with `EACCES`.
6. `gdb` must be able to run the probe. Under CPU emulation (QEMU, Rosetta) `ptrace` is
   unavailable, and the container exits with an explanation instead of accepting traces
   it can never complete.
7. `gdb` must have Python with `gdb.MICommand` (GDB ≥ 13): every trace loads TraceLab's
   in-GDB extension ([section 5](#5-process-isolation-with-prlimit)), so an image whose
   GDB lacks it would fail every trace.
8. `setarch -R` is tried. If it fails, a warning says the container was started without
   the TraceLab seccomp profile and that addresses will change between runs.
9. Anything a previous run left in the workspace is deleted. A run killed before its own
   cleanup can leave directories it locked (`chmod 000`) on a persistent mount, so every
   directory is first made accessible to the service user (`find -execdir chmod u+rwx`,
   applied before find descends; symlinks are never followed), then the tree is deleted.

## 4. Custom seccomp profile

`docker/seccomp/tracelab.json` is Docker's default seccomp profile, taken unchanged from
the pinned upstream `moby/profiles` tag `seccomp/v0.3.0`, plus **exactly one rule**.
`docker/seccomp/generate.py` regenerates it reproducibly from that tag.

### The baseline

The upstream profile is an allow-list. The default action is `SCMP_ACT_ERRNO` with
`EPERM`, so any syscall not listed fails. Some syscalls are never allowed: `pivot_root`,
`kexec_load`, `keyctl` / `add_key` / `request_key`, `swapon`, `userfaultfd` and
`io_uring_setup`. Others are allowed only with a capability the container does not hold:
`mount`, `umount2`, `unshare`, `setns`, `bpf`, `perf_event_open`,
`init_module` / `finit_module`, `open_by_handle_at`, `reboot` and clock setting.
`clone3` returns `ENOSYS`, so glibc falls back to `clone`, which the filter can inspect,
and `clone` itself is masked against namespace-creation flags.

### The one addition: `personality(ADDR_NO_RANDOMIZE)`

```json
{
  "names": ["personality"],
  "action": "SCMP_ACT_ALLOW",
  "args": [{ "index": 0, "value": 262144, "op": "SCMP_CMP_EQ" }]
}
```

`262144` is `0x0040000`, `ADDR_NO_RANDOMIZE`. GDB's `disable-randomization` (set on every
session) calls `personality(ADDR_NO_RANDOMIZE)` in the forked child just before it execs
the program, so the program's heap, stack and libraries land at the same addresses on
every run. TraceLab depends on that for reproducible traces, stable pointer identities
across steps, and the address-window classifier. Upstream allows only a few fixed
`personality` values (`0x0`, `0x8`, `0x20000`, `0x20008` and the `0xffffffff` query), so
without this rule GDB's call fails and every run is randomized.

The rule is an exact-value match (`SCMP_CMP_EQ`): no other personality flag
(`READ_IMPLIES_EXEC`, `ADDR_COMPAT_LAYOUT`, `MMAP_PAGE_ZERO`, …) becomes reachable, alone
or combined. Disabling ASLR affects only the process that requests it and the programs it
execs. Here that is the submitted program, which is already attacker-controlled code
running with the service user's privileges, so ASLR inside it protects nothing.
Randomization for the server and GDB is unaffected.

### `arch_prctl` and `ptrace`: inherited, not added

Two syscalls a debugger sandbox needs are already in the upstream allow-list, and the
profile keeps them exactly as upstream ships them:

- **`arch_prctl`** is allowed on `amd64` and `x32`. On x86-64, glibc's startup code calls
  `arch_prctl(ARCH_SET_FS, …)` to install the thread pointer used for thread-local
  storage, so every dynamically linked program needs it, including the traced program,
  GDB, Valgrind and Python. arm64 has no `arch_prctl`: user space sets the thread
  pointer register directly, and the profile's separate arm rules cover the remaining
  architecture-specific calls. TraceLab makes no change here; no extra x86 rule was
  needed to make GDB work.
- **`ptrace`, `process_vm_readv`, `process_vm_writev`** are allowed without
  `CAP_SYS_PTRACE` on kernels ≥ 4.8. Since 4.8, seccomp is re-checked after a ptrace
  stop, so a tracer cannot use `ptrace` to skip the filter. GDB only traces children it
  starts itself.

### Why integration tests cannot run during `docker build`

Build steps always run under Docker's default profile, which refuses the
`ADDR_NO_RANDOMIZE` personality. `make docker-test` therefore runs lint and unit tests in
the build, then the integration tests in a container started with the TraceLab profile
and the same sandbox flags as production (`--cap-drop ALL`, `no-new-privileges`,
`--read-only`, a pids limit and an exec-enabled tmpfs).

## 5. Process isolation with prlimit

Every child process gets its own resource limits. Limits are applied in two ways,
depending on whether the code is trusted:

- **Trusted binaries (`gcc`, `gdb`)** are spawned with `start_new_session=True` and limited
  from the parent with `prlimit(2)` immediately after spawn (`sandbox/limits.py`).
  `preexec_fn` is avoided because it is unsafe in a multi-threaded server.
- **Untrusted code only ever starts under `prlimit(1)`.** GDB's `exec-wrapper` is
  `prlimit --core=0 --as=… --cpu=… --fsize=… --nproc=… --`, so the limits are in place
  before the submitted program's first instruction. If GDB answers that setting (or the
  stdin redirection) with `^error`, the session fails closed with a `DebuggerError`
  before `-exec-run`; the program never starts without its limits. Valgrind (Memcheck for audits,
  Callgrind for profiles) is exec'd through the same wrapper: `run_valgrind` in
  `valgrind/process.py` owns the limits (`valgrind_limits`, shared by both tools), so
  its guest program inherits them from the start. If `prlimit` is missing (never in the
  image), `run_valgrind` logs a warning and applies the same limits with `prlimit(2)`
  right after spawn instead of failing; Valgrind's own start-up runs long before the
  guest program's first instruction. A profile adds only `LD_BIND_NOW=1` (or removes
  it) to the inherited environment; the request carries a strict boolean, never an
  environment string.

| Limit | Compiler | GDB | Submitted program | Valgrind |
| --- | --- | --- | --- | --- |
| Address space (`RLIMIT_AS`) | 1 GiB | 2 GiB | 512 MiB | 1 GiB (shadow memory) |
| CPU time (`RLIMIT_CPU`) | 6 s | 90 s (session + program) | 30 s | 30 s |
| File size (`RLIMIT_FSIZE`) | 64 MiB | 16 MiB | 16 MiB | 16 MiB |
| Processes (`RLIMIT_NPROC`) | n/a | current + 168 | current + 136 | current + 136 |
| Core dumps (`RLIMIT_CORE`) | 0 | 0 | 0 | 0 |
| Wall clock | 5 s | 60 s per trace, 3 s per step | inside GDB's budget | 8 s per audit, 15 s per profile (+2 s for Callgrind to write its profile) |

`RLIMIT_NPROC` counts every task (thread) the UID owns, so the budget is computed as
"tasks this UID owns right now, plus N" (`_uid_task_count()` scans `/proc`). For the
program N is 64 (`inferior_max_procs`) plus a reserve of 24 (`session_task_reserve`) for
each other session slot, 136 with four slots; GDB gets 32 more. Without the reserve, the
GDB processes and programs of sessions starting at the same time used up each other's
budget, and an innocent program's `pthread_create` failed with `EAGAIN`. The reserve covers
the image's GDB (9 tasks) plus a program of about 14 threads per neighbour; GDB builds with
Guile run up to 24 tasks, so raise it there.

The kernel cannot tell the reserve's purpose, so it is also what a fork bomb may use: one
bomb stops at about 150 tasks in an otherwise idle container, and each later session's
limit starts from the tasks already there. `pids_limit: 512` stops the container as a
whole; several simultaneous bombs can still fill it until their sessions time out.

Every limit in the table is also capped at the hard limit of the process that starts the
child (GDB for the submitted program, the server otherwise): `prlimit` may not raise a hard
limit, and `prlimit(1)` would refuse to start the program. A host with a lower hard limit
therefore runs programs under that limit.

Inside a container, `/proc` lists only the container's tasks, while the kernel counts
every task the UID owns on the host (Docker does not remap UIDs by default). A host
account with the container's UID would therefore use up the "+ N" headroom unseen, and the
program's `pthread_create` or `fork` would fail. The image runs as uid 10001 for that
reason: GitHub's runner user (and the first desktop users) are uid 1000–1001, and the M15
arm64 CI leg failed thread tests while the image used 1001. If you run the image under a
UID that host processes also use, raise `TRACELAB_INFERIOR_MAX_PROCS` or pick another UID.
Limits applied from the parent are clamped to any lower hard limit already in place. All
of them are configurable through `TRACELAB_SESSION_TASK_RESERVE` and the
`TRACELAB_INFERIOR_*`, `TRACELAB_DEBUGGER_*` and `TRACELAB_VALGRIND_*` settings
(`backend/src/tracelab/config.py`).

**Output caps.** Program output is collected from a private pty and capped at 1 MiB per
trace (then `[output truncated]`). Audit and profile stdout, stderr and the Valgrind log are
capped at 64 KiB. Compiler diagnostics keep their first and last 32 KiB, with `[output truncated]`
for the middle, so the error behind a flood of warnings stays visible. The cut falls
between whole lines, or between words when one line is longer than the cap, so no
sandbox path is left in part for `strip_workdir` to miss. gcc's pipe is
drained as it writes and the backend never holds more than about twice the cap: a few
hundred bytes of nested macros can produce tens of megabytes of warnings, which
`-fmax-errors` does not limit. The Memcheck XML is read up to 64 MiB, the xtree report up
to 16 MiB and the Callgrind output file up to 16 MiB, and at most 500 diagnostics are
kept.

**Live leak scans.** Leak detection adds no process, no syscall and no sandbox surface.
Its memory reads are bounded `-data-read-memory-bytes` commands sent through the trace's
existing GDB session, which already `ptrace`s the program: at most one batch per step,
only on steps where typed evidence leaves a block unreached, covering the program's own
globals region (`[&__data_start, &_end)`) and tracked heap blocks of known size. A batch
over `TRACELAB_LEAK_SCAN_MAX_BYTES` (256 KiB) is not sent at all; the step reports
`inconclusive`. The scan reads only the traced program's memory, and its results stay in
the session (the snapshot carries verdicts and counters, never the raw words). The
Valgrind command line is unchanged: the allocation sites come from the
`--xtree-memory-file` every audit already wrote, now parsed by a pure reader with the
same 16 MiB cap.

**Allocator journal.** Trace binaries are linked with a small C object that records the
program's own `malloc` / `free` / `realloc` / `strdup` / `getline` / … calls into
`alloc.journal`, a file the backend creates in the session's workspace and presizes
with `ftruncate` before the program starts (64 B header + 40 B per record, 65,536
records by default, `TRACELAB_ALLOC_JOURNAL_CAPACITY`). GDB passes its path in the
`TRACELAB_ALLOC_JOURNAL` environment variable. The shim `open`s and `mmap`s the file
once in a constructor, then only writes into the mapping: the program never extends the
file, so `RLIMIT_FSIZE` cannot trigger, and a full journal sets an overflow bit instead
of growing. It uses no syscall the program could not already make (`open`, `lseek`,
`mmap`, `munmap`, `close`, `sched_yield`), so the seccomp profile is unchanged. Before the
journal goes live, the constructor also allocates and frees one 16-byte chunk through
glibc to read the tcache key glibc writes into it (journal ABI v3). It then allocates the
chunk again and keeps it, and writes the key into the header. The program's own heap is
unchanged apart from that one 32-byte chunk, which no record mentions.

The journal's path is in the program's environment and the file belongs to the same
user, so the program can open, shrink or replace it. The backend therefore never maps
the file and never reopens it by path. It opens the file once, before the program runs
(`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, regular files only), keeps that descriptor for
the whole trace, and reads it with bounded `pread` calls. A program that truncates the
journal cannot fault the server (a mapping read past a shrunk end would raise SIGBUS in
the server process); the short read marks the journal lost and the leak check turns
off. A program that unlinks the path and leaves a FIFO there cannot block the server,
because that path is never opened again. Every read is bounded by the capacity in the
header, and a malformed header or an unknown record is treated as a lost journal too.
A program can forge records in the journal, but that only falsifies its own trace
(`journal_truncated.c` and `journal_swapped_for_fifo.c` pin both attacks). Memcheck audits and Callgrind profiles
compile the source without the shim (`instrument=False`), so Valgrind still sees the
program exactly as written.

The image links the read-only prebuilt object `/usr/lib/tracelab/alloc_journal.o`
(`TRACELAB_ALLOC_SHIM_OBJECT`). A development checkout without that setting builds the
object lazily, once, into `<workspace_root>/.alloc-shim/` (written atomically, keyed by a
hash of the shim source, rebuilt if it disappears; a failed build leaves that trace
uninstrumented and is retried by the next one). That cache sits outside every session
workspace but is writable by any program running as the same user, so on a dev machine a
traced program could replace the object later traces link. This is a dev-only risk: the
container never takes the lazy path, and outside the container submitted code already
runs as your own user, without the image's seccomp profile or read-only root
filesystem.

**Journal lap spill.** When a lap is three quarters full, the shim calls a hook on
which TraceLab's in-GDB extension keeps a breakpoint that never stops the program. The
extension copies a fully committed lap out with `Inferior.read_memory`, keeps the raw
bytes in GDB's memory and zeroes the lap's whole records and the header's `reserved`
word, then increments the header's `laps` word. It never parses a record; the backend
fetches the bytes and validates them with the same checks as file records. GDB holds at
most `TRACELAB_ALLOC_JOURNAL_SPILL_MAX_RECORDS` (4 Mi records, 160 MiB, inside GDB's 2 GiB
address-space limit) unfetched; past that it ORs the overflow bit into the header's
`lost` word, which marks the journal lost. Those records and the `reserved`, `laps` and
`lost` words are the only bytes of the program it ever writes. No syscall,
descriptor or process is added. A program that forges the header or its records still
falsifies only its own trace.

**GDB and its Python.** GDB starts as `gdb --nx --quiet -iex "set auto-load off"`: no
`.gdbinit`, and auto-load off before the binary is read. A binary can carry a
`.debug_gdb_scripts` section (or ship a `*-gdb.py` next to it) whose Python GDB would
run with GDB's own privileges and limits, outside the program's `prlimit` wrapper, once
auto-load trusts it; GDB's default safe-path already declines it, and TraceLab removes
the mechanism entirely. `gdb_autoload_script.c` embeds such a script and proves it never
runs (with a positive control that runs it under a permissive safe-path), and the
container smoke test repeats the check through the service's own GDB start.

TraceLab's own extension (`tracelab_gdb.py`) is `source`d by absolute path from the
installed package: in the image it lives under `/opt/venv`, root-owned on a read-only
root filesystem, and the smoke test checks that the service user cannot write it. Apart
from the journal lap spill's writes (`inferior.write_memory`, described above), it only
reads typed memory and frames for the backend: its arguments are one JSON object of
integers, the source filename, journal layout metadata and DWARF type names (looked up
with `gdb.lookup_type`), nothing passes
through `parse_and_eval` or `exec`, no command selects a frame or resumes the program,
and every command is bounded by node, byte and frame counts so program data cannot make
it loop. Values read from the program travel back as ASCII-only JSON, which the backend
decodes as data; a reply that does not decode ends the session with a `DebuggerError`.

**Recording windows.** A window's fast-forward and tail run the program natively, with
no per-step timeout; they stay under the session's 60 s wall clock (the timeout names the
window), the program's `RLIMIT_CPU` and cancellation, which the transport checks on every
1.5 ms tick, so a client closing the tab during an endless loop before the window reaps
GDB and the program within one tick. Window lines past the source are refused before a
session slot is claimed.

**Workspaces.** Each session compiles in its own `trace-XXXX`, `audit-XXXX` or
`profile-XXXX` directory, created by `mkdtemp` with mode 0700 on the workspace tmpfs and
removed in a `finally` block, however the session ends. The removal unlocks directories the program left without
permissions and copes with any nesting depth (each level is moved up before it is read),
creates nothing (the program may have used the last inode), never follows a symlink, and
logs a workspace it still could not delete. Diagnostics shown to the user have the
workspace path stripped.

## 6. Deterministic teardown

The goal is zero zombie or orphaned GDB, Valgrind and program processes, whatever the
exit path.

- **Process groups.** gcc, GDB and Valgrind are each the leader of a new session.
  `terminate_process()` sends SIGTERM to the whole group, waits 0.5 s (2 s for Callgrind,
  which writes its profile on SIGTERM so a timed-out run keeps its costs), escalates to
  SIGKILL, reaps the leader, and then sweeps the group with SIGKILL anyway, because
  grandchildren may outlive the leader. A program that ignores SIGTERM is killed at the
  end of the grace like any other.
- **GDB shutdown** (`MiTransport.close()`): `-gdb-exit`, a short grace period, the group
  sweep above, and then a separate SIGKILL to the program's own process group. GDB starts
  the program in a session of its own (the pty is its controlling terminal), outside
  GDB's group, so the sweep never reaches it and it is killed explicitly.
- **Orphans.** When GDB dies before it has reaped the program (SIGKILL after the grace
  period), the dead program is reparented to the nearest subreaper, else to PID 1. In
  the container that is `tini`, which reaps it. `make docker-test-int` runs pytest under
  `tini` too: as PID 1, pytest would adopt every such zombie and never reap it. The
  integration tests make pytest a child subreaper (`PR_SET_CHILD_SUBREAPER`), so every
  leftover, live or dead, becomes a direct child wherever pytest runs. The leak checks
  reap the dead ones and fail on any live one.
- **Client disconnect.** A watcher task sets the session's cancel event the instant the
  socket closes. The transport checks it on every 1.5 ms tick, so an in-flight step
  returns promptly. The trace generator is then closed on a worker thread, which unwinds
  its `with` blocks: GDB and the program are killed and the workspace is deleted.
- **Audit and profile cancellation.** `run_in_slot` hands the slot's cancel event to the
  Memcheck or Callgrind job, and `run_valgrind` polls it every 50 ms: once it is set, the
  group gets SIGTERM, 0.5 s of grace (never Callgrind's 2 s dump grace, since nobody reads
  a cancelled run's output) and SIGKILL. A request whose task is cancelled sets the
  event itself and keeps its slot until the worker has stopped, which takes at most one
  poll plus the 0.5 s grace. A second cancellation (a forced shutdown) stops that wait
  and releases the slot at once, so for up to that grace the registry can count one
  session fewer than busy workers; a new job then queues on the registry's worker pool,
  which never runs more jobs than there are slots. `CancelledError` always propagates,
  and a job that fails after cancellation is logged, never left unretrieved.
- **Server shutdown.** The FastAPI lifespan calls `SessionRegistry.shutdown()`, which
  refuses new sessions, cancels every live one (stopping a running Memcheck or Callgrind
  within one poll), and waits for their workers to unwind.
  `tini -g` forwards the container's stop signal to the whole group and reaps anything
  left.
- **Container start.** The entrypoint wipes the workspace, in case a persistent mount
  replaced the tmpfs, unlocking directories a killed run left without permissions.

## 7. Bounded session registry

`trace/registry.py` bounds how many debuggers, audits and profiles can run at once:

- **Capacity** is `TRACELAB_MAX_CONCURRENT_SESSIONS` (default 4; `compose.yaml` passes
  the shell or `.env` value through). Lowering it is always safe; raising it also needs a
  higher `pids_limit` and possibly `TRACELAB_SESSION_TASK_RESERVE` (section 5). Traces,
  audits and profiles share the bound, since each runs gcc plus a heavy tool.
- **`claim(kind)`** is a context manager that reserves a slot under a lock or raises
  `ServerBusy`. The slot is released however the block exits.
- **Rejection is explicit.** A trace socket receives `ErrorEvent(error_type="ServerBusy")`
  and close code **1013** (try again later). An audit or a profile receives HTTP **503**
  with `Retry-After: 2` (`api/offload.run_in_slot`). Work that a server shutdown refuses
  after the slot was claimed is rejected the same way. The frontend retries with backoff
  only before the first snapshot.
- **One worker per slot.** The registry owns a `ThreadPoolExecutor` with exactly
  `capacity` workers. Blocking GDB and Valgrind work runs there, never on the event loop,
  so one slow session cannot stall the server's I/O. An audit or profile whose request
  task is cancelled (its HTTP client disconnected) sets the slot's cancel event and keeps
  the slot until its worker has stopped Valgrind (at most one 50 ms poll plus the 0.5 s
  grace, section 6), so the registry never counts fewer sessions than running workers;
  only a second cancellation (a forced shutdown) stops that wait early.
- **Per-session isolation of control.** Each `SessionHandle` has its own cancel event and
  its own processes. Starting, cancelling or finishing one session never touches another.
  The prototype this project replaced killed every tracer when a new one started.
- **Shutdown** sets a closed flag (new claims fail), cancels every handle and waits for
  the pool.

`GET /api/health` reports `active_sessions` and `capacity`.

## 8. API surface

| Control | Where | Detail |
| --- | --- | --- |
| Loopback binding | `compose.yaml` | Only `127.0.0.1` is published |
| Same-origin WebSocket | `api/guards.py` `origin_allowed` | Browsers do not apply CORS to WebSockets. `/ws/trace` closes with 1008 unless `Origin` matches `Host` or is listed in `TRACELAB_ALLOWED_ORIGINS`; an `Origin` that is not a valid URL (`http://[::1`) is refused the same way. The refusal comes before the handshake is accepted, so a client sees HTTP 403. This defends against cross-site WebSocket hijacking: a malicious page cannot drive a local TraceLab. Clients that send no `Origin` (scripts) are allowed; this is not authentication |
| CORS | `api/app.py` | Off unless `TRACELAB_ALLOWED_ORIGINS` is set; then only `GET`/`POST`, `Content-Type`, no credentials |
| Body size | `BodySizeLimit` middleware | HTTP bodies whose `Content-Length` is over 256 KiB (`TRACELAB_MAX_REQUEST_BYTES`) are rejected with 413 before being read, and one that is not a decimal number with 400; any `Transfer-Encoding` gets 411, even beside a `Content-Length`; bytes are also counted as they arrive, so a body framed any other way stops with 413 at the limit |
| WebSocket message size | uvicorn `--ws-max-size 262144`, `api/ws_trace.py` | 256 KiB per message. uvicorn's flag bounds what is buffered (the image fixes it; `make dev` passes `TRACELAB_MAX_REQUEST_BYTES`); the start request is checked against `TRACELAB_MAX_REQUEST_BYTES` again and refused with `InvalidRequest` and close code 1009 |
| Source and stdin | `contracts/protocol.py` | At most 65,536 characters each; empty source is rejected |
| Strict models | `WireModel` (`extra="forbid"`) | Unknown fields are rejected, not ignored |
| Start timeout | `ws_start_timeout_sec` (30 s) | A socket that never sends its start request is closed (1008) |
| XML parsing | `valgrind/xml_parser.py` | Any document declaring a DTD or entity is rejected outright (no entity-expansion attacks); incremental parsing tolerates truncation |
| Path hygiene | `compiler.py`, `valgrind/process.py`, `valgrind/profile.py` | Workspace and sandbox paths are stripped from compiler diagnostics and Valgrind logs (with `==pid==` and `--pid--` prefixes); Valgrind's `--pid:tid:` debug lines (its out-of-memory address-space dump, which names sandbox paths) are dropped from the program's stderr; Callgrind's `cmd:` line and `fl=` paths never reach the wire (library rows report `file: ""`); internal audit and profile errors report only the exception type, the exception itself goes to the server log |
| Host details | `valgrind/profile_runner.py` | Callgrind's cache auto-detection lines, which describe the host CPU before the fixed simulated geometry overrides them, are dropped from the log |
| Profile request | `contracts/protocol.py` `ProfileRequest` | `simulate_cache` and `bind_now` are strict booleans; the cache geometry is a code constant, never taken from a request or a setting |
| Server header | uvicorn `--no-server-header` | No version banner |
| Exported reports | `frontend/src/features/report/format/` | Reports are built in the browser from program text that is untrusted (source, stdin, stdout and stderr, symbol and file names, Valgrind messages), and every format escapes it: HTML through `escapeHtml` everywhere, SVG text included, with no `<script>` and a `Content-Security-Policy` of `default-src 'none'; style-src 'unsafe-inline'; img-src data:`; LaTeX through `escapeLatex` (backslash and `{ } $ & # ^ _ % ~ [ ]`, newlines collapsed in cells, headings and macros, characters outside ASCII written as `[U+XXXX]`), listing bodies with an `escapeinside` pair absent from every listing and any `\end{lstlisting}` broken; Markdown with HTML entities, punctuation escapes, line-start block markers and autolinks neutralised, and code fences longer than any backtick run; CSV quoted per RFC 4180 with a `'` prefix on text cells that start with `=`, `+`, `-`, `@`, tab or CR (numeric cells untouched) |
| Report printing | `features/report/run/deliver.ts` | PDF printing loads the HTML report into a hidden `<iframe srcdoc>` with `sandbox="allow-same-origin allow-modals"`: no `allow-scripts`, so nothing in the document can run, and the frame is removed after printing |

## 9. Determinism versus hardening

Two deliberate choices trade a hardening feature of the *submitted program* for
reproducible traces:

- **ASLR off** for the traced program (section 4).
- **`-no-pie`**, so text and data sit at `0x400000` and the address-window classifier can
  tell heap and data pointers from stack and library ones.

The allocator journal shim shifts `.text` and `.bss` by a fixed amount, so heap
addresses stay identical from run to run. Its constructor runs before `main` and sizes the
journal with `lseek` rather than `fstat`, so it leaves no inode or timestamp bytes on the
stack. A program that reads uninitialised locals usually prints the same values on every
run, but not always: in the hardened container about one run in ten still differs
(`journal_uninitialised.c`, on `main` as well as M15.5), a known flake whose source is
not identified yet. The tcache key probe leaves glibc's random key in the stack frames of
its allocator calls (glibc 2.39 in the image does), so the constructor clears 4 KiB of
stack where those frames were; without that, every container run differed. With it, 10
runs on the host and 6 in the container all matched, against 2 failures in 10 on `main`
on the host, but the old flake is not proven gone. That clearing function is built
without a stack protector: under GCC's default `-fstack-protector-strong` it stored the
process's random canary in the very frame it cleared, one random word left where the
program's locals later lie, which may explain the remaining flake.
One per-run value is visible to the program: `TRACELAB_ALLOC_JOURNAL` in its environment
holds the session workspace path, so a program that prints its environment (or reads
that variable) gets different output on every run.

Both affect only the untrusted program, which already runs arbitrary code with the same
privileges these mitigations would protect. The server, GDB and Valgrind keep the
system's normal randomization.

The live leak detector leans on the same two choices and on the program's `RLIMIT_AS`:
with randomization off, the brk heap starts right after `.bss` and can grow at most
`TRACELAB_INFERIOR_ADDRESS_SPACE_BYTES` above it, which bounds where an undecoded
container may sit. If `prlimit` is missing (never in the image), the program inherits
GDB's larger limit, the backend logs a warning and the detector widens that bound to the
inherited limit.

## 10. Residual risks and deployment guidance

These risks are known and accepted for the intended use: a single user on their own
machine, with the port on loopback.

- **No authentication.** Anyone who can reach the port can run code in the sandbox. Keep
  the default `127.0.0.1` binding. To share an instance, put it behind an authenticating
  reverse proxy with TLS, and add the proxy's origin to `TRACELAB_ALLOWED_ORIGINS`.
- **Outbound network access.** The container uses Docker's default bridge network, and
  the seccomp profile allows `AF_INET` / `AF_INET6` sockets, so a submitted program can
  open network connections. Where that matters, attach the service to a network without
  external egress (an `internal: true` Docker network behind a reverse proxy) or enforce
  an egress firewall on the host.
- **No isolation between concurrent sessions.** All sessions run as uid 10001 in one
  container. A malicious program can signal processes of the same UID, `ptrace` them
  when the host's Yama `ptrace_scope` is 0, read other sessions' workspaces, fill the
  shared workspace tmpfs, or kill the server (`restart: unless-stopped` brings it back). For mutually untrusted
  users, run one container per user or per session.
- **Shared kernel.** A container is not a virtual machine. Seccomp and dropped
  capabilities shrink the kernel attack surface, but a kernel vulnerability reachable
  through the allowed syscalls could still lead to a host compromise. For hostile,
  multi-tenant exposure, use a stronger boundary: a dedicated VM, or a sandboxed runtime
  such as gVisor or Kata Containers (verify that GDB's `ptrace` and Valgrind work under it
  first).
- **Readable image contents.** The program can read any file the service user can read
  in the container, and compiler tricks such as `#include "/etc/passwd"` reveal the same
  files. The image contains no secrets. Never pass credentials to the container through
  environment variables or mounts.
- **Denial of service within the caps.** A session can consume its full budget (60 s,
  CPU and memory limits), and four such sessions occupy the service until their budgets
  expire. Lower `TRACELAB_MAX_CONCURRENT_SESSIONS`, `TRACELAB_CPUS` or `TRACELAB_MEMORY`
  for smaller hosts.

**Never** run the container with `--privileged`, add capabilities (`CAP_SYS_PTRACE` is not
needed), replace the profile with `seccomp=unconfined`, mount host directories into it, or
publish the port on `0.0.0.0` without an authenticating proxy in front.

**The static demo on GitHub Pages** (`.github/workflows/pages.yml`, see
[architecture §5.10](architecture.md#510-static-demo-mode)) is a separate deployment with
none of the risks above. It is a plain Vite bundle built with `VITE_DEMO_MODE=true`: no
backend, no compiler, no debugger, no sandbox and no secrets. Its pages request only
same-origin static files (the app, its fonts and the committed `recordings/*.tracelab.json`)
and never open a WebSocket or call `/api/`; the browser checks for M13.5 confirmed both.
The recordings are produced by `make demo-recordings` from the presets with the real
engine, reviewed in the commit like any other file, and still parsed as untrusted input by
the same `parseRecording` that checks user imports (size cap, envelope, wire schema
version, frame shapes), so a damaged or hand-edited file shows an error banner instead of
loading. They contain the presets' source and the addresses of the machine that generated
them, nothing else. The workflow's build job only reads the repository; the deploy job alone
holds `pages: write` and `id-token: write`. The runtime image never carries the recordings
(`.dockerignore` and the normal Vite build both leave them out).

## 11. How the controls are verified

The controls are tested, not only configured:

- **`make docker-smoke`** builds the image, starts it with `compose.yaml`, and checks:
  - `/api/health` and every bundled frontend asset;
  - a full WebSocket trace of the 24-node AVL fixture;
  - identical heap addresses across two runs (proves `ADDR_NO_RANDOMIZE` works under the
    profile);
  - a live leak: tracing `leak_and_uaf.c` reports one `leak` warning on the `kept = NULL;`
    line with `leak_check: "complete"`, and the exit report counts 16 lost bytes;
  - a recording window on `leak_and_uaf.c`: the opening on the start line, the leak on
    its exact line, the tail run natively and the same 16 lost bytes at exit;
  - a window after 400,000 allocator events (200,000 allocations and 200,000 frees): the journal's laps spilled into GDB keep the
    ledger exact;
  - the GDB extension through the service's own GDB start: the handshake, the extension
    file not writable by uid 10001, and an embedded `.debug_gdb_scripts` script that
    never runs;
  - a Memcheck audit with an auxiliary stack and a non-empty allocation-sites table;
  - four Callgrind profiles: exact recursion costs (exact call counts where
    `call_graph_reliable` holds; on arm64 the flag must be false), then a simulated cache with the fixed
    geometry telling row-major from column-major traversal (more than 10× the D1 and LL
    read misses), with no sandbox path in either response and no host cache detection
    in the log, and a `malloc`/`printf` program profiled with and without `bind_now`
    (no `_dl_fixup` row with `LD_BIND_NOW=1`, one without it). Callgrind needs no seccomp
    addition;
  - the hardening: uid 10001, `/` mounted read-only (the `ST_RDONLY` mount flag: a failed
    write proves nothing, since uid 10001 cannot write the root-owned `/app` on a writable
    root filesystem either), `CapEff` is all zeros,
    `NoNewPrivs: 1`, `Seccomp: 2`, `setarch -R` succeeds (only the TraceLab profile allows
    it), and the bundled profile matches `docker/seccomp/tracelab.json`;
  - that no `gdb`, `valgrind`, `memcheck`, `callgrind` or program process remains after
    the sessions end.
- **`make docker-test`** runs the backend integration suite inside the image under the
  production sandbox flags.
- **Backend tests** cover:
  - budgets: a one-line infinite loop and a call that never returns hit the step timeout;
    the session timeout and the step budget are enforced; a recording window behind an
    endless loop times out naming the window and leaves no process; a Memcheck or
    Callgrind timeout leaves no processes behind, including a program that ignores
    SIGTERM;
  - cancellation: a client disconnect cancels only that session and kills its GDB (also
    during a window's fast-forward), and concurrent traces never kill each other; a
    cancelled Valgrind run is stopped and reaped, and a cancelled audit request keeps its
    slot until its worker stops;
  - Valgrind limits are in force with and without `prlimit(1)` on the host, and no
    `prlimit(1)` flag exceeds the hard limit of the process that starts the program;
  - GDB's auto-load stays off for a binary that embeds a GDB script, and a broken or
    mismatched extension is a `DebuggerError`;
  - the origin, body-size and CORS guards, registry capacity and `ServerBusy`;
  - sandbox paths stripped from diagnostics, profiles and internal error details, and
    truncated or DTD-bearing Memcheck XML.
- **CI** runs all of the above on every push to `main` and on pull requests, natively on
  amd64, with an arm64 leg for public repositories.
