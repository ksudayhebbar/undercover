import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EvaluationView } from "./EvaluationView";
import { evaluation, renderFor, stubApi } from "./fixtures";
import { Scoreboard } from "./Scoreboard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists each evaluation with every measure", async () => {
  stubApi({
    "/api/evaluations": [
      {
        ...evaluation,
        run_id: 5,
        claim_set: "held_out",
        tiny: true,
        effort: "default",
        status: "stopped",
        seconds: null,
        measures: null,
      },
      evaluation,
    ],
  });
  renderFor(<Scoreboard />);
  expect(await screen.findByText("Held-out set, tiny claims")).toBeDefined();
  expect(screen.getByText("Stopped")).toBeDefined();
  expect(screen.getByText(/Default effort, 25 at once/)).toBeDefined();
  for (const value of [
    "92%",
    "88%",
    "1.85",
    "$1,550.00",
    "84%",
    "$0.0105",
    "33s",
  ]) {
    expect(screen.getByText(value)).toBeDefined();
  }
  expect(screen.getByText("1m 1s")).toBeDefined();
});

it("starts an evaluation on the set chosen", async () => {
  const fetchMock = stubApi({
    "/api/evaluations": [],
    "/api/agent/evaluation": {},
  });
  renderFor(<Scoreboard />);
  expect(await screen.findByText(/No evaluations yet/)).toBeDefined();
  fireEvent.change(screen.getByLabelText("Claims"), {
    target: { value: "held_out" },
  });
  fireEvent.click(screen.getByLabelText("Only the five tiny claims"));
  fireEvent.click(screen.getByRole("button", { name: "Start an evaluation" }));
  expect(
    await screen.findByText("Started. Progress shows on this page."),
  ).toBeDefined();
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/agent/evaluation",
    expect.objectContaining({
      body: JSON.stringify({ claim_set: "held_out", tiny: true, agents: 3 }),
    }),
  );
});

it("shows the agent beside the handler, with the misses marked", async () => {
  const [right, wrong] = evaluation.claims;
  stubApi({
    "/api/evaluations/4": {
      ...evaluation,
      claims: [
        right,
        wrong,
        { ...right, claim_id: "EV4-1003", payout: 500, right: false },
        {
          ...wrong,
          claim_id: "EV4-1004",
          status: "needs_handler",
          decision: null,
          payout: null,
        },
      ],
    },
  });
  renderFor(<EvaluationView runId="4" />);
  expect(
    (await screen.findByRole("link", { name: "EV4-1002" })).getAttribute(
      "href",
    ),
  ).toBe("#/claims/EV4-1002");
  expect(screen.getAllByText("Excluded by section 8.")).toBeDefined();
  expect(screen.getByText("Right")).toBeDefined();
  expect(screen.getAllByText("Wrong decision")).toHaveLength(2);
  expect(screen.getByText("Wrong amount")).toBeDefined();
  expect(screen.getAllByText("Same grounds: Yes")).toHaveLength(2);
  expect(screen.getAllByText("Same section: No")).toHaveLength(2);
  expect(screen.getAllByText("Not graded")).toHaveLength(2);
  expect(screen.getByText("$0.0008")).toBeDefined();
  expect(screen.getByText("Left for a handler")).toBeDefined();
});

it("says when they cannot load", async () => {
  stubApi({});
  renderFor(
    <>
      <Scoreboard />
      <EvaluationView runId="9" />
    </>,
  );
  expect(
    await screen.findByText(/Could not load the scoreboard/),
  ).toBeDefined();
  expect(await screen.findByText(/Could not load evaluation 9/)).toBeDefined();
});
