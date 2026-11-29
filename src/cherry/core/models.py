from enum import StrEnum


class InteractionMode(StrEnum):
    AUTO = "auto"
    EXPLAIN = "explain"
    GUIDE = "guide"
    ACT = "act"


class ToolRisk(StrEnum):
    READ = "read"
    GUIDE = "guide"
    WRITE = "write"
    EXTERNAL = "external"
    DESTRUCTIVE = "destructive"
    ARBITRARY_CODE = "arbitrary_code"


class PolicyDecision(StrEnum):
    ALLOW = "allow"
    REQUIRE_GUIDE_MODE = "require_guide_mode"
    REQUIRE_ACT_MODE = "require_act_mode"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"

