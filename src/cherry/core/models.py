from enum import StrEnum


class ScreenPermission(StrEnum):
    """The one user setting that replaces the old interaction modes."""

    ASK = "ask"
    NEVER = "never"


class ToolRisk(StrEnum):
    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"
    DESTRUCTIVE = "destructive"
    ARBITRARY_CODE = "arbitrary_code"


class PolicyDecision(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"
