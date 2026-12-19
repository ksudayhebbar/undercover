import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { detail, stubApi, summary } from "./fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

it("opens the queue, then a claim", async () => {
  stubApi({ "/api/claims": [summary], "/api/claims/CLM-1001": detail });
  render(<App />);
  expect(await screen.findByText("Claims queue")).toBeDefined();
  act(() => {
    window.location.hash = "#/claims/CLM-1001";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  expect(await screen.findByText("Covered by trip delay.")).toBeDefined();
});

it("opens the instructions", async () => {
  stubApi({ "/api/instructions": { queue: "Be careful.", claim: "Read it." } });
  window.location.hash = "#/instructions";
  render(<App />);
  expect(await screen.findByText("Be careful.")).toBeDefined();
});
