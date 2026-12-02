# Leave Management System

A web application to manage employee leave end-to-end: organisation setup, leave configuration,
balance tracking, leave requests, multi-approver workflows, and email notifications.

- **Backend:** Python 3.12 + FastAPI + SQLModel + Alembic
- **Frontend:** React + Vite + JavaScript (JSX)
- **Database:** PostgreSQL 16 (via Docker Compose or managed PostgreSQL)

## Prerequisites

- **Python 3.12+** (check: `python3 --version`)
- **Node.js 20.19+ or 22+** (check: `node --version`) and npm — with nvm, run `nvm use 22`
- **Docker** (only if you want a local database)

## 1. Docker Setup (Run Full App or Database)

The project includes a complete multi-container setup in `docker-compose.yml`:
- **`leave_db`**: PostgreSQL 16 on port `5432` with automated health checks.
- **`leave_backend`**: FastAPI application with automatic Alembic migrations on startup (port `8008`).
- **`leave_worker`**: Background email outbox worker & daily maintenance processor (`python -m app.worker`).
- **`leave_frontend`**: React web application served via Nginx (port `5173`).
- **`leave_mailpit`**: Optional local email testing inbox (SMTP port `1025`, Web UI at `http://localhost:8025`).

### Quick Start with Docker (Entire Stack)

```bash
# 1. Copy the docker environment configuration at repo root
cp .env.example .env

# 2. Build and start all services (Database + Backend + Worker + Frontend)
docker compose up -d --build

# 3. Verify running containers
docker compose ps
```

Once started:
- **Frontend Web UI:** <http://localhost:5173>
- **Backend API Docs (Swagger):** <http://localhost:8008/docs>
- **Backend Health Check:** <http://localhost:8008/health/ready>
- **PostgreSQL Database:** `localhost:5432` (user `leave_user`, db `leave_db`)

> [!NOTE]
> If you only want to run the database in Docker (and run backend/frontend manually via venv/npm):
> ```bash
> docker compose up -d db
> ```

---

### Docker Operations & Useful Commands

| Task | Command |
| --- | --- |
| **Start entire app (build & run)** | `docker compose up -d --build` |
| **Start database only** | `docker compose up -d db` |
| **Start everything + Mailpit email inbox** | `docker compose --profile mail up -d --build` |
| **Check running containers & health** | `docker compose ps` |
| **View backend logs (live stream)** | `docker compose logs -f backend` |
| **View worker logs (email dispatch & queue)** | `docker compose logs -f worker` |
| **View database logs** | `docker compose logs -f db` |
| **View frontend logs** | `docker compose logs -f frontend` |
| **View all container logs** | `docker compose logs -f` |
| **Restart all containers** | `docker compose restart` |
| **Enter Postgres terminal directly** | `docker compose exec db psql -U leave_user -d leave_db` |
| **Create first admin in Docker** | `docker compose exec backend python -m app.cli.seed_admin` |
| **Stop containers (preserve data)** | `docker compose down` |
| **Stop and wipe database (fresh reset)** | `docker compose down -v` |

---

### B. Cloud Database Alternative (Supabase)

If you prefer Supabase instead of local Docker when running manually:

```bash
cd backend && cp .env.example .env
# Edit backend/.env:
# DATABASE_URL=postgresql://postgres:<password>@db.<project-ref>.supabase.co:5432/postgres?sslmode=require
```

## 2. Backend (Manual Dev)

```bash
cd backend
python3 -m venv venv               # one-time
source venv/bin/activate           # Windows: venv\Scripts\activate
pip install -r requirements.txt    # one-time
cp .env.example .env               # one-time, then set DATABASE_URL + JWT_SECRET

alembic upgrade head               # create/update the database tables
uvicorn app.main:app --reload --port 8008
```

Check it works:

```bash
curl http://localhost:8008/health      # {"status":"ok"}
curl http://localhost:8008/health/db   # {"database":"ok"}
```

Interactive API docs: <http://localhost:8008/docs>

## 3. Create your first admin

The app starts with an empty database, so there is nobody to log in as yet:

```bash
cd backend && source venv/bin/activate
python -m app.cli.seed_admin
```

It asks for a full name, email and password (twice). It creates "Head Office" / "Administration" if
no division/department exists, and refuses to run if an active admin already exists (use `--force`).

In Docker, run: `docker compose exec backend python -m app.cli.seed_admin`.

## 4. Frontend (Manual Dev)

```bash
cd frontend
npm install                        # one-time
cp .env.example .env               # one-time, then set VITE_API_URL=http://localhost:8008
npm run dev                        # start the dev server
```

Open <http://localhost:5173> and sign in with the admin you just created.

To confirm the production build works:

```bash
npm run build
npm run lint
```

## 5. Email worker

Emails are queued in the database (`email_outbox`) by leave actions, and a separate worker process
sends them (Docker runs this automatically in `leave_worker`). In development the default backend is
`console` (no external email sent):

```bash
cd backend && source venv/bin/activate
python -m app.worker            # keep running
python -m app.worker --once     # one pass, then exit (useful for testing)
```

Set `EMAIL_BACKEND=file` to write one `.eml` per message into `backend/outbox_dev/` (git-ignored)
instead of printing them.

## 6. Optional: local mail inbox (Mailpit)

To inspect real rendered emails locally without external SMTP credentials:

```bash
docker compose --profile mail up -d mailpit
```

Then configure SMTP in root `.env` (for Docker) or `backend/.env` (for manual runs):

```ini
EMAIL_BACKEND=smtp
SMTP_HOST=mailpit       # use localhost when running python -m app.worker on host
SMTP_PORT=1025
SMTP_STARTTLS=false
```

Restart the worker (or run `python -m app.worker`) and open <http://localhost:8025> to read captured mail locally.

## Project layout

```text
.
├── backend/                     # FastAPI app
│   ├── app/
│   │   ├── main.py              # app wiring, CORS, health checks
│   │   ├── core/                # settings, security (argon2 + JWT), dependencies
│   │   ├── db/session.py        # async engine + session dependency
│   │   ├── models/              # SQLModel tables + Pydantic schemas
│   │   ├── routers/             # auth, org, leave, approvals, seed import, reports, admin logs
│   │   ├── services/            # business rules, outbox, mailer, seed import, calendar, security
│   │   ├── templates/email/     # one .txt + .html per email event
│   │   ├── worker.py            # sends the outbox & runs daily retention cleanup
│   │   └── cli/                 # seed_admin, cleanup, unlock_login, demo_data, archive_calendar
│   ├── alembic/                 # migrations
│   ├── outbox_dev/              # .eml files from EMAIL_BACKEND=file
│   └── .env.example             # copy to backend/.env (manual runs)
├── frontend/                    # React + Vite + JavaScript (JSX)
│   ├── src/api/client.js        # Axios instance + interceptors
│   ├── src/auth/                # AuthContext + ProtectedRoute
│   ├── src/components/          # Layout, calendars, modals, popups
│   ├── src/pages/               # application pages (leave, approvals, calendar, admin, import, account)
│   └── .env.example             # copy to frontend/.env (manual runs)
├── scripts/
│   └── full_test_pipeline.sh    # full pre-deployment test, build, and E2E verification script
├── docs/
│   └── postman/                 # Postman collection & local environment
├── docker-compose.yml           # full stack (PostgreSQL 16, backend, worker, frontend, Mailpit)
└── .env.example                 # copy to .env at repo root (used by docker-compose.yml)
```


## Security model

**Two tokens.** Logging in returns a short-lived **access token** (15 minutes) and sets a long-lived
**refresh token** as an **httpOnly cookie** (`refresh_token`, `Path=/auth`, `SameSite=lax`, `Secure` in
production). The access token is kept **only in a JavaScript variable** — never in `localStorage` or
`sessionStorage` — so a reload simply refreshes silently, and a page script that injects code cannot read a
stored token afterwards.

**Silent refresh.** When a request comes back `401`, the API client asks a small coordinator for a refresh.
The coordinator is **single-flight**: every request that 401s at the same moment waits on the same
`POST /auth/refresh`, and the browser's **Web Locks** make two tabs take turns. The new token is stored in
memory and the original request is retried once. If the refresh is refused, the session ends and you land on
`/login` with “Your session has expired”. A *network* failure does not end the session.

**Rotation and reuse detection.** Every refresh replaces the cookie with a new one in the same *family*. If
an old cookie is presented again after a short grace window, that means a copy leaked: the whole family is
revoked, both sessions must sign in again, and a `REFRESH_REUSE_DETECTED` audit row is written.

**What the flags protect against.** `httpOnly` — page scripts cannot read the cookie (XSS cannot steal it).
`SameSite=lax` — another site's page cannot make your browser send it (CSRF). `Secure` — it only travels over
HTTPS. `allow_credentials` + an explicit origin list on the API — the browser only lets our own front-end use
the cookie, and the API also checks the `Origin` header on `/auth/refresh`.

**Same host in development.** `localhost` and `127.0.0.1` are *different sites*, so a `SameSite` cookie issued
to one is not sent by the other. Use **http://localhost:5173** with **http://localhost:8008** (set in root
`.env` for Docker, or `frontend/.env` and `backend/.env` for manual runs). In production the front-end and the
API must be on the same **site**, for example `app.example.com` and `api.example.com` (both `example.com`).

**Before running in production**, the app refuses to start unless these are set: `APP_ENV=production`, a real
`JWT_SECRET` (32+ random characters), `IP_HASH_KEY` (32+ random characters), `COOKIE_SECURE=true`,
`COOKIE_SAMESITE` (`lax` or `strict`), `ENABLE_DOCS=false`, `CORS_ORIGINS` with only https origins,
`EMAIL_BACKEND=smtp`, `TRUSTED_PROXY_COUNT=1`, and `ACCESS_TOKEN_MINUTES` ≤ 60.

**Locked out?** `python -m app.cli.unlock_login --email someone@example.com` deletes that email's login
attempts and revokes its sessions — it prints only counts.

**Session & password controls:** per-device session management (`/auth/sessions`), forced first-login password
change (`must_change_password`), and email password reset are built in. **Not covered yet:** two-factor
authentication, serving the `Content-Security-Policy` header in Docker Nginx (builder exists in
`backend/app/services/csp_rules.py` for Caddy), and rotation of `JWT_SECRET`.


## Running the tests

Run the full pre-deployment pipeline (backend pytest, frontend oxlint + vitest + build, Docker health, and
live API E2E checks) from the repo root:

```bash
./scripts/full_test_pipeline.sh
```

Or run suites individually:

```bash
cd backend && source venv/bin/activate
pytest -q                 # unit tests only — no database, no network
```
The **integration** tests (below) are excluded by `pytest.ini`, so a plain `pytest -q` can never touch a
database. Run them explicitly:

```bash
pytest -m integration -q
```
Those tests **refuse to run** unless `DATABASE_URL` points at a throw-away database: the host must be
`localhost`/`127.0.0.1`/`postgres`, the database name must end with `_test`, and a hosted host is rejected.
Only the rule that failed is printed — never the URL. That guard exists because the suite runs
`alembic upgrade head`, which is destructive on the wrong database.

```bash
cd frontend
npm test        # Vitest unit tests
npm run lint
npm run build
```

## CI

`.github/workflows/ci.yml` runs on every push and pull request, with `permissions: contents: read` (least
privilege) and **no secrets**: CI never receives Supabase or SMTP credentials. Five jobs: **backend** (unit
tests + a non-blocking `pip-audit`), **migrations** (a `postgres:16` service container, `alembic upgrade
head`, then `alembic check` to fail on drift between the models and the migrations), **frontend**
(`npm ci`, lint, tests, build, non-blocking `npm audit`), **integration** (the golden path against a real
`lms_test` database) and **hygiene** (fails if a `.env`, a `venv/`, `node_modules/` or a private key is
tracked by git). `.github/dependabot.yml` opens weekly updates for pip, npm and the actions themselves.

## Maintenance and retention

Only three things ever expire:

| Table | Rule | Default |
| --- | --- | --- |
| `login_attempt` | older than the cutoff | 30 days |
| `refresh_token` | unusable (expired/revoked/replaced) and older than the cutoff | 30 days |
| `email_outbox` (+ its `email_attempt` rows) | **SENT** and older than the cutoff | 90 days |

The audit log, the adjustment ledger, the carry-forward log and every business table are kept **forever**.

```
cd backend && source venv/bin/activate
python -m app.cli.cleanup            # DRY RUN: prints counts, deletes nothing
python -m app.cli.cleanup --apply    # really deletes, in batches of 1000
```
Deleting happens in batches with a commit per batch, so no long lock is taken, and a second run deletes 0.
The worker also runs it once a day behind a **PostgreSQL advisory lock** (`pg_try_advisory_lock`), so two
workers can never prune at the same time. It is a system action: it writes no audit row and logs counts only.

## Health endpoints

* `GET /health` — **liveness**: the process answers. No database call.
* `GET /health/ready` — **readiness**: `SELECT 1`, the applied migration matches the code's head revision,
  and how old the oldest PENDING email is. `200 {"status":"ok","warnings":[...]}` or
  `503 {"status":"unavailable","reasons":[...]}`. It never exposes versions, revision ids, hosts or error
  text — only short reasons like `database` or `migrations`. A **stale pending email only warns**: the API is
  fine, the worker may just be slow.

## Troubleshooting

**`permission denied ... connect to the Docker daemon socket`** — your user isn't allowed to use
Docker yet. Add yourself to the `docker` group once:

```bash
sudo usermod -aG docker $USER
newgrp docker            # applies it to this shell (or log out and back in)
docker run hello-world   # should print "Hello from Docker!"
```

Note: membership in the `docker` group is effectively root-level access on this machine.

**`port 5432: bind: address already in use`** — this happens if a PostgreSQL server is already running directly on your host machine. You can either:
1. Stop the host PostgreSQL:
   ```bash
   sudo systemctl stop postgresql
   ```
2. Or change the port in root `.env` to another port such as `5433`:
   ```ini
   POSTGRES_PORT=5433
   ```
   And for manual runs (outside Docker), update `DATABASE_URL=postgresql://leave_user:leave_password@localhost:5433/leave_db` in `backend/.env`.

**`Docker daemon is not running`** — start the Docker service with:
```bash
sudo systemctl start docker
```

**Vite engine warning / build fails on an old Node** — this project needs Node 20.19+ (or 22+).
Check `node --version`; with nvm, run `nvm use 22` before `npm install`.

**CORS error in the browser console** — the API only allows origins listed in `CORS_ORIGINS` (root `.env`
for Docker, `backend/.env` for manual runs; default `http://localhost:5173,http://127.0.0.1:5173`). Add your
origin there and restart the backend.
