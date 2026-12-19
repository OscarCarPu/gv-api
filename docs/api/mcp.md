# MCP connector

A remote MCP server (Streamable HTTP, stateless) at `POST /mcp`, so Claude web can use gv-api as a custom connector. Add it in Claude → Settings → Connectors with the URL `https://gv-api.lab-ocp.com/mcp`.

## Authentication

`/mcp` requires a `full` token. Claude obtains it through OAuth 2.1 (authorization code + PKCE S256, dynamic client registration, no client secret):

| Endpoint                                      | Purpose                                                              |
|-----------------------------------------------|----------------------------------------------------------------------|
| `GET /.well-known/oauth-protected-resource`   | Points to the authorization server.                                  |
| `GET /.well-known/oauth-authorization-server` | Endpoints and supported methods.                                     |
| `POST /register`                              | Registers a client; `redirect_uris` must be https or localhost.      |
| `GET/POST /authorize`                         | Login page: private password + TOTP code. The semi-private password is refused. |
| `POST /token`                                 | Exchanges the code for a `full` token (30 days, no refresh token).   |

Clients and codes are JWTs signed with `JWT_SECRET`, so there are no tables and a restart does not invalidate them. Codes live 5 minutes and are single use (in memory). After 10 failed logins in 10 minutes `/authorize` answers 429 until the window passes.

The base URL in the metadata comes from `X-Forwarded-Proto`/`Host`; set `PUBLIC_URL` to pin it.

## Tools

| Tool         | Description                                                                                          |
|--------------|------------------------------------------------------------------------------------------------------|
| `sql`        | One SELECT/WITH/VALUES/TABLE/EXPLAIN/SHOW statement. Runs in a `READ ONLY` transaction with a 10 s timeout, at most 500 rows, cells over 2000 chars truncated. |
| `schema`     | Public tables with approximate row counts, or the columns and constraints of one table.              |
| `api_routes` | Write endpoints (POST/PUT/PATCH/DELETE) with the JSON schema of their body.                          |
| `api_call`   | Calls one of those endpoints in process with a one-minute `full` token, so the usual validators apply. |

`/domotics/*` (printers, binary uploads), `/login` and the MCP endpoints are not callable through `api_call`.
