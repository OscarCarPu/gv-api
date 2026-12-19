from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager

from fastapi import APIRouter, FastAPI
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from gv_api.auth.service import AuthService
from gv_api.config import Config
from gv_api.mcp import tools
from gv_api.mcp.urls import base_url, metadata_url

INSTRUCTIONS = (
    "Tools for the gv-api personal backend. Read data with sql (read-only) and schema. "
    "Change data only with api_call, after listing the endpoints with api_routes."
)


class Endpoint:
    def __init__(self, cfg: Config, auth: AuthService, engine: AsyncEngine) -> None:
        self._cfg = cfg
        self._auth = auth
        self._ref = tools.AppRef()
        server = MCPServer("gv", instructions=INSTRUCTIONS)
        tools.register(server, engine, auth, self._ref)
        server.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        self._manager = server.session_manager

    def run(self) -> AbstractAsyncContextManager[None]:
        return self._manager.run()

    def attach(self, app: FastAPI, routers: Sequence[APIRouter]) -> None:
        self._ref.app = app
        self._ref.routers = routers
        app.router.routes.append(Route("/mcp", endpoint=self))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Bearer ")
        if token == header or self._auth.token_kind(token) != "full":
            challenge = f'Bearer resource_metadata="{metadata_url(base_url(request, self._cfg))}"'
            response = JSONResponse(
                {"error": "Unauthorized"}, status_code=401, headers={"WWW-Authenticate": challenge}
            )
            await response(scope, receive, send)
            return
        await self._manager.handle_request(scope, receive, send)
