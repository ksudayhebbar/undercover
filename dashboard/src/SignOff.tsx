import { money } from "./api";
import { useSignedIn } from "./session";
import { useAction } from "./useAction";

export function SignOff({
  claimId,
  payout,
}: Readonly<{ claimId: string; payout: number }>) {
  const { handler } = useSignedIn();
  const { act, problem, busy } = useAction();

  return (
    <div className="sign-off">
      <p>
        The payout of <span className="mono">{money(payout)}</span> is over the
        approval limit. It is paid when a handler signs it off.
      </p>
      {handler.can_approve_over_limit ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            void act(`/api/claims/${claimId}/sign-off`);
          }}
        >
          Sign off
        </button>
      ) : (
        <p className="muted">
          You can't sign it off, because your account doesn't cover payouts over
          the limit. Ask a senior handler.
        </p>
      )}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}
