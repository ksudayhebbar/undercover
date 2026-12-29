# Plan: security changes before UnderCover goes on AWS (docs/SECURE.md)

SIDENOTE: For consistency with the course, please read `labs/week3day2_lab1.ipynb` and build the check in step 2 in the same style as the lab, and read `labs/week3day2_lab2.ipynb`, which deploys the app, without running it. Where the lab and this document differ, follow this document.

When you say start, I copy this to `docs/PLAN_SECURE.md`, then build, tick off and commit each phase there. Nothing touches AWS.

## Your decisions

- **The agent's tools.** The brief expects eight operations. We have five of them, one under another name. I suggest adding `get_policy`, `get_claim_history` and `search_documents` to the backend and renaming `work_out_payout` to `calculate_payout`, but leaving the claim agent on the five tools it has now. The brief says its tools and instructions stay the same, and changing them would make old scores hard to compare.
- **One set of live runs.** The paid checks for `PLAN_IMPROVE.md` and `PLAN_SWARM.md` are still open. I suggest doing them with this plan's, on one reseed, after phase 4. The same dispatch then covers all three.

## Key choices

- **Three guards in the backend:** the key only, the key or a handler, and a handler only. A test goes through every route, so a new one can't be left open by mistake.
- **The key is read as each request is sent,** in `agent/main.py`, because the command line loads `.env` after its imports.
- **Dashboard reads send the handler's token.** They poll every 2 seconds, so the handler lookup shares the request's database connection instead of taking a second of our four.
- **The check is the claim graph's first node.** Saved progress then means it runs once, and a claim that starts again is checked again.
- **The agent stops at an over-limit approval.** The sign-off pays in the backend, so I remove the agent's pause, its resume route and the backend's call to it.
- **The payment limit is the setting at that moment.** If it is lowered between a decision and its payment, the payment is refused and the claim goes to a handler.

## Phase 1: An API key for the agent

- Add `UNDERCOVER_API_KEY` to `.env` without printing it; guard every route except health; the agent's service won't start without the key
- [x] pytest: an agent route with no, wrong and right key; a shared read with the key, a sign-in and neither; a handler action with only the key; no key set
- [x] pytest: every route except health refuses a request with no credentials
- [x] vitest and Playwright: every page still loads signed in; the end-to-end tests send a fixed test key
- [x] `curl` to an agent route without the key gets a 401 under `npm run dev`

## Phase 2: A check for hidden instructions

- `agent/check.py`, with the lab's instructions and two fields, on Luna at effort `none`, or `MODEL_NAME`
- A flagged claim is referred with a payout of 0, the check's reason and the section "Security check"
- Seed CLM-1901 with its policy and customer, but not its handler's decision. The queue becomes 26 claims
- [x] pytest: a flagged claim is referred and the claim agent's model is never called; a clean one is worked as before
- [x] pytest: an unreadable answer is tried three times, then the claim fails; an error or a timeout never reaches the claim agent
- [x] pytest: each try's cost is recorded; the check is the first step shown; a carried-on claim isn't checked again, a restarted one is
- [x] pytest: CLM-1901 is in the queue and in neither evaluation set

## Phase 3: The agent's own API, and a sign-off that pays

- `GET /api/agent/openapi.json`, generated from the app's routes, with exactly the eight operations
- [x] pytest: the exact operations, no `servers`, no key parameter and no optional inputs
- [x] pytest: a payment over the limit gets a 403 naming the limit, even on a claim never approved
- [x] pytest: a sign-off pays once with the agent's service down; working that claim again makes no payment call
- [x] Playwright: Dana signs off a payout and the claim shows as paid

## Phase 4: Ready for Lambda

- `npm run build` writes `dashboard/dist`; the backend serves it at `/`; `backend.main.handler` uses Mangum
- Requests stop depending on the startup hook, which today sets up the limit on connections
- On Lambda, a connection for each request and no prepared statements
- [ ] pytest: the handler answers a Function URL event for health, `/` and a dashboard page; an unknown `/api/` path gets a JSON 404
- [ ] pytest: with `AWS_LAMBDA_FUNCTION_NAME` set, each request opens its own connection with prepared statements off
- [ ] `npm run check` imports the backend with only the `server` group, in a temporary environment
- [ ] The build prints no warnings; the package, built in a temporary folder for Linux, is under 50 MB zipped, and I report its size

## Phase 5: Live checks and docs

- [ ] Port 6543 with `AWS_LAMBDA_FUNCTION_NAME` set serves the claims to Dana, with only the function's three variables set
- [ ] uvicorn alone serves the built dashboard at `http://127.0.0.1:8000`, where Dana signs in, checked through Playwright MCP
- [ ] After one `npm run seed`: the command line works CLM-1001, then a dispatch refers CLM-1901 with the check's reason and decides the rest
- [ ] Dana signs off a held payout and it is paid once
- [ ] An evaluation of the evaluation set's tiny five flags none
- [ ] The open checks in `PLAN_IMPROVE.md` and `PLAN_SWARM.md`, if you agree
- [ ] SPEC, TECH_STACK (with a Deployment section), PROCESS, CODE_STANDARDS, STATUS and `data/README.md` are up to date
- [ ] `npm run check` is green with `.env` moved aside, and I report what the live runs spent

## Risks

- **Port 6543 may ignore how we choose our schema.** We set it as a connection option, which the transaction pooler might not pass on. I'll test this first in phase 4, and if it fails, name the schema on the tables instead.
- **Cost:** I expect this plan's runs to be a few cents, and the older open runs under $1. Your key has $4.96 left. I'll ask before the reseed and before any paid run.
- **Sign-ups are still on in Supabase.** Turn them off before the app has a public address.
- **Windows isn't tested here.** I'll keep the scripts to `uv run` and Node, as `docs/PROCESS.md` asks.
