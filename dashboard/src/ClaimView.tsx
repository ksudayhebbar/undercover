import { label, money, time, type ClaimDetail, type Decision } from "./api";
import { useHandlerName } from "./session";
import { SignOff } from "./SignOff";
import { StatusBadge } from "./StatusBadge";
import { Steps } from "./Steps";
import { usePolling } from "./usePolling";

// A signed-off payment should show within seconds
const CLAIM_POLL_MS = 1000;

function PaymentLine({
  decision,
  detail,
}: Readonly<{ decision: Decision; detail: ClaimDetail }>) {
  const { payment, claim, run_id, sign_off } = detail;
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
    return <p>Over the approval limit. An evaluation's copy is never paid.</p>;
  }
  if (claim.status === "awaiting_sign_off") {
    return <SignOff claimId={claim.claim_id} payout={decision.payout} />;
  }
  if (sign_off) {
    return (
      <p>
        Signed off by {nameOf(sign_off.signed_off_by)} on{" "}
        {time(sign_off.signed_off_at)}. The payment is on its way.
      </p>
    );
  }
  return <p>Not paid yet</p>;
}

function DecisionPanel({
  decision,
  detail,
}: Readonly<{
  decision: Decision | null;
  detail: ClaimDetail;
}>) {
  return (
    <section className="panel">
      <h3>Decision</h3>
      {decision ? (
        <>
          <p className="decision">
            <span className={`verdict verdict-${decision.decision}`}>
              {label(decision.decision)}
            </span>{" "}
            <span className="mono">{money(decision.payout)}</span>
          </p>
          <p>{decision.reason}</p>
          <p className="muted">{decision.policy_section}</p>
          <PaymentLine decision={decision} detail={detail} />
        </>
      ) : (
        <p>No decision yet</p>
      )}
    </section>
  );
}

export function ClaimView({ claimId }: Readonly<{ claimId: string }>) {
  const { data: detail, error } = usePolling<ClaimDetail>(
    `/api/claims/${claimId}`,
    CLAIM_POLL_MS,
  );

  if (error) return <p className="error">Could not load {claimId}.</p>;
  if (!detail) return <p>Loading {claimId}</p>;
  const { claim, policy, customer } = detail;

  return (
    <div className="claim">
      <header className="claim-header">
        {detail.run_id === null ? (
          <a href="#/">Back to the queue</a>
        ) : (
          <a href={`#/scoreboard/${String(detail.run_id)}`}>
            Back to the evaluation
          </a>
        )}
        <h2>
          <span className="mono">{claim.claim_id}</span> {claim.summary}
        </h2>
        <StatusBadge status={claim.status} />
      </header>

      <div className="columns">
        <div>
          <DecisionPanel decision={detail.decision} detail={detail} />
          <Steps claimId={claim.claim_id} />

          <section className="panel">
            <h3>The claim</h3>
            <dl>
              <dt>Type</dt>
              <dd>{label(claim.claim_type)}</dd>
              <dt>Incident</dt>
              <dd>
                {claim.incident_date}, {claim.incident_location}
              </dd>
              <dt>Submitted</dt>
              <dd>{claim.submitted_on}</dd>
            </dl>
            <p className="story">{claim.story}</p>
            <table>
              <tbody>
                {claim.items.map((item) => (
                  <tr key={item.description}>
                    <td>{item.description}</td>
                    <td>{label(item.category)}</td>
                    <td className="number">{money(item.amount)}</td>
                  </tr>
                ))}
                <tr className="total">
                  <td>Total claimed</td>
                  <td />
                  <td className="number">{money(claim.amount_claimed)}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <section className="panel">
            <h3>Documents</h3>
            {claim.documents.map((doc) => (
              <article key={doc.name} className="document">
                <h4>{doc.name}</h4>
                <p>{doc.content}</p>
              </article>
            ))}
          </section>
        </div>

        <div>
          <section className="panel">
            <h3>Policy</h3>
            <dl>
              <dt>Policy</dt>
              <dd className="mono">{policy.policy_id}</dd>
              <dt>Plan</dt>
              <dd>{detail.plan.name}</dd>
              <dt>Add-ons</dt>
              <dd>{detail.add_ons.map((a) => a.name).join(", ") || "None"}</dd>
              <dt>Bought</dt>
              <dd>{policy.purchased_on}</dd>
              <dt>Trip</dt>
              <dd>
                {policy.trip.destination}, {policy.trip.departs_on} to{" "}
                {policy.trip.returns_on}
              </dd>
              <dt>Travelers</dt>
              <dd>{policy.travelers.join(", ")}</dd>
            </dl>
          </section>

          <section className="panel">
            <h3>Customer</h3>
            <p>
              {customer.name}, a customer since {customer.customer_since}
            </p>
            <h4>Earlier claims</h4>
            {customer.previous_claims.length === 0 ? (
              <p>None</p>
            ) : (
              <ul>
                {customer.previous_claims.map((prior) => (
                  <li key={prior.claim_id}>
                    <span className="mono">{prior.claim_id}</span>,{" "}
                    {prior.filed_on}: {prior.summary} ({prior.outcome})
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
