# Plan: the agent's harness (docs/HARNESS.md)

Six phases, each building on the last.

## Key choices
- A queue agent (`create_agent`) holds the run: it plans a to-do list, hands each claim to a fresh claim subagent through a `work_claim` tool, and ends with a summary. The code doesn't pick the order; the agent does.
- The cap is enforced in code: `work_claim` refuses once the run has worked its cap. `uv run -m agent --cap 5`, `uv run -m agent` (no cap) and `uv run -m agent CLM-1001`.
- Each `work_claim` call starts a new claim agent with an empty history and returns one line: the decision and payout, or the error. Its steps go on that claim, as they do now.
- Recovery is in our code, not in the prompt: LangChain's model retry and tool-error middleware, a request timeout and a step limit on each claim, and a backend `release_claim` that puts an undecided in-progress claim back to `waiting` and counts the attempt. A second failure gives the new status `needs_handler`.
- No double decisions or payments: `record_decision` refuses a claim that already has one (409), and payments stay one per claim.
- Lookups: `list_sections(document)` and `read_section(document, section)` for `wording` and `manual`, cut at `##` headings. Each read is saved as a `read` step, so the claim page can list what was read. `get_policy_wording` goes away.
- Instructions split into `backend/instructions/queue.md` and `claim.md`, written from the wording and the manual only. `data/evals/` stays closed.

## Phase 1: Backend for runs, to-dos and recovery
- Tables `runs` and `todos`; claim `attempts`; operations `start_run`, `set_todos`, `get_current_run`, `release_claim`
- [x] pytest: to-dos are stored and returned in order, with statuses to do, in progress, done and left for a handler
- [x] pytest: release puts a claim back to waiting, a second release gives `needs_handler`, and a decided claim can't be released or decided again

## Phase 2: Section lookups and the claims manual
- `list_sections` and `read_section` for the wording and the manual, each read saved as a step
- [x] pytest: the manual lists sections 1 to 14; reading "9. Repeat claims" returns that section alone

## Phase 3: The queue agent and claim subagents
- `agent/queue.py` (todo tools, `list_waiting_claims`, `work_claim`, `check_missed`) and `agent/claim.py`; DeepSeek V4.1 Flash at low effort by default
- [x] Stub-model tests: cap of 2 leaves the rest waiting; a failing claim doesn't stop the run; a failed claim is retried; two failures give `needs_handler`; the missed-claim check finds a skipped claim

## Phase 4: Instructions
- The two instruction files and `get_instructions` returning both were built in phase 3, which needed them
- `get_instructions` returns both sets; the page shows both, read only
- [x] vitest and pytest cover both sets; a test checks no file under `data/evals/` is read

## Phase 5: Dashboard
- The queue page shows the current run's to-do list; the claim page lists the sections read; a badge for `needs_handler`
- [x] vitest for the to-do list and the sections; Playwright MCP check on both pages

## Phase 6: Live run, e2e and docs
- [x] After reseeding, `uv run -m agent --cap 5` on the default model works five claims; the to-do list fills in and is ticked off; 20 claims stay waiting (run on a freshly seeded scratch backend: CLM-1001 approve $420.00, CLM-1008 approve $2,240.00 and CLM-1011 approve $1,150.00 waiting for sign-off, CLM-1010 decline, and CLM-1018 left for a handler after its payment didn't match its recorded payout)
- [x] e2e tests for the to-do list; `npm run check` green
- [x] `docs/SPEC.md` (manual no longer "Not for now"), `docs/TECH_STACK.md` and `docs/STATUS.md` updated
