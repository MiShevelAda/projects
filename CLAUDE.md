# CLAUDE.md: projects

Alex's personal projects: anything of his that is neither his brand nor his job search. Those two
live in `MiShevelAda/Alex_personal_brand`, and nothing moves between the repos. **One folder per
project**, each with its own README saying what it is and how to run it.

## This repo is public

GitHub Pages is free only for public repos, and the apps here are served from Pages, so everything
committed is readable by anyone, for good. Commit code, docs and generic assets. Personal material
stays on his devices: videos and photos of him, body measurements, health data, names, anything
from the brand repo. Each project's `.gitignore` carries its own list; check it covers a new file
type before that file type first appears.

## Alex is not a coder

His words, 2026-08-07: *"I need to know what you need me to do and you need to guide me through
it... explain it to me like I'm eight years old, because I'm not a coder."* Say who does what in
every reply. A step only he can do (a login, a decision, something only his eyes confirm) comes as
numbered clicks, with what he should see when it worked and how long it takes.

## Before a task: the skill check

His words, 2026-10-10: *"Please before executing a task check which skill could help."* Before
starting work, look through the skills this session lists and this repo's `.claude/skills/`, and use
the one that fits. When none does and the work would clearly gain from one (design, accessibility,
UX copy, testing), search the plugin catalog and offer it to him; installing is his call. Name the
skill used in the reply, or say that none fits.
Where a skill tells you to ask him before acting, ask only what he alone can answer and state your
assumptions for the rest (`.claude/skills/README.md`).

## His decisions

`DECISIONS.md` holds every ruling he makes about these projects, newest first, in his exact words,
with what it changed. Record one the moment he chooses, corrects or overrules, in the same commit
as the work. Write what he said, never what you infer he meant.

## Publishing

A push to `main` publishes. **An app is a top-level folder with an `index.html`**, and
`.github/workflows/pages.yml` serves it at `https://mishevelada.github.io/projects/<folder>/`, on a
front page built from each app's `<title>` and `<meta name="description">`. A new app needs no
publishing change; give it both tags, relative links only, and an `npm test` if it has logic. Any
failing test stops the deploy for every app, and the last good site stays live.

All apps share one origin (mishevelada.github.io), so cache names and localStorage keys must carry
the app's own prefix, and a service worker must never delete a cache it does not own.

## Projects

| Folder | What it is |
|---|---|
| `bike-fit-coach/` | Phone web app: checks his bike position through the camera, with spoken guidance. Live at https://mishevelada.github.io/projects/bike-fit-coach/ |
| `london-museum-guide/` | Natural History Museum Guide (first called First Walk): phone web app, an unofficial audio and text guide to the Natural History Museum, London. Narration recorded with Kokoro-82M from `stops.js` (`tools/README.md`); `npm test` fails if a stop's recording is older than its words. Live at https://mishevelada.github.io/projects/london-museum-guide/ (public, no password; Ask the Guide only on the private claude.ai link) |
| `science-museum-guide/` | Science Museum Guide: the same app for the Science Museum, London. Copy `app.js`, `ask.js`, `walk.js` and `style.css` from `london-museum-guide/` when they change (they read the museum from `stops.js`); its own `stops.js`, `stories.js`, recordings, icons and cache names (`sm-walk-`). Live at https://mishevelada.github.io/projects/science-museum-guide/ |
| `museum-guides/` | Public landing page for the two museum guides: demo video, a Hope audio sample, a card for each guide. Live at https://mishevelada.github.io/projects/museum-guides/ |
| `bike-fitting/` | AI Bike Fit, the video analysis tool (Python), **vendored** from guzlz/ai-bike-fit, AGPL-3.0. Update by re-copying upstream; edit nothing in place. Its own `CLAUDE.md` and `/bikefit` skill (pet names, roasting) are upstream's and apply inside that folder only |
| `sixthai-spike/` | SixthAI analysis engine (Python): transcript, voice, face and body signals, moments to check, and a blind rating sheet that tests whether flagged moments beat random ones. **Not published** (no `index.html`). Public repo: recordings and outputs are gitignored, never commit one |
| `sixthai-app/` | SixthAI beta web app (FastAPI, Next.js, Docker). **Not published.** Contract in `docs/API.md`; needs a server, a hostname and the owner's Anthropic key in `.env` |
