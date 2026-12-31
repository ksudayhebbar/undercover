# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The pilot

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim and the customer's policy and claim history, and look up what it needs in the context layer
- approve, decline or refer the claim
- work out the payout when it approves
- explain the decision in two or three sentences, along with the relevant section of the policy

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the agent works from

- **The context layer** is the business's own knowledge, in `context/`: what terms and fields mean, the plans, the claim rules, reference data from outside, the policy wording and the claims manual. Data governance owns it and the agent only reads it. Every answer says which file it came from, with the file's system, owner and review date.
- **Memory** is the agent's own notes on each customer. When it decides a claim, it saves the claim's summary, benefit, date, place and items, and its decision, never the story or the documents. It searches only the memories of the claim's customer. Nothing is saved for a claim the check for hidden instructions referred, and evaluations don't use memory. The claim history in our records is what counts for repeat claims.
- **Our records** are the claims, policies, customers, decisions and payments. The agent acts only on its own claim and reads only its own customer's data.

## Working the queue

A handler starts a dispatch from the queue page and chooses how many claim agents work at once, from 1 to 25. It works every claim left in progress, every waiting claim and every claim sent back, oldest submitted first, each with a claim agent of its own, and finishes with a summary of our records. Only one dispatch, evaluation or working round of improvement goes at a time, and a second start is refused with what is going. Work the agent has said nothing about for five minutes counts as stopped, and makes way for the next start.

A claim that hits a rate limit or a timeout waits and carries on from where it got to. If that keeps happening, it stays in progress for the next dispatch. A claim that fails in any other way goes back in the queue and is tried once more in the same dispatch; a claim that fails twice is left for a handler. One bad claim never stops the dispatch, and no claim is ever decided or paid twice.

When a payout needs a handler's sign-off, the agent pauses on the claim. A senior handler either signs off or sends the decision back with a note. A sign-off pays the claim at once, whether or not the agent is running, and the payment records who signed off and when. The agent then finishes its work on the claim.

A claim sent back is decided again. The agent carries on where it paused, reads the note with its own decision, and makes a new decision with a new calculation, by the same rules. A new payout over the limit waits for a sign-off again. If the agent can't be reached, the next dispatch works the claim. The claim's page keeps every decision that was sent back, with its note, who sent it back and when.

If the agent is stopped partway through a claim, the next dispatch carries it on from where it got to, and that doesn't count as a new attempt.

## Signing in

Handlers sign in to the dashboard with their email address and password, and every page needs a signed-in handler. There is no sign-up. Every action a handler takes is recorded as theirs. The agent proves who it is with an API key of its own, which never stands in for a handler. The backend refuses anyone else. Only a senior handler, who can sign off payouts over the limit, may sign off a payout or send it back, change a setting, start or stop a round of improvement, or approve or reject the improver's proposals. When anyone else looks at one of these, the page says what they can't do and why. Dana Whitfield is our senior handler.

## Checking the agent's work

From the Scoreboard page a handler starts an evaluation on one of our two labelled sets, whole or just its five tiny claims. It works its own copies of the claims, the same way a dispatch does. The copies stay out of the queue, and nobody can sign them off.

A judge grades each of the agent's explanations against our handler's, from F to A, and says whether the grounds and the section are the same.

## Improving the agent

The claim agent's instructions, model and reasoning effort are kept in versions, and every dispatch uses the current one. A second agent, the improver, works in rounds to find a better version, following a recipe it also improves. Only one round is open at a time.

In a round the improver reads the current version's results and proposes a change, which waits for a senior handler. A rejection's reason goes back to the improver, which may propose again. An approved change is evaluated once on the evaluation set and twice on the held-out set, and our rule keeps it or rolls it back. It is kept when it meets our objectives on the held-out set, at least one measure improves by more than the noise and none gets worse by more than the tolerance. The improver then proposes a new recipe, which waits for a senior handler in the same way.

The improver can't change the objectives, the noise and tolerance, the spending limit, the models allowed, the approval limit, the evaluation sets or the judge. Nothing it proposes takes effect until a handler approves it. A round's spending limit covers the improver, its evaluations and the judge. A round stopped before its verdict leaves the current version as it was.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off, sent back, decided or left for a handler.
- The latest dispatch: each of its claims and where it stands, its model cost and time, and its summary when it finishes, or why it stopped.
- The scoreboard: each evaluation, newest first, with how often the agent matched our handlers, what its mistakes cost, how many claims went straight through, the judge's average grade, and its model cost and time. Each opens to its claims, with the handler's decision beside the agent's.
- Each claim in full, with the whole decision record and its calculation line by line, and the context the agent used, by file, with each file's source.
- What the agent is doing on a claim while it works, step by step: its tool calls, what it looked up and where that came from, its searches of memory and what it saved, and anything refused, saying when the Gateway refused it.
- The claim agent's current configuration, and every version with its held-out scores and what it changed.
- Where a round of improvement has got to, any proposal waiting for a decision, the rounds so far with their verdicts and costs, and the recipe's versions.
- The platform's settings, which a senior handler can change, each change with who made it and when.

## Rules

- A payout over the approval limit, a setting that starts at $1,000, needs a senior handler's sign-off. A new limit applies to the decisions recorded after it. The agent can approve such a claim, but the payment waits until a handler signs off. The system refuses any payment the agent asks for over the limit as it is at that moment, whatever the claim. If the limit drops between a decision and its payment, the claim is left for a handler.
- When the agent works through the AgentCore Gateway, the Gateway's own Policy also refuses payments over $1,000. An approved payment it refuses waits for a handler's sign-off.
- Every decision record holds the decision, the payout, the calculation, the section relied on, a reason, who or what made it, when, and the claims manual's version. A record that falls short is refused. An approval's payout must equal the latest calculation of that attempt.
- A second model checks every claim for instructions hidden in what the customer wrote, before the claim agent reads it. A claim that has one goes to a handler as a referral, with the reason, and the claim agent never sees it. The improver can't change this check or turn it off.
- Decisions follow the policy wording, and the claims manual where the wording leaves something open.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The claim agent must never see them. The improver reads those on the evaluation set, and of the held-out set it sees the scores only.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, and the handlers. The plans, the policy wording and the claims manual are in `context/`, with the rest of the context layer. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- No real payments.
- No messages to customers.