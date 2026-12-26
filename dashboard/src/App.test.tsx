import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { detail, evaluation, stubApi, summary } from "./fixtures";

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
  stubApi({ "/api/instructions": { claim: "Read it." } });
  window.location.hash = "#/instructions";
  render(<App />);
  expect(await screen.findByText("Read it.")).toBeDefined();
});

it("opens the scoreboard, then an evaluation", async () => {
  stubApi({
    "/api/evaluations": [evaluation],
    "/api/evaluations/4": evaluation,
  });
  window.location.hash = "#/scoreboard";
  render(<App />);
  expect(await screen.findByRole("link", { name: "4" })).toBeDefined();
  act(() => {
    window.location.hash = "#/scoreboard/4";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  expect(await screen.findByRole("link", { name: "EV4-1002" })).toBeDefined();
});
