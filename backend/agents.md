# ExamAI — Agent Guide (Backend)

FastAPI. Routes are thin (HTTP only); logic lives in `app/services/`.
`app/schemas/` (Pydantic) is separate from `app/models/` (SQLAlchemy).

## Environment — venv path, running, testing (read this first)

- **Canonical venv: `backend/venv/`** (Python 3.14.6). Run every Python tool
  as `./venv/bin/<tool>` **from the `backend/` directory**
  (`./venv/bin/python`, `./venv/bin/pytest`, `./venv/bin/uvicorn`,
  `./venv/bin/alembic`, `./venv/bin/pip`). Do **not** use the repo-root
  `.venv/` — it is a stale partial duplicate missing the parser libraries
  (pypdf, python-pptx, python-docx, reportlab, …). On a clean checkout, create
  and provision it once from `backend/`: `python3.14 -m venv venv` then
  `./venv/bin/pip install -r requirements-dev.txt`.
- Dependencies are pinned: `requirements.txt` for the server,
  `requirements-dev.txt` adds what the tests need.
- Config: `app/config.py` (pydantic-settings) loads `.env.local` **from the
  current working directory**. Always run uvicorn/alembic/seed/pytest from
  `backend/`, never from the repo root. Template: `.env.example`; real values
  live in the gitignored `.env.local`.
- Run API: `./venv/bin/uvicorn app.main:app --reload` →
  http://localhost:8000 (Swagger at `/docs`, ReDoc at `/redoc`).
- Migrations: `./venv/bin/alembic upgrade head`
- Seed demo data: `./venv/bin/python -m app.seed` — add `--with-rag` to embed
  synthetic material content so Chat/Flashcards resolve real citations (needs
  Qdrant reachable + downloads `all-MiniLM-L6-v2` on first use).
- Provision the Qdrant collection: `./venv/bin/python -m app.provision_qdrant`
- Re-index materials after changing the chunker or embedding model:
  `./venv/bin/python -m app.reindex`
- Tests: `./venv/bin/pytest` from `backend/` — **offline**, no external services
  or `.env.local` required. `tests/test_migrations.py` is skipped without
  `TEST_POSTGRES_URL` (a throwaway local Postgres, which it wipes). Single file:
  `./venv/bin/pytest tests/test_smoke.py -q`.
- No project-level Python linter/typecheck config; `pytest` is the gate.
  The `.vscode/settings.json` interpreter is pinned to `backend/venv/bin/python`
  so the in-editor pyrefly checker uses the real venv.

## Folder structure
```
backend/
  app/
    main.py
    config.py                  # env vars via pydantic-settings
    auth/
      dependencies.py          # get_current_user, require_role("teacher")
      supabase_client.py
      rate_limits.py
    db/
      session.py                # SQLAlchemy engine/session
      base.py
    models/                     # SQLAlchemy ORM
      user.py
      subject.py
      material.py
      quiz.py
      flashcard.py
    schemas/                    # Pydantic — request/response AND LLM
                                 # structured-output spec (define schema
                                 # BEFORE prompting, it IS the prompt spec)
      material.py
      quiz.py
      chat.py
    routes/
      admin.py
      auth.py
      subjects.py
      materials.py
      chat.py
      quizzes.py
      flashcards.py
      analytics.py
    services/
      ingestion/
        parsers/
          pdf_parser.py
          pptx_parser.py
          docx_parser.py
        chunker.py
        embedder.py
        pipeline.py
      rag/
        retriever.py
        citation.py              # resolves chunk -> teacher/material metadata
        chat_service.py
      quiz/
        manual_service.py        # authoring; a started quiz is frozen
        session_service.py       # start, autosave, time limit
        ai_generate_service.py
        grading_service.py
      flashcards/
        generate_service.py
      analytics/
        quiz_analytics.py        # per-quiz: heatmap, grade distribution
        student_progress.py      # cross-quiz, per-student roster + at-risk
      content_transfer_service.py  # a leaving teacher's materials and quizzes
    utils/
      logging.py                 # request ID on every app.* log line
      qdrant_client.py
      gemini_client.py
      retry.py                   # generate_json_with_retry: every Gemini call
                                 # of chat, quiz and flashcards goes through it
```

## Data model (SQL, Supabase/Postgres)
```sql
users (id, email, role, name, created_at)
-- role: student|teacher|admin (CHECK); email is stored in lower case (CHECK)

subjects (id, name)
subject_teachers (subject_id, teacher_id)               -- many-to-many
-- Teacher membership: UNIQUE (subject_id, teacher_id)

-- Student enrollment in subjects.  Required for authorization checks on
-- materials, quizzes, and chat.  A student can only access a subject's
-- content (materials, published quizzes, chat) if they are enrolled here.
student_subjects (
  subject_id  UUID REFERENCES subjects(id),
  student_id  UUID REFERENCES users(id),
  enrolled_at TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (subject_id, student_id)   -- uniqueness constraint prevents
                                         -- duplicate enrollments
)

materials (
  id, subject_id, teacher_id,
  filename, file_type, storage_path,
  status,            -- 'processing' | 'ready' | 'failed' | 'deleting'
  processing_started_at,  -- 'processing' for over 15 min = stalled, can retry
  uploaded_at
)
-- students never write here; teacher-owned only

quizzes (
  id, subject_id, teacher_id, topic,
  source,            -- 'manual' | 'ai_generated'
  status,            -- 'draft' | 'published'
  created_at
)
quiz_questions (
  id, quiz_id, question_text, options JSONB,
  correct_option, topic_tag, difficulty,
  position           -- authored order; always read questions by it
)
quiz_sessions (
  quiz_id, student_id,   -- PK; one per student, created by "start"
  answers JSONB, started_at
)
quiz_attempts (
  id, quiz_id, student_id,
  answers JSONB, score, weak_topics JSONB, submitted_at
)

flashcard_decks (
  id, student_id, subject_id,
  source_material_ids JSONB, title, created_at
)
flashcards (
  id, deck_id, front, back,
  mastery_state,     -- 'new'|'learning'|'mastered'
  position           -- generated order; rating a card must not move it
)
```
`materials.teacher_id` and `quizzes.teacher_id` are ON DELETE RESTRICT: deleting a
teacher must never delete students' results with the quizzes. An admin first moves
the content to another teacher (`POST /api/admin/users/{id}/transfer-content`).

`student_material_selection` is deliberately NOT a table — it's a request-time
payload (`material_ids: []`) sent fresh with each chat/flashcard-gen call, not
persisted as a default. This keeps "adjustable per session" true at the data
layer, not just the UI.

## Authorization rules (enforce in services, not just route handlers)
- **Teacher access**: gate on `subject_teachers` (subject_id, teacher_id).
- **Student access**: gate on `student_subjects` (subject_id, student_id).
  A student with no row in `student_subjects` for the requested subject must
  receive 403, not 404, for all subject-scoped resources (materials, quizzes,
  chat).
- Cross-check both relations where relevant; do not rely solely on the
  requesting user's role field without checking membership.

## Qdrant strategy (load-bearing — get this right before RAG/quiz work)
One collection (e.g. `exam_materials`), **metadata-filtered**, never
per-run wipe/recreate. Every point payload:
```json
{
  "material_id": "uuid",
  "teacher_id": "uuid",
  "teacher_name": "Dr. Smith",
  "subject_id": "uuid",
  "filename": "lecture_notes_v2.pdf",
  "chunk_text": "...",
  "chunk_index": 3,
  "source_locator": {
    "type": "page|slide|paragraph|table",
    "value": 4,
    "end": 5            // only when the chunk runs on into a later one
  }
}
```
`source_locator` is stable, ingestion-time metadata (e.g. `{"type": "page",
"value": 4}` for PDFs, `{"type": "slide", "value": 2}` for PPTX).
Phase 3 uses it for citations so a student can identify exactly which page or
slide the answer came from. `teacher_name`/`filename` in the payload are as of
ingestion; citations use the current values, which `authorize_materials` reads
from Postgres in its one query per request.

## Retrieval filter (apply pre-query authorization before building the filter)

**Before querying Qdrant, always validate that every `material_id` in
`selected_material_ids` belongs to the requested `subject_id`.** This prevents
a student from cross-referencing materials from an unrelated subject by
supplying arbitrary UUIDs.  Do this with a single Postgres query:

```python
# In the retriever / chat service — run BEFORE calling query_points()
authorized_ids = {
    row.id for row in db.execute(
        select(Material.id)
        .where(Material.id.in_(selected_material_ids))
        .where(Material.subject_id == subject_id)
        .where(Material.status == "ready")
    )
}
if not authorized_ids.issuperset(set(selected_material_ids)):
    raise HTTPException(403, "One or more material IDs are not authorized for this subject.")
```

Then build the Qdrant filter including **both** `subject_id` and `material_id`
as defence-in-depth (Qdrant payload fields are already indexed):

```python
query_filter=Filter(
    must=[
        FieldCondition(key="subject_id",   match=MatchValue(value=subject_id)),
        FieldCondition(key="material_id",  match=MatchAny(any=list(authorized_ids))),
    ]
)
```

Client config: full `https://` scheme, `timeout=60` (free-tier cold start),
`api_key=` on constructor, batch upserts at 100, `client.query_points()` not
`.search()` (removed in qdrant-client >= 1.16).

## RAG chat flow
1. Frontend sends `{subject_id, selected_material_ids[], question}`
2. Validate `selected_material_ids` against `subject_id` in Postgres (see above)
3. Embed question → `query_points()` filtered by both `subject_id` and `material_id IN authorized_ids`, top_k=`RAG_TOP_K`
   (8 chunks of up to 180 words)
4. Build numbered context from retrieved chunks, call Gemini
5. Parse response, map each `[1]`/`[2]` marker back to its source chunk's
   payload → attach `{teacher_name, material_filename, material_id, source_locator}`
6. Return `{answer_text, citations: [...], grounded}` (`grounded` is false when
   nothing was cited, and the chat says so)  — this is the contract the
   frontend assumes; missing attribution on any citation is a bug, not a
   cosmetic gap (it's the mechanism that lets a student find the right
   teacher to ask).

## Ingestion (validated from practice projects — port, don't rediscover)
- Common intermediate format across parsers: `{"text": str, "metadata": {...}}`
- **The embedding model reads only 256 tokens** and silently ignores the rest, so
  no chunk may exceed that. `chunker.py` enforces 180 words *and* the token count
  (formulas and code use several tokens per word).
- PDF: sliding window within a page, 180 words / 40 overlap
- PPTX: multi-slide window (2 slides, 1-slide overlap) — better generation
  quality than per-slide even at equal hit-rate. A pair that is too long for the
  model is split by slide
- PPTX reading-order bug: `python-pptx` shape iteration ≠ visual reading
  order — sort shapes by `(top, left)` before chunking, always
- DOCX: the same word window, spanning paragraphs; the locator is the paragraph
  (or table) the window starts in, up to the one it ends in. DOCX and PPTX tables are read too.
- A failed upload keeps its source file so the owner can Retry. An unreadable or
  text-free file returns 422 with the reason (`UnreadableMaterialError`).
- Sparse/title-only slides: prepend title to body or they lose meaning
- Embeddings: local `all-MiniLM-L6-v2`, `.tolist()` to convert (newer
  sentence-transformers dropped the `convert_to_list` kwarg)
- **Concurrency:** the upload/retry/delete handlers run the pipeline off the
  event loop with `await asyncio.to_thread(...)` (the pipeline is thread-safe by
  design — striped per-material `RLock`s, `SELECT … FOR UPDATE` guards,
  version-safe conditional `UPDATE`s). The request's SQLAlchemy `db` session is
  only ever touched from one thread at a time; never share it across threads
  concurrently.
- Hybrid dense+sparse search: flagged gap, not decided for Phase 1 — don't
  block on it

## LLM usage (Gemini)
- **Verify current model name before building.** `gemini-1.5-flash` and
  `gemini-2.5-flash` have been retired; the default is `gemini-3.5-flash-lite`. Confirm quota/billing on the team key early.
- Structured output: define the Pydantic schema first — it doubles as the
  prompt spec. On retry, include (1) verbatim error, (2) full bad response,
  (3) schema again. Generic "try again" only fixed ~50% of failures in
  testing; error-aware retries fixed it on attempt 2 consistently.
- **LLM output logging is opt-in, local-development only, and disabled by
  default.**  Never log raw LLM output in staging or production.
  When enabled for debugging:
  - Gate behind an explicit env flag: `LLM_DEBUG_LOGGING=true` (default:
    `false`). `config.py` forces it off in any non-local `APP_ENV`, so
    production can never enable it regardless of env-var value.
  - Implemented once in `app/utils/gemini_client.py` (`generate_json`): the
    raw model reply is logged to the `app.llm_debug` logger, truncated at
    2 000 characters. The prompt, the user's question, and source-material
    excerpts are never logged.
- Temporary failures (overload, timeout, a rate limit of up to 5 s) are retried
  once with the same prompt; a longer rate limit is a 503 "busy"; anything else
  fails at once. Every failure is logged, without the prompt or the answer.
- `authorize_materials` ends the transaction, so no database connection is held
  while Qdrant and Gemini work. Do not query between it and the reply.
- Known JSON failure modes to guard against: markdown code fences, trailing
  prose, wrong field types (`"0"` vs `0`), short option lists.

## Quiz generation — manual and AI-assisted, same target shape
Both paths produce `quiz_questions` rows; `source` field just tags provenance.
- **Manual**: teacher fills form → direct insert as `draft`
- **AI-assisted**: teacher picks materials + topic → same retriever as chat
  → Gemini generates N questions matching the `quiz_questions` schema →
  returned as `draft` → teacher edits/approves before `publish`. Reuse the
  RAG retriever and the structured-output retry helper here. Generation uses
  `retrieve_for_generation`, which draws from every selected material; a plain
  similarity search can return chunks from only one of them.
All students in a subject take the same published quiz — no per-student quiz
generation in Phase 1–3 (explicit v2 scope, do not build early).

## Taking a quiz
`GET /api/quizzes/{id}` shows a student the topic, question count and time limit
but no questions. `POST …/start` creates the `quiz_sessions` row and returns the
questions; calling it again resumes, with the saved answers and `seconds_left`
(null = untimed). `PATCH …/session` autosaves. `POST /api/quiz-attempts` needs a
session; after the time limit (plus 30 s for slow connections) it grades the saved
answers and ignores the submitted ones. One attempt per student.
Once any student has started a quiz, its author can no longer edit or delete it.

## Analytics — two distinct services, don't merge
- `quiz_analytics.py` — per-quiz: question accuracy heatmap, grade
  distribution, weak topics, scoped to one quiz's attempts
- `student_progress.py` — cross-quiz, per-student roster: avg score,
  completion ratio, last active, at-risk flag, feeds the drill-down view
Every class figure (these two and the teacher dashboard) counts only students
currently enrolled in the quiz's subject.
No teacher→student messaging/broadcast service — flagged out of scope,
do not build even though it appeared in a Stitch export.

## Auth
Supabase-backed, role stored on the user record (`student` | `teacher` |
`admin`, enforced by a CHECK constraint: a new role needs a migration). Gate routes/services with `require_teacher` / `require_student` /
`require_admin` from `app/auth/dependencies.py`. Admin endpoints live in
`app/routes/admin.py` (`/api/admin/*`): user CRUD provisions both the
Supabase Auth account and the local profile (same UUID, mirroring
`seed.py:provision_user`; a failed local commit rolls back and deletes the
auth account it created, never one that already existed). The seed provisions
`admin@examai.com`.

A Supabase outage or rate limit is reported as 503, never as 401: the client
treats 401 as "signed out". Logout always clears the refresh cookie, even with
an expired token.

Limits: chat, generation and login are rate limited (`app/auth/rate_limits.py`,
in memory per process) and `BodySizeLimitMiddleware` rejects oversized bodies
before they are parsed.

Every table has row level security enabled with no policies, so Supabase's REST
API exposes nothing; the API connects as the tables' owner, which RLS does not
restrict. **Every new table needs `ENABLE ROW LEVEL SECURITY` in its
migration** (`tests/test_migrations.py` checks this on a real Postgres).
