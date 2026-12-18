import { useState, type SubmitEvent } from "react";
import { money } from "./api";
import { usePolling } from "./usePolling";

interface Handler {
  handler_id: string;
  name: string;
}

export function SignOff({
  claimId,
  payout,
}: Readonly<{ claimId: string; payout: number }>) {
  const { data: handlers } = usePolling<Handler[]>("/api/handlers");
  const [handlerId, setHandlerId] = useState("");
  const [error, setError] = useState<string>();

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    void fetch(`/api/claims/${claimId}/sign-off`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handler_id: handlerId }),
    }).then((response) => {
      setError(response.ok ? undefined : "The sign-off was refused.");
    });
  };

  return (
    <form className="sign-off" onSubmit={submit}>
      <p>
        The payout of <span className="mono">{money(payout)}</span> is over the
        approval limit and waits for a handler's sign-off.
      </p>
      <label>
        Handler{" "}
        <select
          value={handlerId}
          onChange={(event) => {
            setHandlerId(event.target.value);
          }}
          required
        >
          <option value="">Choose a handler</option>
          {handlers?.map((handler) => (
            <option key={handler.handler_id} value={handler.handler_id}>
              {handler.name}
            </option>
          ))}
        </select>
      </label>{" "}
      <button type="submit" disabled={!handlerId}>
        Sign off and pay
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
