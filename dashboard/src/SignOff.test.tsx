import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { stubApi } from "./fixtures";
import { SignOff } from "./SignOff";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const handlers = [{ handler_id: "HND-01", name: "Dana Whitfield" }];

async function signOff(status: number) {
  const fetchMock = stubApi({ "/api/handlers": handlers });
  fetchMock.mockImplementation((path: string) =>
    Promise.resolve(
      path === "/api/handlers"
        ? new Response(JSON.stringify(handlers))
        : new Response("{}", { status }),
    ),
  );
  render(<SignOff claimId="CLM-1003" payout={3750} />);
  expect(screen.getByText("$3,750.00")).toBeDefined();
  const button = screen.getByRole("button", { name: "Sign off and pay" });
  expect(button.hasAttribute("disabled")).toBe(true);
  await screen.findByRole("option", { name: "Dana Whitfield" });
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "HND-01" },
  });
  fireEvent.click(button);
  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith("/api/claims/CLM-1003/sign-off", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handler_id: "HND-01" }),
    });
  });
}

it("signs off as the chosen handler", async () => {
  await signOff(200);
  expect(screen.queryByText("The sign-off was refused.")).toBeNull();
});

it("says when the sign-off is refused", async () => {
  await signOff(403);
  expect(await screen.findByText("The sign-off was refused.")).toBeDefined();
});
