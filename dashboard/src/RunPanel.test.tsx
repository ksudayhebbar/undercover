import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { dispatch, renderFor, stubApi } from "./fixtures";
import { RunPanel } from "./RunPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const CURRENT = "/api/dispatches/current";

it("shows each claim of a run with its cost and time", async () => {
  stubApi({ [CURRENT]: dispatch });
  renderFor(<RunPanel />);
  expect(await screen.findByText("CLM-1002")).toBeDefined();
  expect(screen.getByText("In progress")).toBeDefined();
  expect(screen.getByText("$0.0123")).toBeDefined();
  expect(screen.getByText("1m 15s")).toBeDefined();
  expect(screen.queryByText(/approved/)).toBeNull();
});

it("shows the summary of a finished run", async () => {
  stubApi({
    [CURRENT]: {
      ...dispatch,
      status: "finished",
      summary: {
        approved: 3,
        declined: 2,
        referred: 1,
        awaiting_sign_off: [{ claim_id: "CLM-1003", payout: 3750 }],
        needs_handler: [{ claim_id: "CLM-1004", payout: null }],
        unfinished: [],
      },
    },
  });
  renderFor(<RunPanel />);
  expect(
    await screen.findByText("3 approved, 2 declined, 1 referred."),
  ).toBeDefined();
  expect(screen.getByText("$3,750.00", { exact: false })).toBeDefined();
  expect(
    screen.getByRole("link", { name: "CLM-1004" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1004");
  expect(screen.queryByText("Not finished")).toBeNull();
});

it("starts a dispatch with the number of agents chosen", async () => {
  const fetchMock = stubApi({ [CURRENT]: null, "/api/agent/dispatch": {} });
  renderFor(<RunPanel />);
  const agents = screen.getByLabelText("Claim agents at once");
  expect(agents).toHaveProperty("value", "3");
  fireEvent.change(agents, { target: { value: "25" } });
  fireEvent.click(screen.getByRole("button", { name: "Start a dispatch" }));
  expect(
    await screen.findByText("Started. Progress shows on this page."),
  ).toBeDefined();
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/agent/dispatch",
    expect.objectContaining({ body: JSON.stringify({ agents: 25 }) }),
  );
});

it.each([
  [
    new Response('{"detail": "A run is going"}', { status: 409 }),
    "A run is going.",
  ],
  [new Response('{"detail": []}', { status: 422 }), "That was refused."],
  [new Error("offline"), "The backend isn't answering."],
])("says why a start failed", async (answer, message) => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (path === CURRENT) return Promise.resolve(new Response("null"));
      return answer instanceof Error
        ? Promise.reject(answer)
        : Promise.resolve(answer);
    }),
  );
  renderFor(<RunPanel />);
  fireEvent.click(screen.getByRole("button", { name: "Start a dispatch" }));
  expect(await screen.findByText(message)).toBeDefined();
});

it("says why a run stopped", async () => {
  const note = "The agent stopped answering";
  stubApi({
    "/api/dispatches/current": { ...dispatch, status: "stopped", note },
  });
  renderFor(<RunPanel />);
  expect(await screen.findByText(note)).toBeDefined();
});
