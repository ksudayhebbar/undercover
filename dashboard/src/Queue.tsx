import { label, money, type ClaimSummary } from "./api";
import { PageHeader } from "./PageHeader";
import { RunPanel } from "./RunPanel";
import { StatusBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

export function Queue() {
  const { data: claims, error } = usePolling<ClaimSummary[]>("/api/claims");

  return (
    <>
      <PageHeader title="Claims queue">
        Every claim and where it stands. Start a dispatch to have the claim
        agent work the ones waiting.
      </PageHeader>
      <RunPanel />
      <section className="panel">
        <h2>Claims</h2>
        {!claims && (
          <p className={error ? "error" : "muted"}>
            {error
              ? "Could not load the queue. This page tries again every few seconds."
              : "Loading the queue"}
          </p>
        )}
        {claims && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Claim</th>
                  <th>Customer</th>
                  <th>Type</th>
                  <th>Summary</th>
                  <th className="number">Claimed</th>
                  <th>Status</th>
                  <th>Decision</th>
                  <th className="number">Payout</th>
                </tr>
              </thead>
              <tbody>
                {claims.map((claim) => (
                  <tr key={claim.claim_id}>
                    <td className="mono">
                      <a href={`#/claims/${claim.claim_id}`}>
                        {claim.claim_id}
                      </a>
                    </td>
                    <td>{claim.customer_name}</td>
                    <td>{label(claim.claim_type)}</td>
                    <td>{claim.summary}</td>
                    <td className="number">{money(claim.amount_claimed)}</td>
                    <td>
                      <StatusBadge status={claim.status} />
                    </td>
                    <td>{claim.decision && label(claim.decision)}</td>
                    <td className="number">
                      {claim.payout !== null && money(claim.payout)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
