import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Run } from "./api";
import { stubApi } from "./fixtures";
import { TodoList } from "./TodoList";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const run: Run = {
  run_id: 3,
  cap: 5,
  summary: null,
  started_at: "2026-12-18 10:00:00",
  finished_at: null,
  todos: [
    { content: "Work CLM-1001", status: "done" },
    { content: "Work CLM-1002", status: "in_progress" },
    { content: "Work CLM-1003", status: "to_do" },
    { content: "Work CLM-1004", status: "left_for_handler" },
  ],
};

it("shows the current run's to-do list", async () => {
  stubApi({ "/api/runs/current": run });
  render(<TodoList />);
  expect(await screen.findByText("Work CLM-1002")).toBeDefined();
  expect(
    screen.getByText(/capped at 5 claims. 1 of 4 done, working./),
  ).toBeDefined();
  expect(screen.getByText("Done")).toBeDefined();
  expect(screen.getByText("In progress")).toBeDefined();
  expect(screen.getByText("To do")).toBeDefined();
  expect(screen.getByText("Left for a handler")).toBeDefined();
});

it("shows the summary when the run is finished", async () => {
  stubApi({
    "/api/runs/current": {
      ...run,
      todos: [],
      summary: "Worked five claims.",
      finished_at: "2026-12-18 10:05:00",
    },
  });
  render(<TodoList />);
  expect(await screen.findByText("Worked five claims.")).toBeDefined();
  expect(screen.getByText("The agent is planning its work.")).toBeDefined();
  expect(screen.getByText(/finished./)).toBeDefined();
});

it("shows nothing before the first run", async () => {
  const fetchMock = stubApi({ "/api/runs/current": null });
  const { container } = render(<TodoList />);
  await vi.waitFor(() => {
    expect(fetchMock).toHaveBeenCalled();
  });
  expect(container.innerHTML).toBe("");
});
