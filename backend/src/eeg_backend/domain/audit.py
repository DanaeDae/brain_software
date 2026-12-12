from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    occurred_at: datetime
    actor_type: Literal["account", "application", "anonymous", "system"]
    actor: str
    source: str
    action: str
    object_type: str
    object_id: str
    result: str
    reason: str = ""
    operation_id: str = ""


@dataclass(frozen=True)
class AuditVerification:
    healthy: bool
    first_invalid: int | None = None
