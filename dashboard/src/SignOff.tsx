import { useState } from "react";
import { money } from "./api";
import { Dialog } from "./Dialog";
import { useSignedIn } from "./session";
import { useAction } from "./useAction";

export function SignOff({
  claimId,
  payout,
  limit,
}: Readonly<{ claimId: string; payout: number; limit: number }>) {
  const { handler } = useSignedIn();
  const { act, problem, busy } = useAction();
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState("");

  const sendBack = async () => {
    await act(`/api/claims/${claimId}/send-back`, { note });
    setSending(false);
  };

  return (
    <div className="sign-off">
      <p>
        {payout > limit ? (
          <>
            The payout of <span className="mono">{money(payout)}</span> is over
            the approval limit.
          </>
        ) : (
          <>
            The Gateway refused the payment of{" "}
            <span className="mono">{money(payout)}</span>.
          </>
        )}{" "}
        It is paid when a handler signs it off. A handler can also send it back
        to the agent with a note.
      </p>
      {handler.can_approve_over_limit ? (
        <div className="actions">
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              void act(`/api/claims/${claimId}/sign-off`);
            }}
          >
            Sign off
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => {
              setSending(true);
            }}
          >
            Send back
          </button>
        </div>
      ) : (
        <p className="muted">
          You can't sign it off, because your account doesn't cover payouts over
          the limit. Ask a senior handler.
        </p>
      )}
      {sending && (
        <Dialog
          title="Send this decision back?"
          confirm="Send back"
          busy={busy}
          onConfirm={() => {
            void sendBack();
          }}
          onClose={() => {
            setSending(false);
          }}
        >
          <label className="field">
            What should the agent look at again?
            <textarea
              rows={4}
              required
              maxLength={1000}
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
              }}
            />
          </label>
        </Dialog>
      )}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}
