import asyncio
import ctypes

from cherry.desktop.automation import DesktopToolExecutor, Input, desktop_tool_definitions
from cherry.desktop.windows import ActiveWindow


def test_windows_input_structure_has_native_union_size() -> None:
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(Input) == expected_size


def test_desktop_tools_are_namespaced_and_bounded() -> None:
    tools = desktop_tool_definitions()
    assert len(tools) == 9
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


def test_activate_window_is_limited_to_a_fresh_visible_window_catalog() -> None:
    calls: list[tuple] = []

    class FakeAutomation:
        def activate_window(self, handle: int) -> None:
            calls.append(("activate", handle))

    visible = ActiveWindow(42, "DaVinci Resolve - digicam", 9, "C:/Resolve.exe")
    tool = next(
        tool
        for tool in desktop_tool_definitions()
        if tool.name == "desktop_activate_window"
    )
    executor = DesktopToolExecutor(FakeAutomation(), window_provider=lambda: [visible])

    output = asyncio.run(executor.execute(tool, {"window_handle": 42}))

    assert calls == [("activate", 42)]
    assert '"title": "DaVinci Resolve - digicam"' in output


def test_activate_window_rejects_stale_or_unlisted_handles() -> None:
    class FakeAutomation:
        def activate_window(self, _handle: int) -> None:
            raise AssertionError("must not activate an unlisted window")

    tool = next(
        tool
        for tool in desktop_tool_definitions()
        if tool.name == "desktop_activate_window"
    )
    executor = DesktopToolExecutor(FakeAutomation(), window_provider=lambda: [])

    try:
        asyncio.run(executor.execute(tool, {"window_handle": 99}))
    except ValueError as error:
        assert "visible window catalog" in str(error)
    else:
        raise AssertionError("expected a stale handle to be rejected")
