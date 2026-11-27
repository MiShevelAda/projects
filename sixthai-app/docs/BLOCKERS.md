# Blockers (honest list)

- **No Docker daemon in the build sandbox.** Compose file, Dockerfiles and Caddyfile were never built or run. `docker compose config` parses the compose file; nothing else was checked.
- **No real recordings yet.** Everything was tried on synthetic or mock data. Real call quality, speed and accuracy are unknown.
- **Anthropic API key is not available to the sandbox.** The debrief writing step with the real model has not been run here.
- **pyannote token missing.** Speaker diarization with pyannote needs a Hugging Face token and accepted model terms. Until then, speaker labelling uses whatever fallback the engine has (check `sixthai-spike/README.md`).
- **Legal review needed.** Privacy, terms, consent wording, recording laws per country, and GDPR duties (processing records, a data processor agreement with Anthropic, special-category risk for biometric-like data). Placeholders are marked `[LEGAL REVIEW NEEDED]`.
- **Hostname and server needed.** Someone must rent a server and point a DNS name at it before HTTPS works.
- **Build context depends on a sibling folder.** The api image copies `../sixthai-spike`. That folder must sit next to `sixthai-app` on the server, or be vendored into the repo.
- **Web Dockerfile needs `output: "standalone"`** in the Next config, and `/api/health` on the api. Confirm with the web and api authors.

## Face and body check on real video (2026-11-27)
Run on two clips that could be reached from the sandbox: a public-domain NASA portrait looped to 6 s, and the
`carphone` test clip from the scikit-video package (176x144, 4 s, a man talking). Results: the face was found in
100 percent of frames and tracked as one person; the movement scores varied as expected for someone talking
(jaw opening has a large spread); scores stayed nearly identical when the clip was upscaled 4x, so they do not
depend on image size; the 57 px face in the small clip was correctly below the 80 px gate; no wrist or hand was
reported when none was visible. Limits: both clips are far too short and low quality to test event detection,
there is no audio, there is one person, and nothing here shows the flagged moments mean anything.
Open issue: the raw `gaze_away` score sits near 0.6 to 0.8 even for faces looking roughly at the camera, and
reaches above 1.0. The head pitch also reads about 15 degrees up on a frontal portrait. Events use per-person
z-scores, so a constant offset mostly cancels, but the raw numbers are not interpretable until this is
calibrated. Not yet traced to its cause.
Wikimedia returns HTTP 429 to this sandbox (shared address), so no Commons video could be fetched.
