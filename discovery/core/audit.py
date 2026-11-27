"""Structured, append-only audit log.

Every ingest, query, generation, and review is recorded with actor, tenant,
provider, and grounding outcome. Emitted as structured JSON lines so it ships
straight to CloudWatch / OpenTelemetry collectors in production. Kept in memory
here for the offline default; swap `sink` for a real logger/stream.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("discovery.audit")

_LOG: list[dict[str, Any]] = []


def record(event: str, *, actor: str, tenant: str, **fields: Any) -> dict:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "actor": actor,
        "tenant": tenant,
        **fields,
    }
    _LOG.append(entry)
    logger.info(json.dumps(entry))
    return entry


def entries(tenant: str | None = None) -> list[dict]:
    if tenant is None:
        return list(_LOG)
    return [e for e in _LOG if e.get("tenant") == tenant]
