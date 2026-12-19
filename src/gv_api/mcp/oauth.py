import base64
import hashlib
import hmac
import html
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from fastapi import Depends
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from gv_api.auth.errors import AuthError
from gv_api.auth.service import LONG_TTL, AuthService
from gv_api.config import Config
from gv_api.core.deps import service
from gv_api.core.encoding import respond
from gv_api.core.routing import tier_router
from gv_api.mcp.urls import base_url

CLIENT_TTL = timedelta(days=365)
CODE_TTL = timedelta(minutes=5)
MAX_FAILURES = 10
FAILURE_WINDOW = 600.0
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")

router = tier_router("public")
Svc = Annotated[AuthService, Depends(service(AuthService))]

_failures: list[float] = []
_used_codes: dict[str, float] = {}


def _cfg(request: Request) -> Config:
    cfg: Config = request.app.state.container.cfg
    return cfg


def _sign(cfg: Config, kind: str, ttl: timedelta, **claims: Any) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload = {**claims, "kind": kind, "iat": now, "exp": now + int(ttl.total_seconds())}
    return jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")


def _open(cfg: Config, token: str, kind: str) -> dict[str, Any] | None:
    try:
        claims: dict[str, Any] = jwt.decode(
            token, cfg.jwt_secret, algorithms=["HS256"], options={"require": ["exp"]}
        )
    except jwt.InvalidTokenError:
        return None
    return claims if claims.get("kind") == kind else None


def _json(status: int, data: Any) -> Response:
    resp = respond(status, data)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _oauth_error(error: str, description: str = "", status: int = 400) -> Response:
    body = {"error": error}
    if description:
        body["error_description"] = description
    return _json(status, body)


def _redirect_allowed(uri: object) -> bool:
    if not isinstance(uri, str):
        return False
    parts = urlsplit(uri)
    if parts.fragment or not parts.hostname:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)


def _failed() -> None:
    _failures.append(time.monotonic())


def _locked() -> bool:
    cutoff = time.monotonic() - FAILURE_WINDOW
    _failures[:] = [t for t in _failures if t > cutoff]
    return len(_failures) >= MAX_FAILURES


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource(request: Request) -> Response:
    base = base_url(request, _cfg(request))
    return _json(
        200,
        {
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
        },
    )


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server(request: Request) -> Response:
    base = base_url(request, _cfg(request))
    return _json(
        200,
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
        },
    )


@router.post("/register")
async def register(request: Request) -> Response:
    try:
        body = await request.json()
    except ValueError:
        return _oauth_error("invalid_client_metadata", "body must be JSON")
    uris = body.get("redirect_uris") if isinstance(body, dict) else None
    if not isinstance(uris, list) or not uris or not all(_redirect_allowed(u) for u in uris):
        return _oauth_error("invalid_redirect_uri", "redirect_uris must be https or localhost")
    name = str(body.get("client_name") or "")[:100]
    client_id = _sign(_cfg(request), "mcp_client", CLIENT_TTL, uris=uris, name=name)
    return _json(
        201,
        {
            "client_id": client_id,
            "client_name": name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )


FIELDS = ("client_id", "redirect_uri", "code_challenge", "state")


def _form(params: dict[str, str], name: str, error: str = "") -> str:
    hidden = "".join(
        f'<input type="hidden" name="{k}" value="{html.escape(params.get(k, ""))}">' for k in FIELDS
    )
    host = html.escape(urlsplit(params["redirect_uri"]).hostname or "")
    notice = f'<p class="err">{html.escape(error)}</p>' if error else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>gv-api</title>
<style>body{{font:16px system-ui;max-width:22rem;margin:4rem auto;padding:0 1rem}}
input,button{{width:100%;padding:.6rem;margin:.3rem 0;box-sizing:border-box;font:inherit}}
.err{{color:#b00020}}</style></head><body>
<h1>gv-api</h1>
<p><b>{html.escape(name) or "An application"}</b> ({host}) wants full access to gv-api.</p>
{notice}
<form method="post" action="/authorize">{hidden}
<input type="password" name="password" placeholder="Password"
autocomplete="current-password" required>
<input name="code" placeholder="2FA code" inputmode="numeric"
autocomplete="one-time-code" required>
<button type="submit">Authorize</button></form></body></html>"""


def _authorize_params(cfg: Config, source: dict[str, str]) -> tuple[dict[str, str], str] | Response:
    params = {k: source.get(k, "") for k in FIELDS}
    client = _open(cfg, params["client_id"], "mcp_client")
    if client is None or params["redirect_uri"] not in client["uris"]:
        return HTMLResponse("Unknown client or redirect URI.", status_code=400)
    if not params["code_challenge"] or source.get("code_challenge_method", "S256") != "S256":
        return HTMLResponse("PKCE with S256 is required.", status_code=400)
    return params, str(client.get("name") or "")


@router.get("/authorize")
async def authorize_page(request: Request) -> Response:
    parsed = _authorize_params(_cfg(request), dict(request.query_params))
    if isinstance(parsed, Response):
        return parsed
    params, name = parsed
    return HTMLResponse(_form(params, name), headers={"Cache-Control": "no-store"})


@router.post("/authorize")
async def authorize_submit(request: Request, svc: Svc) -> Response:
    cfg = _cfg(request)
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    parsed = _authorize_params(cfg, form)
    if isinstance(parsed, Response):
        return parsed
    params, name = parsed
    if _locked():
        return HTMLResponse(_form(params, name, "Too many attempts, try later."), status_code=429)
    try:
        token, kind = svc.login(form.get("password", ""))
        if kind != "tmp":
            raise AuthError
        svc.login_2fa(token, form.get("code", "").strip())
    except AuthError:
        _failed()
        return HTMLResponse(_form(params, name, "Invalid credentials."), status_code=401)
    code = _sign(
        cfg,
        "mcp_code",
        CODE_TTL,
        cid=params["client_id"],
        ru=params["redirect_uri"],
        ch=params["code_challenge"],
        jti=secrets.token_urlsafe(16),
    )
    query = {"code": code}
    if params["state"]:
        query["state"] = params["state"]
    sep = "&" if urlsplit(params["redirect_uri"]).query else "?"
    return RedirectResponse(
        params["redirect_uri"] + sep + urlencode(query),
        status_code=303,
        headers={"Cache-Control": "no-store"},
    )


def _consume(jti: str, exp: float) -> bool:
    now = time.time()
    for key in [k for k, e in _used_codes.items() if e < now]:
        del _used_codes[key]
    if jti in _used_codes:
        return False
    _used_codes[jti] = exp
    return True


@router.post("/token")
async def token(request: Request, svc: Svc) -> Response:
    cfg = _cfg(request)
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    if form.get("grant_type") != "authorization_code":
        return _oauth_error("unsupported_grant_type")
    claims = _open(cfg, form.get("code", ""), "mcp_code")
    verifier = form.get("code_verifier", "")
    if (
        claims is None
        or not verifier
        or claims["cid"] != form.get("client_id")
        or claims["ru"] != form.get("redirect_uri")
        or not hmac.compare_digest(_challenge(verifier), claims["ch"])
        or not _consume(claims["jti"], float(claims["exp"]))
    ):
        return _oauth_error("invalid_grant")
    return _json(
        200,
        {
            "access_token": svc.generate_token(LONG_TTL, "full"),
            "token_type": "Bearer",
            "expires_in": int(LONG_TTL.total_seconds()),
        },
    )
