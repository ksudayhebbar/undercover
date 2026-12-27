import { duration, grade, modelCost, percent, time } from "./api";
import { useHandlerName } from "./session";
import type { Round } from "./rounds";

function RoundOutcome({ round }: Readonly<{ round: Round }>) {
  if (round.verdict)
    return (
      <span className={`badge badge-${round.verdict}`}>
        {round.verdict === "kept" ? "Kept" : "Rolled back"}
      </span>
    );
  if (round.stage === "stopped")
    return <span className="badge badge-stopped">Stopped</span>;
  return <span className="badge badge-waiting">No version tried</span>;
}

function BeforeAfter({
  before,
  after,
}: Readonly<{ before: string | undefined; after: string | undefined }>) {
  if (!before || !after) return <td className="number muted">Not scored</td>;
  return (
    <td className="number">
      <span className="muted">{before}</span> → {after}
    </td>
  );
}

function Outcome({ round }: Readonly<{ round: Round }>) {
  const nameOf = useHandlerName();
  const why = [round.why, round.note].filter(Boolean).join(". ");
  return (
    <dl>
      {round.tried && (
        <>
          <dt>The improver's reason</dt>
          <dd>{round.tried.reason}</dd>
        </>
      )}
      {why && (
        <>
          <dt>Why it ended this way</dt>
          <dd>{why.charAt(0).toUpperCase() + why.slice(1)}</dd>
        </>
      )}
      <dt>Decisions</dt>
      <dd>
        {round.decisions.length === 0 && "None"}
        <ul className="plain">
          {round.decisions.map((made) => (
            <li key={made.id}>
              {nameOf(made.decided_by)}{" "}
              {made.decision === "approve" ? "approved" : "rejected"} the{" "}
              {made.kind}
              {made.reason && `: ${made.reason}`}{" "}
              <span className="muted">{time(made.decided_at)}</span>
            </li>
          ))}
        </ul>
      </dd>
    </dl>
  );
}

function RoundRows({ round }: Readonly<{ round: Round }>) {
  const { before, after } = round;
  return (
    <tbody>
      <tr>
        <td className="nowrap">
          <strong>
            Round <span className="mono">{round.round_id}</span>
          </strong>
        </td>
        <td>
          <RoundOutcome round={round} />
        </td>
        <td className="nowrap">
          {round.version === null ? (
            <span className="muted">None</span>
          ) : (
            <a href={`#/configuration/${String(round.version)}`}>
              Version <span className="mono">{round.version}</span>
            </a>
          )}
        </td>
        <td className="number">{round.recipe_version}</td>
        <BeforeAfter
          before={before ? percent(before.accuracy) : undefined}
          after={after ? percent(after.accuracy) : undefined}
        />
        <BeforeAfter
          before={before ? grade(before.grade) : undefined}
          after={after ? grade(after.grade) : undefined}
        />
        <BeforeAfter
          before={before ? modelCost(before.cost_per_claim) : undefined}
          after={after ? modelCost(after.cost_per_claim) : undefined}
        />
        <BeforeAfter
          before={before ? duration(before.seconds_per_claim) : undefined}
          after={after ? duration(after.seconds_per_claim) : undefined}
        />
        <td className="number">{modelCost(round.cost)}</td>
      </tr>
      <tr className="detail">
        <td colSpan={9}>
          <Outcome round={round} />
        </td>
      </tr>
    </tbody>
  );
}

export function RoundList({ rounds }: Readonly<{ rounds: Round[] }>) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Round</th>
            <th>Verdict</th>
            <th>Tried</th>
            <th className="number">Recipe</th>
            <th className="number">Accuracy</th>
            <th className="number">
              Grade, <span className="nowrap">0 to 3</span>
            </th>
            <th className="number">Cost per claim</th>
            <th className="number">Time per claim</th>
            <th className="number">Round cost</th>
          </tr>
        </thead>
        {rounds.map((round) => (
          <RoundRows key={round.round_id} round={round} />
        ))}
      </table>
    </div>
  );
}
