# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.

## The agent's five parts

Keep each to its own job:

- `agent/claim.py`: the claim agent, a graph that works one claim
- `agent/harness.py`: works one claim from wherever it stands and puts problems right. It is the only way in to the claim agent
- `agent/dispatcher.py`: hands a run's claims to the harness, with no model
- `agent/service.py`: starts runs and picks claims up, for the backend
- `agent/progress.py`: the locks and the saved progress
