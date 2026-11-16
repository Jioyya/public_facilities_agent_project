"""Safe parser and evaluator for the restricted planning-rule expression DSL."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, Optional, Set, Tuple


class RuleExpressionError(ValueError):
    """Raised when a rule expression is outside the supported DSL."""


_RANGE_RE = re.compile(
    r"^\s*([\[(])\s*([-+]?\d+(?:\.\d+)?)?\s*,\s*([-+]?\d+(?:\.\d+)?)?\s*([\])])\s*$"
)
_COMPARE_RE = re.compile(r"^\s*([A-Za-z_][\w]*)\s*(>=|<=|=|>|<)\s*(.+?)\s*$")
_FIELD_RANGE_RE = re.compile(r"^\s*([A-Za-z_][\w]*)\s+IN\s+(.+?)\s*$", re.I)
_SET_RE = re.compile(r"^\s*(IN|NOT_IN)\s*\{(.*)}\s*$", re.I)
_INCREMENT_RE = re.compile(
    r"^\s*([-+]?\d+(?:\.\d+)?)\s*\+\s*FLOOR\(\s*([A-Za-z_][\w]*)\s*/\s*"
    r"([-+]?\d+(?:\.\d+)?)\s*\)(?:\s*\*\s*([-+]?\d+(?:\.\d+)?))?\s*$",
    re.I,
)


@dataclass(frozen=True)
class NumericRange:
    lower: Optional[float]
    upper: Optional[float]
    include_lower: bool
    include_upper: bool

    def contains(self, value: float) -> bool:
        if self.lower is not None:
            if value < self.lower or (value == self.lower and not self.include_lower):
                return False
        if self.upper is not None:
            if value > self.upper or (value == self.upper and not self.include_upper):
                return False
        return True


@lru_cache(maxsize=4096)
def parse_range(expression: str) -> NumericRange:
    match = _RANGE_RE.match(expression or "")
    if not match:
        raise RuleExpressionError(f"Invalid interval expression: {expression!r}")
    lower = float(match.group(2)) if match.group(2) else None
    upper = float(match.group(3)) if match.group(3) else None
    if lower is not None and upper is not None and lower > upper:
        raise RuleExpressionError(f"Interval lower bound exceeds upper bound: {expression!r}")
    return NumericRange(lower, upper, match.group(1) == "[", match.group(4) == "]")


def canonical_range(expression: str) -> str:
    parsed = parse_range(expression)
    left = "[" if parsed.include_lower else "("
    right = "]" if parsed.include_upper else ")"
    return f"{left}{_number(parsed.lower)},{_number(parsed.upper)}{right}"


@lru_cache(maxsize=4096)
def validate_condition(expression: str) -> str:
    expression = (expression or "TRUE").strip()
    if expression.upper() == "TRUE":
        return "TRUE"
    parts = re.split(r"\s+AND\s+", expression, flags=re.I)
    normalized = [_validate_condition_atom(part) for part in parts]
    return " AND ".join(normalized)


def _validate_condition_atom(expression: str) -> str:
    range_match = _FIELD_RANGE_RE.match(expression)
    if range_match and _RANGE_RE.match(range_match.group(2)):
        return f"{range_match.group(1)} IN {canonical_range(range_match.group(2))}"
    compare_match = _COMPARE_RE.match(expression)
    if compare_match:
        field, operator, raw_value = compare_match.groups()
        return f"{field} {operator} {_canonical_scalar(raw_value)}"
    raise RuleExpressionError(f"Invalid condition expression: {expression!r}")


@lru_cache(maxsize=4096)
def validate_requirement(kind: str, expression: str) -> str:
    kind = (kind or "").strip().lower()
    expression = (expression or "").strip()
    if kind == "boolean":
        if expression not in {"0", "1"}:
            raise RuleExpressionError("Boolean requirement must be 0 or 1")
        return expression
    if kind == "interval":
        return canonical_range(expression)
    if kind == "category":
        match = _SET_RE.match(expression)
        if not match:
            raise RuleExpressionError("Category requirement must use IN {...} or NOT_IN {...}")
        values = sorted(_parse_set(match.group(2)))
        if not values:
            raise RuleExpressionError("Category requirement set cannot be empty")
        return f"{match.group(1).upper()} {{{','.join(values)}}}"
    if kind == "increment":
        match = _INCREMENT_RE.match(expression)
        if not match or float(match.group(3)) <= 0:
            raise RuleExpressionError("Invalid increment expression")
        base, field, divisor, multiplier = match.groups()
        multiplier = multiplier or "1"
        return f"{_number(float(base))} + FLOOR({field} / {_number(float(divisor))}) * {_number(float(multiplier))}"
    raise RuleExpressionError(f"Unsupported requirement kind: {kind!r}")


@lru_cache(maxsize=4096)
def compile_rule(condition_expr: str, requirement_kind: str, requirement_expr: str):
    return (
        validate_condition(condition_expr),
        requirement_kind.strip().lower(),
        validate_requirement(requirement_kind, requirement_expr),
    )


def condition_matches(expression: str, context: Dict[str, Any]) -> bool:
    normalized = validate_condition(expression)
    if normalized == "TRUE":
        return True
    return all(_condition_atom_matches(atom, context) for atom in re.split(r"\s+AND\s+", normalized))


def _condition_atom_matches(atom: str, context: Dict[str, Any]) -> bool:
    range_match = _FIELD_RANGE_RE.match(atom)
    if range_match and _RANGE_RE.match(range_match.group(2)):
        value = _required_context_value(context, range_match.group(1))
        return parse_range(range_match.group(2)).contains(float(value))
    match = _COMPARE_RE.match(atom)
    if not match:
        raise RuleExpressionError(f"Invalid compiled condition: {atom!r}")
    field, operator, raw_expected = match.groups()
    actual = _required_context_value(context, field)
    expected = _scalar(raw_expected)
    return _compare(actual, operator, expected)


def requirement_satisfied(kind: str, expression: str, actual: Any, context: Dict[str, Any]) -> Tuple[bool, Any]:
    normalized = validate_requirement(kind, expression)
    kind = kind.lower()
    if kind == "boolean":
        required = normalized == "1"
        return bool(actual) is required, required
    if kind == "interval":
        required = parse_range(normalized)
        return required.contains(float(actual)), normalized
    if kind == "category":
        match = _SET_RE.match(normalized)
        values = _parse_set(match.group(2))
        satisfied = str(actual).strip() in values
        if match.group(1).upper() == "NOT_IN":
            satisfied = not satisfied
        return satisfied, normalized
    match = _INCREMENT_RE.match(normalized)
    field_value = float(_required_context_value(context, match.group(2)))
    required = float(match.group(1)) + math.floor(field_value / float(match.group(3))) * float(match.group(4) or 1)
    return float(actual) >= required, required


def expression_penalty(actual: Any, required: Any, weight: float = 1.0) -> float:
    if isinstance(required, NumericRange):
        if required.lower is not None and float(actual) < required.lower:
            return (required.lower - float(actual)) * weight
        if required.upper is not None and float(actual) > required.upper:
            return (float(actual) - required.upper) * weight
    if isinstance(required, (int, float)):
        return max(0.0, float(required) - float(actual)) * weight
    return float(weight)


def requirement_signature(kind: str, expression: str) -> str:
    return f"{kind.strip().lower()}:{validate_requirement(kind, expression)}"


def _required_context_value(context: Dict[str, Any], field: str) -> Any:
    if field not in context or context[field] is None:
        raise KeyError(field)
    return context[field]


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "=":
        return actual == expected or str(actual) == str(expected)
    actual_number = float(actual)
    expected_number = float(expected)
    return {
        ">": actual_number > expected_number,
        ">=": actual_number >= expected_number,
        "<": actual_number < expected_number,
        "<=": actual_number <= expected_number,
    }[operator]


def _parse_set(value: str) -> Set[str]:
    return {item.strip() for item in value.split(",") if item.strip()}


def _canonical_scalar(value: str) -> str:
    parsed = _scalar(value)
    return _number(parsed) if isinstance(parsed, float) else str(parsed)


def _scalar(value: str) -> Any:
    value = value.strip()
    try:
        return float(value)
    except ValueError:
        return value


def _number(value: Optional[float]) -> str:
    if value is None:
        return ""
    return str(int(value)) if float(value).is_integer() else format(float(value), ".15g")
