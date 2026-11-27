# Blockers (honest list)

- **No Docker daemon in the build sandbox.** Compose file, Dockerfiles and Caddyfile were never built or run. `docker compose config` parses the compose file; nothing else was checked.
- **No real recordings yet.** Everything was tried on synthetic or mock data. Real call quality, speed and accuracy are unknown.
- **Anthropic API key is not available to the sandbox.** The debrief writing step with the real model has not been run here.
- **pyannote token missing.** Speaker diarization with pyannote needs a Hugging Face token and accepted model terms. Until then, speaker labelling uses whatever fallback the engine has (check `sixthai-spike/README.md`).
- **Legal review needed.** Privacy, terms, consent wording, recording laws per country, and GDPR duties (processing records, a data processor agreement with Anthropic, special-category risk for biometric-like data). Placeholders are marked `[LEGAL REVIEW NEEDED]`.
- **Hostname and server needed.** Someone must rent a server and point a DNS name at it before HTTPS works.
- **Build context depends on a sibling folder.** The api image copies `../sixthai-spike`. That folder must sit next to `sixthai-app` on the server, or be vendored into the repo.
- **Web Dockerfile needs `output: "standalone"`** in the Next config, and `/api/health` on the api. Confirm with the web and api authors.
