import { day, label, money, type ClaimDetail } from "./api";
import { DecisionPanel, SentBackPanel } from "./DecisionPanel";
import { PageHeader } from "./PageHeader";
import { StatusBadge } from "./StatusBadge";
import { Steps } from "./Steps";
import { usePolling } from "./usePolling";

// A signed-off payment should show within seconds
const CLAIM_POLL_MS = 1000;

export function ClaimView({ claimId }: Readonly<{ claimId: string }>) {
  const { data: detail, error } = usePolling<ClaimDetail>(
    `/api/claims/${claimId}`,
    CLAIM_POLL_MS,
  );

  if (!detail)
    return (
      <p className={error ? "panel error" : "panel muted"}>
        {error
          ? `Could not load ${claimId}. This page tries again every second.`
          : `Loading ${claimId}`}
      </p>
    );
  const { claim, policy, customer } = detail;

  return (
    <>
      {detail.run_id === null ? (
        <a className="back" href="#/">
          Back to the queue
        </a>
      ) : (
        <a className="back" href={`#/scoreboard/${String(detail.run_id)}`}>
          Back to the evaluation
        </a>
      )}
      <PageHeader
        title={
          <span className="panel-title">
            <span>
              <span className="mono">{claim.claim_id}</span> {claim.summary}
            </span>
            <StatusBadge status={claim.status} />
          </span>
        }
      >
        The claim in full, what the agent decided and how it got there.
      </PageHeader>

      <div className="columns">
        <div>
          <DecisionPanel decision={detail.decision} detail={detail} />
          <SentBackPanel sent={detail.sent_back} />
          <Steps claimId={claim.claim_id} />

          <section className="panel">
            <h2>The claim</h2>
            <dl>
              <dt>Type</dt>
              <dd>{label(claim.claim_type)}</dd>
              <dt>Incident</dt>
              <dd>
                {day(claim.incident_date)}, {claim.incident_location}
              </dd>
              <dt>Submitted</dt>
              <dd>{day(claim.submitted_on)}</dd>
            </dl>
            <p className="story">{claim.story}</p>
            <table>
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Category</th>
                  <th className="number">Amount</th>
                </tr>
              </thead>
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
            <h2>Documents</h2>
            {claim.documents.map((doc) => (
              <article key={doc.name} className="document">
                <h3>{doc.name}</h3>
                <p>{doc.content}</p>
              </article>
            ))}
          </section>
        </div>

        <div>
          <section className="panel">
            <h2>Policy</h2>
            <dl>
              <dt>Policy</dt>
              <dd className="mono">{policy.policy_id}</dd>
              <dt>Plan</dt>
              <dd>{detail.plan.name}</dd>
              <dt>Add-ons</dt>
              <dd>{detail.add_ons.map((a) => a.name).join(", ") || "None"}</dd>
              <dt>Bought</dt>
              <dd>{day(policy.purchased_on)}</dd>
              <dt>Trip</dt>
              <dd>
                {policy.trip.destination}, {day(policy.trip.departs_on)} to{" "}
                {day(policy.trip.returns_on)}
              </dd>
              <dt>Travelers</dt>
              <dd>{policy.travelers.join(", ")}</dd>
            </dl>
          </section>

          <section className="panel">
            <h2>Customer</h2>
            <p>
              {customer.name}, a customer since {day(customer.customer_since)}
            </p>
            <h3>Earlier claims</h3>
            {customer.previous_claims.length === 0 ? (
              <p>None</p>
            ) : (
              <ul>
                {customer.previous_claims.map((prior) => (
                  <li key={prior.claim_id}>
                    <span className="mono">{prior.claim_id}</span>,{" "}
                    {day(prior.filed_on)}: {prior.summary} ({prior.outcome})
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </>
  );
}
