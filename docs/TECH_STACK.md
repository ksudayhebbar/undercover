# Tech stack

- `backend/`: FastAPI and SQLAlchemy Core, on Supabase when `DATABASE_URL` is in its environment and SQLite otherwise, with each query written once for both. On Supabase all our tables are in the schema `undercover`. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount.
- `agent/`: LangChain and LangGraph on OpenRouter, and no other agent framework. The dispatcher is a LangGraph graph with no model: it fans out with one `Send` for each claim, with `max_concurrency` set to the number of claim agents. Each claim agent is a hand-written LangGraph graph on a thread of its own. Progress is saved after every step with LangGraph's synchronous Postgres checkpointer in the same Supabase database. The agent's service, on FastAPI, starts dispatches and evaluations and picks claims up after a sign-off. The dashboard reaches it only through the backend. The agent reaches claims, the wording, the manual and its instructions only through the backend's API. It uses `openai/gpt-6-luna` with low reasoning effort by default, or the model in the environment variable `MODEL_NAME` if set, such as `openrouter/free`, with no reasoning effort set.
- Tracing: Langfuse, with one session for each claim's thread, and each trace tagged with its run, such as `run-3`.
- Connections: Supabase's free plan allows 15 at once, so each process uses at most 4 and its claims wait for a free one. The agent keeps its locks on one and saves progress on the other 3.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. `data/evals/` holds the answer key, which is seeded into tables of its own. Only the scoreboard's operations read the handlers' decisions, and the agent never sees them.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. `.env` holds the OpenRouter key, `OPENROUTER_API_KEY`; the Supabase session pooler's connection string, `DATABASE_URL`; and the Langfuse keys, `LANGFUSE_SECRET_KEY`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_BASE_URL`.
