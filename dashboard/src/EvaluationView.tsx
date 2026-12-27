import {
  duration,
  label,
  modelCost,
  money,
  setName,
  type EvaluationDetail,
  type ScoredClaim,
} from "./api";
import { PageHeader } from "./PageHeader";
import { RunFacts } from "./RunPanel";
import { RunBadge, StatusBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

function yesOrNo(chance: number): string {
  return chance >= 0.5 ? "Yes" : "No";
}

function GradeCell({ claim }: Readonly<{ claim: ScoredClaim }>) {
  const { grade } = claim;
  if (!grade) return <span className="muted">Not graded</span>;
  return (
    <>
      <strong>{grade.letter}</strong>{" "}
      <span className="mono">{grade.score.toFixed(2)}</span>
      <br />
      <span className="muted nowrap">
        Same grounds: {yesOrNo(grade.same_grounds)}
      </span>
      <br />
      <span className="muted nowrap">
        Same section: {yesOrNo(grade.same_section)}
      </span>
    </>
  );
}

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
            <span className="badge badge-right">Right</span>
          ) : (
            <span className="badge badge-miss">
              {claim.decision_right ? "Wrong amount" : "Wrong decision"}
            </span>
          ))}
      </td>
      <td className="number">{scored && money(claim.mistake_cost)}</td>
      <td>
        {(claim.grade !== null || finished) && <GradeCell claim={claim} />}
      </td>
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

  if (!data)
    return (
      <p className={error ? "panel error" : "panel muted"}>
        {error
          ? `Could not load evaluation ${runId}. This page tries again every few seconds.`
          : `Loading evaluation ${runId}`}
      </p>
    );

  return (
    <>
      <a className="back" href="#/scoreboard">
        Back to the scoreboard
      </a>
      <PageHeader
        title={
          <span className="panel-title">
            <span>
              Evaluation <span className="mono">{data.run_id}</span>
            </span>
            <RunBadge status={data.status} />
          </span>
        }
      >
        {setName(data)}. Each claim, with our handler's decision beside the
        agent's.
      </PageHeader>
      <section className="panel">
        <RunFacts run={data} />
        <p className="muted">
          Judge cost <span className="mono">{modelCost(data.judge_cost)}</span>,
          apart from the claim agent's. The judge compares each explanation with
          our handler's, from F to A.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Claim</th>
                <th>Handler</th>
                <th>Agent</th>
                <th>Result</th>
                <th className="number">Cost of mistake</th>
                <th>Grade</th>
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
    </>
  );
}
