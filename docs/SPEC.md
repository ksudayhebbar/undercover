# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The pilot

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim and the customer's policy and claim history, and look up the sections of the policy wording and the claims manual it needs
- approve, decline or refer the claim
- work out the payout when it approves
- explain the decision in two or three sentences, along with the relevant section of the policy

Our goal is to handle claims straight through, as accurately as our handlers do.

## Working the queue

A handler starts a dispatch from the queue page and chooses how many claim agents work at once, from 1 to 25. It works every claim left in progress and every waiting claim, oldest submitted first, each with a claim agent of its own, and finishes with a summary of our records. Only one dispatch or evaluation runs at a time.

A claim that hits a rate limit or a timeout waits and carries on from where it got to. If that keeps happening, it stays in progress for the next dispatch. A claim that fails in any other way goes back in the queue and is tried once more in the same dispatch; a claim that fails twice is left for a handler. One bad claim never stops the dispatch, and no claim is ever decided or paid twice.

When a payout needs a handler's sign-off, the agent stops and waits, keeping everything it has worked out. Once a handler signs off, the agent picks the claim up and pays it, and the payment records who signed off and when. If the agent isn't running at that moment, the next dispatch picks the claim up. A handler can only sign off for now, not reject.

If the agent is stopped partway through a claim, the next dispatch carries it on from where it got to, and that doesn't count as a new attempt.

## Checking the agent's work

From the Scoreboard page a handler starts an evaluation on one of our two labelled sets, whole or just its five tiny claims. It works its own copies of the claims, the same way a dispatch does. The copies stay out of the queue, and nobody can sign them off.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off, decided or left for a handler.
- The latest dispatch: each of its claims and where it stands, its model cost and time, and its summary when it finishes.
- The scoreboard: each evaluation, newest first, with how often the agent matched our handlers, what its mistakes cost, how many claims went straight through, and its model cost and time. Each opens to its claims, with the handler's decision beside the agent's.
- Each claim in full, with the agent's decision and its reasons, and the sections the agent read.
- What the agent is doing on a claim while it works, step by step.
- The agent's instructions for working a claim, read only.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording, and the claims manual where the wording leaves something open.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.