# Plan: the context layer, memory and the Gateway (docs/CONTEXT.md)

SIDENOTE: For consistency with the course, please read `labs/week3day3.ipynb`, which deploys the app and the context layer, creates the Gateway and the memory, and runs the agent against them, without running it. Where the notebook and this document differ, follow this document.

Five phases, one for each step of the brief, then the live checks. Each phase ends with a commit. Nothing here creates anything on AWS.

## Your decisions

- **Rename `policy_section` to `section`.** The data dictionary calls it `decision.section`, and the deployment notebook sends `section`. I suggest renaming it everywhere: the API, the database, the judge, the improver's results and the dashboard. Otherwise the notebook's check that a bad record is refused gets the wrong refusal.
- **How many claim agents in the live dispatch.** The brief says 25. `docs/STATUS.md` says your OpenRouter account allows 20 requests a minute, which makes 25 at once fail. I suggest 3, unless your limit has gone up.
- **The reseed.** The live checks need one `npm run seed`, which erases every claim, run, score and version now in your Supabase database. I'll ask again before I run it, and before any paid run.

## Where our build differs from the brief's notes

| The brief expects | Our build has | What I'll do |
|---|---|---|
| The instructions end with both documents' contents | The model calls `list_sections` | Add the contents when a version is handed out, and remove `list_sections` |
| A documents table | The app reads the files on each request | Add the table, filled by seeding |
| Payout rules seeded from the plans | `backend/payout.py` reads `data/plans.json` on import | Read the seeded plans from the database |
| `get_claim`, `get_policy` and `get_claim_history` as separate tools | One `get_claim` that returns everything | Give the model all three. Its `get_claim` holds only the claim, the text the security check reads |
| `UNDERCOVER_API` sets the app's address | The address is fixed in `agent/main.py` | Read `UNDERCOVER_API`, with today's address as the default |
| `backend/instructions/improver.md` | The improver's instructions are in `agent/improver.py` | Update the tools sentence there |
| `agent/tools.py`, `ToolRuntime`, `wrap_tool_call` | The tools and the graph are in `agent/claim.py` | Move the tools to `agent/tools.py`, built for each claim |

## Key choices

- **One interface, two routes.** `agent/gateway.py` signs and calls the Gateway. `agent/direct.py` calls the app with the key and the context layer over MCP. Both take an operation and its inputs and return a result or a refusal, so the tools don't know which route they're on.
- **Each MCP call runs on an event loop of its own,** closed afterwards, without touching the thread's own loop. That keeps the agent synchronous and avoids the trap the brief describes.
- **A dropped connection still looks like one.** The MCP client can wrap it in a group of errors, which our retries wouldn't recognize, so the route modules unwrap it.
- **The calculation is kept on the claim** and cleared when an attempt starts, so an old attempt's calculation can't support a new decision.
- **No new field for a payment the Gateway refused.** The decision already keeps its approval limit. A claim waiting for sign-off with a payout at or under that limit can only be one the Gateway refused.
- **Steps get a `detail` column** for what was looked up and its file's system, owner and review date. The dashboard groups by it rather than reading text.

## Phase 1: Tools from the Gateway

- `agent/tools.py`, `agent/gateway.py` and `agent/direct.py`; the tools take no claim, policy or customer id from the model
- The payment goes by the same route. `hold_for_sign_off`, for the agent's key only, moves an approved, unpaid claim in progress to waiting for sign-off
- Until phase 2, the documents still come from the app
- [x] pytest: the model's tools have the same names and inputs on both routes, with no ids
- [x] pytest: a stand-in Gateway with `undercover-app___` names works a claim through to payment
- [x] pytest: a refusal by the app reaches the model as a refusal on each route
- [x] pytest: the Gateway's refusal of a tool is recorded on the claim, and the work goes on
- [x] pytest: a payment the Gateway refuses leaves the claim waiting for sign-off, and Dana's sign-off pays it once
- [x] pytest: `hold_for_sign_off` refuses a handler, a claim that isn't approved and a paid claim
- [x] pytest: a signed request carries a Signature Version 4 header for `bedrock-agentcore`; settings are read when the graph is built
- [x] vitest: the sign-off panel says the Gateway refused the payment

## Phase 2: The context layer

- `context/server.py`, `context/__main__.py` and the seven read-only tools, with `read_section(document, number)` taking `policy_wording` or `claims_manual`
- `handler` builds a fresh server for each request; the files are read once, on import
- Seeding reads `context/`; the app's `search_documents`, `read_section` and `list_sections` go
- A `context` dependency group, `npm run check:context`, `npm run dev:context` on port 8006, and `context/` added to Ruff, pyright, pytest, coverage and the pre-commit hook
- [x] pytest: each tool against the real files, each answer with its source; an unknown term lists the terms; a missing section is refused
- [x] pytest: the Lambda handler lists the tools and then calls one, in one process, with a Function URL's host
- [x] pytest: the agent's API document has exactly the six operations
- [x] pytest: payouts are unchanged with the plans from the database, and no request reads `context/`
- [x] pytest: a version's instructions reach the agent with both documents' contents, and the stored version doesn't have them
- [x] `npm run check:context` and `npm run check:server` pass
- [x] Under `npm run dev`, the agent's context tools answer on the direct route (no model, no cost)
- [x] `git diff` shows the seven files in `context/` unchanged

## Phase 3: A complete decision record

- `decided_by`, `calculation` and `manual_version` on the record; refusals name section 14 and what is missing
- One shared helper in each test suite that records a matching calculation first
- [ ] pytest: a 422 naming section 14 for a blank reason, section or maker, an approval that pays nothing, and a decline or referral that pays something, on any claim
- [ ] pytest: an approval is refused with no calculation, with another payout, and with an earlier attempt's calculation
- [ ] pytest: a full approval, a decline and the security check's referral each hold their maker and the manual's version, 2026.2
- [ ] pytest: the same decision sent again still counts as done
- [ ] Playwright: the decided claim and the sign-off still pass

## Phase 4: Memory of each customer

- `agent/memory.py` with `AgentCoreMemoryStore`; a `remember` node after the decision; `search_memory(query)`
- `backend/instructions/claim.md` rewritten as goals, naming the new sources and tools
- [ ] pytest, with a stand-in store: two events after a decision, with no story and no documents in them
- [ ] pytest: nothing is saved for a claim the check referred, for an evaluation's copy or when there's no decision
- [ ] pytest: a search stays with the claim's customer and leaves out this claim's own summary
- [ ] pytest: no `search_memory` when memory is off or in an evaluation
- [ ] pytest: when AgentCore can't be reached, the decision stands and a search returns a refusal
- [ ] pytest: a claim carried on after a restart doesn't save twice

## Phase 5: Every step on the claim page

- Step kinds `lookup`, `memory_search`, `memory_save` and `refusal`, in the app, the agent and the dashboard. `lookup` replaces `read`
- The Context used panel in place of Sections read, and the whole record in the decision panel
- [ ] vitest: each kind of step; a refusal stands out and names the Gateway when it was the Gateway's
- [ ] vitest: the Context used panel lists each lookup once, by file, with its source
- [ ] vitest: the decision panel shows the calculation line by line, the maker, the time and the manual's version
- [ ] pytest: on the Gateway's route, steps carry the Gateway's names
- [ ] Playwright: a claim with a lookup and a calculation shows both

## Live checks and docs

With memory off, on the direct route, on the default model:

- [ ] After one reseed: `uv run -m agent CLM-1001` records a complete decision
- [ ] `uv run -m agent CLM-1005`, then `uv run -m agent CLM-1006`
- [ ] A dispatch works the rest of the queue, and refers CLM-1901
- [ ] An evaluation of the evaluation set's tiny five
- [ ] Through the Playwright MCP server, Dana sees both claims' tool calls, lookups with their sources, Context used, and the decision with its calculation
- [ ] SPEC, TECH_STACK, PROCESS, CODE_STANDARDS, STATUS and `data/README.md` are up to date
- [ ] `npm run check` is green with `.env` moved aside, and I report what the runs spent

These runs also cover the open live checks in `docs/PLAN_SECURE.md`, apart from the sign-off of a held payout, which I'd do in the same session.

## Risks

- **The Gateway and AgentCore Memory are tested only with stand-ins** until you run the notebook. This laptop has no AWS credentials or region that boto3 can find, so the notebook needs `aws configure` first.
- **Scores will move.** The agent gets new tools, new instructions and longer ones, so earlier scores won't compare. The reseed clears them anyway.
- **Speed.** Each context lookup opens an MCP session: about 0.75 seconds through the Gateway by the brief's measure.
- **Windows isn't tested here.** I'll keep the scripts to `uv run` and Node.
