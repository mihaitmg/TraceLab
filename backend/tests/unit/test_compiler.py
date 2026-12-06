from pathlib import Path

from tracelab.config import Settings
from tracelab.sandbox.compiler import gcc_command


def test_link_flags_follow_the_source_file(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)
    source = tmp_path / "target.c"
    binary = tmp_path / "target"

    argv = gcc_command(source, binary, settings)

    assert argv[0] == "gcc"
    assert argv[argv.index("-o") + 1] == str(binary)
    source_at = argv.index(str(source))
    # The linker resolves libraries left to right, so they must come after the object.
    assert argv[source_at + 1 :] == list(settings.gcc_link_flags)
    assert all(argv.index(flag) < source_at for flag in settings.gcc_flags)


def test_math_library_is_linked_by_default(tmp_path: Path) -> None:
    argv = gcc_command(tmp_path / "target.c", tmp_path / "target", Settings())
    assert argv[-1] == "-lm"
