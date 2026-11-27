# Runbook

All commands run on the server, in the `sixthai-app` folder. `make` wraps `docker compose -f infra/docker-compose.yml --env-file .env`.

## Start, stop, logs
- Start: `make up`
- Stop: `make down` (data volumes stay)
- Status: `docker compose -f infra/docker-compose.yml --env-file .env ps` (every service should say `healthy`)
- Logs, all services: `make logs`
- Logs, one service: `docker compose -f infra/docker-compose.yml --env-file .env logs -f --tail=200 worker`

## Backup and restore
- A `backup` service dumps Postgres every 24 hours into the `backups` volume and keeps 7 files (`infra/backup.sh`).
- Dump now: `make backup`
- Copy a dump off the server (a backup on the same disk is not a backup): `docker compose -f infra/docker-compose.yml --env-file .env cp backup:/data/backups/. ./backups-copy/`. Do not commit that folder.
- Restore:
  1. `docker compose -f infra/docker-compose.yml --env-file .env stop api worker retention`
  2. `docker compose -f infra/docker-compose.yml --env-file .env exec -T postgres psql -U sixthai -d postgres -c "DROP DATABASE sixthai;" -c "CREATE DATABASE sixthai;"`
  3. `gunzip -c sixthai-YYYYmmdd-HHMMSS.sql.gz | docker compose -f infra/docker-compose.yml --env-file .env exec -T postgres psql -U sixthai -d sixthai`
  4. `docker compose -f infra/docker-compose.yml --env-file .env start api worker retention`
- Dumps hold accounts, call metadata, transcripts and feedback. Treat them as personal data. They follow the same deletion promise only after they rotate out (7 days).

## Rotate secrets
1. Edit `.env`: `JWT_SECRET` (all users are logged out), `POSTGRES_PASSWORD`, `ADMIN_PASSWORD`, `ANTHROPIC_API_KEY`.
2. Changing `POSTGRES_PASSWORD` also needs the database user changed: `docker compose ... exec postgres psql -U sixthai -d sixthai -c "ALTER USER sixthai PASSWORD 'NEW';"` and then `make up`.
3. Revoke the old Anthropic key in the Anthropic console after the new one works.
4. `make up` recreates the services with the new values.

## Delete a user's data on request
1. Ask the person to use Settings, Delete all my data. That is one click and removes calls, files, clips and derived records at once.
2. If they cannot log in, an admin finds the user's id in the database: `docker compose ... exec postgres psql -U sixthai -d sixthai -c "select id,email from users where email='...';"`
3. Delete through the API as that user is not possible for an admin by design. Use the retention job with the user's calls expired, or delete rows and folders by hand: `/data/uploads/<call_id>` and `/data/clips/<call_id>` inside the api container, then the `calls` row (cascade removes the rest), then the `users` row.
4. Tell the person it is done. Their data remains in database dumps for up to 7 more days; say so.
5. Keep a one-line note of the request and date, with no content.

## Update the app
1. `git pull`
2. `make deploy` (build, start, run migrations, check the health URL)
3. If the health check fails, run `make logs`, then roll back with `git checkout <previous commit>` and `make deploy`.

## Processing is stuck
Check in this order:
1. `docker compose ... ps`: is `worker` healthy? If not, `docker compose ... restart worker`. The pipeline resumes at the last finished step.
2. `docker compose ... logs --tail=200 worker`: look for a Python error, a missing model download, or an out-of-memory kill (`docker inspect` shows `OOMKilled`). If killed for memory, raise `mem_limit` for worker or close other jobs.
3. Redis: `docker compose ... exec redis redis-cli llen rq:queue:default` (queue name may differ; see `api/app/worker.py`). A long queue with an idle worker points to a crashed worker.
4. Disk: `df -h` and `docker system df`. A full disk stops uploads and clips.
5. Admin page, failed jobs: shows the step and the error text.
6. A call with status `awaiting_counterpart` is waiting for the user to pick the speaker, not stuck.
7. The Anthropic key: debrief writing fails with a clear error in the worker log if the key is wrong or has no credit.
