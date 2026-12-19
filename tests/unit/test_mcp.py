import asyncio
import base64
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pyotp
import pytest

from gv_api import mcp
from gv_api.config import Config
from gv_api.main import build
from gv_api.mcp import oauth

TOTP = "JBSWY3DPEHPK3PXP"
CFG = Config(
    database_url="postgresql://u:p@localhost:1/db",
    password="pw",
    semiprivate_password="semi",
    jwt_secret="test-secret",
    totp_secret=TOTP,
    allowed_origins=["http://x"],
    public_url="https://gv.example",
)
REDIRECT = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 50
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    oauth._failures.clear()
    oauth._used_codes.clear()
    app = build(CFG)
    endpoint = next(r for r in app.router.routes if getattr(r, "path", "") == "/mcp").endpoint
    started, stop = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with endpoint.run():
            started.set()
            await stop.wait()

    task = asyncio.create_task(hold())
    await started.wait()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c
    stop.set()
    await task


async def register(c: httpx.AsyncClient) -> str:
    resp = await c.post("/register", json={"redirect_uris": [REDIRECT], "client_name": "Claude"})
    assert resp.status_code == 201
    return str(resp.json()["client_id"])


def authorize_form(client_id: str, **over: str) -> dict[str, str]:
    form = {
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "code_challenge": CHALLENGE,
        "state": "xyz",
        "password": "pw",
        "code": pyotp.TOTP(TOTP).now(),
    }
    return {**form, **over}


async def get_code(c: httpx.AsyncClient, client_id: str) -> str:
    resp = await c.post("/authorize", data=authorize_form(client_id))
    assert resp.status_code == 303
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    assert query["state"] == ["xyz"]
    return query["code"][0]


def token_form(client_id: str, code: str) -> dict[str, str]:
    return {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "code_verifier": VERIFIER,
    }


async def access_token(c: httpx.AsyncClient) -> str:
    client_id = await register(c)
    resp = await c.post("/token", data=token_form(client_id, await get_code(c, client_id)))
    assert resp.status_code == 200
    return str(resp.json()["access_token"])


async def rpc(c: httpx.AsyncClient, token: str, method: str, params: dict[str, Any]) -> Any:
    resp = await c.post(
        "/mcp",
        headers={**MCP_HEADERS, "authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )
    assert resp.status_code == 200
    return resp.json()["result"]


async def test_metadata(client: httpx.AsyncClient) -> None:
    resource = (await client.get("/.well-known/oauth-protected-resource")).json()
    server = (await client.get("/.well-known/oauth-authorization-server")).json()
    assert resource["resource"] == "https://gv.example/mcp"
    assert resource["authorization_servers"] == ["https://gv.example"]
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint"] == "https://gv.example/token"


async def test_mcp_requires_a_full_token(client: httpx.AsyncClient) -> None:
    resp = await client.post("/mcp", headers=MCP_HEADERS, json={})
    assert resp.status_code == 401
    assert "resource_metadata" in resp.headers["www-authenticate"]
    semi = (await client.post("/login", json={"password": "semi"})).json()["token"]
    bad = await client.post("/mcp", headers={**MCP_HEADERS, "authorization": f"Bearer {semi}"})
    assert bad.status_code == 401


async def test_register_rejects_insecure_redirects(client: httpx.AsyncClient) -> None:
    resp = await client.post("/register", json={"redirect_uris": ["http://evil.example/cb"]})
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_redirect_uri"


async def test_authorize_rejects_unknown_redirect(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    params = {
        "client_id": client_id,
        "redirect_uri": "https://evil.example/cb",
        "code_challenge": CHALLENGE,
    }
    assert (await client.get("/authorize", params=params)).status_code == 400


async def test_authorize_page_names_the_client(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    params = {"client_id": client_id, "redirect_uri": REDIRECT, "code_challenge": CHALLENGE}
    resp = await client.get("/authorize", params=params)
    assert resp.status_code == 200
    assert "Claude" in resp.text
    assert "claude.ai" in resp.text


@pytest.mark.parametrize("over", [{"password": "nope"}, {"code": "000000"}, {"password": "semi"}])
async def test_authorize_rejects_bad_credentials(
    client: httpx.AsyncClient, over: dict[str, str]
) -> None:
    client_id = await register(client)
    resp = await client.post("/authorize", data=authorize_form(client_id, **over))
    assert resp.status_code == 401


async def test_authorize_locks_after_repeated_failures(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    for _ in range(oauth.MAX_FAILURES):
        await client.post("/authorize", data=authorize_form(client_id, password="nope"))
    resp = await client.post("/authorize", data=authorize_form(client_id))
    assert resp.status_code == 429


async def test_code_is_single_use_and_bound_to_pkce(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    code = await get_code(client, client_id)
    wrong = await client.post(
        "/token", data={**token_form(client_id, code), "code_verifier": "w" * 50}
    )
    assert wrong.json() == {"error": "invalid_grant"}
    ok = await client.post("/token", data=token_form(client_id, code))
    assert ok.status_code == 200
    replay = await client.post("/token", data=token_form(client_id, code))
    assert replay.status_code == 400


async def test_token_rejects_a_forged_code(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    resp = await client.post("/token", data=token_form(client_id, client_id))
    assert resp.json() == {"error": "invalid_grant"}


async def test_oauth_tokens_do_not_open_the_api(client: httpx.AsyncClient) -> None:
    client_id = await register(client)
    resp = await client.get("/tasks/projects", headers={"authorization": f"Bearer {client_id}"})
    assert resp.status_code == 401


async def test_tools_after_oauth(client: httpx.AsyncClient) -> None:
    token = await access_token(client)
    info = await rpc(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    )
    assert info["serverInfo"]["name"] == "gv"
    listed = await rpc(client, token, "tools/list", {})
    assert {t["name"] for t in listed["tools"]} == {"sql", "schema", "api_routes", "api_call"}


async def test_api_routes_lists_only_writes(client: httpx.AsyncClient) -> None:
    token = await access_token(client)
    result = await rpc(client, token, "tools/call", {"name": "api_routes", "arguments": {}})
    routes = result["structuredContent"]["result"]
    pairs = {(r["method"], r["path"]) for r in routes}
    assert ("POST", "/tasks/tasks") in pairs
    assert ("PATCH", "/tasks/tasks/{id}") in pairs
    assert not any(m == "GET" for m, _ in pairs)
    assert not any(p.startswith("/domotics/") or p in ("/login", "/login/2fa") for _, p in pairs)
    create = next(r for r in routes if (r["method"], r["path"]) == ("POST", "/tasks/tasks"))
    assert "name" in create["body"]["properties"]


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/tasks/tasks"), ("POST", "/login"), ("DELETE", "/domotics/printers/x/job")],
)
async def test_api_call_refuses_unlisted_endpoints(
    client: httpx.AsyncClient, method: str, path: str
) -> None:
    token = await access_token(client)
    result = await rpc(
        client,
        token,
        "tools/call",
        {"name": "api_call", "arguments": {"method": method, "path": path}},
    )
    assert result["isError"] is True


async def test_sql_refuses_writes_before_reaching_the_database(client: httpx.AsyncClient) -> None:
    token = await access_token(client)
    result = await rpc(
        client, token, "tools/call", {"name": "sql", "arguments": {"query": "delete from tasks"}}
    )
    assert result["isError"] is True
    assert "only SELECT" in json.dumps(result)


def test_exports() -> None:
    assert mcp.router is oauth.router
