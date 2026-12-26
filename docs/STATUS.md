# Status

The pilot is built, to `docs/PLAN.md`, and the agent's harness, to `docs/PLAN_HARNESS.md`. The durable state in `docs/PLAN_DURABLE.md` is being built.

- `backend/`: FastAPI on SQLAlchemy Core: Supabase when `DATABASE_URL` is in its environment, in the schema `undercover`, and SQLite otherwise. An empty database is seeded from `data/` on startup. `data/evals/` and `data/security/` stay out. Operations: `health`, `list_claims`, `get_claim`, `list_sections`, `read_section`, `get_instructions`, `work_out_payout`, `start_claim`, `record_decision`, `pay_claim`, `sign_off`, `list_handlers`, `add_step`, `list_steps`, `release_claim`, `start_run`, `set_todos`, `finish_run` and `get_current_run`. `read_section` returns one numbered section of the policy wording or the claims manual and records the read as a step on the claim. `release_claim` puts a failed claim back to waiting, or to `needs_handler` on its second failure or when it already has a decision; a claim can be decided and paid only once, and the same decision or payment again counts as done. `pay_claim` refuses a payout over the $1,000 limit (from `data/company.json`) with a 403; only `sign_off` by a handler pays it.
- `agent/`: the UnderCover Agent, in two parts. The queue agent (`agent/queue.py`), built with `create_agent`, plans the run as a to-do list with `list_waiting_claims` and `write_todos`, hands each claim to a fresh claim agent with `work_claim`, checks for missed claims with `check_queue` and ends with `finish_run`. The cap is enforced in code. The claim agent (`agent/claim.py`) is a LangGraph graph: `agent` and `tools` loop until the backend accepts a decision, `approval` waits for a sign-off, and `pay` pays. It has the tools `get_claim`, `list_sections`, `read_section`, `calculate_payout` and `record_decision`, records each step on the claim, and makes at most 30 model calls. Its progress is saved after every step in Supabase (`agent/progress.py`), on a thread that `start_claim` makes for each attempt. A claim that fails or is left in progress is released: back to waiting once, then `needs_handler`. Instructions are `backend/instructions/queue.md` and `claim.md`, read through `get_instructions`.
- Payout rules: `backend/payout.py`, through `work_out_payout`. The approval limit comes from `data/company.json`.
- Tracing: `agent/tracing.py` traces each claim in Langfuse, in a session named after its thread, when the `LANGFUSE_` keys are set.
- `dashboard/`: the queue page, with the current run's to-do list (to do, in progress, done, left for a handler) and the claims queue with each claim's status (waiting, in progress, waiting for sign-off, decided, left for a handler); a page for each claim with the decision, the sections of the wording and the manual the agent read, its steps as it works, the sign-off form, the story, items, documents, policy and customer history; and a read-only page of the agent's two sets of instructions, for running the queue and for working a claim. Pages refresh every 2 seconds.
- `e2e/`: Playwright tests of the queue and the to-do list, a decided claim with the sections read, sign-off and the instructions, against a fresh backend on port 8100 and a dashboard on port 5180.

## Running it

- `npm run dev` starts the backend on port 8000 and the dashboard at http://localhost:5173
- `uv run -m agent` runs the queue agent over every waiting claim; `uv run -m agent --cap 5` caps the run at five claims; `uv run -m agent CLM-1001` works one claim, trying once more if it fails. The backend must be running
- The agent uses `deepseek/deepseek-v4.1-flash` at low reasoning effort, or the model in `MODEL_NAME`, such as `openrouter/free`
- `npm run dev` passes `.env` to the backend, so it uses Supabase when `DATABASE_URL` is there. Without it the database is `backend/undercover.db`
- `npm run seed` starts again from `data/`. Stop `npm run dev` first
- A claim can be worked only while it is waiting: `start_claim` refuses any other claim with a 409
- Reseed a database made by an earlier build
- `npm run check` runs every check
