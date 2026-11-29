from dataclasses import dataclass

from cherry.core.models import PolicyDecision, ScreenPermission, ToolRisk


@dataclass(frozen=True, slots=True)
class ToolPolicyContext:
    risk: ToolRisk
    server_trusted: bool = False
    approval_granted: bool = False
    screen_action: bool = False
    screen_permission: ScreenPermission = ScreenPermission.ASK


def evaluate_tool_policy(context: ToolPolicyContext) -> PolicyDecision:
    """Return CHERRY's host-side decision for a proposed tool call.

    MCP server descriptions are treated as capability metadata, never as permission.
    Permission remains a host concern so a server cannot mark its own destructive tool safe.
    Screen actions always need the user's consent, which the pipeline asks for once per task.
    """

    if context.risk is ToolRisk.ARBITRARY_CODE:
        return PolicyDecision.DENY
    if context.risk is ToolRisk.READ:
        return PolicyDecision.ALLOW
    if context.screen_action and context.screen_permission is ScreenPermission.NEVER:
        return PolicyDecision.DENY
    if context.approval_granted:
        return PolicyDecision.ALLOW
    trusted_write = context.risk is ToolRisk.WRITE and context.server_trusted
    if trusted_write and not context.screen_action:
        return PolicyDecision.ALLOW
    return PolicyDecision.REQUIRE_APPROVAL
