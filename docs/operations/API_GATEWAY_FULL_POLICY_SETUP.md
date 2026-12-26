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

## Edge policy templates

- [Cloudflare](../../gateway/cloudflare/policy-template.md)
