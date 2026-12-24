# Deployment

For one Linux server with PostgreSQL 16+, Redis, nginx, Python 3.12+ and uv.

## First installation

1. Create the system user and folders:
   ```bash
   sudo useradd --system --home /opt/avand avand
   sudo mkdir -p /opt/avand/releases /etc/avand /var/backups/avand
   ```
2. Create a PostgreSQL role and database `avand`, then enable the extension once as a superuser:
   ```bash
   sudo -u postgres psql -d avand -c "CREATE EXTENSION IF NOT EXISTS pg_trgm"
   ```
3. Copy `deploy/production.env.example` to `/etc/avand/avand.env`, fill every empty value, and run `sudo chmod 600 /etc/avand/avand.env`.
4. Set a memory limit and `maxmemory-policy volatile-lru` in Redis. Keep PostgreSQL and Redis closed to the public network.
5. Deploy a release (below), then install `deploy/avand@.service` in `/etc/systemd/system/` and run `sudo systemctl enable --now avand@8001 avand@8002`.
6. Get a TLS certificate, adapt `deploy/nginx.conf` to your domain, and reload nginx.
7. Register your account through the API and make it an admin with `python scripts/create_admin.py you@example.com` (with the environment file loaded).

## Releases

Pushing a tag such as `v1.0.0` runs the tests and publishes a release archive.

```bash
V=v1.0.0
sudo mkdir /opt/avand/releases/$V
sudo tar -xzf avand-$V.tar.gz -C /opt/avand/releases/$V
cd /opt/avand/releases/$V
sudo uv sync --locked --no-dev

# Back up first, then migrate once, before restarting any instance.
set -a; source <(sudo cat /etc/avand/avand.env); set +a
PGDATABASE_URL=${DATABASE_URL/+asyncpg/} sudo -E bash deploy/backup.sh
.venv/bin/alembic upgrade head

sudo ln -sfn /opt/avand/releases/$V /opt/avand/current
sudo systemctl restart avand@8001 && curl -f http://127.0.0.1:8001/api/v1/ready
sudo systemctl restart avand@8002 && curl -f http://127.0.0.1:8002/api/v1/ready
```

The virtual environment must be readable by the `avand` user. If uv uses its own downloaded Python, install a system Python instead.

### The upgrade to payments (`5a1f0c9d7e21`)

This migration is **not** compatible with the old code, so stop the application, back up, migrate, and start the new version. It renames `completed` orders to `paid`, marks other legacy statuses `cancelled`, and signs every user out once. Try it on a copy of the database first.

## Rollback

If the release has no new migration, point `current` at the previous folder and restart. Otherwise prefer a new fix release. `alembic downgrade` removes payment records and refresh tokens, so restore a backup into a new database if data is wrong.

## Backup and restore

Run `bash deploy/backup.sh` daily from cron or a systemd timer, and copy the files to another machine. Test a restore regularly:

```bash
createdb avand_restore
PGDATABASE_URL=postgresql://USER:PASSWORD@localhost/avand_restore bash deploy/restore.sh /var/backups/avand/FILE.dump
```

## Daily maintenance

Run `python scripts/cleanup_tokens.py` once a day. Unpaid orders are cancelled by the application itself.

## Monitoring

- Scrape `http://127.0.0.1:8001/metrics` and `:8002/metrics` with Prometheus, using job name `avand` and the `METRICS_TOKEN` as bearer token.
- Load `deploy/prometheus-alerts.yml`, and connect Alertmanager so the alerts reach a person.
- Point an external uptime check at `https://your-domain/api/v1/ready`.
- Read logs with `journalctl -u 'avand@*'`. Every line carries the request ID.
