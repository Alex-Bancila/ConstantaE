# Deploying the backend

How to run the backend on one server behind HTTPS ([#109](https://github.com/Alex-Bancila/ConstantaE/issues/109)).
Everything runs in Docker from [`deploy/compose.yml`](../deploy/compose.yml):

```text
internet ──HTTPS──▶ caddy ──▶ api ──▶ db (Postgres + pgvector)
                              worker ─▶ redis (job queue, live results, caches)
                    backup ── daily pg_dump of db into deploy/backups
```

Only Caddy is reachable from outside. It gets and renews the HTTPS certificate on its own.

## 1. What you need

- **A Linux server** (Ubuntu 24.04 works) with **at least 4 GB of RAM** and about
  15 GB of disk. Real mode loads PyTorch, the image detector and the law embedding model,
  so 1–2 GB free tiers are not enough. Add swap if you have exactly 4 GB:
  ```bash
  sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
  ```
- **Ports 80 and 443 open** to the internet (the provider's firewall and `ufw`, if used).
  Let's Encrypt checks port 80 before it issues the certificate.
- **A hostname** pointing at the server:
  - your own domain: an `A` record such as `api.example.ro` → the server's IP, or
  - no domain: `<ip-with-dashes>.sslip.io`, e.g. `203-0-113-10.sslip.io` for
    `203.0.113.10`. It resolves to that IP with no sign-up.
- **An Anthropic API key** for the legal report.

## 2. Install Docker and get the code

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"   # then log out and back in
git clone https://github.com/Alex-Bancila/ConstantaE.git
cd ConstantaE
```

## 3. Settings and secrets

```bash
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
openssl rand -hex 24              # paste this as POSTGRES_PASSWORD
nano deploy/.env                  # DOMAIN, POSTGRES_PASSWORD, LLM_API_KEY
```

The secrets live only in `deploy/.env` on the server. It is git-ignored; never commit it,
paste it in a chat or put it in an issue.

## 4. Start it

```bash
docker compose -f deploy/compose.yml up -d --build
```

The first build downloads PyTorch and takes several minutes. Then, once:

```bash
docker compose -f deploy/compose.yml run --rm api python -m app.db              # analyses tables
docker compose -f deploy/compose.yml run --rm api python -m app.ai.rag.ingest    # law texts for the legal report
```

## 5. Check it

```bash
curl https://$DOMAIN/health                       # {"status":"ok"}
docker compose -f deploy/compose.yml ps           # api "healthy", everything "running"
docker compose -f deploy/compose.yml logs -f api  # follow the API log
```

The first real analysis downloads the models (about 1 GB, kept in the `hf-cache`
volume), so it is much slower than the ones after it.

Docker restarts any service that stops, and the `api` health check calls `/health` every
30 seconds. Logs are rotated (3 × 10 MB per service), because they contain page addresses
and IPs. For a warning when the whole server is down, add `https://$DOMAIN/health` to a
free uptime monitor such as UptimeRobot.

## 6. Point the extension at it

The extension's backend address is fixed at build time, and its host permission is
derived from it:

- **Release builds** (#111): set the repository variable `WXT_API_URL` to
  `https://$DOMAIN` (Settings → Secrets and variables → Actions → Variables).
- **Local build**: `WXT_API_URL=https://$DOMAIN npm run build` in `extension/`.

## Updating

```bash
git pull
docker compose -f deploy/compose.yml up -d --build
```

When the law texts or the chunking change, run the `ingest` command from step 4 again.
It updates the stored articles and removes the ones that no longer exist.

## Backups

The `backup` service dumps the database once a day into `deploy/backups/` and deletes
dumps older than `BACKUP_KEEP_DAYS` (default 7). The dumps contain everything in the
database, so only root can read them on the server.

A backup on the same disk doesn't survive losing the server, so copy them off now and
then. From your own PC:

```bash
ssh user@server 'docker compose -f ConstantaE/deploy/compose.yml exec -T backup tar -C /backups -cf - .' > constantae-backups.tar
```

To make one right now, for example before an update:

```bash
docker compose -f deploy/compose.yml exec backup pg_dump --format=custom --no-owner --file=/backups/constantae-manual-$(date +%F).dump
```

To restore a dump (this replaces the current data):

```bash
docker compose -f deploy/compose.yml exec backup pg_restore --clean --if-exists --no-owner -d constantae /backups/constantae-<date>.dump
```

## Testing the stack on your own PC

Set `DOMAIN=localhost`, `AI_MODE=mock`, `HTTP_PORT=8080` and `HTTPS_PORT=8443` in
`deploy/.env`. Caddy then uses its own local certificate instead of Let's Encrypt:

```bash
curl -k https://localhost:8443/health
docker compose -f deploy/compose.yml down        # add -v to also delete the data volumes
```

## Before going public

- Rate limiting for `/analyze` and log-in ([#85](https://github.com/Alex-Bancila/ConstantaE/issues/85)) should be merged first.
- The image downloader must refuse internal addresses (`localhost`, private and link-local
  ranges such as the cloud metadata address `169.254.169.254`, the stack's own `db` and
  `redis`), also after redirects. Today any image URL is fetched from the server, and the
  error text that comes back lets anyone probe the server's network.
- When accounts land ([#78](https://github.com/Alex-Bancila/ConstantaE/issues/78)), their token secret goes in `deploy/.env` too.
