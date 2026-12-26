# Deployment

The app ships as a Docker image. This page covers building and running it, the
data volume and its permissions, and a step-by-step guide for a Synology NAS.

```mermaid
flowchart LR
    subgraph Host["Docker host / NAS"]
        direction LR
        P[":7070 published port"] --> C
        subgraph C["Container: finance-track-web"]
            EP["entrypoint (root)<br/>chown /app/data → PUID:PGID<br/>drop privileges"] --> APP["Flask app (appuser)<br/>:7070 · HEALTHCHECK /healthz"]
        end
        APP --> V[("Volume → /app/data<br/>finance.db")]
        CFG["-e FINANCE_* env vars<br/>or user_config.yaml mounted read-only"] -.-> APP
    end
    U([Browser]) --> P
```

## Docker

**Build:**

```sh
# From local checkout
docker build -t finance-track-web .

# From remote repository
docker build -t finance-track-web https://github.com/chuanseng-ng/Finance_Track_Web.git
```

The image is built in two stages (`Dockerfile`): a **builder** stage carries the
compiler toolchain (`gcc`/`g++`/`cargo`/…) and installs all dependencies into an
isolated `/opt/venv`; the **runtime** stage copies only that venv plus the app
source, keeping just the shared runtime libs (`libstdc++`/`libgcc`/`libgomp`).
This drops the final image from ~1.9 GB to ~645 MB.

Dependencies are installed from `uv.lock` (exact pinned versions with hashes),
so rebuilding the same commit gives the same image.

**Configure at runtime, never at build time.** `src/cfg/user_config.yaml` is
excluded from the build context, so secrets are not baked into the image. Pass
config with `-e` (or bind-mount a YAML read-only, see below). Generate the
password hash once:

```sh
docker run --rm -it finance-track-web python -m setup.config
```

**Run:**

```sh
docker run -d --name finance -p 7070:7070 \
  -e FINANCE_ALLOW_REMOTE=true \
  -e FINANCE_ADMIN_USERNAME=admin \
  -e 'FINANCE_ADMIN_PASSWORD_HASH=scrypt:32768:8:1$...' \
  -e FLASK_SECRET_KEY="$(openssl rand -hex 32)" \
  -v finance_data:/app/data \
  finance-track-web
```

Single-quote the hash so the shell does not expand its `$`. App is available at
[http://localhost:7070](http://localhost:7070).

The `/app/data` volume persists the SQLite database (`finance.db`) across
container restarts. Upgrading a container whose volume still holds per-year
`expenses_YYYY.db` files merges them on the first start (see [Upgrading from per-year files](data.md#upgrading-from-per-year-files)); the backup folder is created inside the volume. Back up
from the host with
`docker exec finance python -c "import sqlite3; s=sqlite3.connect('/app/data/finance.db'); d=sqlite3.connect('/app/data/finance-backup.db'); s.backup(d)"`
(the image has no `sqlite3` CLI), then copy `finance-backup.db` out of the volume. Set a fixed `FLASK_SECRET_KEY` (otherwise every restart logs everyone
out). To keep the other settings (API key, SMTP) in a file instead, mount it
read-only:
`-v /path/to/user_config.yaml:/app/src/cfg/user_config.yaml:ro`.

> **⚠️ `allow_remote` + published ports:** with the secure default
> `allow_remote: false`, the localhost guard (`setup/auth.py`) returns **403 for
> every request** whose source IP isn't `127.0.0.1`/`::1`, *including*
> `/healthz` and `/login`. Traffic through a published port (`-p 7070:7070`)
> comes from the Docker bridge gateway (e.g. `172.17.0.1`), so every route 403s
> from your host while the container's own `HEALTHCHECK` (which calls from
> inside) still reports *healthy*. Set `-e FINANCE_ALLOW_REMOTE=true` to use
> the app through a published port. The startup log warns about this, and the
> first 403 for each address is logged with the rejected IP.

To reach the app from outside your network (Tailscale, Cloudflare Tunnel, or
a reverse proxy with HTTPS and `FINANCE_TRUSTED_PROXIES=1`), see
[Remote access](remote-access.md).

**Data-directory permissions (`PUID`/`PGID`).** The app runs as `appuser`
(uid `100`, gid `101`). The container starts as root only long enough for its
entrypoint (`docker/entrypoint.py`) to `chown` `/app/data` to `PUID:PGID`
(default `100:101`) when the owner differs, then drops to that uid/gid. A named
volume needs nothing. For a host-folder bind mount, set `PUID`/`PGID` to the
folder owner's ids (`id <user>` on the host), e.g.
`-e PUID=1026 -e PGID=100 -v /srv/finance:/app/data`. If you run with
`--user`, no chown happens, so make the folder writable yourself
(`chown -R 100:101 <host dir>`). An unwritable data dir is logged at startup,
and `/healthz` logs the underlying error and returns 503.

> **Rotate credentials from older images.** Images built before
> `user_config.yaml` was excluded from the build context contain it in a layer.
> Rebuild them, delete old copies (registries, `docker save` tarballs), and
> rotate the admin password, exchange-rate API key and SMTP password they held.

## Synology NAS

Build the image **on the NAS** so its architecture matches the NAS CPU
(avoids `exec format error` / emulation), then run it via **Container Manager**
(auto-restart, log/port/volume UI). The first build is slow on NAS hardware
because some wheels compile from source; later rebuilds are layer-cached.

1. **Prepare config outside the image.** Do not create
   `src/cfg/user_config.yaml` in the build folder (it is excluded from the
   build anyway). Either use the environment variables below, or copy
   `src/cfg/user_config_copy.yaml` to a NAS folder such as
   `/volume1/docker/finance/user_config.yaml`, fill it in, and mount it
   read-only (step 3).
2. **Build on the NAS** (SSH in, `cd` into the repo, or use Container Manager's
   *Image → Build* with the project folder as context). Over SSH, run Docker
   with **`sudo`**: on Synology only root can use the Docker daemon, so your
   account needs to be in the DSM *administrators* group, and DSM asks for its
   password.
   ```sh
   sudo docker build -t finance-track-web .
   ```
   - `permission denied while trying to connect to the Docker daemon socket at
     unix:///var/run/docker.sock` means the command ran without `sudo`. Run it
     again with `sudo`. Every other `docker` command over SSH (`run`, `compose`,
     `logs`, `images`) needs it too.
   - `DEPRECATED: The legacy builder is deprecated ... Install the buildx
     component` is only a warning: DSM's Docker ships without `buildx`, so it
     uses the classic builder, which builds this image fine. Nothing needs
     installing.
   - Avoid giving your account direct access to `/var/run/docker.sock`
     (a `docker` group plus `chown` on the socket): DSM resets the socket's
     owner on reboot and on Container Manager updates, and Docker access is
     equivalent to root anyway.
3. **Run via Container Manager**: create a container from the
   `finance-track-web` image with:
   - **Port:** host `7070` → container `7070`
   - **Volume:** a NAS folder on the NAS's own volume (not a network share
     mounted from elsewhere; see [Data safety](data.md#data-safety)), e.g.
     `/volume1/docker/finance/data` → **`/app/data`** (only this path: never mount onto `/app` or `/app/src`,
     which hides `main.py`). Optional second mapping for the config file:
     `/volume1/docker/finance/user_config.yaml` →
     `/app/src/cfg/user_config.yaml` (read-only).
   - **Environment:**
     - `FINANCE_ALLOW_REMOTE` = `true` (required to reach the app through the
       published port)
     - `FINANCE_ADMIN_USERNAME`, `FINANCE_ADMIN_PASSWORD_HASH` (generate the
       hash over SSH with
       `sudo docker run --rm -it finance-track-web python -m setup.config`)
     - `FLASK_SECRET_KEY`: a fixed random string (otherwise sessions/CSRF reset
       on every restart)
     - `PUID` / `PGID`: the owner of the data folder. Shared folders created in
       DSM are usually owned by your DSM user (find the ids with `id <user>`
       over SSH, typically `1026` and `100`). The entrypoint chowns the folder
       to these ids on start, then drops root.
   - **Auto-restart:** enabled (survives NAS reboots)
   - Do **not** set a custom user in Container Manager: the entrypoint needs
     to start as root to fix the folder ownership. If you must, `chown -R`
     the data folder to that uid/gid yourself.

If `/healthz` returns 503 or pages error, check the container log: an
unwritable `/app/data` is reported at startup with the uid/gid it ran as.

If the container keeps restarting, run `sudo docker logs --tail 30 finance`.
`entrypoint: error: the app runs as 100:101 and cannot read
/app/src/cfg/user_config.yaml` means the mounted config file is readable only
by its owner (your DSM user), while the app runs as `PUID:PGID` (`100:101`
unless set). Either set `PUID`/`PGID` to the file's owner (`id -u; id -g`
over SSH), or hand the file to the app's user with
`sudo chown 100:101 user_config.yaml && sudo chmod 400 user_config.yaml`.
Avoid `chmod 644`: it makes the passwords readable by every NAS account.

**Updating to a new version.** The data lives in the mounted folder, not in
the container, so an update is: back up, rebuild, replace the container.

1. Back up the database (see [Data safety](data.md#data-safety)):
   `sudo docker exec finance python -c "import sqlite3; s=sqlite3.connect('/app/data/finance.db'); d=sqlite3.connect('/app/data/finance-backup.db'); s.backup(d)"`
2. `git pull` in the repo folder (or replace it with the latest download).
3. `sudo docker build -t finance-track-web .` (fast: unchanged layers are reused).
4. Replace the container with the same port, volume, environment and
   `PUID`/`PGID` as before: in Container Manager, note the old container's
   settings, delete it (not the image or the folder) and create a new one
   from `finance-track-web`; or over SSH,
   `sudo docker stop finance && sudo docker rm finance`, then the same
   `docker run` as before. Use your container's real name (`sudo docker ps -a`
   lists them) and keep `FLASK_SECRET_KEY` unchanged so nobody is logged out.
5. Check `sudo docker logs --tail 30 finance`, then free the old image with
   `sudo docker image prune`.

**Access from outside your home network.** Do not forward port 7070 on your
router. Use Tailscale (Package Center), Cloudflare Tunnel (a `cloudflared`
container next to the app), or the DSM reverse proxy with a Let's Encrypt
certificate; [Remote access](remote-access.md) walks through each, with a
Compose file for the tunnel and the firewall settings.

**Where is the built image?** A locally built Docker image is **not a file in
your repo folder** — it lives in the Docker daemon's storage on the NAS, under
`/var/lib/docker/` (Synology DSM 7 puts this on `/volume1/@docker/`). You don't
access it by path; you manage it through Docker/Container Manager. To confirm it
built and see its size:
```sh
sudo docker images finance-track-web
```
It appears in **Container Manager → Image** as `finance-track-web:latest`. To
move it to another machine without rebuilding, export it with
`sudo docker save finance-track-web -o finance-track-web.tar` and load it
elsewhere with `sudo docker load -i finance-track-web.tar`.
