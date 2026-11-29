from dataclasses import dataclass

from cherry.core.models import InteractionMode, PolicyDecision, ToolRisk


@dataclass(frozen=True, slots=True)
class ToolPolicyContext:
    mode: InteractionMode
    risk: ToolRisk
    server_trusted: bool = False
    approval_granted: bool = False


def evaluate_tool_policy(context: ToolPolicyContext) -> PolicyDecision:
    """Return CHERRY's host-side decision for a proposed tool call.

    MCP server descriptions are treated as capability metadata, never as permission.
    Permission remains a host concern so a server cannot mark its own destructive tool safe.
    """

    if context.risk is ToolRisk.ARBITRARY_CODE:
        return PolicyDecision.DENY

    if context.risk is ToolRisk.READ:
        return PolicyDecision.ALLOW

    if context.mode is InteractionMode.AUTO:
        if context.risk is ToolRisk.GUIDE:
            return PolicyDecision.ALLOW
        if context.risk in {ToolRisk.EXTERNAL, ToolRisk.DESTRUCTIVE}:
            return (
                PolicyDecision.ALLOW
                if context.approval_granted
                else PolicyDecision.REQUIRE_APPROVAL
            )
        if context.risk is ToolRisk.WRITE:
            if context.server_trusted or context.approval_granted:
                return PolicyDecision.ALLOW
            return PolicyDecision.REQUIRE_APPROVAL

    if context.risk is ToolRisk.GUIDE:
        if context.mode in {InteractionMode.GUIDE, InteractionMode.ACT}:
            return PolicyDecision.ALLOW
        return PolicyDecision.REQUIRE_GUIDE_MODE

    if context.mode is not InteractionMode.ACT:
        return PolicyDecision.REQUIRE_ACT_MODE

    if context.risk in {ToolRisk.EXTERNAL, ToolRisk.DESTRUCTIVE}:
        if context.approval_granted:
            return PolicyDecision.ALLOW
        return PolicyDecision.REQUIRE_APPROVAL

    if context.risk is ToolRisk.WRITE and not context.server_trusted:
        if context.approval_granted:
            return PolicyDecision.ALLOW
        return PolicyDecision.REQUIRE_APPROVAL

    return PolicyDecision.ALLOW

