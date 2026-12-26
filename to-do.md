# Pending

Component follow-ups: [backend/to-do.md](backend/to-do.md) and
[frontend/to-do.md](frontend/to-do.md).

## Before the next deploy (as of 2026-12-26)

Blocked: the Supabase project and the Qdrant cluster in the local env files
could not be reached. Restore or recreate them in their dashboards, then run from
`backend/`, in this order:

1. `./venv/bin/alembic upgrade head`
2. Set `SEED_PASSWORD` in `.env.local`, then
   `./venv/bin/python -m app.seed --reset-passwords`
3. `./venv/bin/python -m app.reindex` (uploaded materials), and
   `./venv/bin/python -m app.seed --with-rag` for the demo materials
4. On a new Qdrant cluster, run `./venv/bin/python -m app.provision_qdrant`
   before step 3.

A new Supabase project also needs the private storage bucket, and both env files
and the host need its new values. Old uploads do not carry over.

Then create the Blueprint from `render.yaml`, and deploy when nobody is taking a
quiz: quiz pages opened in the old version cannot submit.

## Not verified against live services

- Gemini answers with the new citation prompt, and that the configured model name
  is still offered.
- Upload, chat, flashcards and quiz generation end to end.
- The Render deployment.

## Decisions open

- Separate Supabase and Qdrant projects for development and production (both
  env files currently use the same ones).
- Hybrid (dense + sparse) search: not built.
