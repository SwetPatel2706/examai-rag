# Backend to-do / known follow-ups

## Open — deferred structural work (not minimal fixes)

- **Alembic / SQLAlchemy PK Indexes**: Remove `index=True` from UUID primary-key
  `id` columns across `User`, `Subject`, `Material`, `Flashcard`, `Quiz` to
  prevent redundant indexing. `index=True` remains on every PK `id` in
  `app/models/`.
- **User Model Unique Index and Constraints**: Supplement `User.email` with a
  functional unique index on `lower(email)` in Postgres, and enforce role values
  with a `CHECK` constraint.
- **requirements.txt pinned constraints / pip-audit CI**: requires a full
  dependency audit + pinning exercise plus a CI workflow; no `.github/` exists
  yet. Documented as a note; not a minimal code fix.
- **Server-side `time_limit` enforcement**: requires a `started_at` model field,
  a new migration, and a "start quiz" endpoint. Until then the limit is enforced
  only in the browser, and reloading the page restarts the clock. Structural addition — belongs in
  its own task.

- **`update_material_status` / `MaterialNotFoundError`** in
  `app/services/material_service.py` are used only by `tests/test_phase_1.py`.
  An earlier note said they were removed; they were not.

## Done / resolved in the Level 2 cleanup (kept for history)

- ~~`app.dependency_overrides` → module-scoped fixture move~~ — completed in
  Level 2 (`module_db_override` / shared helpers in `tests/conftest.py`).
- ~~Foreign-key indexes~~ — added in `c3e8f0a2d6b9_ordering_and_fk_indexes`.
