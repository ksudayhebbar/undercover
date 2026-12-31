import {
  cleanup,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { marcus, renderFor, stubApi } from "./fixtures";
import { SignOff } from "./SignOff";

vi.mock("./supabase", () => ({
  supabase: {
    auth: {
      getSession: () =>
        Promise.resolve({ data: { session: { access_token: "a-token" } } }),
    },
  },
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const PATH = "/api/claims/CLM-1003/sign-off";

it("signs off as the signed-in handler", async () => {
  const fetchMock = stubApi({ [PATH]: {} });
  renderFor(<SignOff claimId="CLM-1003" payout={3750} limit={1000} />);
  expect(screen.getByText("$3,750.00")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign off" }));
  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      PATH,
      expect.objectContaining({
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: "Bearer a-token",
        },
      }),
    );
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says why the sign-off is refused", async () => {
  const refused = new Response('{"detail": "Claim CLM-1003 is decided"}', {
    status: 409,
  });
  stubApi({}).mockResolvedValue(refused);
  renderFor(<SignOff claimId="CLM-1003" payout={3750} limit={1000} />);
  fireEvent.click(screen.getByRole("button", { name: "Sign off" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Claim CLM-1003 is decided.",
  );
});

it("tells a handler who can't sign off why", () => {
  renderFor(<SignOff claimId="CLM-1003" payout={3750} limit={1000} />, marcus);
  expect(screen.getByText(/Ask a senior handler/)).toBeDefined();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when the Gateway refused the payment", () => {
  renderFor(<SignOff claimId="CLM-1003" payout={3750} limit={5000} />);
  expect(screen.getByText(/The Gateway refused the payment of/)).toBeDefined();
  expect(screen.queryByText(/over the approval limit/)).toBeNull();
});

it("sends the decision back with a note", async () => {
  const path = "/api/claims/CLM-1003/send-back";
  const fetchMock = stubApi({ [path]: {} });
  renderFor(<SignOff claimId="CLM-1003" payout={3750} limit={1000} />);
  fireEvent.click(screen.getByRole("button", { name: "Send back" }));
  const dialog = within(screen.getByRole("dialog"));
  const note = dialog.getByLabelText<HTMLTextAreaElement>(
    "What should the agent look at again?",
  );
  expect([note.required, note.maxLength]).toEqual([true, 1000]);
  fireEvent.change(note, { target: { value: "Check the receipt." } });
  fireEvent.click(dialog.getByRole("button", { name: "Send back" }));
  await waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith(
      path,
      expect.objectContaining({ body: '{"note":"Check the receipt."}' }),
    );
  });
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
