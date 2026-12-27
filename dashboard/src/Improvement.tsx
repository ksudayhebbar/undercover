import { useState } from "react";
import { modelCost, money, percent } from "./api";
import type { Version } from "./Configuration";
import { Dialog } from "./Dialog";
import { PageHeader } from "./PageHeader";
import { ProposalPanel } from "./ProposalPanel";
import { Recipes } from "./Recipes";
import { RoundList } from "./RoundList";
import { RoundProgress } from "./RoundProgress";
import { isOpen, type Recipe, type Round } from "./rounds";
import { ScoreChart } from "./ScoreChart";
import { useSignedIn } from "./session";
import { useAction } from "./useAction";
import { usePolling } from "./usePolling";

function ConfirmedAction({
  button,
  title,
  text,
  path,
  danger = false,
}: Readonly<{
  button: string;
  title: string;
  text: string;
  path: string;
  danger?: boolean;
}>) {
  const [asking, setAsking] = useState(false);
  const { act, problem, busy } = useAction();
  const confirm = async () => {
    await act(path);
    setAsking(false);
  };
  return (
    <>
      <button
        type="button"
        className={danger ? "secondary end" : "end"}
        disabled={busy}
        onClick={() => {
          setAsking(true);
        }}
      >
        {button}
      </button>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {asking && (
        <Dialog
          title={title}
          confirm={button}
          danger={danger}
          busy={busy}
          onConfirm={() => {
            void confirm();
          }}
          onClose={() => {
            setAsking(false);
          }}
        >
          <p>{text}</p>
        </Dialog>
      )}
    </>
  );
}

function CurrentRound({
  round,
  senior,
}: Readonly<{ round: Round | undefined; senior: boolean }>) {
  if (!round)
    return (
      <section className="panel">
        <div className="panel-title">
          <h2>No round is open</h2>
          {senior && (
            <ConfirmedAction
              button="Start a round"
              title="Start a round of improvement?"
              text="The improver evaluates the current version if it needs to, then proposes a change for you to approve. No dispatch can start while it is working."
              path="/api/agent/round"
            />
          )}
        </div>
        <p className="muted">
          A round tries one change to the claim agent and keeps it only if it
          scores better on claims the improver never sees.
        </p>
      </section>
    );
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>
          Round <span className="mono">{round.round_id}</span>
        </h2>
        <span className="muted">
          <span className="mono">{modelCost(round.cost)}</span> spent of{" "}
          <span className="mono">{money(round.settings.spending_limit)}</span>
        </span>
        {senior && (
          <ConfirmedAction
            button="Stop the round"
            title={`Stop round ${String(round.round_id)}?`}
            text="No more claims or model calls start. A version without its verdict is rolled back, and the current version stays as it is."
            path={`/api/rounds/${String(round.round_id)}/stop`}
            danger
          />
        )}
      </div>
      <RoundProgress round={round} />
      {round.verdict && round.why && (
        <p>
          Version <span className="mono">{round.version}</span> was{" "}
          {round.verdict === "kept" ? "kept" : "rolled back"}: {round.why}.
        </p>
      )}
    </section>
  );
}

function Scores({ versions }: Readonly<{ versions: Version[] }>) {
  if (!versions.some((version) => version.scores.held_out)) return null;
  return (
    <section className="panel">
      <h2>Scores by version</h2>
      <p className="muted">
        Averages over the held-out set. Filled points were kept and joined by
        the line, and hollow ones were not.
      </p>
      <div className="charts">
        <ScoreChart
          title="Accuracy"
          versions={versions}
          measure={(scores) => scores.accuracy}
          ticks={[0, 0.5, 1]}
          show={percent}
        />
        <ScoreChart
          title="Grade, 0 to 3"
          versions={versions}
          measure={(scores) => scores.grade}
          ticks={[0, 1, 2, 3]}
          show={(value) =>
            Number.isInteger(value) ? String(value) : value.toFixed(2)
          }
        />
      </div>
    </section>
  );
}

function Rounds({
  rounds,
  recipes,
  versions,
  senior,
}: Readonly<{
  rounds: Round[];
  recipes: Recipe[];
  versions: Version[];
  senior: boolean;
}>) {
  const open = rounds.find(isOpen);
  const past = rounds.filter((round) => !isOpen(round));
  return (
    <>
      <CurrentRound round={open} senior={senior} />
      {open?.proposal && (
        <ProposalPanel
          key={open.proposal.number}
          roundId={open.round_id}
          proposal={open.proposal}
          senior={senior}
        />
      )}
      <section className="panel">
        <h2>Rounds so far</h2>
        {past.length === 0 ? (
          <p className="muted">
            None yet. Each round is listed here when it ends, with its scores
            before and after.
          </p>
        ) : (
          <RoundList rounds={past} />
        )}
      </section>
      <Scores versions={versions} />
      <Recipes recipes={recipes} />
    </>
  );
}

export function Improvement() {
  const { handler } = useSignedIn();
  const senior = handler.can_approve_over_limit;
  const rounds = usePolling<Round[]>("/api/rounds");
  const recipes = usePolling<Recipe[]>("/api/recipes");
  const versions = usePolling<Version[]>("/api/configurations");
  const loaded = rounds.data && recipes.data && versions.data;
  const failed = rounds.error ?? recipes.error ?? versions.error;
  return (
    <>
      <PageHeader title="Improvement">
        The improver proposes better instructions for the claim agent. A senior
        handler approves each change, and our rule decides whether it is kept.
      </PageHeader>
      {!senior && (
        <p className="notice">
          Only a senior handler can start or stop a round, or decide on a
          proposal. You can follow each round here.
        </p>
      )}
      {!loaded && !failed && <p className="panel muted">Loading the rounds</p>}
      {!loaded && failed && (
        <p className="panel error">
          Could not load the rounds. This page tries again every few seconds.
        </p>
      )}
      {rounds.data && recipes.data && versions.data && (
        <Rounds
          rounds={rounds.data}
          recipes={recipes.data}
          versions={versions.data}
          senior={senior}
        />
      )}
    </>
  );
}
