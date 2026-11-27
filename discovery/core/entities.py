"""Entity extraction — a lightweight, deterministic ontology signal.

Not a full inference engine (that's the Helix-Foundry category we deliberately
skip): this pulls *named things* — certifications, standards, regulations,
technologies, organizations — from text so the platform can answer
"what do we know about SOC 2 / GDPR / SAML?" across the corpus, the library,
and every project question.

Three deterministic signals, no model call (works fully offline):
  1. Lexicon match — a curated vocabulary of compliance/security/procurement
     terms canonicalized ("ISO 27001" and "ISO-27001" -> one entity).
  2. ALL-CAPS acronyms — 2-6 letters (SOC, MFA, DPA, KMS…), minus stopwords.
  3. Capitalized phrases — Proper-Noun chains ("Meridian Freight", "Google
     Workspace"), capped by frequency.

When a real LLM is configured, `llm_enrich` can refine this later — the
entity set stays the same shape either way.
"""
from __future__ import annotations

import re

# Canonical entity -> surface forms (matched case-insensitively, word-boundaried)
LEXICON: dict[str, list[str]] = {
    # Certifications / frameworks / regulations
    "SOC 2": ["soc 2", "soc2", "soc-2", "service organization control 2"],
    "ISO 27001": ["iso 27001", "iso-27001", "iso/iec 27001", "iso27001"],
    "ISO 9001": ["iso 9001", "iso-9001", "iso9001"],
    "GDPR": ["gdpr", "general data protection regulation"],
    "HIPAA": ["hipaa", "health insurance portability"],
    "PCI DSS": ["pci dss", "pci-dss", "payment card industry"],
    "FedRAMP": ["fedramp", "fed ramp"],
    "NIST": ["nist", "nist 800-53", "nist cybersecurity framework"],
    "CCPA": ["ccpa", "california consumer privacy act"],
    "CJIS": ["cjis"],
    "ITAR": ["itar"],
    # Security / identity
    "SSO": ["sso", "single sign-on", "single sign on"],
    "SAML 2.0": ["saml", "saml 2.0", "saml2"],
    "OIDC": ["oidc", "openid connect", "open id connect"],
    "SCIM": ["scim"],
    "MFA": ["mfa", "multi-factor authentication", "multifactor authentication",
            "two-factor authentication", "2fa"],
    "RBAC": ["rbac", "role-based access control"],
    "OAuth 2.0": ["oauth", "oauth2", "oauth 2.0"],
    # Crypto / infra
    "AES-256": ["aes-256", "aes 256", "aes256"],
    "TLS 1.3": ["tls 1.3", "tls1.3", "tls"],
    "KMS": ["kms", "key management"],
    "HSM": ["hsm", "hardware security module"],
    # Delivery / commercial
    "SLA": ["sla", "service level agreement", "uptime"],
    "DPA": ["dpa", "data processing agreement", "data processing addendum"],
    "NDA": ["nda", "non-disclosure agreement"],
    "RFP": ["rfp", "request for proposal"],
    "RFI": ["rfi", "request for information"],
    "API": ["api", "rest api", "restful"],
    "Webhooks": ["webhook", "webhooks"],
    "Kubernetes": ["kubernetes", "k8s"],
    "Docker": ["docker", "container", "containerized"],
    "AWS": ["aws", "amazon web services"],
    "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud"],
    "Okta": ["okta"],
    "Entra ID": ["entra id", "azure ad", "azure active directory"],
    "Google Workspace": ["google workspace", "g suite", "gsuite"],
}

_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,5}\b")
_PROPER = re.compile(r"\b(?:[A-Z][a-z0-9]{2,}(?:[ -][A-Z][a-z0-9]{2,}){1,3})\b")

_ACRONYM_STOP = {
    "THE", "AND", "FOR", "ALL", "ANY", "NOT", "YOU", "YOUR", "OUR", "ARE",
    "CAN", "WILL", "MUST", "SHALL", "MAY", "USA", "PDF", "TXT", "CSV", "DOC",
    "DOCX", "XLSX", "ID", "NO", "YES", "IF", "OR", "IN", "ON", "AT", "TO",
    "OF", "A", "I", "IT", "IS", "AS", "BY", "DO", "WE", "US",
}
_PROPER_STOP = {
    "Request For", "Please Describe", "The Vendor", "The Bidder",
    "The Supplier", "The Contractor", "The Company", "Your Company",
}


def extract_entities(text: str, *, max_entities: int = 12) -> list[str]:
    """Extract canonical entity names from text, ranked by signal strength."""
    if not text:
        return []
    found: dict[str, int] = {}
    low = text.lower()
    padded = f" {low} "
    for canonical, forms in LEXICON.items():
        hits = sum(padded.count(f" {form} ")
                   + padded.count(f" {form}.")
                   + padded.count(f" {form},")
                   + padded.count(f" {form};")
                   + padded.count(f" {form}:")
                   for form in forms)
        if hits:
            found[canonical] = found.get(canonical, 0) + hits * 3   # strong signal
    for m in _ACRONYM.findall(text):
        if m not in _ACRONYM_STOP and m not in found:
            found[m] = found.get(m, 0) + 2
    for m in _PROPER.findall(text):
        if m not in _PROPER_STOP:
            found[m] = found.get(m, 0) + 1
    ranked = sorted(found, key=lambda e: (-found[e], e))
    return ranked[:max_entities]
