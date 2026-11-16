"""
trade_off/benchmark/metrics.py - benchmark metric helpers.
"""


OBJECTIVES = {
    "coverage": "max",
    "elderly_coverage": "max",
    "gini": "min",
    "avg_travel_time": "min",
    "compliance_score": "max",
    "land_suitability": "max",
    "hard_violation_count": "min",
    "soft_violation_count": "min",
}


def _dominates(left, right, objectives=None):
    objectives = objectives or OBJECTIVES
    better_or_equal = True
    strictly_better = False
    for metric, direction in objectives.items():
        left_value = left.get(metric, 0 if direction == "max" else 1)
        right_value = right.get(metric, 0 if direction == "max" else 1)
        if direction == "max":
            better_or_equal = better_or_equal and left_value >= right_value
            strictly_better = strictly_better or left_value > right_value
        else:
            better_or_equal = better_or_equal and left_value <= right_value
            strictly_better = strictly_better or left_value < right_value
    return better_or_equal and strictly_better


def compute_pareto_frontier(results_list, objectives=None):
    """Compute the non-dominated frontier across efficiency, equity, and access."""
    objectives = objectives or OBJECTIVES
    frontier = []
    for candidate in results_list:
        dominated = False
        for other in results_list:
            if other is candidate:
                continue
            if _dominates(other, candidate, objectives):
                dominated = True
                break
        if not dominated:
            frontier.append(candidate)
    return frontier


def nondominated_rank(results_list, objectives=None):
    """Assign NSGA-II style non-dominated ranks to metric dictionaries."""
    remaining = list(results_list)
    ranks = {}
    rank = 0
    while remaining:
        front = compute_pareto_frontier(remaining, objectives)
        for item in front:
            ranks[id(item)] = rank
        remaining = [item for item in remaining if item not in front]
        rank += 1
    return ranks


def value_consistency_test(efficiency_props, equity_props):
    """Value consistency test used by analysis scripts."""
    if not efficiency_props or not equity_props:
        return {"t_statistic": 0, "p_value": 1.0, "significant": False}

    from scipy import stats

    eff_cov = [proposal.expected_metrics.coverage for proposal in efficiency_props]
    equ_cov = [proposal.expected_metrics.coverage for proposal in equity_props]
    t_stat, p_value = stats.ttest_ind(eff_cov, equ_cov, alternative="greater")
    return {"t_statistic": t_stat, "p_value": p_value, "significant": p_value < 0.05}


def evidence_density(debate_log):
    """Ratio of critiques that include evidence."""
    total = 0
    with_evidence = 0
    for round_log in debate_log:
        for critique in round_log.critiques:
            total += 1
            if critique.evidence:
                with_evidence += 1
    return with_evidence / max(total, 1)
