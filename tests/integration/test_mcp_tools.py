import asyncio
import os
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from gv_api.auth import AuthService
from gv_api.config import Config
from gv_api.main import build

HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture
async def client(db: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    cfg = Config(
        database_url=os.environ["TEST_DB_URL"],
        password="pw",
        semiprivate_password="semi",
        jwt_secret="test-secret",
        totp_secret="JBSWY3DPEHPK3PXP",
        allowed_origins=["http://x"],
    )
    app = build(cfg)
    endpoint = next(r for r in app.router.routes if getattr(r, "path", "") == "/mcp").endpoint
    started, stop = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with endpoint.run():
            started.set()
            await stop.wait()

    task = asyncio.create_task(hold())
    await started.wait()
    token = AuthService(cfg).generate_token(timedelta(hours=1), "full")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://t", headers={"authorization": f"Bearer {token}"}
    ) as c:
        yield c
    stop.set()
    await task
    await app.state.container.engine.dispose()


async def call(c: httpx.AsyncClient, name: str, **arguments: Any) -> dict[str, Any]:
    resp = await c.post(
        "/mcp",
        headers=HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200
    result: dict[str, Any] = resp.json()["result"]
    return result


def text_of(result: dict[str, Any]) -> str:
    return str(result["content"][0]["text"])


async def test_sql_reads(client: httpx.AsyncClient) -> None:
    result = await call(client, "sql", query="select 1 as n, 'a:b %' as s, now() as t")
    assert result["isError"] is False
    out = result["structuredContent"]
    assert out["columns"] == ["n", "s", "t"]
    assert out["rows"][0][:2] == [1, "a:b %"]
    assert out["truncated"] is False


async def test_sql_caps_rows(client: httpx.AsyncClient) -> None:
    result = await call(client, "sql", query="select generate_series(1, 50)", max_rows=10)
    out = result["structuredContent"]
    assert len(out["rows"]) == 10
    assert out["truncated"] is True


@pytest.mark.parametrize(
    "query",
    [
        "with d as (delete from tasks returning 1) select * from d",
        "select nextval('tasks_id_seq')",
        "select 1; delete from tasks",
        "explain analyze delete from tasks",
    ],
)
async def test_sql_cannot_write(client: httpx.AsyncClient, query: str) -> None:
    result = await call(client, "sql", query=query)
    assert result["isError"] is True


async def test_sql_reports_database_errors(client: httpx.AsyncClient) -> None:
    result = await call(client, "sql", query="select * from nope")
    assert result["isError"] is True
    assert "nope" in text_of(result)


async def test_sql_times_out(client: httpx.AsyncClient) -> None:
    result = await call(client, "sql", query="select pg_sleep(30)")
    assert result["isError"] is True
    assert "timeout" in text_of(result)


async def test_schema(client: httpx.AsyncClient) -> None:
    listing = await call(client, "schema")
    assert ["tasks"] in [[row[0]] for row in listing["structuredContent"]["rows"]]
    table = await call(client, "schema", table="tasks")
    cols = table["structuredContent"]["columns"]["rows"]
    assert "name" in [c[0] for c in cols]
    assert table["structuredContent"]["constraints"]["rows"]
    assert (await call(client, "schema", table="nope"))["isError"] is True


async def test_api_call_writes_through_the_validators(client: httpx.AsyncClient) -> None:
    bad = await call(client, "api_call", method="POST", path="/tasks/tasks", body={"name": ""})
    assert bad["structuredContent"]["status"] == 400

    ok = await call(
        client, "api_call", method="POST", path="/tasks/tasks", body={"name": "from mcp"}
    )
    assert ok["structuredContent"]["status"] in (200, 201)
    created = ok["structuredContent"]["body"]

    rows = await call(client, "sql", query="select name from tasks")
    assert rows["structuredContent"]["rows"] == [["from mcp"]]

    gone = await call(client, "api_call", method="DELETE", path=f"/tasks/tasks/{created['id']}")
    assert gone["structuredContent"]["status"] in (200, 204)
    rows = await call(client, "sql", query="select count(*) from tasks")
    assert rows["structuredContent"]["rows"] == [[0]]
