import { useState } from "react";
import { signedInHeader } from "./api";

async function send(path: string, body: unknown, method: string) {
  const signedIn = await signedInHeader();
  const response = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...signedIn,
    },
    body: JSON.stringify(body),
  }).catch(() => undefined);
  if (!response) return "The backend isn't answering.";
  if (response.ok) return undefined;
  const { detail } = (await response.json()) as { detail: unknown };
  const refusal = typeof detail === "string" ? detail : "That was refused";
  return `${refusal}.`;
}

export interface Action {
  /** Sends the action as the signed-in handler, and says whether it was accepted. */
  act: (path: string, body?: unknown, method?: string) => Promise<boolean>;
  problem: string | undefined;
  busy: boolean;
}

export function useAction(): Action {
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const act = async (path: string, body: unknown = {}, method = "POST") => {
    setBusy(true);
    const refused = await send(path, body, method);
    setProblem(refused);
    setBusy(false);
    return !refused;
  };
  return { act, problem, busy };
}
