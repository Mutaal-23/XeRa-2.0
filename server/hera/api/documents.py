"""Raw document upload and retrieval endpoints (no multipart dependency)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from hera.documents import DocumentError, chunk_text, extract_document
from hera.settings import settings
from hera.state import get_memory

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
_SAFE_NAME = re.compile(r"^[^/\\\\]{1,180}$")


@router.get("")
def list_documents(limit: int = 50, agent: str | None = None) -> dict:
    limit = max(1, min(limit, 100))
    return {"documents": get_memory().document_list(limit=limit, agent=agent)}


@router.post("", status_code=201)
async def upload_document(request: Request) -> dict:
    filename = Path(request.headers.get("x-filename", "document.txt")).name
    if not _SAFE_NAME.fullmatch(filename):
        raise HTTPException(status_code=422, detail="invalid filename")
    agent = request.headers.get("x-agent", "hera")[:32] or "hera"
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > settings.document_max_bytes:
            raise HTTPException(status_code=413, detail="document is too large")
    try:
        text = await asyncio.to_thread(extract_document, filename, bytes(data))
    except DocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    chunks = await asyncio.to_thread(chunk_text, text)
    if not chunks:
        raise HTTPException(status_code=422, detail="no readable chunks")
    memory = get_memory()
    document_id = memory.document_add(filename, agent)
    count = memory.document_add_chunks(document_id, chunks)
    memory.audit_append("user", "document.add", f"{document_id}:{filename}:{count}")
    return {
        "id": document_id,
        "filename": filename,
        "agent": agent,
        "chunks": count,
        "characters": len(text),
    }


@router.delete("/{document_id}")
def delete_document(document_id: str) -> dict:
    memory = get_memory()
    if not memory.document_delete(document_id):
        raise HTTPException(status_code=404, detail="unknown document")
    memory.audit_append("user", "document.delete", document_id)
    return {"id": document_id, "deleted": True}
