import {
  duration,
  label,
  modelCost,
  money,
  setName,
  type EvaluationDetail,
  type ScoredClaim,
} from "./api";
import { RunFacts } from "./RunPanel";
import { StatusBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

function Row({
  claim,
  finished,
}: Readonly<{ claim: ScoredClaim; finished: boolean }>) {
  const scored = finished || claim.decision !== null;
  return (
    <tr>
      <td className="mono">
        <a href={`#/claims/${claim.claim_id}`}>{claim.claim_id}</a>
      </td>
      <td>
        {label(claim.handler_decision)}{" "}
        <span className="mono">{money(claim.handler_payout)}</span>
      </td>
      <td>
        {claim.decision ? (
          <>
            {label(claim.decision)}{" "}
            <span className="mono">{money(claim.payout ?? 0)}</span>
          </>
        ) : (
          <StatusBadge status={claim.status} />
        )}
      </td>
      <td>
        {scored &&
          (claim.right ? (
            "Right"
          ) : (
            <span className="badge badge-miss">
              {claim.decision_right ? "Wrong amount" : "Wrong decision"}
            </span>
          ))}
      </td>
      <td className="number">{scored && money(claim.mistake_cost)}</td>
      <td>{claim.reason}</td>
      <td className="number">{modelCost(claim.cost)}</td>
      <td className="number">{duration(claim.seconds)}</td>
    </tr>
  );
}

export function EvaluationView({ runId }: Readonly<{ runId: string }>) {
  const { data, error } = usePolling<EvaluationDetail>(
    `/api/evaluations/${runId}`,
  );

  if (error) return <p className="error">Could not load evaluation {runId}.</p>;
  if (!data) return <p>Loading evaluation {runId}</p>;

  return (
    <section className="panel">
      <a href="#/scoreboard">Back to the scoreboard</a>
      <h2>
        Evaluation <span className="mono">{data.run_id}</span> {data.status}
      </h2>
      <p>{setName(data)}</p>
      <RunFacts run={data} />
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>Handler</th>
              <th>Agent</th>
              <th>Result</th>
              <th className="number">Cost of mistake</th>
              <th>The agent's reason</th>
              <th className="number">Model cost</th>
              <th className="number">Time</th>
            </tr>
          </thead>
          <tbody>
            {data.claims.map((claim) => (
              <Row
                key={claim.claim_id}
                claim={claim}
                finished={data.status === "finished"}
              />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
