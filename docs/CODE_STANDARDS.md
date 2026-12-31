# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.

## The agent's parts

Keep each to its own job:

- `agent/claim.py`: the claim agent, a graph that works one claim
- `agent/tools.py`: the claim agent's tools, thin layers that fill in the claim, its policy and its customer, so the model never gives an id
- `agent/gateway.py` and `agent/direct.py`: the two routes to the tools, the only modules that know which one the agent is on. Both use `agent/mcp_client.py` for MCP
- `agent/memory.py`: the agent's memory of each customer, and the only module that reaches AgentCore Memory
- `agent/steps.py`: the steps the dashboard shows
- `agent/check.py`: the security check on a claim, before the claim agent's model sees it
- `agent/harness.py`: works one claim from wherever it stands and puts problems right. It is the only way in to the claim agent
- `agent/dispatcher.py`: hands a run's claims to the harness, with no model
- `agent/improver.py`: the improver, which works a round and pauses for a handler. Only it uses `agent/improver_api.py`, so the claim agent has no way to the scores or the handlers' decisions
- `agent/entrypoint.py`: the agent's AgentCore app, which takes the backend's requests and works on them in the background
- `agent/ready.py`: gets the agent ready on its first request, since importing it must open nothing, and the only module that reaches AgentCore Identity
- `agent/hold.py`: the agent's hold on a claim, and its word every minute that work goes on
- `agent/progress.py`: the saved progress

Write an agent's instructions as goals. The recipe is data the improver follows, so it may be a list of steps.

Each outside service is called from one module: the judge in `backend/judge.py`, the agent in `backend/agent_service.py`, and Supabase Auth in `dashboard/src/supabase.ts` for signing in and `backend/auth.py` for checking tokens.
