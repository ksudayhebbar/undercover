import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Source, Step } from "./api";
import { stubApi } from "./fixtures";
import { Steps } from "./Steps";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const glossary: Source = {
  file: "glossary.yaml",
  system: "The policy wording, version 2026.1",
  owner: "Legal",
  reviewed: "2026-09-01",
};
const wording: Source = {
  file: "policy_wording.md",
  system: "Published policy documents",
  owner: "Legal",
  reviewed: "2026-09-01",
};
const manual: Source = {
  file: "claims_manual.md",
  system: "Claims operations",
  owner: "Head of claims operations",
  reviewed: "2026-09-01",
};

function show(...steps: Partial<Step>[]) {
  const filled = steps.map((step, id) => ({
    id,
    detail: null,
    created_at: "",
    ...step,
  }));
  stubApi({ "/api/claims/CLM-1001/steps": filled });
  render(<Steps claimId="CLM-1001" />);
}

function gave(result: string, sources: Source[] = [], by_gateway = false) {
  return { result, sources, by_gateway };
}

it("shows each step the agent took", async () => {
  show(
    { kind: "check", content: "Passed. Nothing." },
    { kind: "tool_call", content: "undercover-app___get_claim {}" },
    { kind: "tool_result", content: `get_claim: ${"x".repeat(300)}` },
    { kind: "reply", content: "Approved, $420.00." },
  );
  expect(await screen.findByText("Approved, $420.00.")).toBeDefined();
  expect(screen.getByText("undercover-app___get_claim {}")).toBeDefined();
  for (const label of ["Security check", "Calls", "Result", "Says"])
    expect(screen.getByText(label)).toBeDefined();
  expect(screen.queryByText("Context used")).toBeNull();
});

it("shows a lookup with what it gave and its file", async () => {
  show({
    kind: "lookup",
    content: 'The term "Carrier"',
    detail: gave("An airline or railway", [glossary]),
  });
  expect(await screen.findByText("Looks up")).toBeDefined();
  expect(screen.getByText("from glossary.yaml")).toBeDefined();
  expect(screen.getByText("An airline or railway")).toBeDefined();
});

it("shows what memory gave and what was saved", async () => {
  show(
    {
      kind: "memory_search",
      content: 'A search for "passport"',
      detail: gave("A giraffe ate a passport."),
    },
    {
      kind: "memory_save",
      content: "This claim and its decision",
      detail: gave("Claim CLM-1001: Flight home canceled"),
    },
  );
  expect(await screen.findByText("Searches memory")).toBeDefined();
  expect(screen.getByText("A giraffe ate a passport.")).toBeDefined();
  expect(screen.getByText("Saves to memory")).toBeDefined();
  expect(
    screen.getByText("Claim CLM-1001: Flight home canceled"),
  ).toBeDefined();
});

it("tells the Gateway's refusals from the others", async () => {
  show(
    {
      kind: "refusal",
      content: "record_decision: Refused (422): Claims manual section 14",
      detail: gave(""),
    },
    {
      kind: "refusal",
      content: "undercover-app___pay_claim: Refused by the Gateway: Denied",
      detail: gave("", [], true),
    },
  );
  const ours = await screen.findByText("Refused");
  const gateways = screen.getByText("Refused by the Gateway");
  for (const label of [ours, gateways])
    expect(label.closest("li")?.className).toContain("step-refusal");
});

it("lists the context used once each, by file", async () => {
  const section = {
    kind: "lookup" as const,
    content: "Section 9, Repeat claims",
    detail: gave("Three claims", [manual]),
  };
  show(section, section, {
    kind: "lookup",
    content: 'A search for "strike"',
    detail: gave("Two sections", [wording, manual]),
  });
  const panel = within(
    await screen.findByRole("region", { name: "Context used" }),
  );
  expect(panel.getAllByRole("heading", { level: 3 })).toHaveLength(2);
  expect(panel.getAllByText("Section 9, Repeat claims")).toHaveLength(1);
  expect(panel.getAllByText('A search for "strike"')).toHaveLength(2);
  expect(
    panel.getByText(
      "Claims operations. Owner: Head of claims operations. Reviewed Sep 1, 2026.",
    ),
  ).toBeDefined();
});

it("says when the agent has not started", async () => {
  show();
  expect(
    await screen.findByText("The agent has not worked this claim yet."),
  ).toBeDefined();
});
