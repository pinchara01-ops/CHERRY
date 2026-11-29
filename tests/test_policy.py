import pytest

from cherry.core.models import InteractionMode, PolicyDecision, ToolRisk
from cherry.core.policy import ToolPolicyContext, evaluate_tool_policy


@pytest.mark.parametrize("mode", list(InteractionMode))
def test_read_tools_are_allowed_in_every_mode(mode: InteractionMode) -> None:
    decision = evaluate_tool_policy(ToolPolicyContext(mode=mode, risk=ToolRisk.READ))
    assert decision is PolicyDecision.ALLOW


def test_write_tool_requires_act_mode() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(mode=InteractionMode.GUIDE, risk=ToolRisk.WRITE, server_trusted=True)
    )
    assert decision is PolicyDecision.REQUIRE_ACT_MODE


def test_guide_tool_is_allowed_in_guide_mode() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(mode=InteractionMode.GUIDE, risk=ToolRisk.GUIDE)
    )
    assert decision is PolicyDecision.ALLOW


def test_guide_tool_is_blocked_in_explain_mode() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(mode=InteractionMode.EXPLAIN, risk=ToolRisk.GUIDE)
    )
    assert decision is PolicyDecision.REQUIRE_GUIDE_MODE


def test_untrusted_write_requires_approval() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(mode=InteractionMode.ACT, risk=ToolRisk.WRITE, server_trusted=False)
    )
    assert decision is PolicyDecision.REQUIRE_APPROVAL


def test_external_action_can_run_after_approval() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(
            mode=InteractionMode.ACT,
            risk=ToolRisk.EXTERNAL,
            approval_granted=True,
        )
    )
    assert decision is PolicyDecision.ALLOW


def test_arbitrary_code_starts_disabled() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(
            mode=InteractionMode.ACT,
            risk=ToolRisk.ARBITRARY_CODE,
            server_trusted=True,
            approval_granted=True,
        )
    )
    assert decision is PolicyDecision.DENY


def test_auto_mode_allows_the_model_to_choose_safe_desktop_risk() -> None:
    assert (
        evaluate_tool_policy(
            ToolPolicyContext(mode=InteractionMode.AUTO, risk=ToolRisk.GUIDE)
        )
        is PolicyDecision.ALLOW
    )
    assert (
        evaluate_tool_policy(
            ToolPolicyContext(
                mode=InteractionMode.AUTO,
                risk=ToolRisk.WRITE,
                server_trusted=True,
            )
        )
        is PolicyDecision.ALLOW
    )


def test_auto_mode_still_requires_approval_for_untrusted_writes() -> None:
    decision = evaluate_tool_policy(
        ToolPolicyContext(
            mode=InteractionMode.AUTO,
            risk=ToolRisk.WRITE,
            server_trusted=False,
        )
    )

    assert decision is PolicyDecision.REQUIRE_APPROVAL

