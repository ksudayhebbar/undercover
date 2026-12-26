"""Run the UnderCover Agent: uv run -m agent [--cap N] [CLAIM_ID ...]."""

import argparse
import signal
import sys

from dotenv import load_dotenv

from agent import progress
from agent.main import call, model
from agent.queue import carry_on_all, run_queue, work_safely


def main(args: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_ids", nargs="*", help="work only these claims")
    parser.add_argument("--cap", type=int, help="the most claims the run may work")
    options = parser.parse_args(args)
    carried_on = carry_on_all(model)
    for claim_id in options.claim_ids:
        result = carried_on.get(claim_id) or work_safely(claim_id, model)
        if result.endswith("back in the queue"):
            print(result, flush=True)
            result = work_safely(claim_id, model)
        print(result, flush=True)
    if not options.claim_ids:
        run_queue(options.cap or len(call("GET", "/api/claims")))


if __name__ == "__main__":
    # Ctrl-C stops the agent at once: its progress is saved after every step
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    load_dotenv(override=True)
    progress.set_up()
    main(sys.argv[1:])
    progress.pool().close()
