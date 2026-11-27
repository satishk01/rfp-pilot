"""Document intake — multi-format parsing, chunking, and export rendering.

Commercial RFP/RFI platforms must accept the formats buyers actually send:
PDF, Word (.docx), Excel (.xlsx), CSV, and plain text/markdown. This module
extracts text from all of them:

  - .txt/.md/.csv     — decoded directly (stdlib)
  - .docx/.xlsx       — stdlib-only OOXML parsing (zipfile + ElementTree), no
                        heavy dependency required
  - .pdf              — pypdf when installed; a clear error otherwise
                        (pip install pypdf — listed as an optional extra)

`chunk_text` splits long documents into overlapping, retrieval-sized chunks so
a 200-page RFP becomes searchable evidence rather than one unmatchable blob.

`render_docx` writes a minimal, valid .docx for the "export a submission-ready
Word file" workflow — also stdlib-only.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

_MAX_BYTES = 25 * 1024 * 1024  # 25 MB, matching commercial ingest limits


class DocumentParseError(ValueError):
    """Raised when an uploaded file cannot be parsed."""


@dataclass
class ParsedDocument:
    filename: str
    content_type: str          # logical type: text | docx | xlsx | pdf | csv
    text: str
    pages: int | None = None
    truncated: bool = False
    metadata: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Format detection / text extraction
# --------------------------------------------------------------------------- #
def _ext(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def extract_text(filename: str, data: bytes) -> ParsedDocument:
    """Dispatch on file extension and return normalized plain text."""
    if len(data) > _MAX_BYTES:
        raise DocumentParseError(
            f"File '{filename}' exceeds the {_MAX_BYTES // (1024 * 1024)} MB limit.")
    ext = _ext(filename)
    if ext in {"txt", "md", "markdown", "text"}:
        return ParsedDocument(filename, "text", _decode(data))
    if ext == "csv":
        return ParsedDocument(filename, "csv", _decode(data))
    if ext == "docx":
        return ParsedDocument(filename, "docx", _docx_text(data))
    if ext == "xlsx":
        return ParsedDocument(filename, "xlsx", _xlsx_text(data))
    if ext == "pdf":
        return _pdf_text(filename, data)
    # Last resort: try to decode as text (covers .tsv, .log, pasted exports).
    try:
        return ParsedDocument(filename, "text", _decode(data))
    except DocumentParseError:
        raise DocumentParseError(
            f"Unsupported file type '.{ext}'. Supported: txt, md, csv, docx, xlsx, pdf.")


def _decode(data: bytes) -> str:
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DocumentParseError("Could not decode file as text.")


def _docx_text(data: bytes) -> str:
    """Extract paragraph text from a .docx (OOXML zip) using only stdlib."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise DocumentParseError("Invalid .docx file (not a valid OOXML archive).") from e
    try:
        xml = zf.read("word/document.xml")
    except KeyError as e:
        raise DocumentParseError("Invalid .docx file (missing word/document.xml).") from e

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(xml)
    lines: list[str] = []
    for para in root.iter(f"{W}p"):
        # Detect table rows separately so cells are pipe-joined, preserving the
        # questionnaire table structure RFPs rely on.
        texts = [node.text or "" for node in para.iter(f"{W}t")]
        line = "".join(texts).strip()
        if line:
            lines.append(line)
    # Tables: join cells per row so "Question | Answer" rows stay intact.
    for tbl in root.iter(f"{W}tbl"):
        for row in tbl.iter(f"{W}tr"):
            cells = []
            for cell in row.iter(f"{W}tc"):
                cell_text = " ".join(
                    "".join(n.text or "" for n in p.iter(f"{W}t")).strip()
                    for p in cell.iter(f"{W}p")
                ).strip()
                cells.append(cell_text)
            row_line = " | ".join(c for c in cells if c)
            if row_line and row_line not in lines:
                lines.append(row_line)
    return "\n".join(lines)


def _xlsx_text(data: bytes) -> str:
    """Extract rows from .xlsx (OOXML zip) using only stdlib.

    Emits one line per row with cells joined by " | " — preserving the
    question/answer matrix layout buyers use for questionnaire spreadsheets.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise DocumentParseError("Invalid .xlsx file (not a valid OOXML archive).") from e

    NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    # Shared strings table.
    shared: list[str] = []
    if "xl/sharedStrings.xml" in zf.namelist():
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in root.iter(f"{NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{NS}t")))

    lines: list[str] = []
    sheet_names = sorted(n for n in zf.namelist()
                         if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    for name in sheet_names:
        root = ET.fromstring(zf.read(name))
        for row in root.iter(f"{NS}row"):
            cells: list[str] = []
            for c in row.iter(f"{NS}c"):
                if c.get("t") == "s":
                    v = c.find(f"{NS}v")
                    cells.append(shared[int(v.text)] if v is not None and v.text else "")
                elif c.get("t") == "inlineStr":
                    cells.append("".join(t.text or "" for t in c.iter(f"{NS}t")))
                else:
                    v = c.find(f"{NS}v")
                    cells.append(v.text if v is not None and v.text else "")
            line = " | ".join(x.strip() for x in cells if x and x.strip())
            if line:
                lines.append(line)
    if not lines:
        raise DocumentParseError("No readable sheet content found in .xlsx file.")
    return "\n".join(lines)


def _pdf_text(filename: str, data: bytes) -> ParsedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise DocumentParseError(
            "PDF support requires pypdf (pip install pypdf). Re-upload as "
            "docx/txt, or enable the pdf extra.") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [p.extract_text() or "" for p in reader.pages]
    except Exception as e:  # noqa: BLE001
        raise DocumentParseError(f"Could not parse PDF: {e}") from e
    return ParsedDocument(filename, "pdf", "\n".join(pages).strip(), pages=len(pages))


# --------------------------------------------------------------------------- #
# Chunking — split long documents into retrieval-sized pieces
# --------------------------------------------------------------------------- #
def chunk_text(text: str, *, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Split text into overlapping chunks on paragraph/sentence boundaries.

    Long RFPs and policy docs must be chunked: a single embedding of a whole
    document dilutes every requirement into noise. Overlap keeps questions that
    span a boundary retrievable.
    """
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            # Prefer to break at a paragraph, then sentence, then whitespace.
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind("\n"))
            if cut < max_chars // 2:
                cut = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
            if cut < max_chars // 2:
                cut = window.rfind(" ")
            if cut > 0:
                end = start + cut + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def csv_rows(text: str) -> list[list[str]]:
    """Parse CSV text into rows (used for questionnaire matrix imports)."""
    try:
        return [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    except csv.Error:
        return []


# --------------------------------------------------------------------------- #
# Minimal .docx writer — export submission-ready Word files, stdlib only
# --------------------------------------------------------------------------- #
_DOCX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

_DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def render_docx(pages: list[dict]) -> bytes:
    """Build a minimal valid .docx from structured pages.

    `pages` is a list of {"title": str, "blocks": [{"heading"?: str,
    "paragraphs": [str]}]} — enough for proposal/answer-matrix exports.
    """
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def esc(s: str) -> str:
        return (s.replace("&", "&amp;").replace("<", "&lt;")
                 .replace(">", "&gt;").replace('"', "&quot;"))

    def para(text: str, style: str | None = None) -> str:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{esc(text)}</w:t></w:r></w:p>'

    body = []
    for page in pages:
        body.append(para(page.get("title", ""), "Heading1"))
        for block in page.get("blocks", []):
            if block.get("heading"):
                body.append(para(block["heading"], "Heading2"))
            for p in block.get("paragraphs", []):
                for line in p.split("\n"):
                    body.append(para(line))

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"><w:body>{''.join(body)}
<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>
</w:body></w:document>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _DOCX_CONTENT_TYPES)
        zf.writestr("_rels/.rels", _DOCX_RELS)
        zf.writestr("word/document.xml", document)
    return buf.getvalue()
