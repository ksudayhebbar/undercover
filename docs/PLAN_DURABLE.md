# Plan: approvals that wait, and work that survives a restart (docs/DURABLE.md)

SIDENOTE: For consistency with the course, please read `labs/week2day3.ipynb` and build the solution in the same style as the lab. Where the lab and the brief differ, follow the brief.

Six phases, each building on the last. The payout rules and the tracing come first, as the brief asks.

## Key choices

- **The graph** (`agent/claim.py`), in the lab's style, with four nodes:
  - `agent` calls the model, and `tools` runs what it asks for. They loop until the backend accepts a decision.
  - `approval` waits with `interrupt()`, and `pay` pays.
  - After an accepted decision, the claim's status from the backend picks the way: `awaiting_sign_off` goes to `approval`, an approval still `in_progress` goes to `pay`, and `decided` ends. The graph never sees the limit.
- **One difference from the lab:** the lab has a `decide` node with structured output. We keep the `record_decision` tool, so the backend's refusals go back to the model, as the brief asks.
- **Threads:** each attempt at a claim has a thread, such as `CLM-1008-ab12cd34`, made and stored by `start_claim`. Resuming uses the stored thread. Releasing a failed claim clears it, so the next attempt starts afresh. The same name is the Langfuse session.
- **Sign-off:** a new `sign_offs` table holds who and when. `sign_off` saves it, moves the claim to `in_progress`, commits, and only then calls the agent's service in a background task. `pay_claim` refuses a payout over the limit that has no sign-off.
- **Two processes, one claim:** a run and the service could both pick up the same claim. Whoever works a claim first takes a Postgres advisory lock on its claim id. Postgres drops the lock when a process dies, so a crash never leaves a claim stuck. Runs are locked the same way.
- **Repeats:** claim ids are primary keys for decisions, sign-offs and payments. The same decision or payment again returns the claim; a different one is a 409.
- **Stopped or failed:** an exception releases the claim, as today. Ctrl-C or a kill releases nothing, so the claim stays `in_progress` with its thread and the next run carries on, with the attempts unchanged.
- **Stopped runs:** the queue agent is saved with the same checkpointer. The next `uv run -m agent` first carries on with stopped and signed-off claims. If a run was left unfinished, it finishes that run under its original cap and does not start a second one.
- **Database:** `DATABASE_URL` in the backend's environment selects Supabase; otherwise SQLite. Pools hold 3 connections in each process, 9 in all: below the brief's 4 each, because other tools also use the 15.
- **Reseeding:** a new `npm run seed` rebuilds the `undercover` schema only, checkpoints included. It never touches the lab's `lab` schema. Stop `npm run dev` first.

## Limits to know about

- A step that runs again after a crash can appear twice in a claim's list of steps. Decisions and payments can't repeat.
- If payment fails after the decision is recorded, the claim is left for a handler, as today, because it can't be decided again.
- The live agent now needs `DATABASE_URL`, because its progress is kept in Postgres. The tests use an in-memory checkpointer.

## Phase 1: Payout rules and tracing

- `backend/payout.py` from `labs/week2day1_payout.py`, taking the limit from `data/company.json`; operation `work_out_payout`, all inputs required
- A `calculate_payout` tool for the claim agent, and `claim.md` changed to use it
- Langfuse's callback handler on each claim, on only when its keys are set; `.env` is loaded by the entry points, not on import, so tests never see it
- [x] pytest: item, electronics, cash, hotel and meal limits, the deductible, amounts paid by others, the benefit maximum, and the sign-off flag on both sides of the limit
- [x] pytest: a stub-model claim uses the tool; no test loads `.env` or calls Langfuse
- [x] One live claim appears in Langfuse, under a session named after its thread

## Phase 2: Our records on Supabase

- SQLAlchemy Core in `backend/db.py`, each query written once for SQLite and Postgres; `search_path` set to `undercover` on the connection
- `npm run seed`, and `npm run dev` passes `.env` to the backend
- [x] The existing backend tests pass on SQLite with no network
- [x] `npm run seed` twice in a row leaves 25 waiting claims on Supabase, seen through the MCP server
- [x] The `lab` schema's tables are unchanged

## Phase 3: The claim agent as a graph

- The graph above, with `PostgresSaver` and `durability="sync"`; `pay_claim` leaves the agent's tools and `claim.md`
- What the middleware did: retries on model calls and dropped connections, refusals returned to the model, every step recorded, at most 30 model calls
- `start_claim` returns the thread; repeats of a decision or payment count as done
- [x] pytest, stub model: under the limit pays; over the limit pauses unpaid; decline and refer end without paying
- [x] pytest: a refusal reaches the model; the 31st model call fails the claim; the count carries across a resume
- [x] pytest: a repeated decision or payment returns the claim, and a different decision is a 409

## Phase 4: A sign-off picks the claim back up

- `sign_offs`, and the payment showing who signed off and when; `sign_off` no longer pays
- `agent/service.py`: a FastAPI service on port 8002 with one operation, `resume_claim`, which answers at once and works in the background. `npm run dev` starts it. The backend calls it at `UNDERCOVER_AGENT`
- Dashboard: "in progress" after a sign-off, then paid with the handler and the time
- [x] pytest: a sign-off resumes the claim and pays once; calling the service twice still pays once
- [x] pytest: the sign-off stands when the service can't be reached; paying over the limit without one is a 403
- [x] vitest for the changed views; Playwright test that a sign-off reaches a stand-in service on port 8003

## Phase 5: Work survives a restart

- Runs carry on with stopped and signed-off claims first, then finish a stopped run; advisory locks; the claims each run has worked are stored, so its cap holds after a restart
- [x] pytest: a claim stopped partway carries on from its last step with the same thread and attempts, and one decision
- [x] pytest: a stop between recording a decision and saving the checkpoint still gives one decision and one payment
- [x] pytest: a claim that fails with an error starts afresh on a new thread
- [x] pytest: a stopped run is finished by the next one, within its cap; a claim locked elsewhere is skipped
- [x] Live: a run killed after a claim's first steps carries on with the same thread, unchanged attempts and one decision

## Phase 6: Live trial and docs

- [x] After `npm run seed`, `uv run -m agent --cap 5` on the default model works five claims, and one over the limit waits
- [x] Signed off on the dashboard through the Playwright MCP server, it shows as paid within five seconds, with the handler and the time
- [x] During the run, `pg_stat_activity` shows no more than 12 connections for the user postgres
- [x] Langfuse's API shows traces from before and after the sign-off in the held claim's session
- [x] `docs/SPEC.md` (working the queue only, not its Rules), `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md` where it describes the agent's parts, and `docs/STATUS.md` are up to date
- [x] `npm run check` is green with `.env` moved out of the way
