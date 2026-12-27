import type { Round, RoundEvaluation } from "./rounds";

type State = "done" | "now" | "next";

interface Step {
  name: string;
  state: State;
  detail: string;
}

const EVALUATIONS = 3;

function evaluationsDetail(runs: RoundEvaluation[], state: State): string {
  if (state === "next") return "Not started";
  if (state === "now")
    return `${String(Math.max(runs.length, 1))} of ${String(EVALUATIONS)}`;
  return runs.length === 0 ? "Already scored" : "Done";
}

function answered(round: Round, kind: "change" | "recipe"): boolean {
  return round.decisions.some(
    (made) => made.kind === kind && made.decision === "approve",
  );
}

function steps(round: Round): Step[] {
  const { stage, version } = round;
  const first = round.evaluations.filter(
    (run) => run.version === round.base_version,
  );
  const tried = round.evaluations.filter((run) => run.version === version);
  const working = stage === "improver_working";
  const firstState: State = stage === "first_evaluations" ? "now" : "done";
  const changeState = (): State => {
    if (version !== null) return "done";
    return stage === "first_evaluations" ? "next" : "now";
  };
  const testState = (): State => {
    if (round.verdict) return "done";
    return stage === "evaluations" ? "now" : "next";
  };
  const recipeState = (): State => {
    if (answered(round, "recipe")) return "done";
    if (stage === "recipe_waiting") return "now";
    return round.verdict && working ? "now" : "next";
  };
  const waitingOr = (state: State, waiting: boolean, done: string): string => {
    if (state === "done") return done;
    if (state === "next") return "Not started";
    return waiting ? "Waiting for a handler" : "The improver is working";
  };
  const verdict = round.verdict === "kept" ? "Kept" : "Rolled back";
  return [
    {
      name: `Evaluate version ${String(round.base_version)}`,
      state: firstState,
      detail: evaluationsDetail(first, firstState),
    },
    {
      name: "Propose a change",
      state: changeState(),
      detail: waitingOr(changeState(), stage === "change_waiting", "Approved"),
    },
    {
      name:
        version === null
          ? "Evaluate the new version"
          : `Evaluate version ${String(version)}`,
      state: testState(),
      detail: round.verdict ? verdict : evaluationsDetail(tried, testState()),
    },
    {
      name: "Improve the recipe",
      state: recipeState(),
      detail: waitingOr(recipeState(), stage === "recipe_waiting", "Approved"),
    },
  ];
}

export function RoundProgress({ round }: Readonly<{ round: Round }>) {
  return (
    <ol className="progress" aria-label="Where the round has got to">
      {steps(round).map((step) => (
        <li
          key={step.name}
          className={`progress-${step.state}`}
          aria-current={step.state === "now" ? "step" : undefined}
        >
          <strong>{step.name}</strong>
          <span className="muted">{step.detail}</span>
        </li>
      ))}
    </ol>
  );
}
