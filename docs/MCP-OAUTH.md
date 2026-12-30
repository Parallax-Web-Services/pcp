# Connect an assistant through OAuth

Each installation handles sign-in and issues its own access tokens. The panel uses the [MCP authorization flow](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) for public clients with dynamic registration and an authorization code. An OAuth connection gets read-only access for one hour. For clients that need a manually provisioned token, see [MCP connections](MCP.md).

## Connect

1. Give your assistant the HTTPS MCP URL shown in **MCP connections**. Choose OAuth sign-in and open the panel in your browser.
2. Check the panel hostname, your username and the app's return address. The app supplies its own display name. Approve a loopback address only for a desktop app you just started on this device.
3. Select the tools and sites to share. A site includes every domain attached to it, including domains added later. Individual selections follow the site through a primary domain change. **All current and future sites** also includes sites you gain access to later.
4. Choose **Allow selected access**. Server and fleet tools require an operator account and the all-sites option. OAuth clients cannot request operations such as deployments or DNS changes.
5. Open **MCP connections** and choose **Revoke** beside the app to end access early. Otherwise reconnect when the hour expires. This flow issues no refresh token.

## Configure an installation

Apply the panel migrations and set `PCP_PUBLIC_HOST` to the installation's canonical hostname. Forward the routes below to the dashboard through HTTPS. Preserve the original host, the trusted proxy's HTTPS indication and the Authorization header. Keep client secrets, authorization codes, state parameters and tokens out of proxy and application logs. HTTP is available for local testing only with `APP_ENV=local` and both endpoints on loopback.

Public registration accepts an HTTP callback on `127.0.0.1`, `[::1]` or `localhost` with an explicit port. For a hosted integration, add the exact HTTPS callback supplied by the application to the panel environment. Separate multiple URLs with commas. For example, an installation might use these settings.

```dotenv
PCP_PUBLIC_HOST=panel.example.org
PCP_OAUTH_REDIRECT_URIS=https://assistant.example.org/oauth/callback,https://other.example.org/return
```

Use a simple path containing letters, digits, slashes, periods, underscores or hyphens. Wildcards, embedded credentials, query strings, fragments and relative path segments are rejected. Reload the panel's configuration after changing the list. Removing a URL prevents new approvals and exchanges for that address. Revoke existing tokens separately.

## Integrate a client

An unauthenticated `POST /mcp` returns a 401 Bearer challenge with the protected resource metadata URL. The server publishes its endpoints through [protected resource metadata](https://www.rfc-editor.org/rfc/rfc9728.html) and [authorization server metadata](https://www.rfc-editor.org/rfc/rfc8414.html).

| Method and path | Purpose |
| --- | --- |
| `GET /.well-known/oauth-protected-resource/mcp` | Discover the resource URI, issuer and `mcp:read` scope. Also available at `/.well-known/oauth-protected-resource`. |
| `GET /.well-known/oauth-authorization-server` | Discover the registration, authorization, token and revocation endpoints. |
| `POST /oauth/register` | Register a public client with JSON. |
| `GET /oauth/authorize` | Open the login and consent page in the user's browser. The panel handles the consent POST. |
| `POST /oauth/token` | Exchange the code using a form-encoded request. |
| `POST /oauth/revoke` | Revoke the access token using a form-encoded request. |

Use [dynamic client registration](https://www.rfc-editor.org/rfc/rfc7591.html) with one to five callback URLs and `token_endpoint_auth_method` set to `none`. For example, a desktop app listening on port 41623 could send this JSON.

```json
{
  "client_name": "Desktop assistant",
  "redirect_uris": ["http://127.0.0.1:41623/oauth/callback"],
  "token_endpoint_auth_method": "none",
  "grant_types": ["authorization_code"],
  "response_types": ["code"]
}
```

Keep the returned `client_id` with this installation's issuer and registered callback. Complete the first approval within 24 hours. Each approval renews the registration for 90 days. Register again if the registration expires or the callback port changes.

1. Generate a fresh verifier and [PKCE S256 challenge](https://www.rfc-editor.org/rfc/rfc7636.html) for each request. Generate a separate unpredictable `state` value and bind both to this login attempt.
2. Send `response_type=code`, `client_id`, `redirect_uri`, `scope=mcp:read`, `state`, `code_challenge_method=S256`, `code_challenge` and `resource` to the authorization endpoint. Use the exact resource from discovery, including the `/mcp` path. Consent expires in ten minutes.
3. Verify the returned `state` and [issuer](https://www.rfc-editor.org/rfc/rfc9207.html) before accepting a response. A declined request returns `error=access_denied`.
4. Within two minutes, send `grant_type=authorization_code`, `code`, `code_verifier`, `client_id`, `redirect_uri` and `resource` to the token endpoint. Reuse the original client, redirect URI and resource values exactly. Each code works once. A repeat exchange with the same proof revokes the previously issued token, following [RFC 6749](https://www.rfc-editor.org/rfc/rfc6749.html#section-4.1.2).
5. Protect the returned access token and present it only in the `Authorization: Bearer` header on requests to this installation's `/mcp`. To disconnect, submit `client_id` and `token` to the [revocation endpoint](https://www.rfc-editor.org/rfc/rfc7009.html).
