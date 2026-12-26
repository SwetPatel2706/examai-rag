# ExamAI

AI-powered exam prep platform. Students ask questions (RAG) over teacher-approved
materials, take teacher-authored shared quizzes, and study AI-generated
flashcards. Teachers upload materials, author/generate quizzes, and monitor
class performance.

- **Backend** — FastAPI (Python) in `backend/`
- **Frontend** — React + Vite in `frontend/`
- **Stack** — Gemini · Qdrant Cloud · Supabase (Postgres/Auth/Storage) · local
  sentence-transformers · Render.com deployment

Architecture and behavior conventions live in `agents.md` (root),
`backend/agents.md`, and `frontend/agents.md` — read those before changing code.

## Prerequisites

- Python 3.14
- Node.js 20.19+ or 22.12+ (repo currently runs on v25)
- The backend virtualenv `backend/venv/`. On a clean checkout, create and
  provision it once from the repository root:

  ```bash
  python3.14 -m venv backend/venv
  backend/venv/bin/pip install -r backend/requirements-dev.txt
  ```

  (Equivalently, from inside `backend/`: `python3.14 -m venv venv` then
  `./venv/bin/pip install -r requirements-dev.txt`.)
- Backend env: copy `backend/.env.example` → `backend/.env.local` and fill in
  real Supabase / Qdrant / Gemini values. The backend reads `.env.local` from
  its working directory — run all backend commands from `backend/`.

## Run the app (two terminals)

```bash
# Terminal 1 — API server → http://localhost:8000  (Swagger docs: /docs)
cd backend
./venv/bin/uvicorn app.main:app --reload

# Terminal 2 — Vite dev server → http://localhost:5173
cd frontend
npm run dev
```

> **Venv note:** the canonical virtualenv is `backend/venv/`. The root-level
> `.venv/` is a stale partial duplicate and must not be used. Always invoke
> Python via `backend/venv/bin/…` (i.e. `./venv/bin/…` from inside `backend/`).

## Backend one-time setup (all from `backend/`)

```bash
./venv/bin/pip install -r requirements-dev.txt # install/refresh deps
./venv/bin/alembic upgrade head                # apply Postgres migrations (again after every pull)
./venv/bin/python -m app.seed                  # seed demo users (incl. admin)/subjects/quizzes
# optional — for RAG Chat and Flashcard generation:
./venv/bin/python -m app.provision_qdrant      # create the Qdrant collection
./venv/bin/python -m app.seed --with-rag       # also embed synthetic materials
```

## Tests

```bash
cd backend
./venv/bin/pytest          # full suite, offline (no external services)
./venv/bin/pytest tests/test_smoke.py -q   # single file
```

Frontend: `npm run lint` (oxlint), `npm run build`, and `npm test` (Vitest +
Testing Library). CI runs all of these on every pull request.

The migration tests need a throwaway Postgres and are skipped without one:

```bash
docker run --rm -d -p 127.0.0.1:55432:5432 -e POSTGRES_PASSWORD=test postgres:17-alpine
TEST_POSTGRES_URL=postgresql://postgres:test@127.0.0.1:55432/postgres ./venv/bin/pytest tests/test_migrations.py
```

## Deployment (Render)

`render.yaml` defines the API (Docker image from `backend/Dockerfile`) and the
web app (static site). Create a Blueprint from it in the Render dashboard and
enter the values it asks for. `CORS_ORIGINS` is the web app's URL and
`VITE_API_BASE_URL` the API's.

Deploys are started by hand in the dashboard. Before deploying a version with new
migrations, run `./venv/bin/alembic upgrade head` against the production database. After a change to the chunker or embedding
model, run `./venv/bin/python -m app.reindex`.

## Demo logins

Seeded accounts use the password you set as `SEED_PASSWORD` in
`backend/.env.local`; there is no default (see `backend/README.md` for the full
table):

| Role | Email | Subjects |
|---|---|---|
| Admin | `admin@examai.com` | All (via the `/admin` console, not enrollments) |
| Teacher | `teacher1@examai.com` | Software Engineering; Advanced Database Systems |
| Student | `student1@examai.com` | Software Engineering; Data Structures & Algorithms |
