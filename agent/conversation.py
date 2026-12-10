"""Canonical conversation ordering without altering the external request schema."""
from datetime import datetime
from agent.models import ThreadInput


def ordered_thread(payload: dict) -> ThreadInput:
    thread = ThreadInput.model_validate(payload)
    # Timestamp offsets are compared as instants. Python's stable sort preserves
    # input order when timestamps tie; no fabricated chronology breaks ties.
    return thread.model_copy(update={"messages": sorted(thread.messages, key=lambda m: datetime.fromisoformat(m.ts))})
