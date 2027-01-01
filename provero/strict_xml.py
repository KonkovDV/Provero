"""XML of a contractor's file: decoded by its declaration, read within safety limits, with DOCTYPE and
entities refused, and helpers that find an element or an attribute by its name in any case."""

from __future__ import annotations

import codecs
import hashlib
import re
import xml.etree.ElementTree as ET  # nosec B405

from provero.unit_normalizer import short_text_cache

MAX_XML_BYTES = 10 * 1024 * 1024  # 10 MiB hard DoS limit
MAX_XML_ELEMENTS = 50_000
# Estimates and acts nest a dozen levels at most. The estimate is walked level by level and written
# back by the anonymizer recursively: a file nested thousands of levels deep, within the two limits
# above, would stop them with RecursionError instead of an input error.
MAX_XML_DEPTH = 64
_XML_DECLARED_ENCODING = re.compile(rb"""^\s*<\?xml[^>]*?encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")
# A version other than 1.x. Whether expat refuses it depends on its release, and one file must have one
# answer on every computer.
_OTHER_XML_VERSION = re.compile(r"""\A\ufeff?<\?xml\s+version\s*=\s*(["'])(?!1\.[0-9]+\1)""")


def decode_xml_bytes(raw: bytes, name: str = "XML") -> str:
    """Text of an XML file by its byte-order mark or declared encoding, UTF-8 if it declares none.

    Russian accounting programs often write XML in windows-1251 and say so in the declaration:
    read as UTF-8, a valid estimate would become an input error.
    """
    if raw.startswith(codecs.BOM_UTF8):
        raw, encoding = raw[len(codecs.BOM_UTF8) :], "utf-8"
    else:
        declared = _XML_DECLARED_ENCODING.match(raw[:256])
        encoding = declared.group(1).decode("ascii") if declared else "utf-8"
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise ValueError(f"{name}: unknown XML encoding {encoding!r}") from exc
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{name}: not readable as {encoding}") from exc


def xml_attributes(**values: str | None) -> str:
    """The attributes of an element as XML writes them, those with no value left out. The readers of
    tables put what they read into XML with these."""
    return "".join(f' {name}="{_escaped(value)}"' for name, value in values.items() if value is not None)


def _escaped(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def text_sha256(text: str) -> str:
    """SHA-256 of a document's text as the core reads it: binds a model matches file to its act."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_xml(xml_text: str) -> ET.Element:
    """Enforce size/element caps and reject DOCTYPE/ENTITY anywhere in the XML payload."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("Empty XML payload")
    raw_bytes = xml_text.encode("utf-8")
    if len(raw_bytes) > MAX_XML_BYTES:
        raise ValueError(f"XML payload exceeds safety limit ({MAX_XML_BYTES} bytes)")
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed XML DOCTYPE/ENTITY declaration detected")
    if declared := _OTHER_XML_VERSION.match(xml_text):
        before = declared.group(0)
        line, column = before.count("\n") + 1, len(before) - before.rfind("\n") - 1
        raise ValueError(f"XML declaration not well-formed: line {line}, column {column}")
    # Full-payload DOCTYPE/ENTITY rejection and the size cap are enforced above. The expat
    # message is kept word for word: callers prefix it and messages_ru translates it.
    try:
        root = ET.fromstring(xml_text)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError(str(exc)) from exc
    check_xml_shape(root)
    return root


def xml_depth_exceeds(root: ET.Element, limit: int = MAX_XML_DEPTH) -> bool:
    """Whether elements nest deeper than `limit` (the root is level 1), found level by level."""
    level = [root]
    depth = 1
    while level:
        if depth > limit:
            return True
        level = [child for node in level for child in node]
        depth += 1
    return False


def check_xml_shape(root: ET.Element) -> None:
    """The element count and the nesting of a parsed document, against the safety limits."""
    count = 0
    for _ in root.iter():
        count += 1
        if count > MAX_XML_ELEMENTS:
            raise ValueError(f"XML element count exceeds safety limit ({MAX_XML_ELEMENTS})")
    if xml_depth_exceeds(root):
        raise ValueError(f"XML nesting exceeds safety limit ({MAX_XML_DEPTH} levels)")


def local_tag(tag: str) -> str:
    """Strip XML namespace URI ({ns}Tag -> Tag) for schema-agnostic element lookup."""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


@short_text_cache(maxsize=1024)
def tag_key(tag: str) -> str:
    """The local tag in lower case, as elements are matched: a document repeats a few dozen tags."""
    return local_tag(tag).lower()


def child_text(node: ET.Element, *names: str) -> str | None:
    """Text of the first direct child with one of these names. What stands deeper belongs to another
    element: the index of a position is not the index of its section."""
    wanted = {n.lower() for n in names}
    for child in node:
        if tag_key(child.tag) in wanted and child.text and child.text.strip():
            return child.text.strip()
    return None


def child_element(node: ET.Element, name: str) -> ET.Element | None:
    """The first direct child with this local name, case ignored."""
    wanted = name.lower()
    return next((ch for ch in node if tag_key(ch.tag) == wanted), None)


def path_text(node: ET.Element, *path: str) -> str | None:
    """Text at a path of direct children (Totals/Current), or None."""
    cur: ET.Element | None = node
    for name in path:
        cur = child_element(cur, name) if cur is not None else None
    if cur is None or cur.text is None or not cur.text.strip():
        return None
    return cur.text.strip()


def attribute(node: ET.Element, *names: str) -> str | None:
    """Case-insensitive XML attribute lookup."""
    wanted = {n.lower() for n in names}
    for k, v in node.attrib.items():
        if k.lower() in wanted and v.strip():
            return v.strip()
    return None


def attribute_fields(node: ET.Element, fields: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    """Every field of an element in one pass over its attributes.

    `fields` maps an attribute name in lower case to the field it fills. Each field gets exactly what
    `attribute(node, *its names)` gives: the first attribute in document order with one of its names,
    case ignored, and a value that is not blank, stripped. `present` holds each field that has an
    attribute at all, blank or not. One pass costs a dict read per attribute; asking `attribute` for
    ten fields cost ten passes with a lower-case copy of every name in each.
    """
    values: dict[str, str] = {}
    present: set[str] = set()
    get = fields.get
    for key, value in node.attrib.items():
        slot = get(key)
        if slot is None:
            slot = get(key.lower())
        if slot is None:
            continue
        present.add(slot)
        if slot not in values:
            stripped = value.strip()
            if stripped:
                values[slot] = stripped
    return values, present


def field_map(**aliases: tuple[str, ...]) -> dict[str, str]:
    """Attribute name in lower case -> the field it fills. A name fills one field only."""
    out: dict[str, str] = {}
    for slot, names in aliases.items():
        for name in names:
            if out.setdefault(name.lower(), slot) != slot:
                raise ValueError(f"Attribute {name!r} would fill two fields")
    return out
