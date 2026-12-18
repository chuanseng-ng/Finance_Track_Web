# Security Policy

## Supported versions

Only the latest commit on `main` is supported. Fixes are not backported.

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Report them
privately through GitHub's
[private vulnerability reporting](https://github.com/chuanseng-ng/Finance_Track_Web/security/advisories/new)
(Security tab → "Report a vulnerability"). Include the affected route or file,
steps to reproduce, and the impact you expect.

## Deployment notes

This is a single-user, self-hosted app holding personal financial data.

- It binds to localhost by default. Only enable `allow_remote` /
  `FINANCE_ALLOW_REMOTE` on a trusted network, and put it behind HTTPS
  (then set `FINANCE_SECURE_COOKIES=true`) if it is reachable beyond your LAN.
- Set a stable `FLASK_SECRET_KEY` and store the admin password as a hash
  (`admin_password_hash` / `FINANCE_ADMIN_PASSWORD_HASH`; generate one with
  `python -m setup.config` from `src/`).
- Never commit `src/cfg/user_config.yaml` or the `data/*.db` files.
