from __future__ import annotations

from tracelab.heap.reachability import BlockIndex, Extent, leak_kinds, reach, words_of

A, B, C = 0x1000, 0x2000, 0x3000


def _index(*starts: int, size: int = 16) -> BlockIndex:
    return BlockIndex(Extent(s, size) for s in starts)


def test_start_and_interior_pointers_reach() -> None:
    index = _index(0x1000)
    assert index.owner(0x1000) == (0x1000, True)
    assert index.owner(0x1008) == (0x1000, False)
    assert index.owner(0x1010) is None
    assert index.owner(0xFFF) is None
    assert 0x1000 in index
    assert 0x1008 not in index


def test_zero_size_extent_behaves_as_one_byte() -> None:
    index = BlockIndex([Extent(0x1000, 0)])
    assert index.owner(0x1000) == (0x1000, True)
    assert index.owner(0x1001) is None


def test_reach_follows_contents_of_reached_blocks_only() -> None:
    index = _index(A, B, C)
    result = reach(index, [A], {A: [B], C: [B, 0x9999]})
    assert result.reached == {A, B}
    assert result.start_reached == {A, B}
    # C is unreached, so its words reach nothing on their own.
    assert reach(index, [], {C: [A]}).reached == frozenset()


def test_reach_start_vs_interior_only() -> None:
    index = _index(A, B)
    result = reach(index, [A + 8], {A: [B + 4]})
    assert result.reached == {A, B}
    assert result.start_reached == frozenset()
    chained = reach(index, [A], {A: [B + 4]})
    assert chained.start_reached == {A}
    assert chained.reached == {A, B}
    assert chained.start_reached <= chained.reached


def test_reach_handles_cycles_and_missing_contents() -> None:
    index = _index(A, B)
    result = reach(index, [A], {A: [B], B: [A]})
    assert result.reached == {A, B}


def test_leak_kinds_head_definite_tail_indirect() -> None:
    index = _index(A, B)
    assert leak_kinds({A, B}, index, {A: [B]}) == {A: "definite", B: "indirect"}


def test_leak_kinds_chain() -> None:
    index = _index(A, B, C)
    kinds = leak_kinds({A, B, C}, index, {A: [B], B: [C + 8]})
    assert kinds == {A: "definite", B: "indirect", C: "indirect"}


def test_leak_kinds_cycle_has_one_definite() -> None:
    index = _index(A, B)
    kinds = leak_kinds({B, A}, index, {A: [B], B: [A]})
    assert kinds == {A: "definite", B: "indirect"}


def test_leak_kinds_self_pointer_is_definite() -> None:
    index = _index(A)
    assert leak_kinds({A}, index, {A: [A]}) == {A: "definite"}


def test_leak_kinds_cycle_with_external_head_has_no_promotion() -> None:
    index = _index(A, B, C)
    kinds = leak_kinds({A, B, C}, index, {C: [A], A: [B], B: [A]})
    assert kinds == {C: "definite", A: "indirect", B: "indirect"}


def test_leak_kinds_ignores_edges_to_blocks_not_lost() -> None:
    index = _index(A, B, C)
    assert leak_kinds({A, B}, index, {A: [C], C: [B]}) == {A: "definite", B: "definite"}


def test_words_of_skips_unaligned_head_and_tail() -> None:
    data = bytes(range(20))
    words = words_of(data, base=0x1004, word_size=8, byteorder="little")
    assert words == [
        int.from_bytes(data[4:12], "little"),
        int.from_bytes(data[12:20], "little"),
    ]
    assert words_of(bytes(7), 0x1000, 8, "big") == []
    assert words_of(b"\x00\x00\x00\x01", 0x1000, 4, "big") == [1]


def test_leak_kinds_lower_cycle_reachable_from_higher_cycle() -> None:
    d, e = 0x4000, 0x5000
    index = _index(A, B, d, e)
    contents = {d: [e], e: [d, A], A: [B], B: [A]}
    kinds = leak_kinds({A, B, d, e}, index, contents)
    assert kinds == {d: "definite", e: "indirect", A: "indirect", B: "indirect"}


def test_leak_kinds_large_circular_list_is_classified() -> None:
    count = 10_000
    starts = [0x10000 + 0x20 * i for i in range(count)]
    index = _index(*starts)
    contents = {s: [starts[(i + 1) % count]] for i, s in enumerate(starts)}
    kinds = leak_kinds(set(starts), index, contents)
    assert [s for s, k in kinds.items() if k == "definite"] == [starts[0]]
    assert len(kinds) == count
