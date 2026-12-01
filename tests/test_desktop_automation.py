import ctypes

import pytest

from cherry.core.models import ScreenPermission
from cherry.core.observation import Rect, UiElement
from cherry.desktop.automation import Input
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.runtime.desktop_tools import desktop_tool_definitions, run_desktop_tool


def test_windows_input_structure_has_native_union_size() -> None:
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(Input) == expected_size


def test_never_permission_offers_no_screen_actions() -> None:
    names = {tool.name for tool in desktop_tool_definitions(ScreenPermission.NEVER)}

    assert names == {"desktop_list_windows", "desktop_wait", "desktop_look_at_window"}


def test_screenshot_pixels_are_scaled_to_screen_coordinates() -> None:
    desktop = FakeDesktop()
    observation = desktop.observe()

    run_desktop_tool(desktop, "desktop_click", {"x": 200, "y": 150}, observation)

    # 400x300 screenshot of an 800x600 window whose top-left is (100, 50).
    assert desktop.actions == [("click", 500, 350, "left", 1)]


def test_element_ids_aim_at_the_accessibility_bounds() -> None:
    element = UiElement("e1", "Button", "New", Rect(200, 100, 260, 140))
    desktop = FakeDesktop([fake_observation(elements=(element,))])
    observation = desktop.observe()

    run_desktop_tool(desktop, "desktop_click", {"element_id": "e1"}, observation)

    assert desktop.actions == [("click", 230, 120, "left", 1)]
    assert "(65, 35)" in observation.describe()


@pytest.mark.parametrize("arguments", [{"x": 400, "y": 10}, {"element_id": "e9"}, {}])
def test_unresolvable_targets_never_click(arguments: dict) -> None:
    desktop = FakeDesktop()
    observation = desktop.observe()

    with pytest.raises(ValueError):
        run_desktop_tool(desktop, "desktop_click", arguments, observation)

    assert desktop.actions == []


def test_input_is_refused_after_the_user_switches_windows() -> None:
    desktop = FakeDesktop()
    observation = desktop.observe()
    desktop.foreground = 999

    with pytest.raises(RuntimeError, match="active window changed"):
        run_desktop_tool(desktop, "desktop_type_text", {"text": "secret"}, observation)

    assert desktop.actions == []


def test_activate_window_rejects_unlisted_handles() -> None:
    desktop = FakeDesktop()

    with pytest.raises(ValueError, match="current window list"):
        run_desktop_tool(
            desktop, "desktop_activate_window", {"window_handle": 42}, desktop.observe()
        )

    assert desktop.actions == []
