# Running the Search Agent Locally

How to start the app and watch real jobs land in Postgres via the Search agent
(Phase 3, `specs/search.md`).

## 1. Bring up the dev DB and apply migrations

```bash
docker compose up -d db
set -a && source .env && set +a
.venv/bin/alembic upgrade head
```

## 2. Start the API

```bash
set -a && source .env && set +a
.venv/bin/uvicorn app.main:app --reload
```

With `SEARCH_SCHEDULER_ENABLED=false` (the `.env.example` default), the
1-hour poll loop won't fire automatically — trigger a run manually instead.

## 3. Trigger a search run

In another terminal:

```bash
curl -X POST http://localhost:8000/api/v1/search/run \
  -H "Authorization: Bearer $APP_API_KEY"
```

Returns `{"run_id": "...", "status": "started"}` immediately; the fetch runs
in the background.

**Note:** only the **Remotive** adapter fetches anything by default — it
needs no token and hits the real `remotive.com` public API (live network,
real jobs). The **Greenhouse** adapter only activates if you set
`GREENHOUSE_BOARD_TOKENS` in `.env` to one or more real board tokens (a
company's Greenhouse board slug) before starting the server.

## 4. See the jobs via the API

```bash
curl -s http://localhost:8000/api/v1/jobs -H "Authorization: Bearer $APP_API_KEY" | python3 -m json.tool
```

Or a specific one, including the full `raw` payload: `GET /api/v1/jobs/{id}`.

## 5. Or look straight at the DB

```bash
docker compose exec db psql -U jobagents -d jobagents -c \
  "SELECT source, title, company, discovered_at FROM jobs ORDER BY discovered_at DESC;"

docker compose exec db psql -U jobagents -d jobagents -c \
  "SELECT kind, entity_type, created_at FROM events ORDER BY created_at DESC LIMIT 20;"
```

There's no `GET /events` endpoint yet (spec'd in `spec.md` §8.7 but out of
this phase's scope), so `psql` is the way to see `job.discovered` /
`search.run.completed` / `job.seen_duplicate` events for now.

## 6. Confirm dedup

Run step 3 again — the second run should produce `job.seen_duplicate`
events instead of new rows for anything already fetched, with no duplicate
`jobs` rows inserted.
