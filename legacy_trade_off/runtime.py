"""Original four-value-agent negotiation entry point (compatibility frozen)."""
from __future__ import annotations

from typing import Any


def run_four_agent_negotiation(*, district: str, facility_type: str,
                               n_new: int = 3,
                               task_id: str | None = None) -> dict[str, Any]:
    """Run the historical four-agent protocol against PostGIS data."""
    from trade_off.legacy_four_agent.agents.protocol import run_negotiation

    return run_negotiation(
        district=district,
        facility_type=facility_type,
        n_new=n_new,
        task_id=task_id,
    )
