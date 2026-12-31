# Plan: sending claims back, and the agent on AgentCore Runtime (docs/RUNTIME.md)

SIDENOTE: For consistency with the course, please read `labs/week3day4_lab2.ipynb`, which deploys the agent on AgentCore Runtime and points the app at it, without running it. Where the notebook and this document differ, follow this document. The pause in step 1 was in the course's build for self-improvement, before the security build took it out: `git show week2day5-end:agent/harness.py` has its `wait_for_sign_off` node, and `git show week2day5-end:agent/service.py` its `resume_claim` route. Lab 1's `agentcore dev` also serves on port 8080, so stop it before `npm run dev`.

Once you approve, I'll save this as `docs/PLAN_RUNTIME.md`, then build one phase per step of the brief with a commit after each. Nothing here creates anything on AWS.

## Your decisions

- **Claim agents in the live dispatch:** the brief says 25, but `docs/STATUS.md` says your OpenRouter account allows 20 requests a minute. I suggest 3 again.
- **One reseed for two plans:** the live checks in `docs/PLAN_CONTEXT.md` are still open. I suggest doing them with this plan's, after a single `npm run seed`. It erases everything in your Supabase database, so I'll ask again before it and before any paid run.
- **The platform team's folders:** `runtime/` and `agentcore/` are still in `setup/setup_week3day4/`. I'd move them to the root, unchanged, in phase 3.

## What I found in our build

- **Our claim locks won't work on Runtime.** `agent/progress.py` uses Postgres session locks, which Supabase's transaction pooler can't hold reliably. The brief doesn't mention this. I'll replace them with a hold on the claim in the app, renewed every minute and expiring after five. The cost: after Ctrl-C on `uv run -m agent`, that claim can't be picked up again for up to five minutes.
- **Stopping a round only sets a flag in the agent's memory.** On Runtime that message reaches a different session, so the app's answer to each minute's check-in will also say when to stop.
- **Memory is saved before payment today.** It has to move to the end, or a decision that gets sent back would be remembered.
- **A failed claim loses its thread.** A sent-back claim that fails will return to sent back with its note, then go to a handler on the second failure.
- **One cell in Lab 2 won't run on our database.** It counts claims by `evaluation_id`, and our column is `run_id`. I'll tell you the one-word change and leave the notebook alone.

## Phase 1: The pause for sign-off

- Add a pause to the claim graph with `interrupt()`, `resume_claim` on today's service, and a sign-off that pays first and then tells the agent
- [x] pytest: an approval over the limit and a payment the Gateway refused both pause with their place saved; an evaluation's copy doesn't
- [x] pytest: a sign-off ends the work and saves to a stand-in memory; `resume_claim` refuses a claim that isn't paused
- [x] pytest: the payment stands when the agent can't be reached

## Phase 2: Send back

- Add `send_back_claim`, the sent back status, a history of sent-back decisions, the claim hold, and the note as a message in the agent's code
- Add the Send back button and note, and show earlier decisions on the claim page
- [x] pytest: the refusals; a sign-off and a send back at once, where only one wins; a resume and a dispatch at once, where only one takes the claim
- [x] pytest: a new decision is paid or waits again; the next dispatch works a send back the agent never received; a dispatch leaves a resuming claim alone
- [x] vitest and Playwright: the required note, both decisions, and who sent it back and when

## Phase 3: The agent as an AgentCore app

- `agent/entrypoint.py` replaces `agent/service.py`, on port 8080, with the agent's key required off Runtime and credentials from Identity on it
- `backend/agent_service.py` gets two routes, laptop and Runtime, each making one attempt and telling "not taken" from "may have started"
- Add the `runtime` dependency group and `check:runtime`, and turn prepared statements off
- [x] pytest: every agent and app-route case in the brief's step 3, with nothing opened on import
- [x] `npm run check:runtime` passes, and `runtime/main.py` answers its health check on port 8080

## Phase 4: The app keeps one run at a time (the largest)

- The app creates runs and rounds and records reviews, then sends `work_run`, `work_round` or `carry_round_on`. One guarded row makes two starts at once safe on both SQLite and Postgres
- Work not heard from for five minutes counts as stopped, with its reason on the dashboard. A failure stops only its own run or round
- [x] pytest: every case in the brief's step 4, including two starts at once, a start the agent didn't take, and a timeout that changes nothing
- [x] Playwright: all end-to-end tests pass, with the agent's stand-in finishing the work it's given

## Live checks and docs

- [ ] After the reseed: the open checks in `docs/PLAN_CONTEXT.md`, then a dispatch, with a second start refused on the dashboard
- [ ] As Dana Whitfield, through the Playwright MCP server: send one claim back and see it decided again, and sign off another
- [ ] An evaluation of the tiny five, and a report of what the runs spent
- [x] SPEC, TECH_STACK with its Deployment section, PROCESS, CODE_STANDARDS and STATUS are up to date
- [x] `npm run check` is green with `.env` moved aside

## Risks

- Runtime, Identity and the transaction pooler are only tested with stand-ins until you run Lab 2, which needs `aws configure` first.
- New tables and columns mean the app won't work on your Supabase database until the reseed.
