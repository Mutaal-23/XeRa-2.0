"""Bounded local extraction and chunking for personal document RAG."""

from __future__ import annotations

import io
import os
import re
import select
import subprocess
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from hera.settings import settings

_TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
_SUPPORTED = _TEXT_EXTENSIONS | {".pdf", ".docx"}
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_PDF_TIMEOUT = 30
_PDF_COMMAND = ["pdftotext", "-enc", "UTF-8", "-layout", "-", "-"]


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


def pdf_output_limit() -> int:
    """Hard cap on bytes read from the PDF extractor.

    Cleaned text is already truncated to ``document_max_extracted_chars``, so
    anything beyond a few times that is not going to be stored anyway. The cap
    stops a hostile or pathological PDF from filling memory.
    """
    return max(4096, min(settings.document_max_bytes, 4 * settings.document_max_extracted_chars))


def _collect_bounded(
    command: list[str],
    data: bytes,
    *,
    limit: int,
    timeout: float = _PDF_TIMEOUT,
) -> tuple[int, bytes]:
    """Run *command* on *data* reading at most *limit* bytes of stdout.

    Output is read incrementally from a non-blocking pipe and the child is
    killed as soon as the cap or the deadline is crossed. Input goes through a
    temporary file so a child that never reads stdin cannot block the caller.
    """
    try:
        with tempfile.TemporaryFile() as stdin:
            stdin.write(data)
            stdin.seek(0)
            proc = subprocess.Popen(
                command,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
    except OSError as exc:
        raise DocumentError("PDF extraction failed") from exc

    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    deadline = time.monotonic() + timeout
    out = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                raise DocumentError("PDF extraction timed out")
            ready, _, _ = select.select([fd], [], [], min(remaining, 0.5))
            if not ready:
                continue
            try:
                block = os.read(fd, 65536)
            except BlockingIOError:
                continue
            if not block:
                break
            out.extend(block)
            if len(out) > limit:
                proc.kill()
                raise DocumentError("PDF text output is too large")
    finally:
        proc.stdout.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    return proc.returncode, bytes(out)


def _extract_pdf(data: bytes, collector: Callable = _collect_bounded) -> str:
    limit = pdf_output_limit()
    try:
        returncode, out = collector(
            list(_PDF_COMMAND), data, limit=limit, timeout=_PDF_TIMEOUT
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DocumentError("PDF extraction failed") from exc
    if returncode != 0:
        raise DocumentError("PDF extraction failed")
    if len(out) > limit:
        raise DocumentError("PDF text output is too large")
    return out.decode("utf-8", errors="replace")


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
    collector: Callable = _collect_bounded,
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
        text = _extract_pdf(data, collector)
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


@dataclass(frozen=True)
class ChunkPlan:
    """Chunks plus whether the character cap stopped indexing early."""

    chunks: list[str]
    truncated: bool
    total_chars: int
    indexed_chars: int


def plan_chunks(text: str) -> ChunkPlan:
    """Character chunks with sentence/paragraph boundaries and small overlap.

    Reports truncation: a long document is indexed up to
    ``document_max_chunks`` and the remainder is dropped, which the upload
    response must say out loud rather than pretend the document is complete.
    """
    size = max(200, settings.document_chunk_chars)
    overlap = max(0, min(settings.document_chunk_overlap, size // 3))
    max_chunks = max(0, settings.document_max_chunks)
    chunks: list[str] = []
    start = 0
    truncated = False
    while start < len(text):
        if len(chunks) >= max_chunks:
            truncated = True
            break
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
    indexed = sum(len(chunk) for chunk in chunks)
    return ChunkPlan(
        chunks=chunks,
        truncated=truncated,
        total_chars=len(text),
        indexed_chars=indexed,
    )


def chunk_text(text: str) -> list[str]:
    return plan_chunks(text).chunks
