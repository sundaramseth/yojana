"""Shared agent base contracts and result envelopes."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

AgentStatus = Literal["OK", "NEEDS_REVIEW", "FALLBACK", "BLOCKED", "ERROR"]


class AgentResult(BaseModel):
    agent_name: str
    status: AgentStatus = "OK"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    used_ai: bool = False
    cache_hit: bool = False
    data: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    error: Optional[str] = None
