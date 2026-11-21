"""Session identity.

A session is the unit the UI, avatar and voice share. It is deliberately thin:
identity, lifecycle and the opening event. Behaviour belongs to the runtime.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Session:
    session_id: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    client: str = "unknown"
    runtime: str = "none"

    @classmethod
    def create(cls, client: str = "unknown", runtime: str = "none") -> "Session":
        return cls(session_id=f"ses_{uuid.uuid4().hex[:16]}", client=client, runtime=runtime)

    def public(self) -> dict[str, object]:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat(),
            "client": self.client,
            "runtime": self.runtime,
        }
