"""Screen actions offered to the model, translated onto a DesktopEnvironment."""

import json
from typing import Any

from cherry.core.models import ScreenPermission, ToolRisk
from cherry.core.observation import Observation
from cherry.core.tools import ToolDefinition
from cherry.desktop.environment import DesktopEnvironment

SOURCE = "desktop"
WINDOWS_SOURCE = "windows"
LOOK = "desktop_look_at_window"
INPUT_TOOLS = {"desktop_click", "desktop_type_text", "desktop_press_keys"}
WINDOW_CHANGED = (
    "Nothing was done: the active window changed since the last observation. "
    "Look at the new observation before acting."
)


def _tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str],
    risk: ToolRisk = ToolRisk.WRITE,
) -> ToolDefinition:
    if risk is ToolRisk.WRITE:
        expect = {"type": "string", "description": "What should be visible after this action."}
        properties = {**properties, "expect": expect}
        if name in INPUT_TOOLS:
            properties["effect"] = {
                "type": "string",
                "enum": ["normal", "deletes", "sends_or_spends"],
                "description": "Say if this action deletes or overwrites, or sends, "
                "publishes or pays for something.",
            }
    return ToolDefinition(
        name=name,
        description=description,
        input_schema={
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
        risk=risk,
        source=SOURCE,
        trusted=True,
    )


def desktop_tool_definitions(permission: ScreenPermission) -> list[ToolDefinition]:
    tools = [
        _tool(
            "desktop_list_windows",
            "List visible application windows and their handles.",
            {},
            [],
            ToolRisk.READ,
        ),
        _tool(
            "desktop_wait",
            "Wait for a loading screen or animation, then observe again.",
            {"seconds": {"type": "number", "minimum": 0.5, "maximum": 10}},
            ["seconds"],
            ToolRisk.READ,
        ),
    ]
    # Looking at another window reveals more of the screen, so the user approves it.
    tools.append(
        ToolDefinition(
            name=LOOK,
            description="See another window without switching to it, to cross-reference it. "
            "Use a handle from desktop_list_windows.",
            input_schema={
                "type": "object",
                "properties": {"window_handle": {"type": "integer", "minimum": 1}},
                "required": ["window_handle"],
                "additionalProperties": False,
            },
            risk=ToolRisk.EXTERNAL,
            source=WINDOWS_SOURCE,
        )
    )
    if permission is ScreenPermission.NEVER:
        return tools
    return tools + [
        _tool(
            "desktop_activate_window",
            "Bring a window to the front using a handle from desktop_list_windows.",
            {"window_handle": {"type": "integer", "minimum": 1}},
            ["window_handle"],
        ),
        _tool(
            "desktop_click",
            "Click a control. Prefer element_id from the current observation; otherwise give "
            "x and y in screenshot pixels.",
            {
                "element_id": {"type": "string"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 3},
            },
            [],
        ),
        _tool(
            "desktop_type_text",
            "Type text into the focused control. Does not press Enter.",
            {"text": {"type": "string", "maxLength": 4000}},
            ["text"],
        ),
        _tool(
            "desktop_press_keys",
            "Press one key or shortcut, keys in press order, e.g. ['ctrl', 's'].",
            {
                "keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 4,
                }
            },
            ["keys"],
        ),
    ]


def resolve_position(
    observation: Observation,
    element_id: str | None,
    x: int | None,
    y: int | None,
) -> tuple[int, int]:
    """Aim with accessibility bounds when possible, screenshot pixels otherwise."""

    if element_id:
        return observation.element(element_id).bounds.center
    if x is None or y is None:
        raise ValueError("Give element_id, or both x and y.")
    return observation.to_screen(int(x), int(y))


def describe_action(name: str, arguments: dict[str, Any], observation: Observation) -> str:
    """Short human description, for memory, progress and the consent question."""

    if name == "desktop_click":
        element_id = arguments.get("element_id")
        if not element_id:
            return f"click at ({arguments.get('x')}, {arguments.get('y')})"
        try:
            element = observation.element(element_id)
        except ValueError:
            return f"click {element_id}"
        return f"click {element.role} {element.name!r}"
    if name == "desktop_type_text":
        return f"type {str(arguments.get('text', ''))[:60]!r}"
    if name == "desktop_press_keys":
        return f"press {'+'.join(map(str, arguments.get('keys', [])))}"
    if name == "desktop_activate_window":
        return "switch window"
    if name == LOOK:
        return "look at another window"
    return name


def run_desktop_tool(
    desktop: DesktopEnvironment,
    name: str,
    arguments: dict[str, Any],
    observation: Observation,
) -> str:
    if name == "desktop_list_windows":
        windows = [
            {
                "window_handle": window.handle,
                "application": window.executable_name,
                "title": window.title,
            }
            for window in desktop.list_windows()
        ]
        return json.dumps(windows, ensure_ascii=False)
    if name == "desktop_wait":
        desktop.settle(min(10.0, max(0.5, float(arguments["seconds"]))))
        return "Waited."
    if name == "desktop_activate_window":
        handle = int(arguments["window_handle"])
        if all(window.handle != handle for window in desktop.list_windows()):
            raise ValueError("That window handle is not in the current window list.")
        desktop.activate_window(handle)
        return "Window activation sent. Verify the result in the new observation."
    if name not in INPUT_TOOLS:
        raise ValueError(f"Unsupported desktop tool: {name}")
    if not desktop.ensure_foreground(observation.window_handle):
        raise RuntimeError(WINDOW_CHANGED)
    if name == "desktop_click":
        x, y = resolve_position(
            observation,
            arguments.get("element_id"),
            arguments.get("x"),
            arguments.get("y"),
        )
        desktop.click(x, y, str(arguments.get("button", "left")), int(arguments.get("count", 1)))
        return "Click sent. Verify the result in the new observation."
    if name == "desktop_type_text":
        desktop.type_text(str(arguments["text"]))
        return "Text sent. Verify the result in the new observation."
    desktop.press_keys([str(key) for key in arguments["keys"]])
    return "Keys sent. Verify the result in the new observation."
