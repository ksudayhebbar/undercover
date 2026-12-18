import { usePolling } from "./usePolling";

export function Instructions() {
  const { data, error } = usePolling<{ text: string }>("/api/instructions");

  if (error) return <p className="error">Could not load the instructions.</p>;
  if (!data) return <p>Loading the instructions</p>;

  return (
    <section className="panel">
      <h2>The agent's instructions</h2>
      <p className="muted">Read only</p>
      <pre className="instructions">{data.text}</pre>
    </section>
  );
}
