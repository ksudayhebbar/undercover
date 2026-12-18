import { label, money, type ClaimDetail, type Decision } from "./api";
import { StatusBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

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
          {detail.payment ? (
            <p>
              Paid <span className="mono">{money(detail.payment.amount)}</span>
              {detail.payment.signed_off_by &&
                ` after sign-off by ${detail.payment.signed_off_by}`}
            </p>
          ) : (
            decision.decision === "approve" && <p>Not paid yet</p>
          )}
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
  );

  if (error) return <p className="error">Could not load {claimId}.</p>;
  if (!detail) return <p>Loading {claimId}</p>;
  const { claim, policy, customer } = detail;

  return (
    <div className="claim">
      <header className="claim-header">
        <a href="#/">Back to the queue</a>
        <h2>
          <span className="mono">{claim.claim_id}</span> {claim.summary}
        </h2>
        <StatusBadge status={claim.status} />
      </header>

      <div className="columns">
        <div>
          <DecisionPanel decision={detail.decision} detail={detail} />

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
