"""Provero Minimal Viable Kernel (MVK v0.1) — System of Verified Action."""

__version__ = "0.1.2"

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from provero.anonymizer import AnonymizeStats, ConstructionAnonymizer
    from provero.audit import AuditFinding, ConstructionAuditResult, audit_construction_package
    from provero.camel_guard import AutonomyLevel, CaMeLGuard, PolicyDecision, TaintedValue
    from provero.evidence_ledger import EvidenceEntry, MerkleEvidenceLedger
    from provero.kernel import ProveroKernel
    from provero.mandat_engine import AuthorityPackage, MandatResult, evaluate_mandat
    from provero.notary import NotaryCheckResult, verify_1c_protocol_independently
    from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
    from provero.strict_json import StrictJsonError, canonical_jcs, canonical_jcs_bytes, loads_strict
    from provero.tabular_io import load_tabular_ks6a, tabular_ks2_to_xml
    from provero.unit_normalizer import CanonicalUnit, conversion_factor, parse_unit
    from provero.wdl import VerificationLevel, WDLContract, WDLValidationError

# Each public name and the module it lives in. A module is imported the first time one of its names
# is read (PEP 562): `provero audit` does not load the anonymizer or the notary, and a call from 1C
# starts sooner. `import provero` alone loads nothing but this table.
_LAZY = {
    "AnonymizeStats": "provero.anonymizer",
    "ConstructionAnonymizer": "provero.anonymizer",
    "AuditFinding": "provero.audit",
    "ConstructionAuditResult": "provero.audit",
    "audit_construction_package": "provero.audit",
    "AutonomyLevel": "provero.camel_guard",
    "CaMeLGuard": "provero.camel_guard",
    "PolicyDecision": "provero.camel_guard",
    "TaintedValue": "provero.camel_guard",
    "EvidenceEntry": "provero.evidence_ledger",
    "MerkleEvidenceLedger": "provero.evidence_ledger",
    "ProveroKernel": "provero.kernel",
    "AuthorityPackage": "provero.mandat_engine",
    "MandatResult": "provero.mandat_engine",
    "evaluate_mandat": "provero.mandat_engine",
    "NotaryCheckResult": "provero.notary",
    "verify_1c_protocol_independently": "provero.notary",
    "render_shadow_audit_html": "provero.report_generator",
    "render_shadow_audit_markdown": "provero.report_generator",
    "StrictJsonError": "provero.strict_json",
    "canonical_jcs": "provero.strict_json",
    "canonical_jcs_bytes": "provero.strict_json",
    "loads_strict": "provero.strict_json",
    "load_tabular_ks6a": "provero.tabular_io",
    "tabular_ks2_to_xml": "provero.tabular_io",
    "CanonicalUnit": "provero.unit_normalizer",
    "conversion_factor": "provero.unit_normalizer",
    "parse_unit": "provero.unit_normalizer",
    "VerificationLevel": "provero.wdl",
    "WDLContract": "provero.wdl",
    "WDLValidationError": "provero.wdl",
}


# The modules of the package. `import provero` once loaded them all, so `provero.gge_parser` worked
# without importing it by name; it still does, the module being loaded when it is first read.
_SUBMODULES = frozenset(
    {
        "act",
        "act_table",
        "anonymizer",
        "audit",
        "camel_guard",
        "cli",
        "estimate",
        "estimate_table",
        "evidence_ledger",
        "figures",
        "gge_parser",
        "grades",
        "journal",
        "journal_table",
        "journal_volumes",
        "kernel",
        "keys",
        "linking",
        "lot",
        "lot_page",
        "mandat_engine",
        "masking",
        "messages_ru",
        "model_matches",
        "notary",
        "onec_bridge",
        "order",
        "page",
        "periods",
        "price_scale",
        "report_generator",
        "rules",
        "spreadsheet",
        "strict_json",
        "strict_xml",
        "table_layout",
        "tabular_io",
        "unit_normalizer",
        "wdl",
    }
)


def __getattr__(name: str) -> Any:
    if name in _SUBMODULES:
        return importlib.import_module(f"provero.{name}")
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'provero' has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    # What the package offers, not the helpers this file imports for itself.
    return sorted((set(globals()) - {"importlib", "Any", "TYPE_CHECKING"}) | set(_LAZY) | _SUBMODULES)


__all__ = [
    "__version__",
    "AnonymizeStats",
    "ConstructionAnonymizer",
    "AutonomyLevel",
    "CaMeLGuard",
    "PolicyDecision",
    "TaintedValue",
    "EvidenceEntry",
    "MerkleEvidenceLedger",
    "AuditFinding",
    "ConstructionAuditResult",
    "audit_construction_package",
    "ProveroKernel",
    "AuthorityPackage",
    "MandatResult",
    "evaluate_mandat",
    "NotaryCheckResult",
    "verify_1c_protocol_independently",
    "render_shadow_audit_markdown",
    "render_shadow_audit_html",
    "StrictJsonError",
    "canonical_jcs",
    "canonical_jcs_bytes",
    "loads_strict",
    "CanonicalUnit",
    "parse_unit",
    "conversion_factor",
    "tabular_ks2_to_xml",
    "load_tabular_ks6a",
    "VerificationLevel",
    "WDLContract",
    "WDLValidationError",
]
