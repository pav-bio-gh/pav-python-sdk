"""Pure-code unit tests for Kit-1 conformal auto-accept, Duo signals, and cascade routing."""

from __future__ import annotations

import asyncio
import math
import typing

import pytest
from pav_bio import (
    CascadeDecision,
    CascadeResult,
    Choice,
    DuoSignals,
    Noul,
    Score,
    SystemOneResponse,
    async_cascade,
    cascade,
    escalation_reasons,
    should_auto_accept,
)
from pav_bio.triage import CONFORMAL_TAUS


def _make_duo_response() -> SystemOneResponse:
    return SystemOneResponse.model_validate(
        {
            "model": "kit-1-duo",
            "answers": {
                "program_status": {
                    "type": "choice",
                    "choice": "discontinued",
                    "confidence": 0.96,
                    "probabilities": {"active": 0.02, "discontinued": 0.98},
                    "auto_accept_95": True,
                    "auto_accept_99": True,
                    "duo": {"models_agree": True, "jsd": 0.002, "max_prob_diff": 0.02},
                },
                "safety_hold": {
                    "type": "noul",
                    "noul": 0.01,
                    "auto_accept_95": True,
                    "auto_accept_99": True,
                    "duo": {"models_agree": False, "jsd": 0.21, "max_prob_diff": 0.52},
                },
                "efficacy_signal": {
                    "type": "score",
                    "score": 1.15,
                    "confidence": 0.42,
                    "legend": {"0": "Low", "1": "Moderate", "2": "High"},
                    "probabilities": {"0": 0.15, "1": 0.55, "2": 0.30},
                    "auto_accept_95": False,
                    "auto_accept_99": False,
                    "duo": {"models_agree": True, "jsd": 0.03, "max_prob_diff": 0.08},
                },
            },
            "usage": {"input_tokens": 310, "output_tokens": 3},
        }
    )


def _make_kit1_response(*, omit_conformal: bool = False) -> SystemOneResponse:
    status_ans: dict[str, typing.Any] = {
        "type": "choice",
        "choice": "discontinued",
        "confidence": 0.96,
        "probabilities": {"active": 0.02, "discontinued": 0.98},
    }
    noul_ans: dict[str, typing.Any] = {
        "type": "noul",
        "noul": 0.12,  # p_false = 0.88 -> >= tau_95 (0.80369), < tau_99 (0.97375)
    }
    score_ans: dict[str, typing.Any] = {
        "type": "score",
        "score": 0.0,
        "confidence": 1.0,
        "legend": {"0": "Only"},
        "probabilities": {"0": 1.0},
    }
    if not omit_conformal:
        status_ans.update({"auto_accept_95": True, "auto_accept_99": True})
        noul_ans.update({"auto_accept_95": True, "auto_accept_99": False})
        score_ans.update({"auto_accept_95": True, "auto_accept_99": True})
    return SystemOneResponse.model_validate(
        {
            "model": "kit-1",
            "answers": {
                "program_status": status_ans,
                "safety_hold": noul_ans,
                "single_level": score_ans,
            },
            "usage": {"input_tokens": 120, "output_tokens": 3},
        }
    )


def test_public_exports_and_type_hints_resolve() -> None:
    assert CONFORMAL_TAUS["kit-1"] == {"95": 0.80369, "99": 0.97375}
    assert CONFORMAL_TAUS["kit-1-duo"] == {"95": 0.72691, "99": 0.95777}
    assert typing.get_type_hints(should_auto_accept)["return"] is bool
    assert typing.get_type_hints(escalation_reasons)
    assert (
        DuoSignals(models_agree=True, jsd=0.01, max_prob_diff=0.02).models_agree is True
    )


def test_should_auto_accept_server_flags_and_duo_gates() -> None:
    resp = _make_duo_response()
    status = resp.choices["program_status"]
    safety = resp.nouls["safety_hold"]
    efficacy = resp.scores["efficacy_signal"]

    # High confidence + Duo agrees -> accepted at 99%
    assert should_auto_accept(status, level="99") is True
    assert (
        should_auto_accept(status, level="99", max_duo_jsd=0.01, max_duo_prob_diff=0.05)
        is True
    )
    assert should_auto_accept(status, level="99", max_duo_jsd=0.001) is False
    assert escalation_reasons(status, level="99", max_duo_jsd=0.001) == (
        "duo_jsd_exceeded",
    )

    # High conformal score, but Duo models disagreed -> escalated by default
    assert should_auto_accept(safety, level="99") is False
    assert escalation_reasons(safety, level="99") == ("duo_disagreement",)
    assert escalation_reasons(
        safety, level="99", max_duo_jsd=0.05, max_duo_prob_diff=0.20
    ) == ("duo_disagreement", "duo_jsd_exceeded", "duo_prob_diff_exceeded")
    # Disabling duo agreement requirement allows conformal flag to accept it
    assert should_auto_accept(safety, level="99", require_duo_agreement=False) is True

    # Below conformal 95% and 99%
    assert should_auto_accept(efficacy, level="95") is False
    assert escalation_reasons(efficacy, level="95", min_confidence=0.6) == (
        "below_conformal_95",
        "below_min_confidence",
    )
    # Disabling conformal level lets min_confidence/duo checks decide alone
    assert (
        should_auto_accept(efficacy, level=None, min_confidence=0.40, max_duo_jsd=0.05)
        is True
    )


def test_should_auto_accept_fallback_when_server_omits_conformal_flags() -> None:
    legacy = _make_kit1_response(omit_conformal=True)
    assert legacy.choices["program_status"].auto_accept_99 is None
    assert legacy.choices["program_status"].duo is None

    # kit-1 fallback uses tau_95=0.80369, tau_99=0.97375; duo=None never triggers duo_disagreement
    assert (
        should_auto_accept(legacy.choices["program_status"], level="99", model="kit-1")
        is True
    )
    assert (
        should_auto_accept(legacy.nouls["safety_hold"], level="95", model="kit-1")
        is True
    )
    assert (
        should_auto_accept(legacy.nouls["safety_hold"], level="99", model="kit-1")
        is False
    )
    assert (
        should_auto_accept(legacy.scores["single_level"], level="99", model="kit-1")
        is True
    )

    # Noul confidence uses abs(2*p - 1): noul=0.12 -> confidence=0.76
    assert (
        should_auto_accept(legacy.nouls["safety_hold"], level="95", min_confidence=0.75)
        is True
    )
    assert (
        should_auto_accept(legacy.nouls["safety_hold"], level="95", min_confidence=0.80)
        is False
    )

    # kit-1-duo fallback uses lower tau_95=0.72691 vs kit-1 tau_95=0.80369
    borderline = {"type": "noul", "noul": 0.75}
    assert should_auto_accept(borderline, level="95", model="kit-1") is False
    assert should_auto_accept(borderline, level="95", model="kit-1-duo") is True


def test_validation_errors_on_invalid_thresholds() -> None:
    ans = _make_kit1_response().choices["program_status"]
    with pytest.raises(ValueError, match="level"):
        should_auto_accept(ans, level="90")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="min_confidence"):
        should_auto_accept(ans, min_confidence=1.2)
    with pytest.raises(ValueError, match="max_duo_jsd"):
        should_auto_accept(ans, max_duo_jsd=-0.1)
    with pytest.raises(ValueError, match="max_duo_prob_diff"):
        should_auto_accept(ans, max_duo_prob_diff=1.5)


def test_cascade_partitions_and_invokes_fallback_only_for_escalated() -> None:
    resp = _make_duo_response()
    state = {"drug": "EX-402", "excerpt": "Discontinued for futility in Phase 2b."}
    questions = {
        "program_status": Choice(
            criteria={"active": "Active", "discontinued": "Stopped"}
        ),
        "safety_hold": Noul(instructions="Stopped for safety?"),
        "efficacy_signal": Score(criteria=["Low", "Moderate", "High"]),
    }

    calls: list[tuple[typing.Any, dict[str, typing.Any], str]] = []

    def s2_fallback(
        st: typing.Any,
        escalated_qs: dict[str, typing.Any],
        kit1_resp: SystemOneResponse,
    ) -> dict[str, str]:
        calls.append((st, escalated_qs, kit1_resp.model))
        return {k: f"system2_review:{k}" for k in escalated_qs}

    result = cascade(
        resp,
        state=state,
        questions=questions,
        level="99",
        require_duo_agreement=True,
        fallback=s2_fallback,
    )

    assert isinstance(result, CascadeResult)
    assert set(result.accepted) == {"program_status"}
    assert set(result.escalated) == {"safety_hold", "efficacy_signal"}
    assert result.escalated_questions == ["safety_hold", "efficacy_signal"]
    assert result.total_count == 3
    assert result.accepted_count == 1
    assert result.escalated_count == 2
    assert math.isclose(result.auto_accept_rate, 1 / 3, abs_tol=1e-9)
    assert result.needs_escalation is True
    assert result.escalation_reasons == {
        "safety_hold": ("duo_disagreement",),
        "efficacy_signal": ("below_conformal_99",),
    }
    assert result.decisions["program_status"] == CascadeDecision(
        question="program_status",
        accepted=True,
        answer=resp.answers["program_status"],
        reasons=(),
        fallback_value=None,
    )
    assert (
        result.decisions["safety_hold"].fallback_value == "system2_review:safety_hold"
    )
    assert (
        result.decisions["efficacy_signal"].fallback_value
        == "system2_review:efficacy_signal"
    )
    assert result.fallback_result == {
        "safety_hold": "system2_review:safety_hold",
        "efficacy_signal": "system2_review:efficacy_signal",
    }

    # Fallback received original question specs ONLY for the 2 escalated questions
    assert len(calls) == 1
    assert calls[0][0] == state
    assert set(calls[0][1]) == {"safety_hold", "efficacy_signal"}
    assert calls[0][1]["safety_hold"] is questions["safety_hold"]
    assert calls[0][2] == "kit-1-duo"


def test_cascade_skips_fallback_when_all_auto_accepted_and_response_methods() -> None:
    resp = _make_kit1_response()
    called = False

    def should_not_run(*_args: typing.Any) -> str:
        nonlocal called
        called = True
        return "unexpected"

    # At level="95", all 3 answers in _make_kit1_response() pass auto-accept
    res95 = resp.cascade(level="95", fallback=should_not_run)
    assert called is False
    assert res95.needs_escalation is False
    assert res95.escalated_count == 0
    assert res95.auto_accept_rate == 1.0
    assert res95.fallback_result is None

    # Response convenience filters match cascade partitioning
    assert set(resp.auto_accepted(level="99")) == {"program_status", "single_level"}
    assert set(resp.escalated(level="99")) == {"safety_hold"}

    # Non-mapping fallback return value when questions omitted passes escalated answers dict
    seen_keys: list[str] = []

    def scalar_fallback(
        st: typing.Any,
        escalated_answers: dict[str, typing.Any],
        _kit1_resp: SystemOneResponse,
    ) -> str:
        assert st is None
        seen_keys.extend(escalated_answers.keys())
        return "queued_for_human_review"

    res99 = cascade(resp, level="99", fallback=scalar_fallback)
    assert seen_keys == ["safety_hold"]
    assert res99.fallback_result == "queued_for_human_review"
    assert res99.decisions["safety_hold"].fallback_value is None


def test_sync_and_async_cascade_client_dispatch() -> None:
    resp = _make_duo_response()
    questions = {
        "program_status": Choice(
            criteria={"active": "Active", "discontinued": "Stopped"}
        ),
        "safety_hold": Noul(instructions="Stopped for safety?"),
        "efficacy_signal": Score(criteria=["Low", "Moderate", "High"]),
    }

    class _SyncRunner:
        def __init__(self) -> None:
            self.seen: list[tuple[typing.Any, typing.Any, typing.Optional[str]]] = []

        def system_one(
            self,
            state: typing.Any,
            qs: typing.Mapping[str, typing.Any],
            *,
            model: typing.Optional[str] = None,
            request_options: typing.Optional[typing.Any] = None,
        ) -> SystemOneResponse:
            self.seen.append((state, qs, model))
            return resp

    class _AsyncRunner:
        async def system_one(
            self,
            state: typing.Any,
            qs: typing.Mapping[str, typing.Any],
            *,
            model: typing.Optional[str] = None,
            request_options: typing.Optional[typing.Any] = None,
        ) -> SystemOneResponse:
            return resp

    sync_runner = _SyncRunner()
    # Empty string state is valid (sentinel distinguishes omitted from "")
    sync_res = cascade(sync_runner, "", questions, model="kit-1-duo", level="99")
    assert sync_runner.seen[0][0] == ""
    assert sync_runner.seen[0][2] == "kit-1-duo"
    assert sync_res.escalated_count == 2

    with pytest.raises(ValueError, match="requires `state`"):
        cascade(sync_runner)

    async def _run_async() -> tuple[CascadeResult, CascadeResult]:
        async def async_fb(
            st: typing.Any,
            esc_qs: dict[str, typing.Any],
            _r: SystemOneResponse,
        ) -> dict[str, str]:
            await asyncio.sleep(0)
            return {k: f"async:{st}:{k}" for k in esc_qs}

        r1 = await async_cascade(
            _AsyncRunner(),
            "doc-1",
            questions,
            model="kit-1-duo",
            level="99",
            fallback=async_fb,
        )
        # Also supports an already-fetched SystemOneResponse + sync fallback
        r2 = await async_cascade(
            resp,
            state="doc-2",
            level="99",
            fallback=lambda st, esc, _r: f"sync:{st}:{len(esc)}",
        )
        return r1, r2

    r1, r2 = asyncio.run(_run_async())
    assert r1.decisions["safety_hold"].fallback_value == "async:doc-1:safety_hold"
    assert r2.fallback_result == "sync:doc-2:2"
