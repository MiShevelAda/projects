# Web notes

Run: `npm run dev:mock` (mock API on :4010, Next on :3000). Mock invite code `BETA-DEMO`, admin `admin@example.com` / `admin-password-1`.
Checks: `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, `npm run e2e` (builds into `.next-e2e`, starts mock and Next, writes `screenshots/`).
`API_ORIGIN` is read when `next build` runs (rewrites are baked in) and again at `next start`. Set it for both.
Mock switches: `MOCK_FAST=1` (short steps), `EVAL_MODE=false`, `MOCK_FAIL_CHUNK_ONCE=<n>`.

## Ambiguities in docs/API.md and what the web assumes
1. Chunk numbers `n` are 0-based; `X-Total-Chunks` is the count. Resume resends every chunk.
2. `X-Filename` is sent as plain ASCII (other characters become `_`). The server should use only the extension.
3. CSRF cookie issuance: the client reads the `csrf` cookie; if absent before a mutating call it does one `GET /api/auth/me` to get it. The backend must set `csrf` on that response, even a 401, or exempt login and signup. If not, the first login fails with 403.
4. Settings `PUT` needs both fields, so the client does GET then PUT with the merged object. Account language wins over the cookie once after login.
5. `GET /api/admin/invites` and `/api/admin/failed` have no response shape. The web renders any array of objects as key/value rows.
6. Before reveal in eval mode the web shows only the cards. Summary, point to check, topics, next questions, timeline and transcript wait for `revealed`, because the summary text could name flagged moments.
7. Timeline values have no stated range. Each series is scaled to its own min and max and the page says so. Marker click scrolls to the moment card and plays its clip from 0 (clip padding is unknown).
8. A random moment is any moment without `channels` while `revealed` and `eval_mode` are both true.
9. Topic labels have no numeric value, so the bar is a three-step scale (Negative, Mixed, Positive) with the matching step filled.
10. Post-call usefulness (1..5) is shown only after reveal.
11. `/api/feedback` response body is ignored. After each rating the web re-fetches the debrief to learn whether `revealed` flipped.
