import { usePolling } from "./usePolling";

interface AgentInstructions {
  claim: string;
}

export function Instructions() {
  const { data, error } = usePolling<AgentInstructions>("/api/instructions");

  if (error) return <p className="error">Could not load the instructions.</p>;
  if (!data) return <p>Loading the instructions</p>;

  return (
    <>
      <section className="panel">
        <h2>The agent's instructions</h2>
        <p className="muted">
          Read only. Each claim agent follows these to work one claim.
        </p>
      </section>
      <section className="panel">
        <h3>Working a claim</h3>
        <pre className="instructions">{data.claim}</pre>
      </section>
    </>
  );
}
