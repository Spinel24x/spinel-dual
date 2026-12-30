# spinel-dual

## Deployment

**No manual environment variables needed — all auto.** Just deploy and open the panel (`/`) or `/config` to copy the generated config.

### Start command

```bash
python app.py
```

## Zero manual config (all auto)

- **UUID** — if the `UUID` env var is missing or invalid, a `uuid4` is auto-generated at startup. It is stable for the lifetime of the process and is shown in the panel, in `/config`, and in the startup logs. (A restart generates a new one unless you set the optional `UUID` override below.)
- **WS_PATH** — if the `WS_PATH` env var is missing, it is auto-derived as `/ws-<first 8 characters of the UUID without dashes>` (for example, UUID `12345678-…` gives `/ws-12345678`).
- **PUBLIC_DOMAIN** — auto-detected from the environment / `Host` / `X-Forwarded-Host` headers; the panel and `/config` use the detected host, falling back to `localhost:PORT` when no public host is detected.
- **PORT** — set automatically by the platform; fallback `8080` if unset.

## Optional environment overrides

None of these are required. Set them only if you want fixed values instead of the auto-generated ones:

| Variable | Notes |
| --- | --- |
| `UUID` | Optional override; must be a valid UUID, otherwise one is auto-generated |
| `WS_PATH` | Optional override for the WebSocket path; otherwise auto-derived from the UUID |
| `PUBLIC_DOMAIN` | Optional override; otherwise auto-detected from env / `Host` / `X-Forwarded-Host`, fallback `localhost:PORT` |
| `PORT` | Set automatically by the platform; fallback `8080` if unset |

### Endpoints

- Panel: `/` (shows the auto-generated UUID, WS_PATH, and detected public host)
- Health: `/health`
- Config: `/config`

### Protocols

- VLESS over WebSocket (VLESS-WS) with TLS on port `443`, path = the auto-derived (or overridden) `WS_PATH`
- Hysteria2: only if the platform forwards public UDP
