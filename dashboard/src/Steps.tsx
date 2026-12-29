import { usePolling } from "./usePolling";

export interface Step {
  id: number;
  kind: "check" | "tool_call" | "tool_result" | "reply" | "read";
  content: string;
  created_at: string;
}

const KIND_LABELS: Record<Step["kind"], string> = {
  check: "Security check",
  tool_call: "Calls",
  tool_result: "Result",
  reply: "Says",
  read: "Reads",
};

const PREVIEW_CHARS = 160;

function StepRow({ step }: Readonly<{ step: Step }>) {
  const long = step.content.length > PREVIEW_CHARS;
  return (
    <li className={`step step-${step.kind}`}>
      <span className="step-kind">{KIND_LABELS[step.kind]}</span>
      {long ? (
        <details>
          <summary className="mono">
            {step.content.slice(0, PREVIEW_CHARS)}
          </summary>
          <pre>{step.content}</pre>
        </details>
      ) : (
        <span className={["reply", "check"].includes(step.kind) ? "" : "mono"}>
          {step.content}
        </span>
      )}
    </li>
  );
}

export function Steps({ claimId }: Readonly<{ claimId: string }>) {
  const { data: steps } = usePolling<Step[]>(`/api/claims/${claimId}/steps`);
  const reads = (steps ?? []).filter((step) => step.kind === "read");

  return (
    <section className="panel">
      <h2>What the agent did</h2>
      {reads.length > 0 && (
        <>
          <h3>Sections read</h3>
          <ul className="reads">
            {reads.map((step) => (
              <li key={step.id}>{step.content}</li>
            ))}
          </ul>
        </>
      )}
      {!steps || steps.length === 0 ? (
        <p>The agent has not worked this claim yet.</p>
      ) : (
        <ol className="steps">
          {steps.map((step) => (
            <StepRow key={step.id} step={step} />
          ))}
        </ol>
      )}
    </section>
  );
}
