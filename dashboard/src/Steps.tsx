import type { Step } from "./api";
import { ContextUsed } from "./ContextUsed";
import { usePolling } from "./usePolling";

const KIND_LABELS: Record<Step["kind"], string> = {
  check: "Security check",
  tool_call: "Calls",
  tool_result: "Result",
  reply: "Says",
  lookup: "Looks up",
  memory_search: "Searches memory",
  memory_save: "Saves to memory",
  refusal: "Refused",
  sent_back: "Sent back",
};

const PREVIEW_CHARS = 160;
const CODE = ["tool_call", "tool_result"];

function StepText({ step }: Readonly<{ step: Step }>) {
  const { content, detail, kind } = step;
  if (detail?.result) {
    const files = detail.sources.map((source) => source.file).join(" and ");
    return (
      <details>
        <summary>
          {content}
          {files && <span className="muted"> from {files}</span>}
        </summary>
        <pre>{detail.result}</pre>
      </details>
    );
  }
  if (content.length > PREVIEW_CHARS) {
    return (
      <details>
        <summary className="mono">{content.slice(0, PREVIEW_CHARS)}</summary>
        <pre>{content}</pre>
      </details>
    );
  }
  return <span className={CODE.includes(kind) ? "mono" : ""}>{content}</span>;
}

function StepRow({ step }: Readonly<{ step: Step }>) {
  return (
    <li className={`step step-${step.kind}`}>
      <span className="step-kind">
        {step.detail?.by_gateway
          ? "Refused by the Gateway"
          : KIND_LABELS[step.kind]}
      </span>
      <StepText step={step} />
    </li>
  );
}

export function Steps({ claimId }: Readonly<{ claimId: string }>) {
  const { data } = usePolling<Step[]>(`/api/claims/${claimId}/steps`);
  const steps = data ?? [];

  return (
    <>
      <ContextUsed steps={steps} />
      <section className="panel">
        <h2>What the agent did</h2>
        {steps.length === 0 ? (
          <p>The agent has not worked this claim yet.</p>
        ) : (
          <ol className="steps">
            {steps.map((step) => (
              <StepRow key={step.id} step={step} />
            ))}
          </ol>
        )}
      </section>
    </>
  );
}
