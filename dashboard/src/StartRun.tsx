import { useState, type ReactNode, type SubmitEvent } from "react";
import { useAction } from "./useAction";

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
  const [accepted, setAccepted] = useState(false);
  const { act, problem, busy } = useAction();

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    void act(path, { ...options, agents }).then(setAccepted);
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
      <button type="submit" disabled={busy}>
        {button}
      </button>
      {accepted && (
        <p className="muted">Started. Progress shows on this page.</p>
      )}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}
