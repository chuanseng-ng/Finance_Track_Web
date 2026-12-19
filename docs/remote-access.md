# Remote access

The app holds your whole spending history behind one password. By default it
cannot be reached from outside your home network. It answers only from
localhost unless `allow_remote` is on, and even then your router must forward
a port to it. This page covers the safe ways to reach it from elsewhere, for
example when it runs on a NAS.

## Pick an approach

```mermaid
flowchart TD
    Q{"Who needs to reach it<br/>from outside?"}
    Q -- "Only you / your devices" --> VPN["<b>VPN (recommended)</b><br/>Tailscale, WireGuard or the NAS's VPN server.<br/>No port forward; the app stays LAN-only."]
    Q -- "A browser with no VPN client" --> RP["<b>Reverse proxy + HTTPS</b><br/>Forward only 443 to the proxy.<br/>Set trusted_proxies: 1."]
    Q -- "Nobody" --> LAN["<b>LAN only</b><br/>No port forward. Nothing to do."]
```

| Approach | Exposed to the internet | Effort | Notes |
| --- | --- | --- | --- |
| **VPN** | The VPN's port only (none with Tailscale) | Low | The app keeps its LAN-only setup. Best choice for a personal finance app. |
| **Reverse proxy + HTTPS** | Port 443 | Medium | Anyone on the internet can reach the login page; follow the checklist below. |
| **Forward port 7070 directly** | The app itself, over plain HTTP | Low | **Don't.** The password and session cookie cross the internet unencrypted. |

## VPN (recommended)

Install a VPN on the NAS or router and connect to it before opening the app:

- **Tailscale**: an install on the NAS and on each device. No router change.
- **WireGuard**, or the VPN Server package on a Synology NAS: forward only the
  VPN's port.

Use the app's LAN address (`http://<nas-ip>:7070`) once connected. No app
setting changes beyond the usual `allow_remote: true` for Docker.

## Reverse proxy with HTTPS

A reverse proxy (the DSM reverse proxy, nginx, Caddy, Traefik) ends HTTPS and
passes requests on to the app.

```mermaid
flowchart LR
    B([Browser]) -- "HTTPS :443" --> R[Router]
    R -- "port forward 443 only" --> P["Reverse proxy<br/>(TLS certificate)"]
    P -- "HTTP 127.0.0.1:7070<br/>+ X-Forwarded-For / -Proto" --> A[Finance Track]
    L([LAN device]) -. "blocked: 7070 not<br/>reachable directly" .-x A
```

### App settings

| Setting | Value | Why |
| --- | --- | --- |
| `allow_remote` / `FINANCE_ALLOW_REMOTE` | `true` | Internet clients are not localhost |
| `trusted_proxies` / `FINANCE_TRUSTED_PROXIES` | `1` (one proxy in front) | See below |
| `FINANCE_SECURE_COOKIES` | `true` | The session cookie is sent over HTTPS only |
| `FLASK_SECRET_KEY` | a fixed random string | Sessions survive restarts |

**Why `trusted_proxies`.** Behind a proxy every request comes from the proxy's
address. With the default `0` the app cannot tell clients apart:

- The login rate limit (5 failures in 5 minutes) is per address. One attacker
  guessing passwords locks *everyone* out for five minutes.
- If the proxy connects from `127.0.0.1`, every internet request looks local
  and passes the localhost guard.

With `trusted_proxies: 1` the app takes the client address from the last
`X-Forwarded-For` entry (the one your proxy added) and the scheme from
`X-Forwarded-Proto`. Entries a client adds itself are ignored. Use `2` only
when two proxies are chained (for example Cloudflare in front of nginx). When
the setting is `0` and a request carries `X-Forwarded-For`, the app logs a
one-time warning that suggests it.

> [!WARNING]
> Trust the header only when **the proxy is the only way in**. If clients can
> still reach port 7070 directly, they can send their own `X-Forwarded-For`
> and pick the address the rate limit and localhost guard see. Publish the
> port on localhost only (`-p 127.0.0.1:7070:7070`), or block 7070 in the
> firewall for everything but the proxy.

### Proxy settings

- Forward to `http://127.0.0.1:7070` (or the container's address).
- Send `X-Forwarded-For` and `X-Forwarded-Proto` (nginx:
  `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` and
  `proxy_set_header X-Forwarded-Proto $scheme;`; in DSM add them under
  *Custom Header* if they are missing).
- Pass the original `Host` header (nginx: `proxy_set_header Host $host;`). The
  app does not trust `X-Forwarded-Host`, and CSRF checks on HTTPS compare the
  `Referer` with the host.
- Use a real certificate (Let's Encrypt).

On a **Synology NAS**: create the rule under *Control Panel → Login Portal →
Advanced → Reverse Proxy* (source `HTTPS`, your hostname, port `443`;
destination `HTTP`, `localhost`, `7070`). Get the certificate under *Control
Panel → Security → Certificate*.

## Network checklist

- [ ] **Router:** forward only 443 (proxy) or the VPN port. Never 7070, and
      never the NAS admin ports (5000/5001).
- [ ] **UPnP off** on the router, so nothing opens ports by itself.
- [ ] **Firewall** (DSM *Control Panel → Security → Firewall*): allow 7070
      only from the LAN subnet or localhost; allow 443 from anywhere only if
      you use the proxy.
- [ ] **Strong password** for the app login, and 2FA on the NAS admin account.
      The app itself has no 2FA, which is another reason to prefer a VPN.
- [ ] **Updates:** keep the NAS, the proxy and the image (`docker build` from
      the latest code) up to date.
- [ ] **Backups:** see [Data & backups](data.md).
- [ ] **Watch the log** for repeated `429` login lockouts or the
      `X-Forwarded-For` warning.

See also [Configuration](configuration.md) and [Deployment](deployment.md).
