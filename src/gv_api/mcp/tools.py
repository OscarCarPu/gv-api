import inspect
import json
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from pydantic_core import to_jsonable_python
from sqlalchemy import text
from sqlalchemy.engine import Result
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from gv_api.auth.service import AuthService
from gv_api.core.routing import TIER_TAG

STATEMENT_TIMEOUT_MS = 10_000
MAX_ROWS = 500
MAX_CELL_CHARS = 2_000
MAX_BODY_CHARS = 60_000
READ_STATEMENT = re.compile(r"\s*(select|with|values|table|explain|show)\b", re.IGNORECASE)
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
WRITE_TIERS = ("full", "semi")
EXCLUDED_PREFIXES = ("/domotics/",)
INTERNAL_TOKEN_TTL = timedelta(minutes=1)
BODY_MODEL = re.compile(r"parse_body\(\s*request,\s*(\w+)")
MAX_ERROR_CHARS = 1_000

Reader = Callable[[AsyncConnection], Awaitable[Result[Any]]]


def _cell(value: Any) -> Any:
    if isinstance(value, bytes | memoryview):
        return f"<{len(value)} bytes>"
    cell = to_jsonable_python(value, fallback=str)
    if isinstance(cell, str) and len(cell) > MAX_CELL_CHARS:
        return f"{cell[:MAX_CELL_CHARS]}...(+{len(cell) - MAX_CELL_CHARS} chars)"
    return cell


async def read(engine: AsyncEngine, run: Reader, max_rows: int) -> dict[str, Any]:
    limit = max(1, min(max_rows, MAX_ROWS))
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            result = await run(conn)
            fetched = result.fetchmany(limit + 1)
            columns = list(result.keys())
    except SQLAlchemyError as err:
        raise ToolError(str(err.__cause__ or err)[:MAX_ERROR_CHARS]) from err
    return {
        "columns": columns,
        "rows": [[_cell(v) for v in row] for row in fetched[:limit]],
        "truncated": len(fetched) > limit,
    }


def _route_pattern(path: str) -> re.Pattern[str]:
    return re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(path)) + "$")


def _body_schema(endpoint: Callable[..., Any]) -> dict[str, Any] | None:
    try:
        source = inspect.getsource(endpoint)
    except OSError, TypeError:
        return None
    found = BODY_MODEL.search(source)
    model = getattr(sys.modules.get(endpoint.__module__), found.group(1), None) if found else None
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        return None
    return model.model_json_schema()


def write_routes(routers: Sequence[APIRouter]) -> list[dict[str, Any]]:
    routes: list[dict[str, Any]] = []
    for route in (r for router in routers for r in router.routes):
        if not isinstance(route, APIRoute) or route.path.startswith(EXCLUDED_PREFIXES):
            continue
        tiers = {str(t).removeprefix(TIER_TAG) for t in route.tags or []}
        if not tiers & set(WRITE_TIERS):
            continue
        for method in sorted((route.methods or set()) & set(WRITE_METHODS)):
            routes.append(
                {"method": method, "path": route.path, "body": _body_schema(route.endpoint)}
            )
    return sorted(routes, key=lambda r: (r["path"], r["method"]))


class AppRef:
    def __init__(self) -> None:
        self.app: FastAPI | None = None
        self.routers: Sequence[APIRouter] = ()

    def get(self) -> FastAPI:
        if self.app is None:
            raise RuntimeError("app not attached")
        return self.app


def register(server: MCPServer, engine: AsyncEngine, auth: AuthService, ref: AppRef) -> None:
    @server.tool()
    async def sql(query: str, max_rows: int = 200) -> dict[str, Any]:
        """Run one read-only SQL statement (SELECT, WITH, VALUES, TABLE, EXPLAIN or SHOW) on the
        gv-api Postgres database. Never writes: use api_call for changes. Rows are capped by
        max_rows (limit 500) and long values are truncated."""
        if not READ_STATEMENT.match(query):
            raise ToolError("only SELECT, WITH, VALUES, TABLE, EXPLAIN or SHOW statements")
        return await read(engine, lambda conn: conn.exec_driver_sql(query), max_rows)

    @server.tool()
    async def schema(table: str = "") -> dict[str, Any]:
        """Without arguments, list the public tables with their approximate row counts. With a
        table name, list its columns and constraints."""
        if not table:
            return await read(
                engine,
                lambda conn: conn.execute(
                    text(
                        "select c.relname as table, c.reltuples::bigint as approx_rows "
                        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                        "where n.nspname = 'public' and c.relkind = 'r' order by 1"
                    )
                ),
                MAX_ROWS,
            )
        columns = await read(
            engine,
            lambda conn: conn.execute(
                text(
                    "select column_name, data_type, is_nullable, column_default "
                    "from information_schema.columns "
                    "where table_schema = 'public' and table_name = :t order by ordinal_position"
                ),
                {"t": table},
            ),
            MAX_ROWS,
        )
        if not columns["rows"]:
            raise ToolError(f"unknown table: {table}")
        constraints = await read(
            engine,
            lambda conn: conn.execute(
                text(
                    "select conname, pg_get_constraintdef(oid) as definition from pg_constraint "
                    "where conrelid = to_regclass(quote_ident(:t)) order by 1"
                ),
                {"t": table},
            ),
            MAX_ROWS,
        )
        return {"columns": columns, "constraints": constraints}

    @server.tool()
    async def api_routes() -> list[dict[str, Any]]:
        """List the write endpoints of gv-api (POST, PUT, PATCH, DELETE) with their query
        parameters and JSON body schema. Writes go through them so the API validators apply."""
        return write_routes(ref.routers)

    @server.tool()
    async def api_call(
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        query: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Call a write endpoint of gv-api listed by api_routes, with the path already filled in
        (for example /tasks/tasks/12). Returns the HTTP status and the response body."""
        app = ref.get()
        method = method.upper()
        allowed = [r for r in write_routes(ref.routers) if r["method"] == method]
        if not any(_route_pattern(r["path"]).match(path) for r in allowed):
            raise ToolError("not a write endpoint listed by api_routes")
        token = auth.generate_token(INTERNAL_TOKEN_TTL, "full")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gv-api.internal"
        ) as client:
            resp = await client.request(
                method,
                path,
                params=query,
                json=body if body is not None else None,
                headers={"Authorization": f"Bearer {token}"},
            )
        content = resp.text
        try:
            parsed: Any = json.loads(content) if content else None
        except ValueError:
            parsed = content
        if len(content) > MAX_BODY_CHARS:
            parsed = f"{content[:MAX_BODY_CHARS]}...(truncated)"
        return {"status": resp.status_code, "body": parsed}
