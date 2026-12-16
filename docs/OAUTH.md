# OAuth 2.1 hosted connector

SVAF's HTTP MCP endpoint can run as a **protected resource** behind any OAuth
2.1 / OIDC authorization server (Keycloak, Auth0, Entra ID, Google, etc.).
This is the deployment pattern for hosted chat connectors.

## Environment

```bash
SVAF_MCP_TRANSPORT=http
SVAF_MCP_HOST=0.0.0.0
SVAF_MCP_PORT=8090
SVAF_OAUTH_ISSUER=https://idp.example/realms/svaf
SVAF_OAUTH_JWKS_URL=https://idp.example/realms/svaf/protocol/openid-connect/certs
SVAF_OAUTH_AUDIENCE=https://svaf.example/mcp
SVAF_OAUTH_RESOURCE=https://svaf.example/mcp
```

- `SVAF_MCP_TOKEN` remains supported for static bearer/API-key clients.
- If both are configured, either a matching static token or a valid OAuth JWT is
  accepted.
- Non-loopback HTTP refuses to start with neither auth mode configured.

## Discovery endpoint

```text
GET /.well-known/oauth-protected-resource
```

returns:

```json
{
  "resource": "https://svaf.example/mcp",
  "authorization_servers": ["https://idp.example/realms/svaf"],
  "bearer_methods_supported": ["header"]
}
```

A `401` response includes:

```text
WWW-Authenticate: Bearer resource_metadata="https://svaf.example/.well-known/oauth-protected-resource"
```

## Token validation

SVAF verifies:

- signature using the issuer JWKS
- `iss` equals `SVAF_OAUTH_ISSUER`
- `exp` is valid
- `aud` equals `SVAF_OAUTH_AUDIENCE` when configured

Algorithms: `RS256`, `ES256`.

The connector asks the configured authorization server for a token for the
resource, then sends `Authorization: Bearer <jwt>` to `/mcp`.

## Scope of this implementation

SVAF is a **resource server**, not an authorization server. It does not issue
tokens, register clients or store user passwords; use your identity provider for
that. This is deliberate: production OAuth belongs in a maintained IdP, not in
the video index.

Put TLS in front of the endpoint (reverse proxy or tunnel). The server itself
does not terminate TLS.
