"""Work every waiting claim in queue order, or the claims named: uv run -m agent."""

import sys
from uuid import uuid4

from agent.main import run, waiting_claims


def main(claim_ids: list[str]) -> None:
    for claim_id in claim_ids or waiting_claims():
        print(f"Working {claim_id}", flush=True)
        print(run(claim_id, f"{claim_id}-{uuid4().hex[:8]}"), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
