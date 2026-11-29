"""Spot screen actions that need their own yes: deleting, sending, spending.

This is the host's judgement. The model may mark an action as risky, but it can
never mark one as safe. Matching is by English control names, keys and the kind
of application, so it narrows the risk rather than removing it.
"""

import re
from dataclasses import dataclass
from typing import Any

from cherry.core.models import ToolRisk
from cherry.core.observation import Observation, UiElement

DELETE_WORDS = re.compile(
    r"\b(delete|remove|erase|discard|destroy|uninstall|permanently|overwrite|wipe|shred|"
    r"reset|empty (recycle bin|trash|folder)|format (disk|drive)|replace (the )?(file|files)|"
    r"clear (all|history|data)|move to (trash|bin|recycle bin))\b",
    re.IGNORECASE,
)
SEND_WORDS = re.compile(
    r"\b(send|post|publish|submit|share|tweet|buy|pay|purchase|place order|checkout|"
    r"check out|transfer|sign out|log out)\b",
    re.IGNORECASE,
)
# Their names are the user's own content (file names, rows), and clicking only selects.
CONTENT_ROLES = {"ListItem", "TreeItem", "DataItem", "Edit", "Header"}
AGREE_NAMES = {"yes", "ok", "okay", "continue", "confirm"}
TERMINALS = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "conhost.exe",
    "wt.exe",
    "bash.exe",
}
MESSENGERS = ("whatsapp", "slack", "discord", "teams", "outlook", "telegram", "gmail")

DECLARED = {
    "deletes": (ToolRisk.DESTRUCTIVE, "CHERRY expects this to delete or overwrite something."),
    "sends_or_spends": (ToolRisk.EXTERNAL, "CHERRY expects this to send or spend something."),
}


@dataclass(frozen=True, slots=True)
class Sensitivity:
    risk: ToolRisk
    reason: str


def _delete(reason: str) -> Sensitivity:
    return Sensitivity(ToolRisk.DESTRUCTIVE, reason)


def _send(reason: str) -> Sensitivity:
    return Sensitivity(ToolRisk.EXTERNAL, reason)


def target_element(arguments: dict[str, Any], observation: Observation) -> UiElement | None:
    """The control a click would land on, whether named by id or by pixels."""

    try:
        element_id = arguments.get("element_id")
        if element_id:
            return observation.element(element_id)
        x, y = observation.to_screen(int(arguments["x"]), int(arguments["y"]))
    except (KeyError, TypeError, ValueError):
        return None
    under = [
        element
        for element in observation.elements
        if element.bounds.left <= x < element.bounds.right
        and element.bounds.top <= y < element.bounds.bottom
    ]
    return min(under, key=lambda item: item.bounds.width * item.bounds.height, default=None)


def _click(arguments: dict[str, Any], observation: Observation) -> Sensitivity | None:
    element = target_element(arguments, observation)
    if not element or element.role in CONTENT_ROLES:
        return None
    if DELETE_WORDS.search(element.name):
        return _delete(f"The control is named {element.name!r}.")
    if SEND_WORDS.search(element.name):
        return _send(f"The control is named {element.name!r}.")
    if element.name.strip().casefold() in AGREE_NAMES and DELETE_WORDS.search(observation.title):
        return _delete(f"This agrees to the {observation.title!r} dialog.")
    return None


def _submits(observation: Observation) -> Sensitivity | None:
    """What pressing Enter would set off in this window."""

    if observation.application.casefold() in TERMINALS:
        return _delete("Enter runs a command in a terminal.")
    where = f"{observation.application} {observation.title}".casefold()
    if any(name in where for name in MESSENGERS):
        return _send("Enter may send a message here.")
    if DELETE_WORDS.search(observation.title):
        return _delete(f"Enter may confirm the {observation.title!r} dialog.")
    return None


def assess(
    tool_name: str, arguments: dict[str, Any], observation: Observation
) -> Sensitivity | None:
    found = None
    if tool_name == "desktop_click":
        found = _click(arguments, observation)
    elif tool_name == "desktop_press_keys":
        keys = {str(key).casefold() for key in arguments.get("keys", [])}
        if "delete" in keys:
            found = _delete("The Delete key removes whatever is selected.")
        elif {"ctrl", "enter"} <= keys:
            found = _send("Ctrl+Enter usually sends.")
        elif "enter" in keys:
            found = _submits(observation)
    elif tool_name == "desktop_type_text":
        text = str(arguments.get("text", ""))
        if "\n" in text or "\r" in text:
            found = _submits(observation)
    else:
        return None
    return found or (
        Sensitivity(*DECLARED[arguments["effect"]])
        if arguments.get("effect") in DECLARED
        else None
    )


def signature(tool_name: str, arguments: dict[str, Any], observation: Observation) -> tuple:
    """Identifies one exact action, so a single approval cannot cover a different one."""

    if tool_name == "desktop_click":
        element = target_element(arguments, observation)
        target: tuple = (
            (element.role, element.name, element.bounds)
            if element
            else (arguments.get("x"), arguments.get("y"))
        )
        target += (arguments.get("button", "left"), arguments.get("count", 1))
    elif tool_name == "desktop_press_keys":
        target = tuple(str(key).casefold() for key in arguments.get("keys", []))
    else:
        target = (arguments.get("text"),)
    return (observation.window_handle, observation.title, tool_name, target)


def unchanged(
    tool_name: str,
    arguments: dict[str, Any],
    before: Observation,
    after: Observation,
) -> bool:
    """Whether the approved action would still do what the user was shown."""

    if (before.window_handle, before.title) != (after.window_handle, after.title):
        return False
    if tool_name != "desktop_click":
        return True
    element = target_element(arguments, before)
    if not element:
        return before.image is not None and before.image == after.image
    return target_element(arguments, after) == element
