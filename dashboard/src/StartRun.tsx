import { useState, type ReactNode, type SubmitEvent } from "react";

export function StartRun({
  path,
  options,
  button,
  children,
}: Readonly<{
  path: string;
  options: Record<string, string | boolean>;
  button: string;
  children?: ReactNode;
}>) {
  const [agents, setAgents] = useState(3);
  const [message, setMessage] = useState<{ text: string; failed: boolean }>();

  const start = async () => {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...options, agents }),
    });
    if (response.ok) {
      setMessage({ text: "The agent has it.", failed: false });
      return;
    }
    const { detail } = (await response.json()) as { detail: unknown };
    const text = typeof detail === "string" ? detail : "The start was refused";
    setMessage({ text: `${text}.`, failed: true });
  };

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    start().catch(() => {
      setMessage({ text: "The backend isn't answering.", failed: true });
    });
  };

  return (
    <form className="start-run" onSubmit={submit}>
      {children}
      <label>
        Claim agents at once{" "}
        <input
          type="number"
          min={1}
          max={25}
          required
          value={agents || ""}
          onChange={(event) => {
            setAgents(event.target.valueAsNumber);
          }}
        />
      </label>
      <button type="submit">{button}</button>
      {message && (
        <p className={message.failed ? "error" : "muted"}>{message.text}</p>
      )}
    </form>
  );
}
