"""RFP/RFI "shredding" — turn a raw solicitation document into structured work.

Every commercial platform's intake step: parse the uploaded RFP and extract
  - individual questions and requirements (what the team must answer),
  - the section each came from (for the compliance matrix),
  - a category (security, pricing, legal, ...) for SME routing,
  - mandatory vs optional flagging (pass/fail risk surfacing),
  - submission metadata (deadlines, go/no-go signals).

The extractor is deterministic and offline — regex + keyword heuristics, no
model call. An LLM vendor can be layered on later to refine labels; the
structured output shape would not change.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Requirement:
    seq: int
    text: str
    kind: str            # "question" | "requirement"
    section: str
    category: str        # see CATEGORY_KEYWORDS
    mandatory: bool
    source_line: int


@dataclass
class ExtractionResult:
    requirements: list[Requirement]
    sections: list[str]
    deadlines: list[str]
    stats: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Signals
# --------------------------------------------------------------------------- #
_NUMBERED = re.compile(
    r"^\s*(?:[(\[]?\d{1,3}(?:\.\d{1,3})*[)\].:–\-]?|[A-Z][).:]|Q\s*\d{1,3}[).:])\s+", re.I)
_BULLET = re.compile(r"^\s*(?:[-*•◦▪]|\u2022)\s+")
_INTERROGATIVE = re.compile(
    r"^(?:what|how|when|where|who|whom|whose|which|why|does|do|is|are|can|could|"
    r"will|would|shall|should|has|have|did|please\s+(?:describe|provide|detail|"
    r"explain|list|state|specify|confirm|indicate)|describe|provide|detail|"
    r"explain|list|state|specify|confirm|indicate|attach|include|submit)\b", re.I)
_MANDATORY = re.compile(
    r"\b(?:shall|must|required to|requirement|mandatory|pass/fail|will comply|"
    r"is required|are required|shall not|must not)\b", re.I)
_OPTIONAL = re.compile(
    r"\b(?:optional|preferred|preferably|nice[- ]to[- ]have|may|if applicable|"
    r"desirable|as applicable)\b", re.I)
_DEADLINE = re.compile(
    r"(?:deadline|due|submit(?:ted)?(?:\s+by|tion)?|response\s+(?:due|by)|"
    r"closing\s+date|no\s+later\s+than|question[s]?\s+due)\s*[:–\-]?\s*"
    r"([A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})",
    re.I)
_SECTION_HEADER = re.compile(
    r"^\s*(?:section|part|chapter|annex|appendix|tab|volume)\s+[\divxA-Z]{1,6}\b"
    r"\s*[:.\-–]?\s*(.*)", re.I)
_ALLCAPS = re.compile(r"^[A-Z0-9][A-Z0-9 ,/&()\-]{6,}$")

CATEGORY_KEYWORDS = {
    "security": ["security", "encrypt", "soc 2", "soc2", "iso 27001", "gdpr",
                 "vulnerability", "penetration", "pen test", "access control",
                 "authentication", "breach", "infosec", "data protection", "sso",
                 "mfa", "firewall", "patch", "audit log"],
    "privacy": ["privacy", "pii", "personal data", "data retention", "consent",
                "ccpa", "hipaa", "anonymiz"],
    "pricing": ["price", "pricing", "cost", "fee", "license", "discount",
                "payment terms", "invoice", "rate card", "total cost", "tco"],
    "delivery": ["timeline", "implementation", "onboarding", "delivery",
                 "milestone", "rollout", "deployment", "go-live", "schedule",
                 "lead time", "migration"],
    "support": ["support", "sla", "uptime", "maintenance", "help desk",
                "escalation", "response time", "availability", "training"],
    "legal": ["indemnif", "liability", "insurance", "contract", "terms and conditions",
              "warranty", "governing law", "dispute", "termination", "confidential"],
    "compliance": ["compliance", "certification", "certified", "regulatory",
                   "regulation", "audit", "standard", "policy", "sox", "ferpa"],
    "company": ["company", "organization", "founded", "employees", "references",
                "case stud", "experience", "customers", "financial stability",
                "duns", "years in business", "headquarters"],
    "technical": ["architecture", "integration", "api", "scalab", "performance",
                  "latency", "failover", "disaster recovery", "backup", "data model",
                  "throughput", "connector", "webhook", "sdk"],
    "functional": ["feature", "functionality", "capability", "workflow", "report",
                   "dashboard", "user interface", "does the solution", "does your"],
}


def categorize(text: str) -> str:
    """Best-fit category for SME routing. Deterministic keyword scoring."""
    low = text.lower()
    best, best_hits = "general", 0
    for cat, words in CATEGORY_KEYWORDS.items():
        hits = sum(1 for w in words if w in low)
        if hits > best_hits:
            best, best_hits = cat, hits
    return best


def _is_question(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if t.endswith("?"):
        return True
    return bool(_INTERROGATIVE.match(t))


def _norm_line(line: str) -> str:
    """Strip numbering/bullets; collapse whitespace."""
    line = _BULLET.sub("", line)
    line = _NUMBERED.sub("", line)
    return re.sub(r"\s+", " ", line).strip()


def extract_requirements(text: str, *, min_len: int = 15, max_len: int = 1200
                         ) -> ExtractionResult:
    """Shred RFP/RFI text into structured requirements.

    A line qualifies if it is a question (? / interrogative opener) or a
    normative requirement statement (shall/must/required). Lines inside
    pipe-joined table rows ("Q | A" layouts) are treated per cell.
    """
    requirements: list[Requirement] = []
    sections: list[str] = []
    deadlines: list[str] = []
    current_section = "General"
    seen: set[str] = set()

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue

        for m in _DEADLINE.finditer(line):
            d = m.group(1).strip()
            if d not in deadlines:
                deadlines.append(d)

        sm = _SECTION_HEADER.match(line)
        if sm or (_ALLCAPS.match(line) and len(line) < 90):
            current_section = (sm.group(1) or sm.group(0)).strip() if sm else line
            current_section = re.sub(r"\s+", " ", current_section)[:120]
            if current_section and current_section not in sections:
                sections.append(current_section)
            continue

        # Table rows from xlsx/docx come through as "cell | cell | cell".
        candidates = [line] if "|" not in line else [c.strip() for c in line.split("|")]

        for cand in candidates:
            frag = _norm_line(cand)
            # "Optional: ..." is a real RFP convention — strip the marker, keep
            # the item, and remember it was declared non-mandatory.
            optional_prefixed = bool(re.match(r"(?i)^optional\s*[:.\-–]\s*", frag))
            if optional_prefixed:
                frag = re.sub(r"(?i)^optional\s*[:.\-–]\s*", "", frag)
            if len(frag) < min_len or len(frag) > max_len:
                continue
            is_q = _is_question(frag)
            is_req = bool(_MANDATORY.search(frag))
            if not (is_q or is_req):
                continue
            key = frag.lower()[:200]
            if key in seen:
                continue
            seen.add(key)
            mandatory = is_req and not (optional_prefixed or _OPTIONAL.search(frag))
            requirements.append(Requirement(
                seq=len(requirements) + 1,
                text=frag,
                kind="question" if is_q else "requirement",
                section=current_section,
                category=categorize(frag),
                mandatory=mandatory,
                source_line=lineno,
            ))

    return ExtractionResult(
        requirements=requirements,
        sections=sections,
        deadlines=deadlines,
        stats={
            "total": len(requirements),
            "questions": sum(1 for r in requirements if r.kind == "question"),
            "requirements": sum(1 for r in requirements if r.kind == "requirement"),
            "mandatory": sum(1 for r in requirements if r.mandatory),
            "by_category": _counts_by(r.category for r in requirements),
            "by_section": _counts_by(r.section for r in requirements),
        },
    )


def _counts_by(items) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
