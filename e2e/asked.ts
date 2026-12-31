import { expect, type APIRequestContext } from "@playwright/test";

interface Payload {
  operation: string;
  run_id: number;
  round_id: number;
}

let taken = 0;

/** Waits for the app to ask the agent for an operation, and returns what it sent. */
export async function asked(
  request: APIRequestContext,
  operation: string,
): Promise<Payload> {
  let found: Payload | undefined;
  await expect(async () => {
    const answer = await request.get("http://127.0.0.1:8003");
    const payloads = (await answer.json()) as Payload[];
    const at = payloads.findIndex(
      (payload, index) => index >= taken && payload.operation === operation,
    );
    expect(at).not.toBe(-1);
    found = payloads[at];
    taken = at + 1;
  }).toPass();
  if (!found) throw new Error(`The agent was never asked to ${operation}`);
  return found;
}
