"""Bounded local extraction and chunking for personal document RAG."""

from __future__ import annotations

import io
import re
import subprocess
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree

from hera.settings import settings

_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
_SUPPORTED = _TEXT_EXTENSIONS | {".pdf", ".docx"}
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class DocumentError(RuntimeError):
    """A document was unsafe, unsupported or could not be extracted."""


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned: list[str] = []
    blank = False
    for line in lines:
        if line:
            cleaned.append(line)
            blank = False
        elif not blank:
            cleaned.append("")
            blank = True
    return "\n".join(cleaned).strip()[: settings.document_max_extracted_chars]


def _extract_pdf(data: bytes, runner: Callable) -> str:
    try:
        result = runner(
            ["pdftotext", "-enc", "UTF-8", "-layout", "-", "-"],
            input=data,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DocumentError("PDF extraction failed") from exc
    if result.returncode != 0:
        raise DocumentError("PDF extraction failed")
    return result.stdout.decode("utf-8", errors="replace")


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if sum(info.file_size for info in infos) > 20_000_000:
                raise DocumentError("DOCX archive is too large when expanded")
            if "word/document.xml" not in archive.namelist():
                raise DocumentError("DOCX has no document body")
            xml = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise DocumentError("invalid DOCX archive") from exc
    if len(xml) > 5_000_000:
        raise DocumentError("DOCX document body is too large")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise DocumentError("invalid DOCX XML") from exc
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{{{_WORD_NS}}}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{_WORD_NS}}}t"))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n".join(paragraphs)


def extract_document(
    filename: str,
    data: bytes,
    *,
    runner: Callable = subprocess.run,
) -> str:
    """Extract text from a small allowlisted document without a paid service."""
    if not data:
        raise DocumentError("empty document")
    if len(data) > settings.document_max_bytes:
        raise DocumentError("document is too large")
    suffix = Path(filename).suffix.lower()
    if suffix not in _SUPPORTED:
        raise DocumentError("supported formats: txt, md, csv, json, log, pdf, docx")
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise DocumentError("invalid PDF signature")
        text = _extract_pdf(data, runner)
    elif suffix == ".docx":
        if not data.startswith(b"PK"):
            raise DocumentError("invalid DOCX signature")
        text = _extract_docx(data)
    else:
        if b"\x00" in data:
            raise DocumentError("binary data is not a text document")
        text = data.decode("utf-8", errors="replace")
    cleaned = _clean(text)
    if not cleaned:
        raise DocumentError("no readable text found")
    return cleaned


def chunk_text(text: str) -> list[str]:
    """Character chunks with sentence/paragraph boundaries and small overlap."""
    size = max(200, settings.document_chunk_chars)
    overlap = max(0, min(settings.document_chunk_overlap, size // 3))
    chunks: list[str] = []
    start = 0
    while start < len(text) and len(chunks) < settings.document_max_chunks:
        end = min(len(text), start + size)
        if end < len(text):
            boundary = max(
                text.rfind("\n", start + int(size * 0.65), end),
                text.rfind(". ", start + int(size * 0.65), end),
                text.rfind(" ", start + int(size * 0.65), end),
            )
            if boundary > start:
                end = boundary + (1 if text[boundary] == "\n" else 0)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks
