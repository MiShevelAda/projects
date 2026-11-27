# SixthAI beta

A web app for a closed beta. A user uploads a recording of a call and gets a debrief of "moments to check", where the other person's words and nonverbal signals do not line up. Signals, not verdicts. It is not lie detection. The analysis engine is the `sixthai` package in the sibling folder `../sixthai-spike`.

## Layout
- `api/` FastAPI app, database migrations, tests
- `web/` Next.js app
- `infra/` Docker Compose, Caddyfile, Dockerfiles, backup script
- `docs/` API contract, runbook, beta guide, research, blockers, backlog, progress
- `Makefile` common tasks (`make help`)

## Run locally
- **Mock mode** (no models, no keys): set `REDIS_URL` empty, then follow `api/` and `web/` instructions to start both; the api uses an in-process runner. Browser tests: `make e2e`.
- **Full mode** (real engine): install `../sixthai-spike/requirements.txt`, set `ANTHROPIC_API_KEY`, then `make up` with Docker.
- Tests and checks: `make check`. Synthetic engine evaluation: `make eval`.

## Environment variables (see `.env.example`)
`PUBLIC_HOSTNAME`, `ACME_EMAIL`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `JWT_SECRET`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `COOKIE_SECURE`, `ANTHROPIC_API_KEY`, `HF_TOKEN`, `EVAL_MODE`, `MAX_UPLOAD_MB`, `RETENTION_DAYS`, `DELETE_RAW_AFTER_PROCESSING`, `REDIS_URL`. The api may read more; `api/` is the source of truth.

## What is NOT verified
- Docker images, Compose startup and Caddy were never built or run (no Docker daemon in the build sandbox). Only the Compose file was parsed.
- No real call recordings were used. Accuracy and speed on real calls are unknown.
- The real Anthropic model step and pyannote speaker labelling were not run.
- Whether flagged moments beat random ones is the question the beta exists to answer. Nothing here shows that they do.
- Privacy, terms and consent wording are placeholders and need legal review.

## What the owner must do
Steps marked OWNER can only be done by you (they need your money, accounts or decisions).

1. OWNER: Rent a Linux server (Ubuntu, 4 CPUs, 16 GB RAM, 100 GB disk or more) from a hosting company. About 10 minutes.
2. OWNER: Buy or choose a hostname, and add a DNS "A record" pointing it to the server's IP address. Allow up to an hour to spread.
3. Install Docker on the server (follow the Docker website steps for Ubuntu) and copy this folder and `sixthai-spike` onto it, side by side.
4. OWNER: In the folder, run `cp .env.example .env` and open `.env` in a text editor. Set `PUBLIC_HOSTNAME`, `ACME_EMAIL`, long random values for `POSTGRES_PASSWORD`, `JWT_SECRET`, and your own `ADMIN_EMAIL` and `ADMIN_PASSWORD`.
5. OWNER: Create an Anthropic API key in the Anthropic console (needs your account and billing) and paste it as `ANTHROPIC_API_KEY` in `.env`.
6. Run `make deploy`. It builds, starts, migrates and checks the health address. The first build takes a long time. You should see `HEALTH CHECK PASSED`.
7. OWNER: Open `https://<your hostname>` and log in with the admin email and password. Create the first invite on the Admin page and send the code to a tester with `docs/BETA_GUIDE.md`.
8. OWNER: Before inviting anyone outside your circle, have the privacy, terms and consent texts reviewed by a lawyer.
