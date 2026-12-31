import {
  label,
  money,
  time,
  type Calculation,
  type ClaimDetail,
  type Decision,
  type SentBack,
} from "./api";
import { useHandlerName } from "./session";
import { SignOff } from "./SignOff";

function PaymentLine({
  decision,
  detail,
}: Readonly<{ decision: Decision; detail: ClaimDetail }>) {
  const { payment, claim, run_id } = detail;
  const nameOf = useHandlerName();
  if (payment) {
    return (
      <p>
        Paid <span className="mono">{money(payment.amount)}</span>
        {payment.signed_off_by &&
          payment.signed_off_at &&
          ` after sign-off by ${nameOf(payment.signed_off_by)} on ${time(payment.signed_off_at)}`}
      </p>
    );
  }
  if (decision.decision !== "approve") return null;
  if (run_id !== null && claim.status === "awaiting_sign_off") {
    return (
      <p>
        {decision.payout > detail.approval_limit
          ? "Over the approval limit."
          : "The Gateway refused the payment."}{" "}
        An evaluation's copy is never paid.
      </p>
    );
  }
  if (claim.status === "awaiting_sign_off") {
    return (
      <SignOff
        claimId={claim.claim_id}
        payout={decision.payout}
        limit={detail.approval_limit}
      />
    );
  }
  return <p>Not paid yet</p>;
}

function CalculationTable({
  calculation,
}: Readonly<{ calculation: Calculation }>) {
  return (
    <table aria-label="Calculation">
      <thead>
        <tr>
          <th>Calculation</th>
          <th className="number">Amount</th>
        </tr>
      </thead>
      <tbody>
        {calculation.lines.map((line, position) => (
          <tr key={`${String(position)} ${line.step}`}>
            <td>{line.step}</td>
            <td className="number">{money(line.amount)}</td>
          </tr>
        ))}
        <tr className="total">
          <td>Payout</td>
          <td className="number">{money(calculation.payout)}</td>
        </tr>
      </tbody>
    </table>
  );
}

function Verdict({ decision }: Readonly<{ decision: Decision }>) {
  return (
    <p className="decision">
      <span className={`verdict verdict-${decision.decision}`}>
        {label(decision.decision)}
      </span>{" "}
      <span className="mono">{money(decision.payout)}</span>
    </p>
  );
}

export function SentBackPanel({ sent }: Readonly<{ sent: SentBack[] }>) {
  const nameOf = useHandlerName();
  if (sent.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="sent-back">
      <h2 id="sent-back">Sent back to the agent</h2>
      {sent.map((decision) => (
        <article key={decision.id} className="document">
          <Verdict decision={decision} />
          <p>{decision.reason}</p>
          <dl>
            <dt>Section</dt>
            <dd>{decision.section}</dd>
            <dt>Decided on</dt>
            <dd>{time(decision.decided_at)}</dd>
            <dt>Sent back by</dt>
            <dd>
              {nameOf(decision.sent_back_by)} on {time(decision.sent_back_at)}
            </dd>
            <dt>Note</dt>
            <dd>{decision.note}</dd>
          </dl>
        </article>
      ))}
    </section>
  );
}

export function DecisionPanel({
  decision,
  detail,
}: Readonly<{
  decision: Decision | null;
  detail: ClaimDetail;
}>) {
  return (
    <section className="panel">
      <h2>Decision</h2>
      {decision ? (
        <>
          <Verdict decision={decision} />
          <p>{decision.reason}</p>
          {decision.calculation && (
            <CalculationTable calculation={decision.calculation} />
          )}
          <dl>
            <dt>Section</dt>
            <dd>{decision.section}</dd>
            <dt>Decided by</dt>
            <dd>{decision.decided_by}</dd>
            <dt>Decided on</dt>
            <dd>{time(decision.decided_at)}</dd>
            <dt>Manual</dt>
            <dd>Version {decision.manual_version}</dd>
          </dl>
          <PaymentLine decision={decision} detail={detail} />
        </>
      ) : (
        <p>
          {detail.claim.status === "sent_back"
            ? "Sent back, and waiting for the agent. If the agent couldn't be reached, the next dispatch works this claim."
            : "No decision yet"}
        </p>
      )}
    </section>
  );
}
