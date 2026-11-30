"""Raw document upload and retrieval endpoints (no multipart dependency)."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from hera.agents import get as get_agent
from hera.documents import DocumentError, extract_document, plan_chunks
from hera.settings import settings
from hera.state import get_memory

log = logging.getLogger("hera.api.documents")

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
_SAFE_NAME = re.compile(r"^[^/\\\\]{1,180}$")
_SAFE_AGENT = re.compile(r"^[a-z][a-z0-9_.-]{0,31}$")


def _embed_chunks(chunks: list[str]) -> tuple[str | None, list[list[float]] | None]:
    """Vectors for a fresh upload, or ``(None, None)`` when unavailable.

    Indexing is best-effort: a missing or failing local embedder must not stop
    the document from being stored and keyword-searchable. The scheduler later
    backfills whatever was skipped.
    """
    from hera.embeddings import from_settings

    embedder = from_settings()
    if embedder is None:
        return None, None
    try:
        vectors = embedder.embed(chunks)
    except Exception:
        log.debug("document embedding skipped", exc_info=True)
        return None, None
    if len(vectors) != len(chunks):
        log.warning("embedder returned %s vectors for %s chunks", len(vectors), len(chunks))
        return None, None
    return embedder.model, vectors


def _validated_agent(raw: str | None) -> str:
    """The uploader must be a real roster agent, not an arbitrary header value."""
    agent = (raw or "hera").strip().lower()
    if not _SAFE_AGENT.fullmatch(agent):
        raise HTTPException(status_code=422, detail="invalid agent")
    try:
        get_agent(agent)
    except KeyError:
        raise HTTPException(status_code=422, detail="unknown agent") from None
    return agent


@router.get("")
def list_documents(limit: int = 50, agent: str | None = None) -> dict:
    limit = max(1, min(limit, 100))
    return {"documents": get_memory().document_list(limit=limit, agent=agent)}


@router.get("/{document_id}")
def get_document(document_id: str, include_text: bool = False) -> dict:
    memory = get_memory()
    document = memory.document_get(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="unknown document")
    if include_text:
        text = memory.document_text(
            document_id, max_chars=settings.document_max_extracted_chars
        )
        if text is not None:
            document["text"] = text
    return document


@router.post("", status_code=201)
async def upload_document(request: Request) -> dict:
    filename = Path(request.headers.get("x-filename", "document.txt")).name
    if not _SAFE_NAME.fullmatch(filename):
        raise HTTPException(status_code=422, detail="invalid filename")
    agent = _validated_agent(request.headers.get("x-agent"))
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > settings.document_max_bytes:
            raise HTTPException(status_code=413, detail="document is too large")
    try:
        text = await asyncio.to_thread(extract_document, filename, bytes(data))
    except DocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    plan = await asyncio.to_thread(plan_chunks, text)
    if not plan.chunks:
        raise HTTPException(status_code=422, detail="no readable chunks")
    model, vectors = await asyncio.to_thread(_embed_chunks, plan.chunks)
    memory = get_memory()
    document_id = memory.document_create(
        filename,
        plan.chunks,
        agent=agent,
        vectors=vectors,
        model=model,
    )
    memory.audit_append(
        "user",
        "document.add",
        f"{document_id}:{filename}:{len(plan.chunks)}"
        f"{':truncated' if plan.truncated else ''}",
    )
    return {
        "id": document_id,
        "filename": filename,
        "title": memory.document_get(document_id)["title"],
        "agent": agent,
        "chunks": len(plan.chunks),
        "characters": len(text),
        "indexed_characters": plan.indexed_chars,
        "truncated": plan.truncated,
    }


@router.delete("/{document_id}")
def delete_document(document_id: str) -> dict:
    memory = get_memory()
    if not memory.document_delete(document_id):
        raise HTTPException(status_code=404, detail="unknown document")
    memory.audit_append("user", "document.delete", document_id)
    return {"id": document_id, "deleted": True}
