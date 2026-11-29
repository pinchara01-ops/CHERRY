import asyncio
import ctypes

from cherry.desktop.automation import DesktopToolExecutor, Input, desktop_tool_definitions


def test_windows_input_structure_has_native_union_size() -> None:
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(Input) == expected_size


def test_desktop_tools_are_namespaced_and_bounded() -> None:
    tools = desktop_tool_definitions()
    assert len(tools) == 7
    assert all(tool.name.startswith("desktop_") for tool in tools)


def test_guide_pointer_moves_the_real_cursor_without_clicking() -> None:
    calls: list[tuple] = []

    class FakeAutomation:
        def move_cursor(self, x: int, y: int) -> None:
            calls.append(("move", x, y))

        def guide_callback(self, x: int, y: int, label: str) -> None:
            calls.append(("label", x, y, label))

    tool = next(tool for tool in desktop_tool_definitions() if tool.name == "desktop_guide_pointer")
    executor = DesktopToolExecutor(FakeAutomation())

    asyncio.run(executor.execute(tool, {"x": 320, "y": 240, "label": "Open settings"}))

    assert calls == [
        ("move", 320, 240),
        ("label", 320, 240, "Open settings"),
    ]
