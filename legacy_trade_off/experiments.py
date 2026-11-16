"""Historical comparison and ablation experiment entry point."""
from __future__ import annotations

from typing import Iterable


def run_legacy_benchmark(methods: Iterable[str] | None = None):
    """Run the original benchmark matrix using its frozen cases and metrics."""
    from trade_off.legacy_four_agent.benchmark.runner import run_benchmark

    return run_benchmark(selected_methods=list(methods) if methods else None)
