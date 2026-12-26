# Plan: a swarm of claim agents and a scoreboard (docs/SWARM.md)

SIDENOTE: For consistency with the course, please read `labs/week2day4.ipynb` and build the dispatcher in the same style as the lab. Where the lab and the brief differ, follow the brief.

Six phases, each building on the last, in the order the brief asks for.

## Key choices

- **Connections come first.** Today each claim holds a Supabase connection for as long as it is worked, for its lock and its saved progress. With 25 claims at once that needs 25, and a process may have 4. So all of a process's locks move to one connection, and every claim's checkpointer borrows from a shared pool of 3 for each save. Each claim gets a checkpointer of its own, so they don't take turns.
- **Fewer calls to the backend.** The backend also has at most 4 connections, and each request takes about half a second on Supabase. Today every step is a request of its own, so 25 agents would queue up. A model reply's steps, tokens, cost and time go in one request instead. Requests wait for a connection rather than fail.
- **The dispatcher** (`agent/dispatcher.py`) is a LangGraph graph in the lab's style with no model: `list_claims`, one `Send` for each claim, and `work_claim`, with `max_concurrency` set to N. It calls one function in the harness, with a claim id and a run id.
- **Two kinds of error.** Rate limits and timeouts pass through the harness without settling the claim. The worker's `RetryPolicy` carries it on, and when the retries run out the claim stays in progress. Any other error fails the claim, which is tried once more in the same dispatch and then left for a handler.
- **One kind of run.** Dispatches and evaluations share the `runs` table, with the kind, N, the model, the reasoning effort, the status (running, finished or stopped) and the times. An evaluation also has its set. Cost and time are recorded for a claim and a run, or no run.
- **Time** is measured step by step, not from start to finish. That leaves out waits for a sign-off and for retries, and a crash loses at most one step's time.
- **One run at a time.** The service refuses a second start with a 409, and holds the lock named `run`. When it starts, it marks any run still running as stopped.
- **Evaluation copies** are claims with a new id, such as `EV3-1001`, and their run's id. The queue, the threads list and `sign_off` leave them out in the backend, not on the dashboard, so no caller can get round it.
- **The answer key** goes in two tables, `held_out_claims` and `handler_decisions`. Only the scoreboard's operations read the decisions, and no claim operation does.
- **Scoring** is a module of its own, `backend/scoring.py`, with the lab's measures. A claim the agent didn't decide counts as a referral.

## Where the brief doesn't match our build

- It names rules 10 and 13 of `docs/CODE_STANDARDS.md` and a list of the agent's four parts. Ours has six rules and no such list. I'll add a short section naming the agent's five parts.
- It mentions `e2e/run.spec.ts` and `backend/agent_service.py`. Our run test is in `e2e/queue.spec.ts`, and the call to the service is in `backend/main.py`. I'll create both files.

## Phase 1: GPT-6 Luna, cost and time

- `openai/gpt-6-luna` at low effort by default; `MODEL_NAME` runs with no effort set
- One backend operation records a model reply's steps, tokens, cost and time
- [x] pytest: cost, tokens and time are recorded for each claim, failed attempts included, with no run for a single claim
- [x] pytest: the wait for a sign-off isn't counted
- [x] pytest: the default model and effort, and `MODEL_NAME` with none
- [ ] One live claim has a cost that matches OpenRouter's in its Langfuse trace

## Phase 2: The dispatcher in place of the queue agent

- The shared connections, the harness function and `agent/dispatcher.py`
- Removed: the queue agent, its middleware, `queue.md`, the to-do list with its table and test, and `uv run -m agent` without a claim id
- [x] pytest: never more than N claims at once; oldest submitted first
- [x] pytest: a rate limit carries on as the same attempt with one decision; when retries run out the claim stays in progress and the dispatch finishes
- [x] pytest: a failed claim is tried once more in the same dispatch, then left for a handler
- [x] pytest: a dispatch carries on stopped claims, and skips one the service is resuming
- [x] On Supabase with a stand-in for the model: 25 claims at once use at most 4 connections in the agent's process, and none fails for want of one

## Phase 3: Starting a dispatch from the dashboard

- Service operations to start a run, `backend/agent_service.py`, and the run panel with N from 1 to 25, starting at 3
- The summary is built from our records; the panel shows each claim, the model cost and the time
- [x] pytest: a second start is a 409; a service that isn't running is reported; N outside 1 to 25 is refused
- [x] pytest: the summary's counts, held payouts and claims left over; a run left running is marked stopped when the service starts
- [x] vitest for the panel; Playwright test that a start reaches the stand-in service with N

## Phase 4: Evaluations

- The answer key tables, the copies, and evaluations through the same dispatcher
- [x] pytest: the queue is the same before and after an evaluation; a dispatch never picks up a copy
- [x] pytest: a held copy counts as finished, its progress is cleared and its sign-off is refused
- [x] pytest: `get_claim` on a copy holds nothing from the handlers' decisions, and no claim operation reads their tables
- [x] pytest: a stopped evaluation shows as stopped

## Phase 5: The scoreboard

- `backend/scoring.py`, the Scoreboard page, and each evaluation's claims beside the handlers' decisions, with the misses marked
- [x] pytest: every measure matches one worked out by hand, for each kind of mistake
- [x] vitest for the page; Playwright test that starts an evaluation and shows one played out through the API

## Phase 6: Live runs, Langfuse and docs

- Each claim's trace is tagged with its run's id
- [ ] After one `npm run seed`: a dispatch at N=3 is killed on port 8002; one at N=25 carries on the claims left in progress as the same attempts, and works the rest at once
- [ ] That run takes well under the sum of its claims' times, and I report how the time for each claim compares with N=3
- [ ] No claim fails for want of a connection, and `pg_stat_activity` shows at most 12 for the user postgres
- [ ] A sign-off still pays within five seconds
- [ ] The evaluation set at N=25 and the held-out set's five `tiny` claims at N=5 are on the scoreboard with every measure, and the queue's counts are unchanged
- [ ] Langfuse's API finds the N=25 dispatch's claims by its tag
- [x] `docs/SPEC.md` (not its Rules), `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md` and `docs/STATUS.md` are up to date
- [ ] `npm run check` is green with `.env` moved out of the way

## Changes made while building

- LangGraph's `error_handler` doesn't stop the dispatch from failing when other claims run beside the one that failed: its executor raises the error again at the end. So `work_claim` itself leaves the claim in progress on its last attempt. The `RetryPolicy` is as planned.
- One run at a time is a lock inside the service, not one in Postgres. Only one service can listen on port 8002.
- Phases 1 to 5 share one commit, since they change the same tables and one reseed serves them all.
- With a stand-in for the model on Supabase, 25 claims at once peaked at 4 connections in the agent's process, and all 25 finished, in 118 seconds.
- The live runs wait for credit on the OpenRouter account, which had none.

## Limits to know about

- The live runs work about 60 claims on your OpenRouter key: 25 in the queue, a few of them partly worked before the kill, 25 in the evaluation and 5 in the held-out one, plus one claim in phase 1.
- The reseed erases the claims now in Supabase, CLM-1003's held payout included.
- Paying within five seconds took 4.5 to 4.6 seconds in the last trial. Phase 1's fewer calls should help, but it is the tightest of the criteria.
- With 4 connections, claims may each take longer at N=25 than at N=3. If they do, I'll report where the time goes instead of adding connections, as the brief asks.
