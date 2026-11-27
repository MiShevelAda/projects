# SixthAI beta app: contract (single source of truth for api/, web/ and infra/)

Product: a user uploads a recording of a call with an outside party and gets a debrief of
"moments to check" where the counterpart's words and nonverbal signals diverge. Signals, not
verdicts. Never say lying. Never label emotions. No em-dashes in any copy or code. Short plain
sentences. The analysis engine already exists as the Python package `sixthai` in
`../sixthai-spike/` (speech.py, voice.py, face.py, body.py, mapping.py, events.py, fusion.py,
llm.py, report.py, run.py). The app calls it; it does not reimplement it.

## Layout
- `api/`   FastAPI app (package `app`), SQLAlchemy 2, Alembic, pytest. SQLite in tests, Postgres in compose.
- `worker/` is `api/app/worker.py` (RQ on Redis in compose; an in-process thread runner when `REDIS_URL` is empty, used by tests and local dev).
- `web/`   Next.js 15 App Router, TypeScript, Tailwind. Talks to the API through the relative path `/api` (next.config rewrite to `API_ORIGIN`).
- `infra/` docker-compose.yml, Caddyfile, backup script, Dockerfiles. Cannot be run in the build sandbox (no Docker daemon): write carefully, validate with `docker compose config` if available.
- `.env.example` documents every variable. Never commit real values, recordings or user data.

## Auth
Cookie session: httpOnly `session` JWT cookie (SameSite=Lax, Secure when `COOKIE_SECURE=true`). CSRF: a readable `csrf` cookie; every POST/PUT/PATCH/DELETE must send header `X-CSRF-Token` equal to it, else 403.
- `POST /api/auth/signup` {email, password (min 10), invite_code} -> 201 {id, email, role}. Invalid or used-up invite -> 400 with {"detail":"invite_invalid"}.
- `POST /api/auth/login` {email, password} -> {id, email, role}. `POST /api/auth/logout`. `GET /api/auth/me` -> 200 user or 401.
- First admin comes from env `ADMIN_EMAIL` / `ADMIN_PASSWORD`, created at startup when absent.
Passwords hashed with argon2 or bcrypt. Rate-limit login (10 per 15 min per IP+email).

## Calls (every route checks ownership; another user's call is 404, never 403)
- `POST /api/calls` {title, language ("auto"|"en"|"de"), consent:{informed:bool, external_party:bool, terms:bool}} -> 201 {id, status:"created"}. ALL THREE consent flags must be true, else 422 {"detail":"consent_required"}. Server stores the flags and a timestamp. Limits: 10 calls per user per UTC day (429).
- `PUT /api/calls/{id}/chunks/{n}` raw bytes (<= 8 MB each), headers `X-Total-Chunks`, `X-Filename`. Idempotent per n. Total size cap `MAX_UPLOAD_MB` (default 2048). Allowed extensions mp4 mov webm mkv m4a mp3 wav, and the content is probed with ffprobe, not trusted by name. Path traversal impossible: files are stored as `/data/uploads/<call_id>/source.<ext>` only.
- `POST /api/calls/{id}/process` -> 202. 409 unless all chunks are present. Re-checks the consent flags server-side. Max 2 jobs running per user (429).
- `GET /api/calls` -> [{id, title, created_at, duration_s, status, source_type, moment_count}]
- `GET /api/calls/{id}` -> {id, title, status, step, progress (0..1), eta_s|null, error|null, source_type, duration_s, language, speakers:[{label, sample_quotes:[str], utterance_count}] (only from awaiting_counterpart on), counterpart:str|null}
- `POST /api/calls/{id}/counterpart` {speaker:"S2"} -> 202. Valid only in status `awaiting_counterpart`; resumes the job.
- `DELETE /api/calls/{id}` -> 204. Removes the row, the source file, the wav, clips, caches and every derived record, at once, even mid-processing (the job stops).
Status values: created, uploading, queued, processing, awaiting_counterpart, done, failed. `step` is one of: transcribing, labelling_speakers, reading_voice, reading_face, finding_moments, writing_debrief, cutting_clips. The pipeline is resumable: a restarted job skips finished steps (the engine caches per step).

## Results (status must be done, else 409)
- `GET /api/calls/{id}/debrief` -> {
  title, duration_s, source_type, quality:{video:"good"|"limited"|"none", notes:[str]},
  eval_mode:bool, revealed:bool,
  summary, point_to_check:{text, at_s}|null, next_questions:[str], caveats:[str],
  topics:[{topic, label:"Positive"|"Mixed"|"Negative"}],
  moments:[{id, start_s, end_s, quote, before:{speaker,text}|null, after:{speaker,text}|null, clip_url|null, rating:"yes"|"no"|"unsure"|null,
            // only when revealed is true AND the moment is a real flagged one:
            channels:["face"|"voice"|"body"], confidence:"high"|"medium"|"low", cues:[str], said:str, showed:str}] }
  BETA EVALUATION MODE (`EVAL_MODE=true`, default true): the moment list mixes the flagged moments with an equal number of matched unlabelled random moments, in a per-call shuffled order, as identical-looking cards (no cues, channels or confidence). `revealed` becomes true only after the user has rated every moment; then flagged moments gain their detail fields and random ones are shown as "random moment, for comparison". The server NEVER sends kind, cues or confidence before reveal. With `EVAL_MODE=false`, only flagged moments are returned, revealed from the start.
- `GET /api/calls/{id}/transcript` -> [{index, speaker, start_s, end_s, text, moment_id|null}] (moment_id only if revealed or eval_mode=false)
- `GET /api/calls/{id}/timeline` -> {duration_s, text_sentiment:[{t,v}], nonverbal:[{t,v}], moments:[{id,t}]} (nonverbal series and marker kinds hidden until revealed in eval mode)
- `GET /api/clips/{moment_id}` -> video/mp4 stream, ownership checked, supports Range. 404 if none (audio-only call: `clip_url` null).
- `POST /api/feedback` {moment_id, rating:"yes"|"no"|"unsure", comment?:str(<=500)} -> 200 (upsert per user and moment). Also `POST /api/feedback/call` {call_id, useful:int 1..5, comment?}.
- `GET /api/calls/{id}/export.json` -> debrief as a downloadable file (PDF is out of scope).

## Account and privacy
- `GET /api/me/settings` / `PUT /api/me/settings` {retention_days: 7|30|90, language:"en"|"de"}. `DELETE /api/me/data` deletes every call of the user (204).
- Raw upload and wav are deleted right after processing when `DELETE_RAW_AFTER_PROCESSING=true` (default). Clips are kept until the call's `delete_after` (created_at + retention_days; default `RETENTION_DAYS`=30). `python -m app.jobs.retention` deletes expired calls and all their files; scheduled daily (compose service or cron).
- Public pages (no auth): `/privacy`, `/terms`, `/how-it-works` with clearly marked `[LEGAL REVIEW NEEDED]` placeholder text. The how-it-works page states: Signals, not verdicts. Not lie detection. Humans spot lies about 54% of the time, barely above chance (Bond and DePaulo 2006). Facial movements alone do not reliably show feelings (Barrett et al. 2019). Quality limits apply. Random comparison moments are mixed in during the beta, and why.

## Admin (role admin only, else 403)
- `POST /api/admin/invites` {max_uses, expires_days} -> {code}. `GET /api/admin/invites`.
- `GET /api/admin/stats` -> {users, calls, failed_calls, avg_processing_s_per_media_minute, feedback:{rated, useful_rate_flagged, useful_rate_random, by_confidence:{high,medium,low}, by_channel:{face,voice,body}, n_flagged, n_random, bar_met:null|bool}}. Admins CAN see flagged vs random here (aggregate only, never a user's transcript).
- `GET /api/admin/failed` -> failed jobs with error text and step log. `GET /api/admin/feedback.csv`.
Admins cannot read other users' transcripts, quotes or clips.

## Web screens (match the design language below)
/login, /signup (invite code), / (calls list + empty state), /upload (drag and drop, three consent checkboxes with disabled button until all ticked, language, chunked upload with progress), /calls/[id] (processing steps with progress; counterpart picker with sample quotes; then the debrief: top line, moments cards with clip player and yes/no/unsure and comment, topics bars, point to check and next questions with copy buttons, timeline, searchable transcript, "Signals, not verdicts" footer, delete button), /settings, /admin, /how-it-works, /privacy, /terms.
Design: ink #171A20, near-black #0B0C0F, light grey #F4F4F4, blue #3E6AE1 for primary buttons, coral #FF8A73 on dark and #B3301A on light for mismatch accents. Font Inter, medium headings. Generous whitespace, 4 px button radius, centered headings, minimal chrome. Wordmark `SIXTH` + coral `AI`, letter-spaced. English plus a German toggle (JSON i18n files, plain direct German). Mobile friendly, touch targets >= 44 px, WCAG AA contrast.
Copy rules: no emotion words as facts, no lying, no hype words, no em-dashes.

## Backend deviations
Additions and clarifications made by `api/`. Nothing above was removed or renamed.
- Chunks: `n` is 0-based, `0 <= n < X-Total-Chunks`. A PUT answers 200 `{n, received, total, complete}`. The file is assembled and probed when the last chunk arrives; a file that fails the ffprobe check gets 415 `{"detail":"unsupported_media"|"no_audio"}` and the upload starts over. Other errors: 413 `chunk_too_large`/`upload_too_large`, 422 `bad_chunk_index`/`total_chunks_changed`/`empty_chunk`, 409 `upload_closed`.
- CSRF: any response to a request without a `csrf` cookie sets one, including `GET /api/auth/me` with 401 and `GET /api/health`. `GET /api/auth/csrf` -> `{csrf}` is an extra convenience. Login and signup are not exempt.
- Other error details: signup with a taken email 400 `signup_failed` (was 409 `email_taken`; see Security hardening below); bad login 401 `invalid_credentials`; login rate limit 429 `rate_limited`; daily limit 429 `daily_limit`; job limit 429 `too_many_jobs`; process without a complete upload 409 `upload_incomplete`; unknown counterpart label 422 `unknown_speaker`; queue down 503 `queue_unavailable`. `process` is also allowed from status `failed` (resumes from the cached steps).
- Before reveal in eval mode the debrief also hides text that can point at a flagged moment: `summary` is a fixed line ("Rate every moment to see the full debrief."), `point_to_check` is null, `next_questions` is `[]`, and `caveats` holds only app caveats (demo mode, one speaker, audio only). `topics` and the transcript text are returned as usual.
- After reveal every moment card gains `kind: "flagged"|"random"`, and timeline markers gain `kind` too, so the web can label random moments. Never sent before reveal.
- `POST /api/feedback` answers `{moment_id, rating, revealed}`. A call with no moments is revealed at once.
- `GET /api/admin/invites` -> `[{code, max_uses, uses, expires_at, created_at, active}]`. `GET /api/admin/failed` -> `[{call_id, step, error, created_at, job_id, call_created_at, step_log}]`. `GET /api/admin/feedback.csv` columns: moment_id, call_id, kind, confidence, channels, rating, has_comment, rated_at (comment text is left out because it may quote the call).
- `GET /api/health` -> `{status:"ok"}`. `POST /api/auth/logout` -> 204.
- The login rate limits are kept in memory, so they hold for one api process (the compose setup runs one).
- Changing `retention_days` in settings also moves `delete_after` of the user's existing calls.

### Security hardening (2026-11-27)
- Startup: with `COOKIE_SECURE=true` the api refuses to start when `JWT_SECRET` is empty, shorter than 32 characters or contains `change-me`, or `ADMIN_PASSWORD` contains `change-me` or is shorter than 10. With `COOKIE_SECURE=false` it logs a warning instead.
- Sessions: the token carries the user's `token_version`. `POST /api/auth/logout` bumps it, which ends every session of that user on every device, not only this browser. Tokens issued before this change carry no version and get 401, so everyone signs in once after the deploy. New: `POST /api/auth/password` {current_password, new_password (min 10)} -> 204, also bumps the version and sets a fresh session cookie for the calling browser; wrong current password 401 `invalid_credentials`.
- Login: three limits, all counted on every attempt within `LOGIN_WINDOW_S`: IP plus email (`LOGIN_ATTEMPTS`, 10), account from any IP (`LOGIN_ACCOUNT_ATTEMPTS`, 20) and IP over all emails (`LOGIN_IP_ATTEMPTS`, 50). Any of them gives 429 `rate_limited`. A wrong password for an existing account can therefore lock that account for the window. An unknown email is checked against a dummy hash, and at most `HASH_CONCURRENCY` (4) hashes run at once.
- Signup with a valid invite and a taken email: 400 `signup_failed`, same hashing work as a real signup, invite not used up. A wrong invite is still 400 `invite_invalid`. A holder of a valid invite still sees 201 versus 400; only an email check flow would hide that.
- Daily limit: counts calls created that UTC day in an append-only table (`call_creations`), so deleting calls or `DELETE /api/me/data` does not reset it. The retention job drops rows older than 7 days.
- Quota: per user `USER_QUOTA_MB` (6144) over chunks of uploads in progress, assembled sources and clips (the engine work folder is not counted). A chunk that would pass it gets 413 `quota_exceeded` (checked after the per-call `upload_too_large`).
- Media: ffprobe and ffmpeg read only local files (`-protocol_whitelist file`) with the demuxer forced by extension (mov for mp4, mov, m4a; matroska for webm, mkv; mp3; wav). Longer than `MAX_MEDIA_DURATION_S` (7200) gives 413 `media_too_long`; a video frame wider than `MAX_VIDEO_WIDTH` or taller than `MAX_VIDEO_HEIGHT` (4096) gives 413 `resolution_too_large`. Both reset the upload like the 415 errors.
- Upload route: database work, file writes, assembly and ffprobe run in the threadpool, and one call's chunks are handled one at a time, so two final chunks assemble once and both answer 200 `complete:true`.
- Start: `process` and `counterpart` move the call to `queued` with one conditional UPDATE under a per-user lock (row lock on Postgres, a thread lock on SQLite), with the running-jobs limit checked inside it. Parallel requests on one call give one 202 and 409 `already_processing`. `POST /api/calls/{id}/counterpart` now also answers 429 `too_many_jobs` when two jobs already run (before, resuming could exceed the limit).
- Delete: waits up to `STOP_WAIT_S` (15) for the job to confirm it stopped, then removes files, so a DELETE of a processing call can take that long. The retention job also removes upload and clip folders that have no call row.
- Retention: the raw upload, wav and caches of a call in `failed` or `awaiting_counterpart` that has not changed for `RAW_FAILED_RETENTION_DAYS` (3) are deleted; the call becomes `failed` with an error asking to upload again in a new call.
- Feedback: after reveal in eval mode, `POST /api/feedback` on that call's moments gives 409 `already_revealed`; ratings are final once kind and cues are visible. Admin stats count only ratings made while blind (eval mode, before reveal), so ratings on `EVAL_MODE=false` calls are left out. `feedback.csv` still lists every rating.
- Moments in eval mode: when the engine finds fewer matched random moments than flagged ones, the flagged list is cut to the same number, keeping the highest scored (extra random ones are cut too), so the card count is always even and says nothing. A call with flagged moments but no matched random one shows no moments. The debrief text comes from the engine before the cut and can, after reveal, mention a moment that was cut.
- Admin failed jobs: `error` is only the exception type and step, for example `RuntimeError at reading_voice`, never the message.
