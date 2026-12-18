from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import cast

import pytest

from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.mi_transport import MiResult, mi_quote
from tracelab.gdb.session import GdbSession, StopEvent
from tracelab.inspect.inferior_layout import InferiorLayout, probe_layout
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


# --------------------------------------------------------------------------- memory reads
class ScriptedSession:
    """Answers MI commands from a script and records every batch it is sent."""

    def __init__(self, replies: Mapping[str, MiResult]) -> None:
        self.replies = dict(replies)
        self.batches: list[list[str]] = []

    def commands(self, commands: Sequence[str]) -> list[MiResult]:
        self.batches.append(list(commands))
        unreadable = MiResult(0, "error", {"msg": "Unable to read memory."})
        return [self.replies.get(cmd, unreadable) for cmd in commands]


def _memory(begin: int, contents: str, offset: int = 0) -> dict[str, str]:
    end = begin + len(contents) // 2
    return {"begin": hex(begin), "offset": hex(offset), "end": hex(end), "contents": contents}


def _read(start: int, length: int, *chunks: dict[str, str]) -> tuple[str, MiResult]:
    return f"-data-read-memory-bytes {start:#x} {length}", MiResult(
        0, "done", {"memory": list(chunks)}
    )


def _reader(*replies: tuple[str, MiResult]) -> tuple[ExpressionEvaluator, ScriptedSession]:
    session = ScriptedSession(dict(replies))
    return ExpressionEvaluator(cast(GdbSession, session)), session


def test_read_memory_many_batches_ranges_and_isolates_errors() -> None:
    evaluator, session = _reader(_read(0x1000, 8, _memory(0x1000, "efbeadde00000000")))
    result = evaluator.read_memory_many([(0x1000, 8), (0x2000, 8)])
    assert result == {(0x1000, 8): bytes.fromhex("efbeadde00000000"), (0x2000, 8): None}
    assert session.batches == [
        ["-data-read-memory-bytes 0x1000 8", "-data-read-memory-bytes 0x2000 8"]
    ]


def test_read_memory_many_sends_nothing_for_no_ranges_or_only_null_ones() -> None:
    evaluator, session = _reader()
    assert evaluator.read_memory_many([]) == {}
    assert evaluator.read_memory_many([(0x0, 8), (0xFFF, 8)]) == {(0x0, 8): None, (0xFFF, 8): None}
    assert session.batches == []


def test_read_memory_many_reads_a_duplicate_range_once() -> None:
    evaluator, session = _reader(_read(0x405000, 4, _memory(0x405000, "01020304")))
    result = evaluator.read_memory_many([(0x405000, 4), (0x405000, 4)])
    assert result == {(0x405000, 4): b"\x01\x02\x03\x04"}
    assert session.batches == [["-data-read-memory-bytes 0x405000 4"]]


def test_read_memory_many_joins_chunks_in_address_order() -> None:
    evaluator, _ = _reader(
        _read(0x405000, 8, _memory(0x405004, "05060708", 4), _memory(0x405000, "01020304"))
    )
    assert evaluator.read_memory_many([(0x405000, 8)]) == {(0x405000, 8): bytes(range(1, 9))}


@pytest.mark.parametrize(
    "chunks",
    [
        [_memory(0x405000, "01020304")],  # short: the tail was unreadable
        [_memory(0x405000, "0102"), _memory(0x405004, "0708", 4)],  # a hole in the middle
        [_memory(0x405002, "030405060708", 2)],  # the head was unreadable
        [],
    ],
)
def test_read_memory_many_rejects_a_reply_that_does_not_cover_the_range(
    chunks: list[dict[str, str]],
) -> None:
    evaluator, _ = _reader(_read(0x405000, 8, *chunks))
    assert evaluator.read_memory_many([(0x405000, 8)]) == {(0x405000, 8): None}


# --------------------------------------------------------------------------- inferior layout
class LayoutEvaluator:
    """Answers the layout probe from a table and records every batch."""

    def __init__(self, answers: Mapping[str, str]) -> None:
        self.answers = dict(answers)
        self.batches: list[list[str]] = []

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr]).get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(exprs)
        self.batches.append(ordered)
        return {e: self.answers.get(e) for e in ordered}

    def evaluate_int(self, expr: str) -> int | None:
        raise AssertionError("the probe batches its reads")

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        raise AssertionError("the probe reads no raw memory")


LAYOUT = {
    "sizeof(void *)": "8",
    "(unsigned long)&__data_start": "4210688",
    "(unsigned long)&_end": "4210752",
}


def test_probe_layout_reads_word_size_and_data_region_in_one_batch() -> None:
    evaluator = LayoutEvaluator(LAYOUT)
    assert probe_layout(evaluator) == InferiorLayout(
        word_size=8, data_start=4210688, data_end=4210752
    )
    assert len(evaluator.batches) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"(unsigned long)&_end": None},
        {"(unsigned long)&__data_start": None},
        {"sizeof(void *)": None},
        {"(unsigned long)&_end": 'No symbol "_end" in current context.'},
        {"(unsigned long)&_end": "4210688"},  # empty region
        {"(unsigned long)&_end": "4210000"},  # ends before it starts
        {"sizeof(void *)": "2"},
    ],
)
def test_probe_layout_returns_none_when_symbols_missing(changes: dict[str, str | None]) -> None:
    answers = {k: v for k, v in {**LAYOUT, **changes}.items() if v is not None}
    assert probe_layout(LayoutEvaluator(answers)) is None


def test_session_setup_sets_environment_before_run(tmp_path: Path) -> None:
    from tracelab.config import Settings

    settings = Settings(workspace_root=tmp_path)
    session = GdbSession(
        tmp_path / "target", settings, environment={"TRACELAB_ALLOC_JOURNAL": "/w/alloc.journal"}
    )
    try:
        setup = session.setup_commands(Path("/dev/null"))
    finally:
        session.close()
    assert "-gdb-set environment TRACELAB_ALLOC_JOURNAL=/w/alloc.journal" in setup
    assert not any(command.startswith("-exec-run") for command in setup)


def test_session_rejects_environment_values_with_newlines(tmp_path: Path) -> None:
    from tracelab.config import Settings

    with pytest.raises(ValueError, match="environment entry"):
        GdbSession(tmp_path / "t", Settings(workspace_root=tmp_path), environment={"K": "a\nb"})


# --------------------------------------------------------------------------- evaluation
def _evaluate(expr: str, value: str) -> tuple[str, MiResult]:
    return f"-data-evaluate-expression {mi_quote(expr)}", MiResult(0, "done", {"value": value})


@pytest.mark.parametrize(
    "expr",
    [
        "(p != 0x0) != 0",
        "((q == 0x0)) != 0",
        "p->next != 0x0",
        "(p != (void *)0x0) != 0",
        "((struct Node *) 0x0 == p->next) != 0",
        "(p == ((char * const)0x0UL)) != 0",
    ],
)
def test_a_comparison_with_a_null_literal_is_evaluated(expr: str) -> None:
    evaluator, session = _reader(_evaluate(expr, "1"))
    assert evaluator.evaluate(expr) == "1"
    assert len(session.batches) == 1


@pytest.mark.parametrize(
    "expr",
    [
        "*(struct Node *) 0x0",
        "((struct Node *)0x0)->next",
        "*(int **) 0x0",
        "(*(char *)(0x0))",
        "( unsigned long * ) 0x0",
        "*(void *[4]*)(0x0)",
        "*(int[3]*)(0x0)",
        "*(int *) 0x0UL",
        "*(int *)0x00",
        "*(int *)0X0",
        "*(int * const) 0x0",
        "*(char *restrict)0x0",
        "((struct Node * volatile)((0x0)))->next",
        "*(int (*)[3]) 0x0",
        "(*(int (*)[3])0x0)[1]",
        "*(int *)0x0 != 0",
        "p != ((struct Node *)0x0)->next",
    ],
)
def test_a_dereference_of_a_null_cast_is_never_sent(expr: str) -> None:
    evaluator, session = _reader()
    assert evaluator.evaluate_many([expr]) == {expr: None}
    assert session.batches == []
