# Status

The pilot is being built to `docs/PLAN.md`. Phases 1 to 3 are done.

- `backend/`: SQLite seeded from `data/` on startup (not `data/evals/`), with `list_claims`, `get_claim`, `get_policy_wording`, `get_instructions` and `health`; `start_claim`, `record_decision`, `pay_claim` (refused over the $1,000 limit), `sign_off`, `list_handlers`, `add_step` and `list_steps`
- `agent/`: the UnderCover Agent, with the tools `get_claim`, `get_policy_wording`, `record_decision` and `pay_claim`. Its instructions are `backend/instructions.md`, read through the API, and it posts each step to the backend
- `dashboard/`: one page that shows whether the backend is up
- `e2e/`: one test of that page

## Running it

- `npm run dev` starts the backend on port 8000 and the dashboard on port 5173
- The database is `backend/undercover.db`. Delete it, or start the backend with `UNDERCOVER_RESET=1`, to start again from `data/`
- `uv run -m agent` works every waiting claim in queue order; `uv run -m agent CLM-1001` works one claim. The backend must be running
- Set `MODEL_NAME=openrouter/free` in `.env` to use the free model
- `npm run check` runs every check
