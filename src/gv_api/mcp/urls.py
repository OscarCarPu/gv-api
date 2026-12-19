from starlette.requests import Request

from gv_api.config import Config


def base_url(request: Request, cfg: Config) -> str:
    if cfg.public_url:
        return cfg.public_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    return f"{proto}://{host}"


def metadata_url(base: str) -> str:
    return f"{base}/.well-known/oauth-protected-resource"
