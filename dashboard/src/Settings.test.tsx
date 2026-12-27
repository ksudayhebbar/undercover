import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { marcus, renderFor, stubApi } from "./fixtures";
import { Settings, type PlatformSettings } from "./Settings";

vi.mock("./supabase", () => ({
  supabase: {
    auth: { getSession: () => Promise.resolve({ data: { session: null } }) },
  },
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const found: PlatformSettings = {
  settings: {
    approval_limit: 1000,
    "objective.accuracy": 0.6,
    "objective.grade": 1,
    "noise.accuracy": 0.1,
    "noise.grade": 0.15,
    "noise.cost_per_claim": 0.15,
    "noise.seconds_per_claim": 0.15,
    "tolerance.accuracy": 0.1,
    "tolerance.grade": 0.15,
    "tolerance.cost_per_claim": 1,
    "tolerance.seconds_per_claim": 0.25,
    spending_limit: 0.5,
    agents: 25,
  },
  changes: [
    {
      id: 1,
      name: "agents",
      old_value: 10,
      new_value: 25,
      changed_by: "HND-01",
      changed_at: "2026-12-26T10:00:00Z",
    },
  ],
  models: [
    {
      model: "openai/gpt-6-luna",
      efforts: ["none", "low", "medium"],
      input_price: 0.1,
      output_price: 0.5,
    },
  ],
};

it("shows each setting with its unit, the models and the changes", async () => {
  stubApi({ "/api/settings": found });
  renderFor(<Settings />);
  expect(await screen.findByText("$1,000.00")).toBeDefined();
  for (const value of ["60%", "10 pts", "100%", "1.00"]) {
    expect(screen.getAllByText(value).length).toBeGreaterThan(0);
  }
  expect(screen.getByText("none, low, medium")).toBeDefined();
  expect(screen.getByText("Dana Whitfield")).toBeDefined();
});

it("changes a setting once it is confirmed", async () => {
  const fetchMock = stubApi({
    "/api/settings": found,
    "/api/settings/noise.cost_per_claim": {},
  });
  renderFor(<Settings />);
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Change the cost per claim noise",
    }),
  );
  const confirm = screen.getByRole("button", { name: "Change it" });
  expect(confirm).toHaveProperty("disabled", true);
  fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "20" } });
  fireEvent.click(confirm);
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/settings/noise.cost_per_claim",
    expect.objectContaining({ method: "PUT", body: '{"value":0.2}' }),
  );
});

it("keeps the dialog open to say why a change is refused", async () => {
  stubApi({ "/api/settings": found }).mockImplementation((path: string) =>
    Promise.resolve(
      path === "/api/settings"
        ? new Response(JSON.stringify(found))
        : new Response('{"detail": "The highest value is 25"}', {
            status: 422,
          }),
    ),
  );
  renderFor(<Settings />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Change the agents at once" }),
  );
  fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "30" } });
  fireEvent.click(screen.getByRole("button", { name: "Change it" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "The highest value is 25.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("tells a handler who can't change them why", async () => {
  stubApi({ "/api/settings": { ...found, changes: [] } });
  renderFor(<Settings />, marcus);
  expect(await screen.findByText(/but not change them/)).toBeDefined();
  expect(screen.getByText(/Nobody has changed a setting yet/)).toBeDefined();
  expect(screen.queryByRole("button")).toBeNull();
});

it("switches the appearance and remembers it", () => {
  stubApi({ "/api/settings": found });
  renderFor(<Settings />);
  expect(screen.getByLabelText("Same as this computer")).toHaveProperty(
    "checked",
    true,
  );
  fireEvent.click(screen.getByLabelText("Dark"));
  expect(document.documentElement.dataset.theme).toBe("dark");
  cleanup();
  renderFor(<Settings />);
  expect(screen.getByLabelText("Dark")).toHaveProperty("checked", true);
});
