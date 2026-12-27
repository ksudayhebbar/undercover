import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Configuration, type Version } from "./Configuration";
import { evaluation, renderFor, stubApi } from "./fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const first: Version = {
  version: 1,
  instructions: "# Working a claim",
  model: "openai/gpt-6-luna",
  effort: "low",
  reason: "The claim agent as our team wrote it.",
  verdict: "kept",
  current: true,
  round_id: null,
  approved_by: null,
  created_at: "2026-12-26T10:00:00Z",
  scores: { held_out: evaluation.measures ?? undefined },
  changes: null,
};

const second: Version = {
  ...first,
  version: 2,
  reason: "Fewer needless referrals.",
  effort: "medium",
  verdict: "rolled_back",
  current: false,
  round_id: 1,
  approved_by: "HND-01",
  scores: {},
  changes: {
    from: { version: 1, model: "openai/gpt-6-luna", effort: "low" },
    instructions: [
      { kind: "same", text: "# Working a claim" },
      { kind: "removed", text: "Be careful." },
      { kind: "added", text: "Check the dates." },
      { kind: "added", text: "Check the plan." },
    ],
  },
};

it("opens the current version, with every version's scores", async () => {
  stubApi({ "/api/configurations": [second, first] });
  renderFor(<Configuration selected={undefined} />);
  const row = (await screen.findByText("88%")).closest("tr");
  expect(row?.textContent).toContain("Current");
  expect(screen.getByText("Rolled back")).toBeDefined();
  expect(screen.getByText("Not tested in a round yet")).toBeDefined();
  expect(screen.getByText("# Working a claim")).toBeDefined();
  expect(screen.getByText("Our team")).toBeDefined();
});

it("shows what a version changed, who proposed it and who approved it", async () => {
  stubApi({ "/api/configurations": [second, first] });
  renderFor(<Configuration selected="2" />);
  const diff = await screen.findByRole("list", {
    name: "Changes to the instructions",
  });
  const lines = within(diff).getAllByRole("listitem");
  expect(lines.map((line) => line.className)).toEqual([
    "diff-same",
    "diff-removed",
    "diff-added",
    "diff-added",
  ]);
  expect(screen.getByText("2 lines added, 1 removed")).toBeDefined();
  expect(screen.getByText("The improver, in round 1")).toBeDefined();
  expect(screen.getByText("Dana Whitfield")).toBeDefined();
});

it("says when only the model changed", async () => {
  const changes = {
    from: { version: 1, model: "openai/gpt-6-luna", effort: "medium" },
    instructions: [],
  };
  stubApi({ "/api/configurations": [{ ...second, changes }, first] });
  renderFor(<Configuration selected="2" />);
  expect(await screen.findByText("No change to the text.")).toBeDefined();
  expect(screen.getByText(/no change\)/)).toBeDefined();
});

it("says when it cannot load", async () => {
  stubApi({});
  renderFor(<Configuration selected={undefined} />);
  expect(
    await screen.findByText(/Could not load the configuration/),
  ).toBeDefined();
});
