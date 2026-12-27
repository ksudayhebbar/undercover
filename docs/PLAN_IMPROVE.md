# Plan: an improver for the claim agent, and handlers who sign in (docs/IMPROVE.md)

SIDENOTE: For consistency with the course, please read `labs/week2day5.ipynb` and build the judge, the configuration's versions and the improver in the same style as the lab. Where the lab and this brief differ, follow the brief.

Six phases, in the order the brief asks for: sign-in first, so that every later page is built signed in. Then the configuration and the settings, the judge, the improver, its page, and last the look of the whole dashboard and the live runs.

## Key choices

- **The backend owns every rule, and the improver gets only what the rule lets it see.** The rule that keeps or rolls back a version, the spending limit, the models allowed and who may approve all live in the backend. The agent's service asks for things and the backend says yes or no. The improver can't get round a rule, because it has no way to the code that applies it.
- **Sign-in is one FastAPI dependency.** `backend/auth.py` reads the `Authorization` header, checks the token with PyJWT's `PyJWKClient` against `{VITE_SUPABASE_URL}/auth/v1/.well-known/jwks.json` with the audience `authenticated`, and finds the handler by the token's email. Every handler action takes a `Handler` parameter, so a route can't forget the check, and a test lists the routes that must have it. A second dependency, `SeniorHandler`, also requires `can_approve_over_limit`.
- **A version is made only when a handler approves it.** The `configurations` table holds versions 1, 2, 3 and so on, each with its instructions, model, effort, what changed, the reason, who proposed and who approved it, and when. A proposal waiting for approval lives on its round, not in the table, so nothing takes effect before it's approved. Each version also has a verdict: kept, rolled back, or waiting for its evaluations. **The current version is the newest kept one.** So rolling back means marking a verdict, not copying or deleting anything.
- **Every run records its version.** `runs` gains `version` and `round_id`. A dispatch and a Scoreboard evaluation take the current version, and a round's evaluations take the version under test. The service builds each run's claim agents from that version, and the claim agent fetches its instructions with `get_configuration`, which holds no scores. It replaces `get_instructions`.
- **Settings are rows in the database.** A `settings` table holds the approval limit, the objectives, the noise, the tolerance, the spending limit and the agents at once, seeded from `data/company.json` and a new `data/improvement.json`. A `setting_changes` table records who changed what and when. The models allowed are in a new `data/models.json`, with prices as numbers, and can't be changed on the page.
- **A decision keeps the approval limit it was made under.** `decisions` gains `approval_limit`, so a new limit applies to the next decision, and `pay_claim` checks the limit stored with the decision.
- **The judge is a module of its own, `backend/judge.py`**, the only place that calls Jev, with the lab's rubric and three questions. `finish_run` grades an evaluation's claims in parallel in a thread pool, with a 10-second timeout and no SDK retries, and stores them in a `grades` table with the judge's cost. A claim with no decision gets an F without a call. A claim the judge can't grade shows as not graded and stays out of the average.
- **The improver is the lab's improver in the agent's service.** `agent/improver.py` is a `create_agent` on Luna at medium effort with the lab's four tools, `HumanInTheLoopMiddleware` on the two propose tools, and a `PostgresSaver` of its own. Its tools reach the backend through a client module of their own, `agent/improver_api.py`. The claim agent's client, `agent/main.py`, gets no way to the scores or the rounds, and a test checks that.
- **A round is a state machine on the backend.** A `rounds` row holds its stage (first evaluations, improver working, change waiting, evaluations, verdict, recipe waiting, finished, stopped), how many of its 3 evaluations are done, the settings it started with, the recipe version, the version tried, the reason, the scores before and after, the verdict and why, who approved or rejected what and when, and its cost. The dashboard polls it, as the queue does today. Once a round is stopped, the backend refuses anything more it records.
- **The spending limit is enforced in the backend.** Before each evaluation in a round, the backend works out the estimate: the claims, times the highest cost per claim seen so far for the model, scaled by the ratio of prices for a model with no runs yet. It refuses the evaluation if that's more than what's left. `start_claim` refuses a new claim in a round's evaluation once the round has spent its limit, so the dispatcher can't overspend however it's written. That evaluation then shows as stopped, and its version is rolled back.
- **One thing at a time, with the service's existing lock.** The `RUN` lock in `agent/service.py` now also records what holds it, so a refusal can say "A dispatch is running" or "Round 2 is running its evaluations". A round's stretch of work holds the lock and runs its own evaluations directly through the dispatcher, so they're never refused because of it. While a round waits for a handler, it lets go of the lock, so dispatches and evaluations can run.
- **The diff is worked out in the backend** with `difflib`, as in the lab, and one dashboard component shows it for both versions and recipes.

## Where the brief doesn't match our build

- It names rules 7, 13 and 14 of `docs/CODE_STANDARDS.md`. Ours has six rules and a list of the agent's five parts. I'll add the improver as the sixth part, and short rules on each part keeping to its own client and on writing instructions as goals, with the recipe left as data the improver follows.
- It calls the claim agent's client `agent/api.py` and mentions `test_the_agent_cant_read_the_scoreboard`. Ours is `agent/main.py`, and there's no such test yet. I'll add one that checks the client's paths.
- It names `start_dispatch` (`POST /api/dispatches`) and `start_evaluation` (`POST /api/evaluations`) as the routes a handler uses. In our build the handler's routes are `ask_for_dispatch` (`POST /api/agent/dispatch`) and `ask_for_evaluation` (`POST /api/agent/evaluation`). Those two get the sign-in. `/api/dispatches` and `/api/evaluations` are the service's own writes, which stay open until Week 3, like `/api/runs`.
- It says the `handlers` table has no email column and the form is `SignOffForm.tsx`. Ours keeps each handler as JSON in `records`, which already holds the email from `data/handlers.json`, and the form is `SignOff.tsx`. `sign_off` takes a `handler_id`, which gives way to the signed-in handler.
- It says the agent waits 30 seconds for `finish_run`. Ours waits 300 seconds (`BACKEND_TIMEOUT`). I'll still keep grading under 20 seconds, as the brief asks.
- It gives version 1's baseline from Ed's swarm run. Our swarm's live runs never ran, for want of credit, so our first numbers come from the first round's evaluations.
- `pyjwt[crypto]` is only in the `server` dependency group. I'll add it to the main dependencies with `uv add "pyjwt[crypto]"`.

## Before the live runs: your setup

These are the steps in "Setting up for the product" at the end of `labs/week2day5.ipynb`. I can build and test everything without them, but not run the live checks in phase 6.

- [ ] The three handlers are users in Supabase Auth, with one password, and sign-ups are off
- [ ] `.env` has `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` and `HANDLER_PASSWORD` (it doesn't yet)
- [ ] The OpenRouter key has credit and a credit limit, such as $5

## Phase 1: Handlers sign in

- `backend/auth.py` with the `Handler` and `SeniorHandler` dependencies. The Supabase address is read once from the environment
- In `data/handlers.json`, Marcus Oyelaran and Priya Raman can't sign off over the limit
- `sign_off` records the signed-in handler. `ask_for_dispatch` and `ask_for_evaluation` need a handler
- The dashboard signs in with `@supabase/supabase-js` and `signInWithPassword` on a Sign in page, sends the access token with each action, and the header shows who is signed in, with Sign out. The Sign off form loses its list of handlers
- Vite reads `.env` from the repo root for `npm run dev` only
- `e2e/auth.ts`, a stand-in for Supabase Auth: it signs tokens with a key of its own, serves its public keys and answers the browser's cross-origin checks
- [x] pytest: each handler action is refused with a 401 without a token, with an expired one, and with one signed by another key
- [x] pytest: a test lists every route and finds the `Handler` check on each handler action
- [x] pytest: Marcus Oyelaran's sign-off over the limit is refused with a 403, and Dana Whitfield's is recorded under her name
- [x] vitest: the Sign in page, an error for a wrong password, and the header with Sign out
- [x] Playwright: every spec signs in through the stand-in, and a page opened without a sign-in shows the Sign in page
- [x] `npm run check` passes with `.env` moved out of the way

## Phase 2: The configuration in versions, and the Settings page

- The `configurations`, `settings` and `setting_changes` tables, seeded with version 1 (`backend/instructions/claim.md`, `openai/gpt-6-luna`, low) and the settings from `data/company.json` and `data/improvement.json`, with the lab's values and 25 agents at once
- `data/models.json` with the lab's three models, their efforts and their prices as numbers. With `MODEL_NAME` set, that model is the only one allowed, at effort `default` and a price of 0
- `get_configuration` for the claim agent, holding no scores. The service builds each run's model from the run's version, and records no effort as `default`
- `runs` records the version, and `decisions` the approval limit
- The Configuration page in place of the Instructions page: the current version, every version with its held-out scores, and the diff of any version from the one before
- The Settings page: every handler sees the settings, and only a senior handler can change them, after a confirmation. The page also lists the models allowed and sets the appearance (light, dark or as the computer), which the browser remembers
- [x] pytest: a dispatch and an evaluation each record the current version, and the claim agent works from that version's instructions and model
- [x] pytest: `get_configuration` holds no scores, and the claim agent's client still can't reach the scores, the rounds or the handlers' decisions
- [x] pytest: a new approval limit applies to the next decision, and a payout held under the old limit still needs a sign-off
- [x] pytest: Marcus Oyelaran's settings change is refused with a 403. Dana Whitfield's change is recorded with her name and the time
- [x] pytest: with `MODEL_NAME` set, that model is the only one allowed, at `default` with a price of 0
- [x] vitest: the Configuration page's versions and diff, the Settings page for both kinds of handler, and the theme switch
- [x] In the browser, signed in through the stand-in: the Configuration page shows version 1, and a changed setting stays changed after a reload

## Phase 3: The judge

- `handler_decisions` gains each label's `reason` and `reference`, from `data/evals/`
- `backend/judge.py`: Jev through OpenRouter's Decisions endpoint with the lab's three questions, `server_url` read once from the environment, a 10-second timeout and no retries
- `finish_run` grades an evaluation's claims in parallel into the `grades` table, with the judge's cost. With `MODEL_NAME` set, the judge isn't called
- The Scoreboard adds the average grade, and each evaluation's page shows each claim's grade with yes or no for the same grounds and the same section. The judge's cost shows apart from the claim agent's
- A judge stand-in for the end-to-end tests
- [x] pytest on a stub judge: the letter is the most likely level, not the score rounded
- [x] pytest: an undecided claim gets an F without a call, an ungraded claim stays out of the average, and an evaluation with none graded has no grade
- [x] pytest: a judge that hangs leaves a claim ungraded, and finishing 25 claims takes under 20 seconds
- [x] pytest: the held-out set's reasons appear in no response the agent's routes give
- [x] vitest for the grade column and the two checks; Playwright: a finished evaluation shows its grades from the judge's stand-in

## Phase 4: The improver

- `backend/improvement.py`: the rounds, the recipes and their versions (version 1 is the lab's recipe, in `backend/instructions/recipe.md`), the improver's view, the rule, the spending limit and the round's stages
- `agent/improver.py` and `agent/improver_api.py`: the lab's improver and its four tools, with its model calls capped for each round and `parallel_tool_calls=False`. A round waiting for approval survives a restart, and each round has a new thread id
- The service's `start_round`, `decide_proposal` and `stop_round`, behind the backend's routes, which a senior handler calls. The service records the decision and the handler before it resumes the improver
- The round's evaluations work through the dispatcher, each claim in a fresh `contextvars.Context`
- Langfuse: the improver's work goes in one session named after the round, and its evaluations' claims are tagged with the round as well as the run
- [x] pytest: the rule on measures worked out by hand: a version kept, one rolled back for missing an objective, one for a measure worse than its tolerance, one for no measure better than its noise, and one with no grade. Cost and time are compared as fractions of the old value, accuracy and the grade as differences
- [x] pytest: a version's scores average only the whole-set evaluations its rounds ran, not tiny ones or Scoreboard ones
- [x] pytest: the improver's view has the wrong claims and the five right ones explained least well, with the handlers' reasons, and nothing from the held-out set but its scores
- [x] pytest on a stub model: a proposal changes nothing until it's approved; a rejection's reason reaches the improver; a proposal outside the models allowed goes back to the improver without reaching a handler
- [x] pytest: an approval while a dispatch runs is refused, saying what is running, and nothing is recorded
- [x] pytest: an evaluation is refused when its estimate is more than what's left; one cut short by the limit shows as stopped, and its version is rolled back
- [x] pytest: a round stopped before its verdict leaves the current version as it was, and one stopped after it keeps its verdict; a stopped round's later records are refused
- [x] pytest: a round keeps the settings it started with when they change
- [x] pytest: a round that proposes nothing finishes with no version tried

## Phase 5: The Improvement page

- Start a round, and stop one that's open, each after a confirmation
- Where a round has got to as it happens: the first evaluations (1, 2 or 3 of 3), the improver working, a change waiting, the evaluations, the verdict, a recipe waiting, and finished or stopped
- A proposal shows its reason, the diff of the instructions and the model and effort before and after, with Approve and Reject, and a reason for a rejection
- The rounds so far, newest first, with the scores before and after, the verdict and why, who decided what and the cost; an SVG chart of the held-out accuracy and grade of each version tried; and the recipe's versions with their diffs
- A handler who isn't a senior handler sees why they can't start, stop or decide, and the backend refuses it too
- [x] vitest for each stage, the proposal with its diff, the chart and the page for a handler who isn't a senior handler
- [x] Playwright: signed in as Dana Whitfield, approve a proposal that the test plays out through the API, and change a setting and switch the theme

## Phase 6: The whole dashboard, the live runs and the docs

- Every page gets the same header, spacing, navigation that shows where you are, tables that line up with right-aligned numbers and their units, statuses as a color and a word, and the dashboard's own dialog before any change to the agent or a setting. Loading, empty and error states say what to do next, and nothing jumps as the page refreshes. Nothing on the existing pages changes how it works
- [ ] After one `npm run seed`, with `npm run dev` and the default model, through the Playwright MCP server, signed in as Dana Whitfield: two rounds from the Improvement page. I reject the first proposal with a reason, approve the next and approve the rest. Each round shows as it happens, and afterwards with its scores before and after, its verdict and its cost
- [ ] The Configuration page shows the versions and their diffs, and Langfuse's API finds each round's improver traces in one session
- [ ] I report how far version 1's two held-out runs differed on each measure, beside the noise and the tolerance
- [ ] A dispatch at N=25 on the current version. Signed in as Marcus Oyelaran, a held payout can't be signed off and the settings can't be changed. Signed in as Dana Whitfield, the same payout is signed off and paid
- [ ] The checks still open in `docs/PLAN_SWARM.md`, on the same reseed: a dispatch at N=3 is killed on port 8002 and the N=25 dispatch carries its claims on; how the time per claim compares with N=3; at most 12 connections; a sign-off pays within five seconds; Langfuse finds the dispatch's claims by their tag; one claim's cost matches OpenRouter's; and the held-out set's five `tiny` claims at N=5 are on the scoreboard
- [x] Screenshots of every page in light and dark mode. A fresh subagent reviews them once, as a senior product designer would, against `docs/BRAND.md` and point 8 of the brief, and I fix what it finds (done on stand-in data, before the live runs)
- [ ] I report what the live checks spent, which should be under $1 on GPT-6 Luna
- [x] `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md`, `docs/STATUS.md` and `data/README.md` describe the product as it now is
- [x] `npm run check` is green with `.env` moved out of the way

## Limits to know about

- The live runs work about 250 claims on your OpenRouter key: version 1's first three evaluations (75 claims), three for each round's new version (150), and the dispatch (25), plus the improver's and the judge's calls. On Luna that should come to well under $1, but it needs credit on the key, which the swarm's live runs didn't have.
- The reseed in phase 6 erases what's in Supabase now: the claims, the scoreboard and any held payout.
- With 25 agents at once, claims waited about 87 seconds each for database connections in the swarm's trial with a stand-in model. A round runs three evaluations, so each round may take several minutes, and the time measures will be noisy. The lab's tolerance on time was measured without a database.
- Free models can't run a round: it needs far more requests than they allow in a day. With `MODEL_NAME` set, everything builds and its tests pass, but the live checks need the default model.
