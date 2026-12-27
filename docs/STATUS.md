# Status

The pilot is built, to `docs/PLAN.md`, the agent's harness, to `docs/PLAN_HARNESS.md`, and the durable state, to `docs/PLAN_DURABLE.md`. The swarm is built to `docs/PLAN_SWARM.md`, but its live runs with the real model are still to do: OpenRouter refused them for want of credit. The improver is being built to `docs/PLAN_IMPROVE.md`: phases 1 to 3, sign-in, the configuration's versions with the settings, and the judge, are done.

- `backend/`: FastAPI on SQLAlchemy Core: Supabase when `DATABASE_URL` is in its environment, in the schema `undercover`, and SQLite otherwise. An empty database is seeded from `data/` on startup. `data/security/` stays out.
  - `backend/main.py`: `health`, `list_claims`, `get_claim`, `get_thread`, `list_sections`, `read_section`, `work_out_payout`, `start_claim`, `release_claim`, `record_decision`, `pay_claim`, `sign_off`, `list_handlers`, `record_work` and `list_steps`. `read_section` records the read as a step on the claim. `release_claim` puts a failed claim back to waiting, or to `needs_handler` on its second failure or when it already has a decision. A claim can be decided and paid only once, and the same decision or payment again counts as done. `pay_claim` refuses a payout over the approval limit with a 403 until `sign_off`, which calls the agent's service. `record_work` records steps with their tokens, cost, time and run.
  - `backend/runs.py`: `ask_for_dispatch`, `create_dispatch`, `get_current_dispatch`, `list_run_claims` and `stop_runs`. The summary is built from the records.
  - `backend/evaluations.py`: `ask_for_evaluation`, `create_evaluation`, `list_evaluations`, `get_evaluation` and `finish_run`, which has the judge grade an evaluation's claims. An evaluation works copies such as `EV3-1001`, which stay out of the queue and can't be signed off. The answer key is in the tables `held_out_claims` and `handler_decisions`, and only this module reads the decisions. `backend/scoring.py` has the measures, which a finished evaluation gets.
  - `backend/judge.py`: the judge, Jev (`typesafe/jev-1.13`) through OpenRouter's Decisions endpoint. It grades the agent's reason against the handler's, from F (0) to A (3), and says whether the grounds and the section are the same. Each call has 10 seconds and one try. A claim with no decision is an F, and one the judge can't grade shows as not graded. With `MODEL_NAME` set it isn't called. `OPENROUTER_URL` changes its address, for the tests.
  - `backend/configuration.py`: the claim agent's configuration in versions, in the table `configurations`: instructions, model and reasoning effort. The current version is the newest one kept. `get_configuration` gives a claim agent the version for its claim, with no scores. With `MODEL_NAME` set, every version runs on that model. Every run records its version. `backend/improvement.py` has `list_configurations`, with each version's scores and diff.
  - `backend/settings.py`: `get_settings` and `change_setting`, each change with who made it and when. A decision keeps the approval limit it was made under. The models allowed are in `data/models.json`.
  - `backend/auth.py`: checks a handler's Supabase token on every handler action (`Handler`), and that they can sign off over the limit where that is needed (`SeniorHandler`). Reads and the agent's own calls need no sign-in yet.
  - `backend/agent_service.py`: the calls to the agent's service, at `UNDERCOVER_AGENT` or `http://127.0.0.1:8002`. A sign-off stands if the service can't be reached, and a start is refused with a 503.
- `agent/`: the UnderCover Agent.
  - `agent/dispatcher.py`: a LangGraph graph with no model that works a run's claims, up to N at once. A rate limit or a timeout is tried up to four times with a wait between, then the claim stays in progress.
  - `agent/harness.py`: works one claim from wherever it stands. A claim that fails is tried once more, then left for a handler.
  - `agent/claim.py`: the claim agent, a LangGraph graph. `agent` and `tools` loop until the backend accepts a decision, `approval` waits for a sign-off, and `pay` pays. It has the tools `get_claim`, `list_sections`, `read_section`, `calculate_payout` and `record_decision`, and makes at most 30 model calls. Its instructions and its model come from its version. Version 1 is seeded from `backend/instructions/claim.md`.
  - `agent/service.py`: `start_dispatch`, `start_evaluation` and `resume_claim`, all in the background. A second start gets a 409 while a run is going. When the service starts, it marks any run still running as stopped.
  - `agent/progress.py`: progress saved after every step in Supabase, and the Postgres locks that keep two processes off the same claim. A process uses 4 connections at most.
- Payout rules: `backend/payout.py`, through `work_out_payout`. The approval limit is a setting, seeded from `data/company.json`.
- Tracing: `agent/tracing.py` traces each claim in Langfuse, in a session named after its thread and tagged with its run, such as `run-3`, when the `LANGFUSE_` keys are set.
- `dashboard/`: a sign-in page, which every other page needs, with the handler's name and Sign out in the header; the queue page, where a handler starts a dispatch and sees its claims, cost, time and summary above the claims queue; the scoreboard, where a handler starts an evaluation and opens one to its claims beside the handlers' decisions; a page for each claim, with the decision, the agent's steps, the sign-off and the claim's details; the Configuration page, with every version and what it changed; and the Settings page, which also sets light or dark. Pages refresh every 2 seconds, and a claim's details every second.
- `e2e/`: Playwright tests of the queue, a dispatch, an evaluation, a decided claim, a sign-off, the configuration, a changed setting and the theme, against a fresh backend on port 8100, a dashboard on port 5180 and stand-ins for the agent's service on port 8003 for Supabase Auth on port 8004 and for the judge on port 8005.

## Running it

- Handlers sign in through Supabase Auth: `.env` needs `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`, and the handlers in `data/handlers.json` need to be users there. The end of `labs/week2day5.ipynb` has the steps
- `npm run dev` starts the backend on port 8000, the agent's service on port 8002 and the dashboard at http://localhost:5173
- Start a dispatch on the queue page and an evaluation on the Scoreboard page
- `uv run -m agent CLM-1001` works one claim, or carries it on, with no run. The backend must be running
- The agent uses its current version's model, `openai/gpt-6-luna` at low reasoning effort to start with, or the model in `MODEL_NAME`, such as `openrouter/free`, at its default effort
- `npm run dev` passes `.env` to the backend, so it uses Supabase when `DATABASE_URL` is there. Without it the database is `backend/undercover.db`
- The agent needs `DATABASE_URL`, where its progress is saved. Run `npm run seed` or `npm run dev` once before the first run, to create the schema
- Stopping the agent, by Ctrl-C or a crash, loses at most the current step, and the run shows as stopped. The next dispatch carries on the claims left in progress as the same attempts. A stopped evaluation isn't carried on
- Many claims at once share 4 connections to Supabase in each process, and a round trip takes about 0.1 seconds. With 25 at once and a stand-in for the model, each claim spent about 87 seconds waiting on the database
- Keep the computer awake during a run: the run waits while it sleeps
- A step that runs again after a crash can show twice in a claim's steps
- `npm run seed` starts again from `data/`, and empties the scoreboard. Stop `npm run dev` first
- Reseed a database made by an earlier build
- `npm run check` runs every check
