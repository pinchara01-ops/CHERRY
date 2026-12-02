import asyncio
import json
import urllib.error
import urllib.request

from PySide6.QtWidgets import QApplication

from cherry.desktop.fake import FakeDesktop
from cherry.integrations.registry import McpRegistry
from cherry.observability.dashboard import Dashboard
from cherry.observability.telemetry import Kind, Outcome, Telemetry
from cherry.providers.client import ModelTurn, ToolCall
from cherry.providers.registry import ProviderRegistry
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline
from cherry.sharing.room import StudyRoom
from cherry.ui.main_window import CherryMainWindow


class Clock:
    def __init__(self) -> None:
        self.now = 10_000.0

    def __call__(self) -> float:
        return self.now


def test_rates_errors_and_latency_are_counted() -> None:
    clock = Clock()
    telemetry = Telemetry(clock=clock)
    telemetry.record(Kind.REQUEST, "request", Outcome.ERROR, 900, "TimeoutError")
    clock.now += 120
    for milliseconds in (100, 200, 300, 400):
        telemetry.record(Kind.TOOL, "files_read", milliseconds=milliseconds)
    telemetry.record(Kind.ACTION, "note added")

    seen = telemetry.snapshot()

    assert seen["actions_last_minute"] == 5 and seen["requests_last_minute"] == 0
    assert seen["errors_last_hour"] == 1 and seen["actions_last_hour"] == 6
    assert seen["latency_ms"]["median"] == 300 and seen["latency_ms"]["p95"] == 900
    assert seen["latency_ms"]["request_median"] == 900
    assert sum(seen["actions"]) == 6 and sum(seen["errors"]) == 1
    assert seen["latency_ms"]["average"] == 380 and seen["latency_ms"]["request_average"] == 900
    assert seen["error_rate_hour"] == 16.7 and seen["error_rate_minute"] == 0.0
    assert seen["errors_last_minute"] == 0
    assert seen["events"][0]["name"] == "note added"
    clock.now += 7200
    assert telemetry.snapshot()["errors_last_hour"] == 0


def test_events_survive_a_restart_without_free_text(tmp_path) -> None:
    path = tmp_path / "events.jsonl"
    telemetry = Telemetry(path)
    telemetry.record(Kind.TOOL, "mcp_x<script>\nname", error="Bad: C:\\secret\\key")
    path.write_text(path.read_text(encoding="utf-8") + "{half", encoding="utf-8")

    event = Telemetry(path).snapshot()["events"][0]

    assert "<" not in event["name"] and "\n" not in event["name"]
    assert "\\" not in event["error"] and len(event["error"]) <= 40


def fetch(url: str, host: str | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def test_five_actions_show_on_the_dashboard_at_once() -> None:
    telemetry = Telemetry()
    dashboard = Dashboard(telemetry, port=0)
    link = dashboard.start()
    try:
        assert link.startswith("http://127.0.0.1:")
        assert b"CHERRY observability" in fetch(link)[1]
        assert json.loads(fetch(f"{link}data")[1])["actions_last_minute"] == 0
        for number in range(5):
            telemetry.record(Kind.ACTION, f"action {number}")
        data = json.loads(fetch(f"{link}data")[1])

        assert data["actions_last_minute"] == 5 and len(data["events"]) == 5
        assert data["devices"][0]["role"] == "user"
        assert fetch(f"{link}data", host="attacker.example")[0] == 403
        assert fetch(f"{link}other")[0] == 404
    finally:
        dashboard.stop()


def test_shared_link_works_only_with_its_secret_and_stops_when_unshared() -> None:
    telemetry = Telemetry()
    dashboard = Dashboard(telemetry, port=0)
    dashboard.start()
    try:
        shared = dashboard.share()
        port = shared.split(":")[2].split("/")[0]
        secret = shared.rstrip("/").rsplit("/", 1)[1]
        base = f"http://127.0.0.1:{port}"
        telemetry.record(Kind.ACTION, "shared action")
        assert b"CHERRY observability" in fetch(f"{base}/s/{secret}/")[1]
        assert json.loads(fetch(f"{base}/s/{secret}/data")[1])["actions_last_minute"] == 1
        assert fetch(f"{base}/")[0] == 404 and fetch(f"{base}/data")[0] == 404
        assert fetch(f"{base}/s/wrong/data")[0] == 404
        assert dashboard.share() == shared
        dashboard.unshare()
        assert dashboard.shared_link == ""
        try:
            assert fetch(f"{base}/s/{secret}/data")[0] != 200
        except OSError:
            pass  # the port is closed: nobody can reach it any more
    finally:
        dashboard.stop()


def test_study_room_viewers_count_as_devices() -> None:
    room = StudyRoom()
    link = room.start(host="127.0.0.1")
    try:
        assert room.viewers() == []
        fetch(f"{link}/state")
        assert room.viewers() == ["127.0.0.1"]
    finally:
        room.stop()
    assert room.viewers() == []


class Session:
    def __init__(self, *turns: ModelTurn) -> None:
        self.turns = list(turns)

    async def start(self, *_arguments) -> ModelTurn:
        return self.turns.pop(0)

    async def continue_with_results(self, *_arguments) -> ModelTurn:
        return self.turns.pop(0)


def test_tool_calls_are_reported_as_they_happen() -> None:
    calls = (
        ToolCall("1", "desktop_list_windows", {}),
        ToolCall("2", "no_such_tool", {}),
    )
    session = Session(ModelTurn("", calls), ModelTurn("Done. [POINT:none]", ()))
    seen = []
    pipeline = TurnPipeline(
        lambda: session, FakeDesktop(), ConversationMemory(), on_tool=seen.append
    )

    asyncio.run(pipeline.run("list"))

    assert [(r.name, r.blocked, r.failed) for r in seen] == [
        ("desktop_list_windows", False, False),
        ("no_such_tool", True, False),
    ]
    assert seen[0].milliseconds is not None


class NoSecrets:
    def get_password(self, *_):
        return None

    def set_password(self, *_):
        pass

    def delete_password(self, *_):
        pass


def test_using_the_app_feeds_the_dashboard(tmp_path) -> None:
    QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", NoSecrets()),
        ProviderRegistry(tmp_path / "providers.json", NoSecrets()),
    )
    for timer in (window.active_window_timer, window.talk_timer, window.point_timer):
        timer.stop()

    window.new_note()
    window.extras.toggle_shelf()
    window.extras.toggle_shelf()
    window._start_new_task()
    window.stop_cherry()
    window.new_note()

    names = [event["name"] for event in window.telemetry.snapshot()["events"]]
    assert names == ["note added", "stop pressed", "new task", "shelf opened", "note added"]
    assert window._connected_devices() == [{"name": "This computer", "role": "host"}]
    window.notes.hide_all()
    window.hide()
