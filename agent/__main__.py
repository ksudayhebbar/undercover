"""Work claims with the UnderCover Agent: uv run -m agent CLAIM_ID [CLAIM_ID ...]."""

import argparse
import signal
import sys

from dotenv import load_dotenv

from agent import progress, tracing
from agent.harness import WAITABLE, work_claim
from agent.main import claim_model


def main(args: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_ids", nargs="+", help="the claims to work, in order")
    for claim_id in parser.parse_args(args).claim_ids:
        try:
            print(work_claim(claim_id, None, claim_model), flush=True)
        except WAITABLE as error:
            print(f"{claim_id}: still in progress ({error}). Run it again", flush=True)


if __name__ == "__main__":
    # Ctrl-C stops the agent at once: its progress is saved after every step
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    load_dotenv(override=True)
    progress.set_up()
    main(sys.argv[1:])
    tracing.flush()
    progress.pool().close()
