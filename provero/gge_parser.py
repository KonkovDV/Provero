"""The checking core of Provero.Stroy under one name.

`provero.gge_parser` is where the core's names have always been imported from; the code itself lives
in modules of its own:

- `figures`: exact figures, tolerances, the comparison of prices;
- `keys`, `grades`: when two spellings of a code, a number or a material grade are one;
- `strict_xml`: XML within safety limits;
- `estimate`, `act`: the documents and their formats;
- `linking`, `journal`: which estimate position a line bills, and what the KS-6a journal gives it;
- `rules`: the rules R-01 ... R-21, a pure function each;
- `audit`: one pass over the acts with the running totals.
"""

from __future__ import annotations

from provero.act import (
    ACT_DATE_FIELDS,
    ACT_GROSS_FIELDS,
    ACT_PRICE_FIELDS,
    ACT_QTY_FIELDS,
    ACT_SUM_FIELDS,
    ACT_TOTAL_FIELDS,
    ACT_VAT_FIELDS,
    STORNO_ACT_TYPES,
    KS2Line,
    ParsedKS2Act,
    corrections_after_their_acts,
    parse_act_date,
    parse_ks2_act,
    parse_ks2_act_full,
)
from provero.audit import AuditFinding, ConstructionAuditResult, audit_construction_package
from provero.estimate import (
    ESTIMATE_BASE_PRICE_FIELDS,
    ESTIMATE_COST_FIELDS,
    ESTIMATE_PRICE_FIELDS,
    OFFICIAL_MONEY_FIELDS,
    EstimateItem,
    ParsedEstimate,
    one_item_per_price,
    parse_estimate_full,
    parse_gge_estimate,
)
from provero.figures import (
    LINE_ARITHMETIC_TOLERANCE_RUB,
    MAX_FIGURE,
    PRICE_ROUNDING_RUB,
    price_gap,
    price_rounding_slack,
)
from provero.grades import billed_grade, grade_above, grade_key
from provero.journal import Ks6aJournal, prior_volumes, read_journal
from provero.keys import act_key, code_key, has_no_rate_code, is_rate_code, position_key
from provero.linking import EstimateIndex, listed
from provero.rules import RULES, VAT_22_FROM, vat_rate_on
from provero.strict_xml import (
    MAX_XML_BYTES,
    MAX_XML_DEPTH,
    MAX_XML_ELEMENTS,
    check_xml_shape,
    decode_xml_bytes,
    text_sha256,
    xml_depth_exceeds,
)

# Every name the parsers read money from, as an attribute or an element (matched without case).
# The anonymizer scales exactly these, so an anonymized package gives the same findings with every
# amount scaled (tests/test_anonymizer_invariance.py); a new alias added here is scaled there too.
MONEY_FIELDS = frozenset(
    name.lower()
    for name in (
        *ESTIMATE_PRICE_FIELDS,
        *ESTIMATE_BASE_PRICE_FIELDS,
        *ESTIMATE_COST_FIELDS,
        *OFFICIAL_MONEY_FIELDS,
        *ACT_PRICE_FIELDS,
        *ACT_TOTAL_FIELDS,
        *ACT_VAT_FIELDS,
        *ACT_SUM_FIELDS,
        *ACT_GROSS_FIELDS,
    )
)

__all__ = [
    "ACT_DATE_FIELDS",
    "ACT_GROSS_FIELDS",
    "ACT_PRICE_FIELDS",
    "ACT_QTY_FIELDS",
    "ACT_SUM_FIELDS",
    "ACT_TOTAL_FIELDS",
    "ACT_VAT_FIELDS",
    "ESTIMATE_BASE_PRICE_FIELDS",
    "ESTIMATE_COST_FIELDS",
    "ESTIMATE_PRICE_FIELDS",
    "LINE_ARITHMETIC_TOLERANCE_RUB",
    "MAX_FIGURE",
    "MAX_XML_BYTES",
    "MAX_XML_DEPTH",
    "MAX_XML_ELEMENTS",
    "MONEY_FIELDS",
    "OFFICIAL_MONEY_FIELDS",
    "PRICE_ROUNDING_RUB",
    "RULES",
    "STORNO_ACT_TYPES",
    "VAT_22_FROM",
    "AuditFinding",
    "ConstructionAuditResult",
    "EstimateIndex",
    "EstimateItem",
    "KS2Line",
    "Ks6aJournal",
    "ParsedEstimate",
    "ParsedKS2Act",
    "act_key",
    "audit_construction_package",
    "billed_grade",
    "check_xml_shape",
    "code_key",
    "corrections_after_their_acts",
    "decode_xml_bytes",
    "grade_above",
    "grade_key",
    "has_no_rate_code",
    "is_rate_code",
    "listed",
    "one_item_per_price",
    "parse_act_date",
    "parse_estimate_full",
    "parse_gge_estimate",
    "parse_ks2_act",
    "parse_ks2_act_full",
    "position_key",
    "price_gap",
    "price_rounding_slack",
    "prior_volumes",
    "read_journal",
    "text_sha256",
    "vat_rate_on",
    "xml_depth_exceeds",
]
