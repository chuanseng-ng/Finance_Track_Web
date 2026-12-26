# Remote access

The app holds your whole spending history behind one password. By default it
cannot be reached from outside your home network. It answers only from
localhost unless `allow_remote` is on, and even then your router must forward
a port to it. This page covers the safe ways to reach it from elsewhere, for
example when it runs on a NAS. In every option below, the app and its database
stay on the NAS: nothing is copied to a cloud service.

## Pick an approach

```mermaid
flowchart TD
    Q{"Who needs to reach it<br/>from outside?"}
    Q -- "Only you, from devices<br/>you can install an app on" --> TS["<b>Tailscale (recommended)</b><br/>Private network between your devices.<br/>No port forward, no public URL."]
    Q -- "You, from any browser<br/>(no app to install)" --> CF["<b>Cloudflare Tunnel + Access</b><br/>Public URL with a Cloudflare login in front.<br/>No port forward."]
    Q -- "Nobody" --> LAN["<b>LAN only</b><br/>Nothing to do."]
    CF -. "can't use Cloudflare?" .-> RP["Reverse proxy + HTTPS<br/>with port 443 forwarded"]
```

| | Tailscale | Cloudflare Tunnel + Access | Reverse proxy + port forward | Forward 7070 directly |
| --- | --- | --- | --- | --- |
| Router port forward | None | None | 443 | 7070 |
| Reachable from the internet | No (your devices only) | Yes, but behind a Cloudflare login | Yes: the app's login page | Yes, over plain HTTP |
| Works from any browser | No: needs the Tailscale app | Yes | Yes | Yes |
| Who can read the traffic | Nobody (end-to-end encrypted) | Cloudflare (it decrypts HTTPS at its edge) | Nobody | Anyone on the path |
| Extra login / 2FA | Your Tailscale account | Yes: Cloudflare Access | No | No |
| Needs | Free Tailscale account | A domain on Cloudflare (about $10/year); Tunnel and Access are free | A domain or DDNS, a certificate | — |
| `trusted_proxies` | `0` | `1` | `1` | — |
| Verdict | **Best for personal use** | Best if you need a normal URL | Fallback | **Don't** |

The rest of this page sets up each option. The [network
checklist](#network-checklist) applies to all of them.

## Tailscale (recommended)

Tailscale joins your NAS, phone and laptop into a private network (a
*tailnet*). Only devices signed in to your account can reach the NAS, traffic
is end-to-end encrypted, and the router needs no change, because both ends
connect out to Tailscale.

```mermaid
flowchart LR
    P([Phone / laptop<br/>with Tailscale]) -- "WireGuard, end-to-end<br/>encrypted" --> N["NAS (Tailscale package)"]
    N --> A["Finance Track :7070"] --> D[(finance.db)]
    X([Anyone else]) -. "no route" .-x N
```

1. **Install on the NAS.** On Synology: *Package Center → Tailscale*, open it
   and sign in. Turn off *key expiry* for the NAS in the Tailscale admin console
   (*Machines → … → Disable key expiry*) so it does not drop off the tailnet
   after six months.
2. **Install on each device** you use (iOS, Android, macOS, Windows, Linux) and
   sign in with the same account.
3. **Open the app** at `http://<nas-name>:7070`, using the NAS's Tailscale name
   (MagicDNS) or its `100.x.y.z` address. Keep `FINANCE_ALLOW_REMOTE=true` as
   for any Docker setup, and leave `trusted_proxies` at `0`.

**Optional: HTTPS with a real certificate.** Plain HTTP is already encrypted
inside the tailnet, but browsers mark it "not secure". To get
`https://<nas-name>.<tailnet>.ts.net`:

1. In the admin console, under *DNS*, enable MagicDNS and *HTTPS
   Certificates*.
2. Over SSH on the NAS, run:
   ```sh
   sudo tailscale serve --bg http://127.0.0.1:7070
   ```
   On Synology the CLI is at `/var/packages/Tailscale/target/bin/tailscale` if
   `tailscale` is not on the `PATH`.
3. Set `FINANCE_SECURE_COOKIES=true`, and publish the container port as
   `127.0.0.1:7070:7070` so the app is reachable only through `serve`. From
   then on use the `https://…ts.net` address everywhere, at home too: the
   login cookie is not sent over plain `http://`, so a LAN address cannot log in.

Leave `trusted_proxies` at `0` with Tailscale: only your own devices can
connect, so a shared login lockout does not matter. If the app logs its
one-time `X-Forwarded-For` warning after you enable `serve`, you may set it to
`1`, but only with the port published on `127.0.0.1`.

> [!NOTE]
> **Don't use Tailscale Funnel** for this app. Funnel publishes the service to
> the whole internet with no login in front of it. If you need a public URL,
> use Cloudflare Tunnel with Access (below), which keeps a login in front of
> the app.

If you share the tailnet with others, limit who can reach the NAS with
[Tailscale access controls](https://tailscale.com/kb/1018/acls). **WireGuard**
or the Synology *VPN Server* package also work; they need the VPN's port
forwarded on the router.

## Cloudflare Tunnel + Access

`cloudflared` runs next to the app on the NAS and opens an *outbound*
connection to Cloudflare. Cloudflare serves your domain over HTTPS and passes
requests down that connection. **Cloudflare Access** asks for a login (a
one-time code sent to your email, or Google, GitHub and others) before any
request reaches the app, so strangers never see its login page. This adds the
second factor the app itself lacks.

```mermaid
flowchart LR
    B([Any browser]) -- "HTTPS" --> E["Cloudflare edge<br/>Access login"]
    E -- "outbound tunnel<br/>(no port forward)" --> C["cloudflared<br/>(NAS)"]
    C -- "HTTP finance-track:7070<br/>+ X-Forwarded-For" --> A["Finance Track"] --> D[(finance.db)]
    X([Port scan of your IP]) -. "nothing open" .-x A
```

**Trade-offs.** Cloudflare decrypts HTTPS at its edge, so it can see the pages
(your spending data) as they pass through. If that is not acceptable, use
Tailscale. If the NAS is off, the site is down. Uploads are limited to 100 MB
on the free plan (the app's Excel import cap is 10 MB).

### 1. Create the tunnel

1. Add your domain to Cloudflare (its nameservers must point at Cloudflare).
2. In the Cloudflare dashboard, open *Zero Trust → Networks → Tunnels*, create
   a tunnel of type *Cloudflared*, and copy its **token**. (Dashboard menu
   names change from time to time; the tunnel and its token are what matter.)
3. Add a **public hostname** to the tunnel: for example `finance.example.com`,
   service type `HTTP`, URL `finance-track:7070` (the Compose service name
   below).

### 2. Run the app and `cloudflared` together

On Synology use *Container Manager → Project → Create* with this
`compose.yaml` (or `sudo docker compose up -d` over SSH). Build the
`finance-track-web` image first ([Deployment](deployment.md#docker)).

```yaml
services:
  finance-track:
    image: finance-track-web
    restart: unless-stopped
    environment:
      FINANCE_ALLOW_REMOTE: "true"      # requests come from the cloudflared container
      FINANCE_TRUSTED_PROXIES: "1"      # take the visitor's IP from X-Forwarded-For
      FINANCE_SECURE_COOKIES: "true"    # visitors use HTTPS
      FLASK_SECRET_KEY: ${FLASK_SECRET_KEY}
      FINANCE_ADMIN_USERNAME: ${FINANCE_ADMIN_USERNAME}
      FINANCE_ADMIN_PASSWORD_HASH: ${FINANCE_ADMIN_PASSWORD_HASH}
      PUID: "1026"                      # owner of the data folder (id <user>)
      PGID: "100"
    volumes:
      - /volume1/docker/finance/data:/app/data
    # No "ports:" on purpose: only cloudflared can reach the app.

  cloudflared:
    image: cloudflare/cloudflared:latest   # pin a version tag if you prefer
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      TUNNEL_TOKEN: ${TUNNEL_TOKEN}
    depends_on:
      - finance-track
```

Put the secrets in a `.env` file next to `compose.yaml` (readable only by you)
rather than in the file itself:

```sh
FLASK_SECRET_KEY='<long random string>'
FINANCE_ADMIN_USERNAME='<username>'
FINANCE_ADMIN_PASSWORD_HASH='<hash from: sudo docker run --rm -it finance-track-web python -m setup.config>'
TUNNEL_TOKEN='<token from step 1>'
```

Keep the **single quotes**: the password hash contains `$` signs, which Compose
would otherwise try to expand as variables.

Leaving out `ports:` is what makes `trusted_proxies: 1` safe. The app is
reachable only through the tunnel, so nobody can send it a forged
`X-Forwarded-For` directly. If you also want LAN access, use the Cloudflare
URL, or Tailscale with a separate port published on `127.0.0.1` only.

### 3. Put Cloudflare Access in front

1. In *Zero Trust → Access → Applications*, add a **self-hosted** application
   for `finance.example.com`.
2. Add a policy: action **Allow**, include **Emails** = your address (and
   anyone else who should get in).
3. Under login methods, keep **One-time PIN** (a code sent to that email) or
   add Google, GitHub and so on.

Now a visitor must pass the Access login *and* the app's own login.

### 4. Check that the app sees real visitor IPs

Cloudflare adds the visitor's address as the last `X-Forwarded-For` entry,
which is the one `trusted_proxies: 1` reads. Check it once with your own setup:

1. Turn Wi-Fi off on your phone, so it uses mobile data, and open the site.
2. Sign in to Access, then enter a **wrong** app password.
3. Check the app's log (*Container Manager → Container → finance-track → Log*)
   for a line like `Failed login from 198.51.100.7 (1 of 5 allowed in 5 min).`
   The address must be your phone's public IP, not a `172.x` Docker address.

If it shows the Docker address, the proxy count is wrong: fix it before you rely
on the login lockout.

## Reverse proxy with HTTPS

Use this when neither Tailscale nor Cloudflare fits. A reverse proxy (the DSM
reverse proxy, nginx, Caddy, Traefik) ends HTTPS and passes requests on to the
app, and the router forwards port 443 to it. Anyone on the internet can reach
the app's login page, so follow the [network checklist](#network-checklist).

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
when two proxies are chained (for example Cloudflare's proxied DNS in front of
nginx). When the setting is `0` and a request carries `X-Forwarded-For`, the
app logs a one-time warning that suggests it.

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

- [ ] **Router:** forward nothing for Tailscale or Cloudflare Tunnel; only 443
      for a reverse proxy, or the VPN's port for WireGuard. Never 7070, and
      never the NAS admin ports (5000/5001).
- [ ] **UPnP off** on the router, so nothing opens ports by itself.
- [ ] **Firewall** (DSM *Control Panel → Security → Firewall*): allow 7070
      only from the LAN subnet, the Tailscale range (`100.64.0.0/10`) or
      localhost; allow 443 from anywhere only if you use a reverse proxy.
- [ ] **Strong password** for the app login, and 2FA on the NAS admin account
      and on your Tailscale or Cloudflare account. The app itself has no 2FA.
- [ ] **Updates:** keep the NAS, Tailscale or `cloudflared`, the proxy and the
      image (`docker build` from the latest code) up to date.
- [ ] **Backups:** see [Data & backups](data.md).
- [ ] **Watch the log** for `Failed login from …` lines (every failed login
      is logged with the client address, and the one that starts a lockout
      says so) and for the one-time `X-Forwarded-For` warning.

See also [Configuration](configuration.md) and [Deployment](deployment.md).
