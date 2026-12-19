import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi } from "./fixtures";
import { Instructions } from "./Instructions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows both sets of instructions with nothing to edit", async () => {
  stubApi({
    "/api/instructions": {
      queue: "# Running the queue",
      claim: "# Working a claim",
    },
  });
  render(<Instructions />);
  expect(await screen.findByText("# Running the queue")).toBeDefined();
  expect(screen.getByText("# Working a claim")).toBeDefined();
  expect(
    screen.getByRole("heading", { name: "Running the queue" }),
  ).toBeDefined();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when the instructions cannot load", async () => {
  stubApi({});
  render(<Instructions />);
  expect(
    await screen.findByText("Could not load the instructions."),
  ).toBeDefined();
});
