# Status

The pilot is built, to `docs/PLAN.md`. The harness (`docs/PLAN_HARNESS.md`) is being built: phases 1 and 2 are done.

- `backend/`: FastAPI on SQLite, seeded from `data/` on startup. `data/evals/` and `data/security/` stay out. Operations: `health`, `list_claims`, `get_claim`, `list_sections`, `read_section`, `get_instructions`, `start_claim`, `record_decision`, `pay_claim`, `sign_off`, `list_handlers`, `add_step`, `list_steps`, `release_claim`, `start_run`, `set_todos`, `finish_run` and `get_current_run`. `read_section` returns one numbered section of the policy wording or the claims manual and records the read as a step on the claim. `release_claim` puts a failed claim back to waiting, or to `needs_handler` on its second failure or when it already has a decision; a claim can be decided only once. `pay_claim` refuses a payout over the $1,000 limit (from `data/company.json`) with a 403; only `sign_off` by a handler pays it.
- `agent/`: the UnderCover Agent, built with `create_agent`, with the tools `get_claim`, `list_sections`, `read_section`, `record_decision` and `pay_claim`. Its instructions are `backend/instructions.md`, which it reads through `get_instructions`. It posts each step to the backend as it works.
- `dashboard/`: the claims queue with each claim's status (waiting, in progress, waiting for sign-off, decided); a page for each claim with the decision, the agent's steps as it works, the sign-off form, the story, items, documents, policy and customer history; and a read-only page of the agent's instructions. Pages refresh every 2 seconds.
- `e2e/`: Playwright tests of the queue, a decided claim, sign-off and the instructions, against a fresh backend on port 8100 and a dashboard on port 5180.

## Running it

- `npm run dev` starts the backend on port 8000 and the dashboard at http://localhost:5173
- `uv run -m agent` works every waiting claim in queue order; `uv run -m agent CLM-1001` works one claim. The backend must be running
- The agent uses `openai/gpt-6-luna` at low reasoning effort, or the model in `MODEL_NAME`, such as `openrouter/free`
- The database is `backend/undercover.db`. To start again from `data/`, stop the backend and delete it, or start the backend with `UNDERCOVER_RESET=1`
- A claim can be worked once: `start_claim` refuses a claim that is not waiting, so the agent stops with a 409
- `npm run check` runs every check
