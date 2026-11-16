"""Command line interface dedicated to the frozen four-agent system."""
from __future__ import annotations

import argparse
import json

from trade_off.legacy_four_agent.diagnosis import diagnose_all_streets, list_frozen_cases
from trade_off.legacy_four_agent.case_extraction import extract_representative_cases
from trade_off.legacy_four_agent.experiments import run_legacy_benchmark
from trade_off.legacy_four_agent.runtime import run_four_agent_negotiation


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Frozen four-agent negotiation, diagnosis and comparison experiments"
    )
    parser.add_argument("command", choices=("negotiate", "benchmark", "diagnose",
                                            "extract-cases", "cases"))
    parser.add_argument("--district", default="武昌区")
    parser.add_argument("--facility", default="community_health")
    parser.add_argument("--n-new", type=int, default=3)
    parser.add_argument("--task-id")
    parser.add_argument("--methods", nargs="+")
    parser.add_argument("--per-group", type=int, default=1)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.command == "negotiate":
        result = run_four_agent_negotiation(
            district=args.district,
            facility_type=args.facility,
            n_new=args.n_new,
            task_id=args.task_id,
        )
        print(json.dumps(result, ensure_ascii=False, default=str))
    elif args.command == "benchmark":
        run_legacy_benchmark(args.methods)
    elif args.command == "diagnose":
        result = diagnose_all_streets(args.facility)
        print(json.dumps([getattr(item, "__dict__", item) for item in result],
                         ensure_ascii=False, default=str))
    elif args.command == "extract-cases":
        result = extract_representative_cases(
            facility_type=args.facility, per_group=args.per_group
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(json.dumps(list_frozen_cases(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
