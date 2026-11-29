import pytest

from cherry.core.models import PolicyDecision, ScreenPermission, ToolRisk
from cherry.core.policy import ToolPolicyContext, evaluate_tool_policy


def decide(risk: ToolRisk, **context) -> PolicyDecision:
    return evaluate_tool_policy(ToolPolicyContext(risk=risk, **context))


@pytest.mark.parametrize("permission", list(ScreenPermission))
def test_reading_is_always_allowed(permission: ScreenPermission) -> None:
    decision = decide(ToolRisk.READ, screen_action=True, screen_permission=permission)

    assert decision is PolicyDecision.ALLOW


def test_screen_actions_need_consent_even_though_desktop_tools_are_trusted() -> None:
    decision = decide(ToolRisk.WRITE, server_trusted=True, screen_action=True)

    assert decision is PolicyDecision.REQUIRE_APPROVAL


def test_never_blocks_screen_actions_even_with_consent() -> None:
    decision = decide(
        ToolRisk.WRITE,
        screen_action=True,
        approval_granted=True,
        screen_permission=ScreenPermission.NEVER,
    )

    assert decision is PolicyDecision.DENY


def test_never_does_not_disable_trusted_connector_writes() -> None:
    decision = decide(
        ToolRisk.WRITE, server_trusted=True, screen_permission=ScreenPermission.NEVER
    )

    assert decision is PolicyDecision.ALLOW


def test_untrusted_connector_write_needs_approval() -> None:
    assert decide(ToolRisk.WRITE) is PolicyDecision.REQUIRE_APPROVAL


@pytest.mark.parametrize("risk", [ToolRisk.EXTERNAL, ToolRisk.DESTRUCTIVE])
def test_external_and_destructive_calls_need_approval_even_when_trusted(
    risk: ToolRisk,
) -> None:
    assert decide(risk, server_trusted=True) is PolicyDecision.REQUIRE_APPROVAL
    assert decide(risk, approval_granted=True) is PolicyDecision.ALLOW


def test_arbitrary_code_stays_disabled() -> None:
    decision = decide(ToolRisk.ARBITRARY_CODE, server_trusted=True, approval_granted=True)

    assert decision is PolicyDecision.DENY
