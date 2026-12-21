# LexiLingo API Gateway Full Policy Setup

## Production gateway

The root `docker-compose.yml` runs nginx as the `gateway` service. It mounts
`gateway/nginx/templates/` and `gateway/nginx/snippets/`, then renders
`default.conf.template` at startup. nginx routes API traffic to backend-service
and ai-service, applies route-specific rate limits, and forwards request IDs.
The upstream services authenticate their endpoints.

The default public API origin is `https://api.lexilingo.me`. Use the gateway's
health routes to check both upstreams after a deployment.

```bash
curl -fsS https://api.lexilingo.me/backend-health
curl -fsS https://api.lexilingo.me/ai-health
```

Follow the deployment procedure in [Workflow](WORKFLOW.md) for changes to
the Compose stack or the mounted nginx configuration.

## Standalone Kong profiles

These profiles can be run separately from the production gateway. Their API
key, ACL, and telemetry settings apply only to the standalone Kong instances.

- Local upstreams use `gateway/docker-compose.kong.yml` and `gateway/kong/kong.yml`.
- Hybrid upstreams use `gateway/docker-compose.kong.hybrid.yml` and `gateway/kong/kong.hybrid.yml`.
- Observability configs are under `gateway/observability/`.

### Standalone policy model

#### Authentication
- `key-auth` plugin enforces `X-Api-Key`.

#### Authorization
- `acl` plugin maps consumers to groups:
  - `mobile-app`
  - `admin-web`
  - `internal`
- Admin endpoints are restricted to `admin-web` and/or `internal`.

#### Quota / Rate limits
- Route-level `rate-limiting` plugin with separate thresholds for:
  - Backend public API
  - Admin routes
  - AI heavy endpoints (STT/TTS/chat)

#### Observability
- `correlation-id` plugin adds `X-Request-Id`.
- `prometheus` plugin exposes `/metrics` on Kong admin endpoint.
- `opentelemetry` plugin exports traces to OTel Collector.
- OTel Collector forwards traces to Jaeger.

### Run the standalone profile locally

Prerequisite:
- Existing network from root stack: `lexilingo-network`.
- Backend and AI services reachable as `backend-service:8000` and `ai-service:8001` in that network.

Start services:

```bash
cd gateway
docker compose -f docker-compose.kong.yml up -d
```

### Run the standalone hybrid profile

Use this profile when backend is on Render and AI is exposed through Cloudflare Tunnel.

```bash
cd gateway
docker compose -f docker-compose.kong.hybrid.yml up -d
```

Important:
- Update `gateway/kong/kong.hybrid.yml` when tunnel URL changes.

Gateway endpoints:
- Public gateway: `http://localhost:8008`
- Kong admin API: `http://localhost:8009`
- Prometheus UI: `http://localhost:9090`
- Grafana UI: `http://localhost:3001`
- Jaeger UI: `http://localhost:16686`

### Standalone health and auth checks

#### Health checks

```bash
curl http://localhost:8008/backend-health
curl http://localhost:8008/ai-health
```

#### Auth required endpoint

```bash
curl -i http://localhost:8008/api/v1/courses
```

Expected: `401` or `403`.

#### Authenticated call

```bash
curl -i http://localhost:8008/api/v1/courses \
  -H "X-Api-Key: replace-mobile-key"
```

### Standalone client integration

Use `http://localhost:8008` for clients of the local standalone profile.

Client policy:
- Send `X-Api-Key` for gateway auth.
- Continue sending Bearer JWT if backend still validates user identity.

### Standalone operating notes

1. Rotate API keys regularly.
2. Never expose Kong admin port publicly.
3. Restrict origin firewall to Cloudflare/APIM egress ranges.
4. Tune route limits based on real traffic.
5. Add dashboards and alerts for:
- 4xx/5xx spikes
- p95 latency
- consumer-level quota saturation

## Edge policy templates

- [Cloudflare](../../gateway/cloudflare/policy-template.md)
- [Azure API Management](../../gateway/apim/azure-apim-policy.xml)
