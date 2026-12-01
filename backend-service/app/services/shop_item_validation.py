"""Refuse a shop item a learner could buy but never use.

Admin create/update used to accept any ``item_type`` string and any ``effects``
JSON. A type with no handler sold fine and then answered "Unknown item type"
when used — the gems were already gone. Every check reads ITEM_TYPE_REGISTRY.
"""

from __future__ import annotations

from typing import Any

from app.core.shop_catalog import ITEM_TYPE_REGISTRY, EffectParam


def _param_problem(key: str, value: Any, spec: EffectParam) -> str | None:
    if spec.kind == "str":
        if not isinstance(value, str):
            return f"effects.{key} must be text"
        if spec.choices and value not in spec.choices:
            return f"effects.{key} must be one of {', '.join(spec.choices)}"
        return None
    # bool is an int subclass in Python; true/false is never a valid amount.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"effects.{key} must be a number"
    if spec.kind == "int" and not float(value).is_integer():
        return f"effects.{key} must be a whole number"
    if spec.min is not None and value < spec.min:
        return f"effects.{key} must be at least {spec.min:g}"
    if spec.max is not None and value > spec.max:
        return f"effects.{key} must be at most {spec.max:g}"
    return None


def validate_item(item_type: str, effects: dict[str, Any] | None) -> list[str]:
    """Problems that would make this item unusable; empty when it is fine."""
    spec = ITEM_TYPE_REGISTRY.get(item_type)
    if spec is None:
        known = ", ".join(sorted(ITEM_TYPE_REGISTRY))
        return [f"item_type '{item_type}' has no effect. Use one of: {known}"]
    problems = [
        f"effects.{key} is not used by {item_type}"
        for key in (effects or {})
        if key not in spec.params
    ]
    for key, param in spec.params.items():
        if key in (effects or {}):
            problem = _param_problem(key, effects[key], param)
            if problem:
                problems.append(problem)
    return problems


def registry_payload() -> list[dict[str, Any]]:
    """The registry as JSON for the admin forms and the app."""
    return [
        {
            "item_type": item_type,
            "category": spec.category,
            "usable_in": list(spec.usable_in),
            "consumable": spec.consumable,
            "params": {
                key: {
                    "kind": p.kind,
                    "default": p.default,
                    "min": p.min,
                    "max": p.max,
                    "choices": list(p.choices) if p.choices else None,
                }
                for key, p in spec.params.items()
            },
        }
        for item_type, spec in ITEM_TYPE_REGISTRY.items()
    ]
