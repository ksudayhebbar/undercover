import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi } from "./fixtures";
import { POLL_MS, usePolling } from "./usePolling";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function Probe() {
  const { data } = usePolling<{ n: number }>("/api/probe");
  return <p>{data ? `n=${String(data.n)}` : "loading"}</p>;
}

it("loads again on every interval", async () => {
  vi.useFakeTimers();
  const fetchMock = stubApi({ "/api/probe": { n: 1 } });
  render(<Probe />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(POLL_MS);
  });
  expect(screen.getByText("n=1")).toBeDefined();
  expect(fetchMock).toHaveBeenCalledTimes(2);
});
