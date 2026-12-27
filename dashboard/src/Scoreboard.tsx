import { useState } from "react";
import {
  duration,
  grade,
  label,
  modelCost,
  money,
  percent,
  setName,
  time,
  type Evaluation,
} from "./api";
import { PageHeader } from "./PageHeader";
import { StartRun } from "./StartRun";
import { RunBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

function Row({ evaluation }: Readonly<{ evaluation: Evaluation }>) {
  const { measures, run_id } = evaluation;
  return (
    <tr>
      <td className="mono">
        <a href={`#/scoreboard/${String(run_id)}`}>{run_id}</a>
      </td>
      <td>
        {setName(evaluation)}
        <br />
        <span className="muted">{time(evaluation.started_at)}</span>
      </td>
      <td>
        Version{" "}
        <a
          className="mono"
          href={`#/configuration/${String(evaluation.version)}`}
        >
          {evaluation.version}
        </a>
        <br />
        <span className="muted">
          <span className="mono">{evaluation.model}</span>
          <br />
          <span className="nowrap">
            {label(evaluation.effort)} effort, {evaluation.agents} at once
          </span>
        </span>
      </td>
      <td>
        <RunBadge status={evaluation.status} />
      </td>
      {measures ? (
        <>
          <td className="number">{percent(measures.decision_accuracy)}</td>
          <td className="number">{percent(measures.accuracy)}</td>
          <td className="number">{grade(measures.grade)}</td>
          <td className="number">{money(measures.cost_of_mistakes)}</td>
          <td className="number">{percent(measures.straight_through)}</td>
          <td className="number">{modelCost(measures.cost_per_claim)}</td>
          <td className="number">{duration(measures.seconds_per_claim)}</td>
        </>
      ) : (
        <td colSpan={7} className="muted">
          Scored when it finishes
        </td>
      )}
      <td className="number">{duration(evaluation.seconds)}</td>
    </tr>
  );
}

export function Scoreboard() {
  const { data, error } = usePolling<Evaluation[]>("/api/evaluations");
  const [claimSet, setClaimSet] = useState("evaluation");
  const [tiny, setTiny] = useState(false);

  return (
    <>
      <PageHeader title="Scoreboard">
        How the claim agent compares with our handlers on claims they have
        already decided.
      </PageHeader>
      <section className="panel">
        <h2>Evaluate the agent</h2>
        <StartRun
          path="/api/agent/evaluation"
          options={{ claim_set: claimSet, tiny }}
          button="Start an evaluation"
        >
          <label>
            Claims{" "}
            <select
              value={claimSet}
              onChange={(event) => {
                setClaimSet(event.target.value);
              }}
            >
              <option value="evaluation">Evaluation set</option>
              <option value="held_out">Held-out set</option>
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={tiny}
              onChange={(event) => {
                setTiny(event.target.checked);
              }}
            />{" "}
            Only the five tiny claims
          </label>
        </StartRun>
      </section>
      <section className="panel">
        <h2>Evaluations</h2>
        {!data && (
          <p className={error ? "error" : "muted"}>
            {error
              ? "Could not load the scoreboard. This page tries again every few seconds."
              : "Loading the scoreboard"}
          </p>
        )}
        {data?.length === 0 && (
          <p className="muted">
            No evaluations yet. Start one above to see how the agent does.
          </p>
        )}
        {data && data.length > 0 && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Claims</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th className="number">Decision accuracy</th>
                  <th className="number">Accuracy</th>
                  <th className="number">
                    Grade, <span className="nowrap">0 to 3</span>
                  </th>
                  <th className="number">Cost of mistakes</th>
                  <th className="number">Straight-through</th>
                  <th className="number">Cost per claim</th>
                  <th className="number">Time per claim</th>
                  <th className="number">Whole run</th>
                </tr>
              </thead>
              <tbody>
                {data.map((evaluation) => (
                  <Row key={evaluation.run_id} evaluation={evaluation} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
