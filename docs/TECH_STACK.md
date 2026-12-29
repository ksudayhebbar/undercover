# Tech stack

- `backend/`: FastAPI and SQLAlchemy Core, on Supabase when `DATABASE_URL` is in its environment and SQLite otherwise, with each query written once for both. On Supabase all our tables are in the schema `undercover`. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount, and a sign-off pays in the backend. The claim agent's eight operations have an API document of their own, at `/api/agent/openapi.json`. Settings, the configuration and the recipe are kept in the database, the last two in versions, and diffs come from Python's `difflib`.
- Sign-in: Supabase Auth. The dashboard signs in with `@supabase/supabase-js` and sends the access token with each request, and the backend checks it against the project's public keys with PyJWT.
- The agent's key: every request from the agent to the backend carries `UNDERCOVER_API_KEY` in an `X-API-Key` header. Every route but `health` is marked in `backend/auth.py`'s terms: for the agent, for a handler, or for either.
- The judge: Jev, `typesafe/jev-1.13`, through OpenRouter's Decisions endpoint with the `openrouter` package, called only from `backend/judge.py`. It isn't called when `MODEL_NAME` is set.
- `agent/`: LangChain and LangGraph on OpenRouter, and no other agent framework. The improver is a LangChain `create_agent` on `openai/gpt-6-luna` at medium reasoning effort, with `HumanInTheLoopMiddleware` for approvals. The claim agent and the improver use the model in `MODEL_NAME` instead if it is set, such as `openrouter/free`, with no reasoning effort set. The dispatcher is a LangGraph graph with no model: it fans out with one `Send` for each claim, with `max_concurrency` set to the number of claim agents. Each claim agent is a hand-written LangGraph graph on a thread of its own. Progress is saved after every step with LangGraph's synchronous Postgres checkpointer in the same Supabase database. The agent's service, on FastAPI, starts dispatches, evaluations and rounds of improvement. The dashboard reaches it only through the backend. The agent reaches claims, the wording, the manual and its instructions only through the backend's API. The claim agent's model and reasoning effort come from its version, `openai/gpt-6-luna` at low effort to start with, and the models allowed are in `data/models.json`.
- The security check: `openai/gpt-6-luna` with no reasoning, with Structured Outputs, as the first node of the claim agent's graph, or the model in `MODEL_NAME`. No version sets it.
- Tracing: Langfuse, with one session for each claim's thread, and each trace tagged with its run, such as `run-3`, and its round. The improver has one session for each round.
- Connections: Supabase's free plan allows 15 at once, so each process uses at most 4 and its claims wait for a free one. The agent keeps its locks on one and saves progress on the other 3.
- `dashboard/`: React, Vite and TypeScript, with charts drawn in SVG.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. `data/evals/` holds the answer key, which is seeded into tables of its own. Only the scoreboard's operations, the judge and the improver's results read the handlers' decisions. The claim agent never sees them, and the improver sees none from the held-out set.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. `.env` holds the OpenRouter key, `OPENROUTER_API_KEY`; the Supabase session pooler's connection string, `DATABASE_URL`; `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` for sign-in; `HANDLER_PASSWORD`, with which Claude Code signs in for its browser checks; `UNDERCOVER_API_KEY`, the agent's key to the backend, a random value of at least 32 characters; and the Langfuse keys, `LANGFUSE_SECRET_KEY`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_BASE_URL`.

## Deployment

The backend and the dashboard run as one app, on AWS Lambda behind a Function URL or on a web server, with the database on Supabase.

- The dashboard: `npm run build` writes it to `dashboard/dist`, with `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` built in, from `.env` or else the environment. When that folder exists, the backend serves it at `/`, and any path outside `/api/` that isn't a file gets `index.html`.
- The package: `backend/`, `data/` and `dashboard/dist/`, with the packages in the `server` dependency group. `npm run check:server` checks that the backend imports with that group alone. The backend writes no files.
- Lambda's handler: `backend.main.handler`, made with Mangum. It never runs the startup hook, so nothing seeds the database there. `npm run seed` does, from a laptop.
- A web server runs `uvicorn backend.main:app`.
- The environment: `DATABASE_URL`, `VITE_SUPABASE_URL` and `UNDERCOVER_API_KEY`, and nothing else. On Lambda, `DATABASE_URL` is Supabase's transaction pooler, on port 6543. When `AWS_LAMBDA_FUNCTION_NAME` is set, each request opens a connection and keeps none, with prepared statements off.
- The agent's service isn't deployed, so a dispatch, an evaluation or a round can't start there. A sign-off works.
