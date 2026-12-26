# Tech stack

- `backend/`: FastAPI and SQLAlchemy Core, on Supabase when `DATABASE_URL` is in its environment and SQLite otherwise, with each query written once for both. On Supabase all our tables are in the schema `undercover`. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount.
- `agent/`: LangChain and LangGraph on OpenRouter, and no other agent framework. The queue agent uses `create_agent`, with LangChain's middleware for retries and tool errors. It hands each claim to the claim agent, a hand-written LangGraph graph whose entry point takes a claim id and a thread id. Progress is saved after every step with LangGraph's synchronous Postgres checkpointer in the same Supabase database. The agent's service, on FastAPI, picks claims up after a sign-off. Both reach claims, the wording, the manual and their instructions only through the backend's API. It uses `deepseek/deepseek-v4.1-flash` with low reasoning effort by default, or the model in the environment variable `MODEL_NAME` if set, such as `openrouter/free`.
- Tracing: Langfuse, with one session for each claim's thread.
- Connections: Supabase's free plan allows 15 at once, so the backend, the agent's service and a run each use at most 3.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The agent never sees `data/evals/`, which holds the answer key.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. `.env` holds the OpenRouter key, `OPENROUTER_API_KEY`; the Supabase session pooler's connection string, `DATABASE_URL`; and the Langfuse keys, `LANGFUSE_SECRET_KEY`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_BASE_URL`.
