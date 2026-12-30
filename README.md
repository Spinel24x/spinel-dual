# spinel-dual

## Deployment

### Start command

```bash
python app.py
```

### Environment variables

| Variable | Value / notes |
| --- | --- |
| `PORT` | Set automatically by the platform; fallback `8080` if unset |
| `UUID` | `a3f8c2e1-9b4d-4e7a-8c1f-2d5b6a9e0f34` |
| `WS_PATH` | `/ws-a3f8` |
| `PUBLIC_DOMAIN` | Optional; auto-detected from `Host` / `X-Forwarded-Host` if unset |

### Endpoints

- Panel: `/`
- Health: `/health`
- Config: `/config`

### Protocols

- VLESS over WebSocket (VLESS-WS) with TLS on port `443`, path `/ws-a3f8`
- Hysteria2: only if the platform forwards public UDP
