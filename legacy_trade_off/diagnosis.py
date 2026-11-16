"""Legacy diagnosis and case-inspection facade."""
from __future__ import annotations

from typing import Any


def diagnose_all_streets(facility_type: str) -> list[Any]:
    """Run the diagnosis used by the historical benchmark/case workflow."""
    from trade_off.data.postgis_client import create_data_client
    from trade_off.legacy_four_agent.engine.diagnostic_engine import DiagnosticEngine

    client = create_data_client()
    try:
        return DiagnosticEngine(client).diagnose_all_streets(facility_type)
    finally:
        close = getattr(client, "close", None)
        if close:
            close()


def list_frozen_cases() -> list[dict[str, Any]]:
    """Return the frozen benchmark cases without mutating the database."""
    from trade_off.legacy_four_agent.benchmark.test_cases import TEST_CASES

    return [
        {
            "task_id": case.task_id,
            "district": case.district,
            "facility_type": case.facility_type,
            "n_new": case.n_new,
            "scenario": case.scenario,
        }
        for case in TEST_CASES
    ]
