"""Memcheck XML (protocol 4) parser that tolerates truncated output.

The document is fed to an incremental pull parser and every *complete* top-level
element is consumed as soon as it closes. When the program is killed mid-run
(timeout, signal) Valgrind leaves the file cut off at an arbitrary byte; parsing
simply stops at the first syntax error and every error record that was fully
written is still reported.

Valgrind never emits a DTD, so any input declaring one is rejected outright:
that rules out entity-expansion attacks without an extra XML hardening library.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from tracelab.contracts.audit import LeakSummary, ValgrindAux, ValgrindDiagnostic, ValgrindFrame

ROOT_TAG = "valgrindoutput"
MAX_DIAGNOSTICS = 500

_FEED_CHUNK = 1 << 16
_DTD_MARKERS = ("<!DOCTYPE", "<!ENTITY")
_DIRECT_INDIRECT_RE = re.compile(r"^\s*[\d,]+\s*\(\s*([\d,]+)\s+direct,\s*[\d,]+\s+indirect\s*\)")
_LEAK_FIELD_BY_KIND = {
    "Leak_DefinitelyLost": "definitely_lost",
    "Leak_IndirectlyLost": "indirectly_lost",
    "Leak_PossiblyLost": "possibly_lost",
    "Leak_StillReachable": "still_reachable",
}


def parse_int(raw: str | None) -> int:
    """Parse ``"4,128"``-style integers; anything unparsable is 0."""
    if not raw:
        return 0
    try:
        return int(raw.replace(",", "").strip())
    except ValueError:
        return 0


def is_user_file(file: str, source_name: str) -> bool:
    return file == source_name or file.endswith(f"/{source_name}")


@dataclass(slots=True)
class MemcheckXml:
    diagnostics: list[ValgrindDiagnostic] = field(default_factory=list)
    leak_summary: LeakSummary = field(default_factory=LeakSummary)
    complete: bool = False
    """``True`` when the closing ``</valgrindoutput>`` was reached (no truncation)."""
    dropped: int = 0
    """Error records beyond :data:`MAX_DIAGNOSTICS` that were counted but not kept."""


def _text(elem: ET.Element, tag: str, default: str = "") -> str:
    return (elem.findtext(tag) or default).strip()


def _frames(stack: ET.Element | None, source_name: str) -> list[ValgrindFrame]:
    if stack is None:
        return []
    return [
        ValgrindFrame(
            ip=_text(frame, "ip"),
            fn=_text(frame, "fn", "??") or "??",
            file=(file := _text(frame, "file")),
            line=parse_int(frame.findtext("line")),
            is_user_code=is_user_file(file, source_name),
        )
        for frame in stack.findall("frame")
    ]


def _stacks(err: ET.Element, source_name: str) -> tuple[list[ValgrindFrame], list[ValgrindAux]]:
    """The primary stack and the aux notes, each with the ``<stack>`` that follows it.

    In document order, the first ``<stack>`` is the primary one; every later ``<stack>``
    belongs to the closest preceding ``<auxwhat>`` / ``<xauxwhat>`` (an aux note with no
    stack after it keeps an empty one).
    """
    primary: list[ValgrindFrame] | None = None
    aux: list[ValgrindAux] = []
    for child in err:
        if child.tag == "stack":
            frames = _frames(child, source_name)
            if primary is None:
                primary = frames
            elif aux and not aux[-1].stack:
                aux[-1].stack = frames
        elif child.tag in ("auxwhat", "xauxwhat"):
            text = (child.text or "") if child.tag == "auxwhat" else _text(child, "text")
            if text.strip():
                aux.append(ValgrindAux(text=text.strip()))
    return primary or [], aux


def _leak_direct_bytes(what: str, total: int) -> int:
    """Bytes owned directly by a loss record.

    ``32 (16 direct, 16 indirect) bytes ... definitely lost`` counts the blocks it
    keeps alive; those 16 indirect bytes have their own ``Leak_IndirectlyLost``
    record, so summing totals would count them twice.
    """
    match = _DIRECT_INDIRECT_RE.match(what)
    return parse_int(match.group(1)) if match else total


def _diagnostic(err: ET.Element, index: int, source_name: str) -> tuple[ValgrindDiagnostic, int]:
    kind = _text(err, "kind", "MemoryError") or "MemoryError"
    xwhat = err.find("xwhat")
    if xwhat is not None:
        what = _text(xwhat, "text")
        leaked_bytes = parse_int(xwhat.findtext("leakedbytes"))
        leaked_blocks = parse_int(xwhat.findtext("leakedblocks"))
    else:
        what = _text(err, "what", kind) or kind
        leaked_bytes = leaked_blocks = 0

    stack, aux = _stacks(err, source_name)
    primary = next((f for f in stack if f.is_user_code and f.line > 0), None)
    if primary is None and stack:
        primary = stack[0]

    diagnostic = ValgrindDiagnostic(
        id=_text(err, "unique") or f"err-{index}",
        kind=kind,
        what=what,
        aux=aux,
        bytes_leaked=leaked_bytes,
        blocks_leaked=leaked_blocks,
        file=primary.file if primary else "",
        line=primary.line if primary else 0,
        function=primary.fn if primary else "",
        stack=stack,
    )
    return diagnostic, _leak_direct_bytes(what, leaked_bytes)


class _Collector:
    def __init__(self, source_name: str) -> None:
        self.source_name = source_name
        self.result = MemcheckXml()
        self.counts: dict[str, int] = {}
        self.leaks: dict[str, int] = {}
        self.index = 0

    def top_level(self, elem: ET.Element) -> None:
        if elem.tag == "error":
            self._error(elem)
        elif elem.tag == "errorcounts":
            for pair in elem.findall("pair"):
                self.counts[_text(pair, "unique")] = parse_int(pair.findtext("count"))

    def _error(self, elem: ET.Element) -> None:
        diagnostic, direct_bytes = _diagnostic(elem, self.index, self.source_name)
        self.index += 1
        prefix = _LEAK_FIELD_BY_KIND.get(diagnostic.kind)
        if prefix is not None:
            self.leaks[f"{prefix}_bytes"] = self.leaks.get(f"{prefix}_bytes", 0) + direct_bytes
            self.leaks[f"{prefix}_blocks"] = (
                self.leaks.get(f"{prefix}_blocks", 0) + diagnostic.blocks_leaked
            )
        if len(self.result.diagnostics) < MAX_DIAGNOSTICS:
            self.result.diagnostics.append(diagnostic)
        else:
            self.result.dropped += 1

    def finish(self) -> MemcheckXml:
        result = self.result
        result.leak_summary = LeakSummary(**self.leaks)
        if self.counts:
            result.diagnostics = [
                d.model_copy(update={"occurrences": self.counts[d.id]})
                if self.counts.get(d.id, 0) > 1
                else d
                for d in result.diagnostics
            ]
        return result


def parse_memcheck_xml(raw: str, source_name: str) -> MemcheckXml:
    """Parse Memcheck XML, keeping every complete record of a possibly truncated file."""
    collector = _Collector(source_name)
    if not raw.strip() or any(marker in raw for marker in _DTD_MARKERS):
        return collector.finish()

    parser: ET.XMLPullParser[ET.Element] = ET.XMLPullParser(events=("start", "end"))
    depth = 0
    try:
        for offset in range(0, len(raw), _FEED_CHUNK):
            parser.feed(raw[offset : offset + _FEED_CHUNK])
            for record in parser.read_events():
                if len(record) != 2 or not isinstance(elem := record[1], ET.Element):
                    continue
                if record[0] == "start":
                    depth += 1
                    continue
                depth -= 1
                if depth == 1:
                    collector.top_level(elem)
                    elem.clear()
                elif depth == 0 and elem.tag == ROOT_TAG:
                    collector.result.complete = True
        parser.close()
    except ET.ParseError:
        pass  # truncated tail: keep what closed cleanly
    return collector.finish()
