"""A JSON document with one field replaced or taken out, for every field at every depth.

The notary and the modules for 1C read the same documents in two languages. They are compared on such
copies: what the notary refuses, the module must refuse too (tests/test_onec_bsl.py, tests/test_lot.py)."""

from __future__ import annotations

import copy
from collections.abc import Iterator, Sequence
from typing import Any


def altered(
    document: dict[str, Any], values: Sequence[Any], _at: tuple[str | int, ...] = ()
) -> Iterator[dict[str, Any]]:
    """Copies of `document` that differ in one field; the value `...` takes the field out."""
    node: Any = document
    for step in _at:
        node = node[step]
    if not isinstance(node, (dict, list)):
        return
    for step in list(node) if isinstance(node, dict) else range(len(node)):
        for value in values:
            changed = copy.deepcopy(document)
            holder: Any = changed
            for outer in _at:
                holder = holder[outer]
            if value is ...:
                del holder[step]
            else:
                holder[step] = value
            yield changed
        yield from altered(document, values, (*_at, step))
