"""System-1 to System-2 cascade helpers for Pav Kit-1 (``POST /v1/systemone``).

Kept across SDK regenerations by ``sdks/generate.py``. Uses Python 3.9-compatible
``typing.Optional`` / ``typing.Union`` annotations so ``typing.get_type_hints`` works
on Python 3.9+.
"""

from __future__ import annotations

import inspect
import typing
from dataclasses import dataclass

if typing.TYPE_CHECKING:
    from .types.system_one_response import SystemOneResponse

ConformalLevel = typing.Literal["95", "99"]

# Fallback split-conformal top-1 probability thresholds (used only when an answer omits
# server-computed ``auto_accept_95`` / ``auto_accept_99`` flags).
CONFORMAL_TAUS: typing.Dict[str, typing.Dict[str, float]] = {
    "kit-1": {"95": 0.80369, "99": 0.97375},
    "kit-1-duo": {"95": 0.72691, "99": 0.95777},
}

_UNSET: typing.Any = object()


def _get_field(obj: typing.Any, name: str, default: typing.Any = None) -> typing.Any:
    if isinstance(obj, typing.Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _top_probability(answer: typing.Any) -> float:
    ans_type = _get_field(answer, "type")
    if ans_type == "noul" or (
        ans_type is None and _get_field(answer, "noul") is not None
    ):
        p_true = float(_get_field(answer, "noul", 0.5))
        p_true = max(0.0, min(1.0, p_true))
        return max(p_true, 1.0 - p_true)
    probs = _get_field(answer, "probabilities")
    if isinstance(probs, typing.Mapping) and probs:
        return max(float(v) for v in probs.values())
    return 0.0


def _answer_confidence(answer: typing.Any) -> float:
    conf = _get_field(answer, "confidence")
    if conf is not None:
        return float(conf)
    ans_type = _get_field(answer, "type")
    if ans_type == "noul" or _get_field(answer, "noul") is not None:
        p_true = max(0.0, min(1.0, float(_get_field(answer, "noul", 0.5))))
        return abs(2.0 * p_true - 1.0)
    return _top_probability(answer)


def _normalize_level(
    level: typing.Optional[typing.Union[str, int]],
) -> typing.Optional[str]:
    if level is None:
        return None
    norm = str(level).strip()
    if norm not in ("95", "99"):
        raise ValueError(f"level must be '95', '99', or None; got {level!r}")
    return norm


def _validate_unit_interval(name: str, value: typing.Optional[float]) -> None:
    if value is not None and not (0.0 <= float(value) <= 1.0):
        raise ValueError(f"{name} must be between 0.0 and 1.0; got {value!r}")


def escalation_reasons(
    answer: typing.Any,
    *,
    level: typing.Optional[ConformalLevel] = "99",
    min_confidence: typing.Optional[float] = None,
    require_duo_agreement: bool = True,
    max_duo_jsd: typing.Optional[float] = None,
    max_duo_prob_diff: typing.Optional[float] = None,
    model: typing.Optional[str] = None,
) -> typing.Tuple[str, ...]:
    """Return the tuple of escalation reason codes for ``answer`` (empty means auto-accept)."""
    norm_level = _normalize_level(level)
    _validate_unit_interval("min_confidence", min_confidence)
    _validate_unit_interval("max_duo_jsd", max_duo_jsd)
    _validate_unit_interval("max_duo_prob_diff", max_duo_prob_diff)

    reasons: typing.List[str] = []

    if norm_level is not None:
        server_flag = _get_field(answer, f"auto_accept_{norm_level}")
        if server_flag is not None:
            if not bool(server_flag):
                reasons.append(f"below_conformal_{norm_level}")
        else:
            taus = CONFORMAL_TAUS.get(model or "kit-1", CONFORMAL_TAUS["kit-1"])
            if _top_probability(answer) < taus[norm_level]:
                reasons.append(f"below_conformal_{norm_level}")

    if min_confidence is not None and _answer_confidence(answer) < float(
        min_confidence
    ):
        reasons.append("below_min_confidence")

    duo = _get_field(answer, "duo")
    if duo is not None:
        models_agree = _get_field(duo, "models_agree")
        if require_duo_agreement and models_agree is False:
            reasons.append("duo_disagreement")
        jsd = _get_field(duo, "jsd")
        if (
            max_duo_jsd is not None
            and jsd is not None
            and float(jsd) > float(max_duo_jsd)
        ):
            reasons.append("duo_jsd_exceeded")
        max_prob_diff = _get_field(duo, "max_prob_diff")
        if (
            max_duo_prob_diff is not None
            and max_prob_diff is not None
            and float(max_prob_diff) > float(max_duo_prob_diff)
        ):
            reasons.append("duo_prob_diff_exceeded")

    return tuple(reasons)


def should_auto_accept(
    answer: typing.Any,
    *,
    level: typing.Optional[ConformalLevel] = "99",
    min_confidence: typing.Optional[float] = None,
    require_duo_agreement: bool = True,
    max_duo_jsd: typing.Optional[float] = None,
    max_duo_prob_diff: typing.Optional[float] = None,
    model: typing.Optional[str] = None,
) -> bool:
    """Return ``True`` when a Kit-1 ``Choice``, ``Noul``, or ``Score`` answer passes auto-accept.

    Uses server-returned ``auto_accept_95`` / ``auto_accept_99`` conformal flags when present,
    falling back to the model's locked top-class probability threshold when omitted. When
    ``kit-1-duo`` signals are present on ``answer.duo``, optionally requires cross-model
    agreement and/or bounded Jensen-Shannon divergence (``max_duo_jsd``) and max probability
    difference (``max_duo_prob_diff``).
    """
    return not escalation_reasons(
        answer,
        level=level,
        min_confidence=min_confidence,
        require_duo_agreement=require_duo_agreement,
        max_duo_jsd=max_duo_jsd,
        max_duo_prob_diff=max_duo_prob_diff,
        model=model,
    )


@dataclass(frozen=True)
class CascadeDecision:
    """Per-question auto-accept vs. escalation routing decision."""

    question: str
    accepted: bool
    answer: typing.Any
    reasons: typing.Tuple[str, ...] = ()
    fallback_value: typing.Any = None


@dataclass(frozen=True)
class CascadeResult:
    """Partitioned Kit-1 auto-accept and System-2 escalation outcome."""

    response: SystemOneResponse
    accepted: typing.Dict[str, typing.Any]
    escalated: typing.Dict[str, typing.Any]
    escalation_reasons: typing.Dict[str, typing.Tuple[str, ...]]
    decisions: typing.Dict[str, CascadeDecision]
    fallback_result: typing.Any = None

    @property
    def total_count(self) -> int:
        return len(self.decisions)

    @property
    def accepted_count(self) -> int:
        return len(self.accepted)

    @property
    def escalated_count(self) -> int:
        return len(self.escalated)

    @property
    def auto_accept_rate(self) -> float:
        if not self.decisions:
            return 0.0
        return len(self.accepted) / len(self.decisions)

    @property
    def needs_escalation(self) -> bool:
        return bool(self.escalated)

    @property
    def escalated_questions(self) -> typing.List[str]:
        return list(self.escalated.keys())


def _is_response(obj: typing.Any) -> bool:
    return (
        hasattr(obj, "answers")
        and hasattr(obj, "model")
        and not hasattr(obj, "system_one")
    )


def _partition_response(
    response: SystemOneResponse,
    *,
    level: typing.Optional[ConformalLevel],
    min_confidence: typing.Optional[float],
    require_duo_agreement: bool,
    max_duo_jsd: typing.Optional[float],
    max_duo_prob_diff: typing.Optional[float],
) -> typing.Tuple[
    typing.Dict[str, typing.Any],
    typing.Dict[str, typing.Any],
    typing.Dict[str, typing.Tuple[str, ...]],
]:
    accepted: typing.Dict[str, typing.Any] = {}
    escalated: typing.Dict[str, typing.Any] = {}
    reasons_by_q: typing.Dict[str, typing.Tuple[str, ...]] = {}
    model_name = getattr(response, "model", None)
    for q_name, ans in response.answers.items():
        reasons = escalation_reasons(
            ans,
            level=level,
            min_confidence=min_confidence,
            require_duo_agreement=require_duo_agreement,
            max_duo_jsd=max_duo_jsd,
            max_duo_prob_diff=max_duo_prob_diff,
            model=model_name,
        )
        if not reasons:
            accepted[q_name] = ans
        else:
            escalated[q_name] = ans
            reasons_by_q[q_name] = reasons
    return accepted, escalated, reasons_by_q


def _build_escalated_payload(
    escalated: typing.Mapping[str, typing.Any],
    questions: typing.Optional[typing.Mapping[str, typing.Any]],
) -> typing.Dict[str, typing.Any]:
    if questions is not None:
        return {k: questions[k] if k in questions else v for k, v in escalated.items()}
    return dict(escalated)


def _finalize_result(
    response: SystemOneResponse,
    accepted: typing.Dict[str, typing.Any],
    escalated: typing.Dict[str, typing.Any],
    reasons_by_q: typing.Dict[str, typing.Tuple[str, ...]],
    fallback_result: typing.Any,
) -> CascadeResult:
    fb_map = fallback_result if isinstance(fallback_result, typing.Mapping) else None
    decisions: typing.Dict[str, CascadeDecision] = {}
    for q_name, ans in response.answers.items():
        is_accepted = q_name in accepted
        decisions[q_name] = CascadeDecision(
            question=q_name,
            accepted=is_accepted,
            answer=ans,
            reasons=() if is_accepted else reasons_by_q[q_name],
            fallback_value=fb_map[q_name]
            if (not is_accepted and fb_map is not None and q_name in fb_map)
            else None,
        )
    return CascadeResult(
        response=response,
        accepted=accepted,
        escalated=escalated,
        escalation_reasons=reasons_by_q,
        decisions=decisions,
        fallback_result=fallback_result,
    )


def cascade(
    target: typing.Any,
    state: typing.Any = _UNSET,
    questions: typing.Optional[typing.Mapping[str, typing.Any]] = None,
    *,
    model: typing.Optional[str] = None,
    request_options: typing.Optional[typing.Any] = None,
    level: typing.Optional[ConformalLevel] = "99",
    min_confidence: typing.Optional[float] = None,
    require_duo_agreement: bool = True,
    max_duo_jsd: typing.Optional[float] = None,
    max_duo_prob_diff: typing.Optional[float] = None,
    fallback: typing.Optional[
        typing.Callable[
            [typing.Any, typing.Dict[str, typing.Any], SystemOneResponse], typing.Any
        ]
    ] = None,
) -> CascadeResult:
    """Partition Kit-1 answers into auto-accepted vs. escalated, optionally running ``fallback``.

    ``target`` may be either an existing :class:`SystemOneResponse` or a :class:`Pav` client
    (in which case ``state`` and ``questions`` are required and ``target.system_one(...)`` is
    invoked automatically).

    When ``fallback`` is provided and at least one question escalates, ``fallback`` is called
    as ``fallback(state, escalated_questions, kit1_response)``. When ``questions`` was supplied,
    ``escalated_questions`` maps escalated question names to their original question specs;
    otherwise it maps escalated question names to their Kit-1 answers.
    """
    if _is_response(target):
        response: SystemOneResponse = target
        state_arg = None if state is _UNSET else state
    else:
        if state is _UNSET or not questions:
            raise ValueError(
                "cascade() requires `state` and non-empty `questions` when given a client"
            )
        state_arg = state
        response = target.system_one(
            state,
            questions,
            model=model,
            request_options=request_options,
        )

    accepted, escalated, reasons_by_q = _partition_response(
        response,
        level=level,
        min_confidence=min_confidence,
        require_duo_agreement=require_duo_agreement,
        max_duo_jsd=max_duo_jsd,
        max_duo_prob_diff=max_duo_prob_diff,
    )

    fallback_result: typing.Any = None
    if fallback is not None and escalated:
        escalated_payload = _build_escalated_payload(escalated, questions)
        fallback_result = fallback(state_arg, escalated_payload, response)

    return _finalize_result(
        response, accepted, escalated, reasons_by_q, fallback_result
    )


async def async_cascade(
    target: typing.Any,
    state: typing.Any = _UNSET,
    questions: typing.Optional[typing.Mapping[str, typing.Any]] = None,
    *,
    model: typing.Optional[str] = None,
    request_options: typing.Optional[typing.Any] = None,
    level: typing.Optional[ConformalLevel] = "99",
    min_confidence: typing.Optional[float] = None,
    require_duo_agreement: bool = True,
    max_duo_jsd: typing.Optional[float] = None,
    max_duo_prob_diff: typing.Optional[float] = None,
    fallback: typing.Optional[
        typing.Callable[
            [typing.Any, typing.Dict[str, typing.Any], SystemOneResponse], typing.Any
        ]
    ] = None,
) -> CascadeResult:
    """Async counterpart to :func:`cascade`.

    Accepts either an :class:`AsyncPav` client (awaited via ``await target.system_one(...)``)
    or an existing :class:`SystemOneResponse`. ``fallback`` may be either an async or sync
    callable taking ``(state, escalated_questions, kit1_response)``.
    """
    if _is_response(target):
        response: SystemOneResponse = target
        state_arg = None if state is _UNSET else state
    else:
        if state is _UNSET or not questions:
            raise ValueError(
                "async_cascade() requires `state` and non-empty `questions` when given a client"
            )
        state_arg = state
        maybe_resp = target.system_one(
            state,
            questions,
            model=model,
            request_options=request_options,
        )
        response = await maybe_resp if inspect.isawaitable(maybe_resp) else maybe_resp

    accepted, escalated, reasons_by_q = _partition_response(
        response,
        level=level,
        min_confidence=min_confidence,
        require_duo_agreement=require_duo_agreement,
        max_duo_jsd=max_duo_jsd,
        max_duo_prob_diff=max_duo_prob_diff,
    )

    fallback_result: typing.Any = None
    if fallback is not None and escalated:
        escalated_payload = _build_escalated_payload(escalated, questions)
        maybe_fb = fallback(state_arg, escalated_payload, response)
        fallback_result = await maybe_fb if inspect.isawaitable(maybe_fb) else maybe_fb

    return _finalize_result(
        response, accepted, escalated, reasons_by_q, fallback_result
    )


__all__ = [
    "CONFORMAL_TAUS",
    "CascadeDecision",
    "CascadeResult",
    "ConformalLevel",
    "async_cascade",
    "cascade",
    "escalation_reasons",
    "should_auto_accept",
]
