# Rural Employment Connect Backend

## Local setup

1. Copy the example environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Generate four independent random secrets locally. Run this command four times and use a different output for each of `PHONE_HASH_SALT`, `REVIEWER_API_KEY`, `INTERNAL_API_KEY`, and `B1_SHARED_SECRET` in `.env`:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   Never commit `.env` or share its contents. The application rejects missing, empty, and known placeholder secret values at startup. `GROQ_API_KEY` is optional.

   On Windows, Groq connections use the Windows certificate store with TLS verification enabled. Ensure your Windows trusted certificates are managed appropriately.

3. Start PostgreSQL with pgvector using Docker Compose:

   ```powershell
   docker compose up -d
   ```

   The database initializes its schema from `app/database/schema.sql`.

4. Install dependencies, seed local development data, and start the backend:

   ```powershell
   python -m pip install -r requirements.txt
   python -m scripts.seed
   uvicorn app.main:app --reload
   ```

5. Run the tests:

   ```powershell
   python -m pytest
   ```

Interactive API documentation is disabled. `/openapi.json` remains enabled and exposes the API schema; do not share it publicly without considering that exposure.

## B1 / B2 / F1 API contract

- B1 calls `POST /process-message` with the `X-B1-Shared-Secret` header.
- The `user_id` and `message` fields must contain non-whitespace text; blank
  values receive HTTP 422 before message processing.
- Profile review and age prompts support `language` codes `en`, `hi`, and `kn`
  (including regional variants such as `hi-IN`); other codes fall back to English
  for these prompts. User-provided profile values are displayed as supplied.
- Age must be explicitly stated. If it is unclear, the user is asked to use the
  wording shown in their language. A standalone yes does not establish age; a
  separate confirmation is required after the completed profile is shown.
- Internal B2 service endpoints use the `X-Internal-API-Key` header. These include candidate retrieval/deletion, profile tools, fraud tools, and `POST /jobs`.
- `GET /jobs` is public job discovery.
- A listing flagged by the upfront-fee rule is held for human review, with a
  minimum risk score of 61. The rule is a heuristic and requires human judgment;
  it does not establish that a listing is fraudulent.
- F1 reviewer endpoints use the `X-API-Key` header:
  - `GET /review/flagged-jobs`
  - `GET /review/audit-history`
  - `PATCH /review/jobs/{job_id}`
- A reviewer approval changes employer trust by +5, rejection by -15, and hold
  by 0, clamped to 0–100. Repeating the same decision does not apply it again;
  changing a decision reverses its previously applied change first. Audit history
  records the reviewer and old/new scores. Decisions made before this policy
  have no recorded trust adjustment to reverse. Verification status is unchanged.
