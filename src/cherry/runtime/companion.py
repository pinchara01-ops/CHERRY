"""Wires the user's configured model and MCP servers into one long-lived pipeline."""

import threading
from collections.abc import Callable, Sequence
from typing import Any

from cherry.core.models import ScreenPermission
from cherry.core.tools import ToolDefinition, ToolExecutionRecord
from cherry.desktop.environment import DesktopEnvironment
from cherry.files import tools as file_tools
from cherry.files.access import SharedFolders
from cherry.integrations.catalog import build_tool_catalog
from cherry.integrations.executor import McpToolExecutor
from cherry.integrations.registry import McpRegistry
from cherry.providers.client import create_model_session
from cherry.providers.registry import ProviderRegistry
from cherry.reel import tool as reel_tool
from cherry.runtime.attachments import Attachment
from cherry.runtime.memory import ConversationMemory, Memory
from cherry.runtime.pipeline import (
    ConsentCallback,
    ModelSession,
    ProgressCallback,
    ToolSet,
    TurnPipeline,
    TurnResult,
)
from cherry.runtime.preferences import Preferences

SessionFactory = Callable[..., ModelSession]


class _ToolRouter:
    """Sends each non-screen tool to whoever runs it."""

    def __init__(
        self,
        connectors: McpToolExecutor,
        folders: SharedFolders,
        progress: ProgressCallback = lambda _message: None,
    ) -> None:
        self.connectors = connectors
        self.files = file_tools.FileToolExecutor(folders)
        self.reels = reel_tool.ReelToolExecutor(folders, progress)

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        if tool.source == file_tools.SOURCE:
            return await self.files.execute(tool, arguments)
        if tool.source == reel_tool.SOURCE:
            return await self.reels.execute(tool, arguments)
        return await self.connectors.execute(tool, arguments)


class CompanionRuntime:
    """Owns the memory, so every trigger continues the same conversation."""

    def __init__(
        self,
        providers: ProviderRegistry,
        servers: McpRegistry,
        desktop: DesktopEnvironment,
        *,
        consent: ConsentCallback,
        progress: ProgressCallback = lambda _message: None,
        memory: Memory | None = None,
        session_factory: SessionFactory = create_model_session,
        folders: SharedFolders | None = None,
        preferences: Preferences | None = None,
        on_tool: Callable[[ToolExecutionRecord], None] = lambda _record: None,
    ) -> None:
        self.on_tool = on_tool
        self.providers = providers
        self.servers = servers
        self.desktop = desktop
        self.consent = consent
        self.progress = progress
        self.memory = memory or ConversationMemory()
        self.session_factory = session_factory
        self.folders = folders or SharedFolders()
        self.preferences = preferences or Preferences()

    def configuration_problem(self) -> str | None:
        provider_id = self.providers.active_provider_id
        provider = self.providers.get(provider_id) if provider_id else None
        if not provider:
            return "Connect OpenAI, Anthropic, or local Ollama in the Models tab first."
        if not self.providers.has_credentials(provider.id):
            return f"{provider.name} does not have a saved API key."
        return None

    def new_task(self) -> None:
        self.memory.clear()

    async def run(
        self,
        request: str,
        permission: ScreenPermission,
        stop_requested: threading.Event | None = None,
        attached: Sequence[Attachment] = (),
        images: Sequence[str] = (),
    ) -> TurnResult:
        problem = self.configuration_problem()
        if problem:
            raise RuntimeError(problem)
        provider = self.providers.get(self.providers.active_provider_id)
        api_key = self.providers.get_api_key(provider.id)
        executor = _ToolRouter(McpToolExecutor([]), self.folders, self.progress)

        async def tools_for(application: str) -> ToolSet:
            matched = self.servers.matching_servers(application)
            executor.connectors.servers.update({server.id: server for server in matched})
            catalog = await build_tool_catalog(matched)
            local = [
                *file_tools.file_tool_definitions(self.folders),
                *reel_tool.reel_tool_definitions(self.folders),
            ]
            return ToolSet((*local, *catalog.tools), catalog.warnings)

        pipeline = TurnPipeline(
            lambda: self.session_factory(provider, api_key),
            self.desktop,
            self.memory,
            tool_provider=tools_for,
            tool_executor=executor,
            consent=self.consent,
            progress=self.progress,
            screen_permission=permission,
            stop_requested=stop_requested,
            style=self.preferences.style,
            on_tool=self.on_tool,
        )
        return await pipeline.run(request, attached, images)
