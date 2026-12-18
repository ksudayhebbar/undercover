import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi } from "./fixtures";
import { Instructions } from "./Instructions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the instructions with nothing to edit", async () => {
  stubApi({ "/api/instructions": { text: "# UnderCover Agent instructions" } });
  render(<Instructions />);
  expect(
    await screen.findByText("# UnderCover Agent instructions"),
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
