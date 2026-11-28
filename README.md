# Cactus — Backend API

Django backend for **Cactus**, a gamified anti-fraud training game for corporate teams. Players investigate phishing emails, scam calls, fake wire transfers and forged documents. Their character stats, city reputation and achievements grow as they learn.

The Android client (Flutter) talks to this API over REST and WebSockets.

**Stack:** Python 3.13 · Django 5.2 · Django REST Framework · SimpleJWT · Channels + Daphne (ASGI, WebSockets) · PostgreSQL 16 · Redis 7 · django-unfold (HR admin) · drf-spectacular (OpenAPI)

## Features

| Area | What it does |
|---|---|
| **Gameplay** (`apps/gameplay`) | Investigation sessions across 4 channels (email, phone call, bank wire, document). Clue spotting, verification tools, AI-driven counterparty (Gemini, with an OpenRouter or scripted fallback), and verdicts with tactic identification. |
| **Progression** (`apps/progression`) | XP and levels, ELO, **4 character stats** (Awareness, Intuition, Speed, Resilience; 0–50) with perks and synergies, **City Reputation** (0–100, 5-factor formula, tiers and gates), **11 achievements** across 6 rarities, leaderboards (weekly, monthly, all-time, Hall of Fame), city feed and teammate notifications. |
| **Scenarios** (`apps/scenarios`) | 20-step curriculum in uz / ru / en, a daily challenge, and **two-month seasons**, each with a Rep 80+ final boss. |
| **Voice** (`apps/voice_sim`) | Live vishing call simulation with TTS audio (edge-tts, Gemini TTS optional). |
| **Tournaments** (`apps/tournaments`) | Multiplayer arena lobbies over WebSockets with JWT auth. |
| **Accounts** (`apps/accounts`) | Guest and registered users, organizations and departments (invite codes), team analytics. |

## Quick start (local)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # then set DJANGO_DEBUG=true for local development
python manage.py migrate
python manage.py seed_cactus --demo   # content + demo orgs/players + dev admin (admin / CactusAdmin2026!)
daphne -b 0.0.0.0 -p 8000 cactus_core.asgi:application
```

- API: `http://127.0.0.1:8000/api/v1/`
- Swagger UI: `http://127.0.0.1:8000/api/docs/`
- HR admin: `http://127.0.0.1:8000/admin/`

Without `DATABASE_URL` / `REDIS_URL`, the app uses SQLite and in-memory channels.

## Production (Docker)

```bash
cp .env.example .env
# Required: DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, DJANGO_CSRF_TRUSTED_ORIGINS, POSTGRES_PASSWORD
# Recommended: DJANGO_SUPERUSER_USERNAME / DJANGO_SUPERUSER_PASSWORD, DJANGO_ADMIN_URL
docker compose up -d --build
```

On every start the container:
1. runs `migrate`;
2. runs `seed_cactus` (idempotent game content plus a superuser from `DJANGO_SUPERUSER_*`; **never** demo data);
3. starts Daphne on port 8000.

You can switch steps 1 and 2 off with `RUN_MIGRATIONS=false` / `SEED_CONTENT=false`.

Put a TLS-terminating reverse proxy (nginx, Caddy or a cloud load balancer) in front of port 8000 and forward `X-Forwarded-Proto`. WebSockets (`/ws/...`) must be proxied too.

**Temporary plain-HTTP setup** (no domain or TLS yet): set the following in `.env`, then restart.

```dotenv
DJANGO_SECURE_SSL_REDIRECT=false
DJANGO_COOKIE_SECURE=false
DJANGO_SECURE_HSTS_SECONDS=0
DJANGO_CSRF_TRUSTED_ORIGINS=http://<server-ip>:<port>
```

Without these, the admin login fails, because browsers drop secure cookies over HTTP. Passwords and tokens are sent unencrypted in this mode, so switch to HTTPS as soon as you can.

### Production defaults
- `DEBUG` is off unless `DJANGO_DEBUG=true`. The app refuses to start without `DJANGO_SECRET_KEY`.
- HTTPS redirect, HSTS, secure cookies, `nosniff` and `X-Frame-Options: DENY` are on.
- No wildcard `ALLOWED_HOSTS`. CORS is closed unless `DJANGO_CORS_ALLOWED_ORIGINS` is set (the Android app does not need it).
- DRF throttling: `API_THROTTLE_ANON` / `API_THROTTLE_USER`.
- WhiteNoise serves compressed, hashed static files. Media serves only the generated TTS cache.
- JSON-only API responses. Logs go to stdout.
- The container runs as a non-root user and has a `HEALTHCHECK` on `/health/` (checks the database).

## Environment variables

See [`.env.example`](.env.example) for the full list. The key ones:

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | **Required** in production |
| `DJANGO_DEBUG` | `true` only for local development |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | e.g. `https://api.example.com` (needed for the admin behind HTTPS) |
| `DATABASE_URL` | `postgresql://user:pass@host:5432/db?sslmode=require` |
| `REDIS_URL` | Channels layer and cache |
| `DJANGO_ADMIN_URL` | Custom admin path |
| `GEMINI_API_KEY` / `OPENROUTER_API_KEY` | Optional AI counterparty (scripted fallback without them) |

## Tests

```bash
python manage.py test
python manage.py check --deploy   # with production env vars set
```

CI (GitHub Actions) runs the migration check, the tests on PostgreSQL, `check --deploy` and a Docker build on every push and pull request.

## Project layout

```
cactus_core/        settings, urls, ASGI entrypoint
apps/accounts/      users, organizations, auth, team analytics
apps/progression/   stats, reputation, achievements, leaderboards, notifications (+ tests)
apps/scenarios/     curriculum, seasons, daily challenge, seed_cactus command
apps/gameplay/      sessions, AI orchestrator, verdict scoring
apps/voice_sim/     vishing call simulation + TTS
apps/tournaments/   arena lobbies, WebSocket consumer
docker/             container entrypoint
templates/admin/    HR dashboard template
```

## License

MIT — see [LICENSE](LICENSE).
