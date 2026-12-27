import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Version } from "./Configuration";
import { evaluation, marcus, renderFor, stubApi } from "./fixtures";
import { Improvement } from "./Improvement";
import type { Recipe, Round, RoundEvaluation } from "./rounds";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const setup = { version: 1, model: "openai/gpt-6-luna", effort: "low" };
const scores = evaluation.measures ?? undefined;
const version: Version = {
  ...setup,
  instructions: "# Working a claim",
  reason: "The claim agent as our team wrote it.",
  verdict: "kept",
  current: true,
  round_id: null,
  approved_by: null,
  created_at: "2026-12-26T10:00:00Z",
  scores: { held_out: scores },
  changes: null,
};
const recipe: Recipe = {
  version: 1,
  recipe: "1. Call read_results.",
  reason: "Our team's first recipe.",
  round_id: null,
  approved_by: null,
  created_at: "2026-12-26T10:00:00Z",
  changes: null,
};
const run: RoundEvaluation = {
  run_id: 1,
  version: 1,
  claim_set: "evaluation",
  status: "running",
};
const round: Round = {
  round_id: 1,
  stage: "first_evaluations",
  recipe_version: 1,
  base_version: 1,
  version: null,
  tried: null,
  proposal: null,
  verdict: null,
  why: null,
  before: null,
  after: null,
  note: null,
  settings: { spending_limit: 0.5 },
  started_by: "HND-01",
  started_at: "2026-12-26T10:00:00Z",
  finished_at: null,
  evaluations: [run, { ...run, run_id: 2, claim_set: "held_out" }],
  decisions: [],
  costs: { improver: 0, evaluations: 0.05, judge: 0 },
  cost: 0.05,
};
const change: Round = {
  ...round,
  stage: "change_waiting",
  proposal: {
    kind: "change",
    number: 3,
    reason: "It missed two late claims.",
    changes: [
      { kind: "removed", text: "Be careful." },
      { kind: "added", text: "Check the dates." },
    ],
    model: "openai/gpt-6-luna",
    effort: "medium",
    from: setup,
  },
};
const tried: Round = {
  ...round,
  stage: "evaluations",
  version: 2,
  tried: { reason: "It missed late claims." },
};
const kept: Round = {
  ...tried,
  stage: "improver_working",
  verdict: "kept",
  why: "accuracy improved by more than the noise",
  before: scores ?? null,
  after: scores ? { ...scores, accuracy: 0.96 } : null,
  decisions: [
    {
      id: 1,
      kind: "change",
      decision: "reject",
      reason: "Too narrow",
      decided_by: "HND-01",
      decided_at: "2026-12-26T10:05:00Z",
    },
    {
      id: 2,
      kind: "change",
      decision: "approve",
      reason: "",
      decided_by: "HND-01",
      decided_at: "2026-12-26T10:05:00Z",
    },
  ],
};

function show(rounds: Round[], handler?: typeof marcus, versions = [version]) {
  const api = stubApi({
    "/api/rounds": rounds,
    "/api/recipes": [recipe],
    "/api/configurations": versions,
    "/api/agent/round": {},
    "/api/agent/rounds/1/decision": {},
    "/api/rounds/1/stop": {},
  });
  renderFor(<Improvement />, handler);
  return api;
}

function sent(api: ReturnType<typeof stubApi>, path: string) {
  const calls = api.mock.calls as unknown as [string, RequestInit?][];
  const call = calls.find(([called]) => called === path);
  const body = call?.[1]?.body;
  return typeof body === "string" ? (JSON.parse(body) as unknown) : undefined;
}

it.each<[string, Round, string, string]>([
  ["the first evaluations", round, "Evaluate version 1", "2 of 3"],
  [
    "the improver at work",
    { ...round, stage: "improver_working" },
    "Propose a change",
    "The improver is working",
  ],
  ["a change waiting", change, "Propose a change", "Waiting for a handler"],
  ["the new version's evaluations", tried, "Evaluate version 2", "1 of 3"],
  [
    "the recipe after a verdict",
    kept,
    "Improve the recipe",
    "The improver is working",
  ],
  [
    "a recipe waiting",
    { ...kept, stage: "recipe_waiting" },
    "Improve the recipe",
    "Waiting for a handler",
  ],
])("shows %s", async (_, shown, step, detail) => {
  show([shown]);
  const now = (await screen.findAllByRole("listitem")).find((item) =>
    item.hasAttribute("aria-current"),
  );
  expect(now?.textContent).toBe(step + detail);
  expect(screen.getByRole("button", { name: "Stop the round" })).toBeDefined();
});

it("starts a round after a confirmation", async () => {
  const api = show([]);
  fireEvent.click(await screen.findByRole("button", { name: "Start a round" }));
  expect(sent(api, "/api/agent/round")).toBeUndefined();
  const dialog = screen.getByRole("dialog");
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Start a round" }),
  );
  await waitFor(() => {
    expect(sent(api, "/api/agent/round")).toEqual({});
  });
});

it("stops a round after a confirmation", async () => {
  const api = show([round]);
  fireEvent.click(
    await screen.findByRole("button", { name: "Stop the round" }),
  );
  const dialog = screen.getByRole("dialog");
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Stop the round" }),
  );
  await waitFor(() => {
    expect(sent(api, "/api/rounds/1/stop")).toEqual({});
  });
});

it("shows a proposal with its diff, and sends a rejection with its reason", async () => {
  const api = show([change]);
  expect(await screen.findByText("It missed two late claims.")).toBeDefined();
  const diff = screen.getByRole("list", {
    name: "Changes to the instructions",
  });
  expect(within(diff).getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText(/, medium/)).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.change(within(dialog).getByRole("textbox"), {
    target: { value: "Say why." },
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
  await waitFor(() => {
    expect(sent(api, "/api/agent/rounds/1/decision")).toEqual({
      proposal: 3,
      decision: "reject",
      reason: "Say why.",
    });
  });
});

it("lists the rounds that ended, with their verdicts and decisions", async () => {
  const stopped: Round = {
    ...round,
    round_id: 2,
    stage: "stopped",
    note: "Stopped by Dana Whitfield",
  };
  show([stopped, { ...kept, stage: "finished" }]);
  const row = (await screen.findByText("Kept")).closest("tr");
  expect(row?.textContent).toContain("88% → 96%");
  const detail = row?.nextElementSibling?.textContent;
  expect(detail).toContain("Accuracy improved by more than");
  expect(detail).toContain("It missed late claims.");
  expect(detail).toContain("Dana Whitfield rejected the change: Too narrow");
  expect(row?.textContent).toContain("$0.0500");
  expect(screen.getByText("Stopped by Dana Whitfield")).toBeDefined();
  expect(screen.getByRole("button", { name: "Start a round" })).toBeDefined();
});

it("draws each version's accuracy and grade", async () => {
  const second: Version = {
    ...version,
    version: 2,
    verdict: "rolled_back",
    current: false,
    scores: { held_out: scores ? { ...scores, accuracy: 0.6 } : undefined },
  };
  show([], undefined, [second, version]);
  expect(
    await screen.findByRole("img", {
      name: "Accuracy: version 1, 88%; version 2, 60%",
    }),
  ).toBeDefined();
  expect(
    screen.getByRole("img", {
      name: "Grade, 0 to 3: version 1, 1.85; version 2, 1.85",
    }),
  ).toBeDefined();
});

it("lets a handler who isn't a senior handler only follow a round", async () => {
  show([change], marcus);
  expect(await screen.findByText(/Only a senior handler can/)).toBeDefined();
  expect(await screen.findByText("It missed two late claims.")).toBeDefined();
  expect(screen.queryAllByRole("button")).toEqual([]);
});

it("says when it cannot load", async () => {
  stubApi({});
  renderFor(<Improvement />);
  expect(await screen.findByText(/Could not load the rounds/)).toBeDefined();
});
