from pathlib import Path

import pytest

from tracelab.gdb.frames import user_call_stack, user_frames
from tracelab.gdb.mi_transport import MiResult, mi_quote
from tracelab.gdb.session import StopEvent
from tracelab.sandbox.limits import ProcessLimits
from tracelab.sandbox.workspace import session_workspace


def test_mi_quote_escapes_c_string() -> None:
    assert mi_quote("a") == '"a"'
    assert mi_quote('p->name == "x"') == '"p->name == \\"x\\""'
    assert mi_quote("a\\b\nc") == '"a\\\\b\\nc"'


def test_mi_result_helpers() -> None:
    assert MiResult(1, "done").ok
    assert MiResult(1, "running").ok
    err = MiResult(2, "error", {"msg": 'No symbol "x" in current context.'})
    assert not err.ok
    assert err.error_message.startswith("No symbol")
    assert MiResult(3, "done", {"msg": "ignored"}).error_message == ""


def test_stop_event_step_frame() -> None:
    stop = StopEvent.from_mi(
        {
            "reason": "end-stepping-range",
            "frame": {
                "func": "insert",
                "file": "target.c",
                "fullname": "/sandbox/workspace/trace-1/target.c",
                "line": "42",
            },
        }
    )
    assert stop.location is not None
    assert (stop.location.func, stop.location.file, stop.location.line) == (
        "insert",
        "target.c",
        42,
    )
    assert not stop.terminal


@pytest.mark.parametrize(
    ("payload", "exited", "crashed", "code"),
    [
        ({"reason": "exited-normally"}, True, False, 0),
        ({"reason": "exited", "exit-code": "03"}, True, False, 3),
        ({"reason": "exited", "exit-code": "012"}, True, False, 10),
        ({"reason": "exited-signalled", "signal-name": "SIGABRT"}, True, True, None),
        ({"reason": "signal-received", "signal-name": "SIGSEGV"}, False, True, None),
        ({"reason": "signal-received", "signal-name": "SIGTRAP"}, False, False, None),
        ({"reason": "function-finished", "frame": {"func": "main"}}, False, False, None),
    ],
)
def test_stop_event_termination(
    payload: dict[str, object], exited: bool, crashed: bool, code: int | None
) -> None:
    stop = StopEvent.from_mi(payload)
    assert stop.exited is exited
    assert stop.crashed is crashed
    assert stop.exit_code == code
    assert stop.terminal is (exited or crashed)


def test_stop_event_not_running_error() -> None:
    assert StopEvent(reason="error", error="The program is not being run.").terminal
    assert not StopEvent(reason="error", error="Cannot find bounds of current function").terminal


def test_frame_line_without_number_is_zero() -> None:
    stop = StopEvent.from_mi({"reason": "end-stepping-range", "frame": {"func": "malloc"}})
    assert stop.location is not None
    assert stop.location.line == 0
    assert stop.location.file == ""


def test_user_call_stack_filters_runtime_and_foreign_frames() -> None:
    raw = [
        {"func": "fact", "file": "target.c", "line": "12"},
        {"func": "printf", "file": "printf.c", "fullname": "/usr/src/glibc/printf.c"},
        {"frame": {"func": "fact", "file": "target.c", "line": "12"}},
        {"func": "main", "file": "target.c", "line": "19"},
        {"func": "__libc_start_call_main"},
        {"func": "_start"},
    ]
    assert user_call_stack(raw, "target.c") == ["main", "fact", "fact"]
    assert user_call_stack([], "target.c") == []
    # Each caller is suspended on its call site; a missing line stays unknown.
    assert user_frames(raw, "target.c") == [("main", 19), ("fact", 12), ("fact", 12)]
    assert user_frames([{"func": "main", "file": "target.c"}], "target.c") == [("main", None)]


def test_prlimit_argv() -> None:
    argv = ProcessLimits(address_space_bytes=1024, cpu_sec=3, max_file_bytes=99).prlimit_argv()
    assert argv == ["prlimit", "--core=0", "--as=1024", "--cpu=3", "--fsize=99", "--"]
    with_procs = ProcessLimits(extra_procs=5).prlimit_argv()
    nproc = next(a for a in with_procs if a.startswith("--nproc="))
    assert int(nproc.split("=")[1]) > 5


def test_session_workspace_is_private_and_removed(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    with session_workspace(root) as path:
        assert path.parent == root
        assert path.stat().st_mode & 0o777 == 0o700
        (path / "target.c").write_text("int main(void) { return 0; }")
    assert not path.exists()

    with pytest.raises(RuntimeError), session_workspace(root) as failing:
        raise RuntimeError("boom")
    assert not failing.exists()
