import { useState } from "react";
import { SetupChange } from "./Configuration";
import { Dialog } from "./Dialog";
import { Diff } from "./Diff";
import type { Proposal } from "./rounds";
import { useAction } from "./useAction";

export function ProposalPanel({
  roundId,
  proposal,
  senior,
}: Readonly<{ roundId: number; proposal: Proposal; senior: boolean }>) {
  const [answering, setAnswering] = useState<"approve" | "reject">();
  const [reason, setReason] = useState("");
  const [sent, setSent] = useState(false);
  const { act, problem, busy } = useAction();
  const change = proposal.kind === "change";
  const thing = change ? "change" : "recipe";

  const send = async () => {
    const accepted = await act(
      `/api/agent/rounds/${String(roundId)}/decision`,
      { proposal: proposal.number, decision: answering, reason },
    );
    setAnswering(undefined);
    setSent(accepted);
  };

  return (
    <section className="panel">
      <div className="panel-title">
        <h2>
          {change ? "A change to the claim agent" : "A new recipe"} is waiting
          for a decision
        </h2>
        {senior && (
          <div className="end actions">
            <button
              type="button"
              className="secondary"
              disabled={busy || sent}
              onClick={() => {
                setAnswering("reject");
              }}
            >
              Reject
            </button>
            <button
              type="button"
              disabled={busy || sent}
              onClick={() => {
                setAnswering("approve");
              }}
            >
              Approve
            </button>
          </div>
        )}
      </div>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      <h3>The improver's reason</h3>
      <p>{proposal.reason}</p>
      {change && <SetupChange before={proposal.from} after={proposal} />}
      <h3>{change ? "The instructions" : "The recipe"}</h3>
      <Diff
        lines={proposal.changes}
        label={change ? "Changes to the instructions" : "Changes to the recipe"}
      />
      {answering && (
        <Dialog
          title={
            answering === "approve"
              ? `Approve this ${thing}?`
              : `Reject this ${thing}?`
          }
          confirm={answering === "approve" ? "Approve" : "Reject"}
          danger={answering === "reject"}
          busy={busy}
          onConfirm={() => {
            void send();
          }}
          onClose={() => {
            setAnswering(undefined);
          }}
        >
          {answering === "approve" ? (
            <p>
              {change
                ? "It is saved as a new version and evaluated three times. It becomes the current version only if our rule keeps it."
                : "The next round follows the new recipe."}
            </p>
          ) : (
            <label className="field">
              What should the improver do differently?
              <textarea
                rows={4}
                required
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value);
                }}
              />
            </label>
          )}
        </Dialog>
      )}
    </section>
  );
}
