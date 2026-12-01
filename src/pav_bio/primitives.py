"""Ergonomic question builders for ``client.system_one(...)`` / ``client.systemone.evaluate(...)``.

Kept across SDK regenerations by ``sdks/generate.py``. Uses Python 3.9-compatible
``typing.Optional`` / ``typing.Union`` so ``typing.get_type_hints`` works on Python 3.9+.
"""

from __future__ import annotations

import typing

from .systemone.types.system_one_request_questions_value import (
    SystemOneRequestQuestionsValue_Choice,
    SystemOneRequestQuestionsValue_Noul,
    SystemOneRequestQuestionsValue_Score,
)
from .types.noul_criteria import NoulCriteria


def Choice(
    *,
    criteria: typing.Mapping[str, typing.Any],
    instructions: typing.Optional[typing.Any] = None,  # noqa: UP045
) -> SystemOneRequestQuestionsValue_Choice:
    """Build a categorical ``choice`` question for Kit-1 System One."""
    return SystemOneRequestQuestionsValue_Choice(
        instructions=instructions,
        criteria=dict(criteria),
    )


def Noul(
    *,
    instructions: typing.Optional[typing.Any] = None,  # noqa: UP045
    criteria: typing.Optional[typing.Union[NoulCriteria, typing.Mapping[str, typing.Any]]] = None,  # noqa: UP007, UP045
) -> SystemOneRequestQuestionsValue_Noul:
    """Build a binary probability ``noul`` question for Kit-1 System One."""
    norm_criteria = NoulCriteria(**criteria) if isinstance(criteria, typing.Mapping) else criteria
    return SystemOneRequestQuestionsValue_Noul(
        instructions=instructions,
        criteria=norm_criteria,
    )


def Score(
    *,
    criteria: typing.Sequence[typing.Any],
    instructions: typing.Optional[typing.Any] = None,  # noqa: UP045
) -> SystemOneRequestQuestionsValue_Score:
    """Build an ordered rubric ``score`` question for Kit-1 System One."""
    return SystemOneRequestQuestionsValue_Score(
        instructions=instructions,
        criteria=list(criteria),
    )


__all__ = ["Choice", "Noul", "Score"]
