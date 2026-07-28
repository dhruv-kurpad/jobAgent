# Throwaway: FastAPI /health workflow test

Not a platform phase — a one-off exercise to test the plan/execution/commit workflow end-to-end.

## Goal

A minimal FastAPI app with a `/health` endpoint returning `{"status": "ok"}`, covered by a passing test.

## Acceptance criteria

- `GET /health` returns HTTP 200 with JSON body `{"status": "ok"}`
- `pytest` run shows the test passing
- Changes committed locally (no push)
