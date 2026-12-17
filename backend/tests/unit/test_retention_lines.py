from __future__ import annotations

from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.retention_lines import retention_lines

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "c"


def _lines_containing(code: str, *needles: str) -> set[int]:
    return {
        number
        for number, text in enumerate(code.splitlines(), start=1)
        if any(needle in text for needle in needles)
    }


def test_library_retaining_calls_are_listed() -> None:
    code = (FIXTURES / "journal_library_retained.c").read_text()
    lines = retention_lines(CSourceIndex(code))
    expected = _lines_containing(code, "putenv(", "setvbuf(", "tsearch(")
    assert expected <= lines
    # Only lines calling something outside NEVER_RETAINS, or a user helper, are not listed.
    never = _lines_containing(
        code, 'strdup("TRACELAB', "malloc(", "free(", "printf(", 'export_setting("', "strcmp("
    )
    assert never.isdisjoint(lines)


def test_threads_and_calls_through_expressions_are_listed() -> None:
    code = (
        "#include <pthread.h>\n"
        "static void *work(void *p) { return p; }\n"
        "int main(void) {\n"
        "    pthread_t t;\n"
        "    pthread_create(&t, 0, work, 0);\n"
        "    void (*fn)(void *) = 0;\n"
        "    (*fn)(0);\n"
        "    return 0;\n"
        "}\n"
    )
    assert {5, 7} <= retention_lines(CSourceIndex(code))


def test_standard_integer_casts_of_a_pointer_hand_it_to_nothing() -> None:
    code = (
        "#include <stdbool.h>\n"
        "#include <stdint.h>\n"
        "#include <stdlib.h>\n"
        "int main(void) {\n"
        "    int *p = malloc(4);\n"
        "    uintptr_t addr = (uintptr_t)(p);\n"
        "    bool set = (bool)(p);\n"
        "    free(p);\n"
        "    return (int)(addr & 1) + set - 1;\n"
        "}\n"
    )
    assert retention_lines(CSourceIndex(code)) == frozenset()


def test_a_program_without_library_handoffs_has_none() -> None:
    code = (
        "#include <stdlib.h>\n"
        "int main(void) {\n"
        "    int *p = malloc(4);\n"
        "    free(p);\n"
        "    return 0;\n"
        "}\n"
    )
    assert retention_lines(CSourceIndex(code)) == frozenset()
