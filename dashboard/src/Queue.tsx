import { label, money, type ClaimSummary } from "./api";
import { StatusBadge } from "./StatusBadge";
import { TodoList } from "./TodoList";
import { usePolling } from "./usePolling";

export function Queue() {
  const { data: claims, error } = usePolling<ClaimSummary[]>("/api/claims");

  if (error) return <p className="error">Could not load the queue.</p>;
  if (!claims) return <p>Loading the queue</p>;

  return (
    <>
      <TodoList />
      <section className="panel">
        <h2>Claims queue</h2>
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
            </tr>
          </thead>
          <tbody>
            {claims.map((claim) => (
              <tr key={claim.claim_id}>
                <td className="mono">
                  <a href={`#/claims/${claim.claim_id}`}>{claim.claim_id}</a>
                </td>
                <td>{claim.customer_name}</td>
                <td>{label(claim.claim_type)}</td>
                <td>{claim.summary}</td>
                <td className="number">{money(claim.amount_claimed)}</td>
                <td>
                  <StatusBadge status={claim.status} />
                </td>
                <td>
                  {claim.decision &&
                    `${label(claim.decision)} ${money(claim.payout ?? 0)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
