"""Detect integer buffers that encode a forest through self-indexing.

Disjoint-set and parent-array code stores, for each slot, the index of another
slot of the same buffer. Three syntactic shapes prove it, independent of names:

* nested self-subscript: ``p[p[x]]``;
* identity initialisation: ``p[i] = i;``;
* root test: ``x != p[x]`` / ``x == p[x]``.
"""

from __future__ import annotations

import re
from functools import lru_cache

from tracelab.analysis.c_lexicon import IDENT, leaf_name


@lru_cache(maxsize=256)
def is_self_indexed_buffer(clean_source: str, buffer_name: str) -> bool:
    leaf = leaf_name(buffer_name)
    if not leaf:
        return False
    esc = re.escape(leaf)
    nested = re.compile(rf"\b{esc}\s*\[[^\]]*\b{esc}\s*\[")
    identity = re.compile(rf"\b{esc}\s*\[\s*({IDENT})\s*\]\s*=\s*\1\s*;")
    root_test = re.compile(rf"\b({IDENT})\s*(?:!=|==)\s*[^;]*\b{esc}\s*\[\s*\1\s*\]")
    return bool(
        nested.search(clean_source)
        or identity.search(clean_source)
        or root_test.search(clean_source)
    )
