# Status

The pilot is being built to `docs/PLAN.md`. Phase 1 is done.

- `backend/`: SQLite seeded from `data/` on startup (not `data/evals/`), with `list_claims`, `get_claim`, `get_policy_wording`, `get_instructions` and `health`
- `agent/`: the hello-world agent
- `dashboard/`: one page that shows whether the backend is up
- `e2e/`: one test of that page

## Running it

- `npm run dev` starts the backend on port 8000 and the dashboard on port 5173
- The database is `backend/undercover.db`. Delete it, or start the backend with `UNDERCOVER_RESET=1`, to start again from `data/`
- `npm run check` runs every check
