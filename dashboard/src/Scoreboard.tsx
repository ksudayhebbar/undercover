import { useState } from "react";
import {
  duration,
  label,
  modelCost,
  money,
  percent,
  setName,
  time,
  type Evaluation,
} from "./api";
import { StartRun } from "./StartRun";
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
        <span className="mono">{evaluation.model}</span>
        <br />
        <span className="muted">
          Effort {evaluation.effort ?? "none"}, {evaluation.agents} at once
        </span>
      </td>
      <td>{label(evaluation.status)}</td>
      {measures ? (
        <>
          <td className="number">{percent(measures.decision_accuracy)}</td>
          <td className="number">{percent(measures.accuracy)}</td>
          <td className="number">{money(measures.cost_of_mistakes)}</td>
          <td className="number">{percent(measures.straight_through)}</td>
          <td className="number">{modelCost(measures.cost_per_claim)}</td>
          <td className="number">{duration(measures.seconds_per_claim)}</td>
        </>
      ) : (
        <td colSpan={6} className="muted">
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

  if (error) return <p className="error">Could not load the scoreboard.</p>;
  if (!data) return <p>Loading the scoreboard</p>;

  return (
    <>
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
        <h2>Scoreboard</h2>
        {data.length === 0 ? (
          <p>No evaluations yet</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Claims</th>
                  <th>Model</th>
                  <th>Status</th>
                  <th className="number">Decision accuracy</th>
                  <th className="number">Accuracy</th>
                  <th className="number">Cost of mistakes</th>
                  <th className="number">Straight-through</th>
                  <th className="number">Model cost per claim</th>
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
