# Plan: the claims pilot

Six phases, each building on the last.

## Key choices
- SQLite is seeded from `data/` on startup, without `data/evals/` or `data/security/`, so the agent can't reach the answers.
- Claim states: `waiting`, `in_progress`, `awaiting_sign_off`, `decided`.
- The backend enforces the $1,000 limit: `pay_claim` refuses an amount over `payout_approval_limit` until a handler signs off. The prompt doesn't decide this.
- The agent's instructions live in `backend/instructions.md` and reach the agent and the dashboard only through `GET /api/instructions`.
- The agent works from the full `policy_wording.md`, not the claims manual.
- Each agent step (tool call, tool result, final reply) is posted to the backend. The dashboard polls for steps every 2 seconds, which is simpler than streaming.

## Phase 1: Backend data and read API
- SQLite schema and a seed loader for claims, policies, customers, plans, handlers and company settings
- `list_claims`, `get_claim` (claim + policy + plan + customer history), `get_policy_wording`, `get_instructions`
- [x] pytest covers every route; `GET /api/claims` returns 25 claims, all `waiting`
- [x] `GET /api/claims/CLM-1001` includes policy POL-2001, the Premium plan and one earlier claim
- [x] No route or table holds anything from `data/evals/` (a test greps the seed sources)

## Phase 2: Decisions, payments and sign-off
- `start_claim`, `record_decision(decision, payout, reason, policy_section)`, `pay_claim(amount)`, `sign_off(handler_id)`, `add_step`, `list_steps`. All inputs are required.
- [x] Approving at or under $1,000 and paying moves the claim to `decided`
- [x] Approving over $1,000 moves it to `awaiting_sign_off`; `pay_claim` returns 403 and records no payment
- [x] `sign_off` by a handler pays the approved amount and moves the claim to `decided`
- [x] Decline and refer go straight to `decided` with no payment

## Phase 3: The UnderCover Agent
- Tools that wrap the API operations; instructions fetched from the backend; a callback that posts each step
- `agent/__main__.py`: `uv run -m agent` works the waiting claims in queue order, and `uv run -m agent CLM-1001` works one claim
- [x] Stub-model tests: approve-and-pay, over-limit approval blocked at payment, decline, refer
- [x] Steps are recorded for each run; coverage at or above 80%
- [x] A live run on CLM-1001 records a decision with a payout, a reason and a policy section (checked with `MODEL_NAME=openrouter/free`: approve, $420.00, Section 3)

## Phase 4: Dashboard queue and claim view
- Brand fonts, colors and light/dark surfaces; a queue with a state badge per claim; a claim page with the story, items, documents, policy and decision
- [x] vitest covers the queue and claim components
- [x] Playwright MCP check: the queue shows 25 claims, and opening CLM-1001 shows its details

## Phase 5: Live steps, sign-off and instructions
- The claim page shows the agent's steps as they arrive; a sign-off control for `awaiting_sign_off` claims; a read-only instructions page
- [x] Playwright MCP check: steps appear while the agent works a claim
- [x] Signing off an over-limit claim moves it to `decided` with a payment
- [x] The instructions page shows `backend/instructions.md` with nothing editable

## Phase 6: End-to-end tests and handover
- Playwright tests for the queue, the claim view, sign-off and instructions, against a backend seeded with a stub decision
- [x] `npm run check` passes in full
- [x] `docs/STATUS.md` lists what's built and every command, including both agent commands
