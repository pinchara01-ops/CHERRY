import ctypes

from cherry.desktop.automation import Input, desktop_tool_definitions


def test_windows_input_structure_has_native_union_size() -> None:
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(Input) == expected_size


def test_desktop_tools_are_namespaced_and_bounded() -> None:
    tools = desktop_tool_definitions()
    assert len(tools) == 7
    assert all(tool.name.startswith("desktop_") for tool in tools)
