# Backend to-do / known follow-ups

## Open

- **Rate limits and ingestion locks are per process.** Correct for the one worker
  the Dockerfile starts; more workers or instances need a shared store (Redis).
- **Ingestion runs inside the upload request.** A restart interrupts it (the owner
  can retry). A job queue would survive that, and would suit larger files.
- **OpenAPI shows every response as the generic envelope.** Typed responses would
  let the frontend generate its client.
- **Three endpoints list materials** (`/api/materials`,
  `/api/subjects/{id}/materials`, `/api/students/me/materials`) with the same
  service behind them.
- **Every request asks Supabase to verify the token.** Verifying the JWT locally
  would save that round trip, but a revoked session would stay valid until expiry.

## Done

- ~~Redundant primary-key indexes, case-insensitive e-mail, role CHECK~~ —
  `a4d7f1b83c96_user_constraints_and_redundant_indexes`.
- ~~Pinned requirements and CI~~ — `requirements*.txt`, `.github/workflows/ci.yml`.
- ~~Server-side time limit~~ — `quiz_sessions` and `session_service.py`.
- ~~Unused `update_material_status` / `MaterialNotFoundError`~~ — removed.
- ~~Shared test fixtures~~ — `tests/conftest.py`.
- ~~Foreign-key indexes~~ — added in `c3e8f0a2d6b9_ordering_and_fk_indexes`.
