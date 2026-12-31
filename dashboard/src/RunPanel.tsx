import { duration, modelCost, money, type Dispatch, type Run } from "./api";
import { StartRun } from "./StartRun";
import { RunBadge, StatusBadge } from "./StatusBadge";
import { usePolling } from "./usePolling";

export function WhyStopped({ run }: Readonly<{ run: Run }>) {
  if (run.status !== "stopped" || !run.note) return null;
  return <p className="error">{run.note}</p>;
}

export function RunFacts({ run }: Readonly<{ run: Run }>) {
  return (
    <p className="muted">
      Version{" "}
      <a className="mono" href={`#/configuration/${String(run.version)}`}>
        {run.version}
      </a>{" "}
      on <span className="mono">{run.model}</span>, reasoning effort{" "}
      {run.effort}, {run.agents} at once. Model cost{" "}
      <span className="mono">{modelCost(run.cost)}</span>
      {run.seconds !== null && (
        <>
          , time <span className="mono">{duration(run.seconds)}</span>
        </>
      )}
      .
    </p>
  );
}

function ClaimLinks({
  title,
  claims,
}: Readonly<{
  title: string;
  claims: { claim_id: string; payout: number | null }[];
}>) {
  if (claims.length === 0) return null;
  return (
    <>
      <dt>{title}</dt>
      <dd>
        {claims.map((claim, index) => (
          <span key={claim.claim_id}>
            {index > 0 && ", "}
            <a className="mono" href={`#/claims/${claim.claim_id}`}>
              {claim.claim_id}
            </a>
            {claim.payout !== null && ` ${money(claim.payout)}`}
          </span>
        ))}
      </dd>
    </>
  );
}

function Summary({
  summary,
}: Readonly<{ summary: NonNullable<Dispatch["summary"]> }>) {
  return (
    <>
      <p>
        {summary.approved} approved, {summary.declined} declined,{" "}
        {summary.referred} referred.
      </p>
      <dl>
        <ClaimLinks
          title="Waiting for a sign-off"
          claims={summary.awaiting_sign_off}
        />
        <ClaimLinks title="Left for a handler" claims={summary.needs_handler} />
        <ClaimLinks title="Not finished" claims={summary.unfinished} />
      </dl>
    </>
  );
}

export function RunPanel() {
  const { data: run } = usePolling<Dispatch | null>("/api/dispatches/current");
  return (
    <section className="panel">
      <h2>Dispatch</h2>
      <StartRun
        path="/api/agent/dispatch"
        options={{}}
        button="Start a dispatch"
      />
      {run && (
        <>
          <div className="panel-title">
            <h3>
              Run <span className="mono">{run.run_id}</span>
            </h3>
            <RunBadge status={run.status} />
          </div>
          <WhyStopped run={run} />
          <RunFacts run={run} />
          {run.summary && <Summary summary={run.summary} />}
          <ul className="run-claims">
            {run.claims.map((claim) => (
              <li key={claim.claim_id}>
                <span className="mono">{claim.claim_id}</span>
                <StatusBadge status={claim.status} />
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
