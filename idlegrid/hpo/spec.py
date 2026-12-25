"""Turns a study's search space into Optuna distributions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from idlegrid.common.models import ParamSpec, StudySpec

if TYPE_CHECKING:
    from optuna.distributions import BaseDistribution


def to_distributions(spec: StudySpec) -> dict[str, BaseDistribution]:
    """Raises ValueError, naming the parameter, if the search space makes no sense."""
    if not spec.search_space:
        raise ValueError("the search space is empty")
    distributions = {}
    for name, param in spec.search_space.items():
        try:
            distributions[name] = _distribution(param)
        except (ValueError, TypeError) as e:
            raise ValueError(f"parameter {name!r}: {e}") from e
    return distributions


def _distribution(param: ParamSpec) -> BaseDistribution:
    from optuna.distributions import CategoricalDistribution, FloatDistribution, IntDistribution

    if param.type == "categorical":
        if not param.choices:
            raise ValueError("needs a list of choices")
        return CategoricalDistribution(param.choices)
    if param.low is None or param.high is None:
        raise ValueError("needs low and high")
    if param.type == "int":
        if param.low != int(param.low) or param.high != int(param.high):
            raise ValueError("low and high must be whole numbers")
        return IntDistribution(int(param.low), int(param.high), log=param.log, step=int(param.step or 1))
    return FloatDistribution(param.low, param.high, log=param.log, step=param.step)


def load_search_space(text: str) -> dict[str, ParamSpec]:
    """Reads a space.json file."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("space.json must be an object: parameter name -> definition")
    return {name: ParamSpec.model_validate(value) for name, value in data.items()}
