import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { dana, detail, evaluation, marcus, stubApi, summary } from "./fixtures";

interface StubSession {
  user: { email: string };
}
type Listener = (event: string, session: StubSession | null) => void;

const auth = vi.hoisted(() => ({
  session: null as StubSession | null,
  listener: undefined as Listener | undefined,
  signInWithPassword: vi.fn(),
}));

vi.mock("./supabase", () => ({
  supabase: {
    auth: {
      onAuthStateChange: (listener: Listener) => {
        auth.listener = listener;
        listener("INITIAL_SESSION", auth.session);
        return { data: { subscription: { unsubscribe: vi.fn() } } };
      },
      getSession: () => Promise.resolve({ data: { session: null } }),
      signInWithPassword: auth.signInWithPassword,
      signOut: () => {
        auth.listener?.("SIGNED_OUT", null);
        return Promise.resolve({ error: null });
      },
    },
  },
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

function open(routes: Record<string, unknown>, email = dana.email) {
  auth.session = { user: { email } };
  stubApi({ "/api/handlers": [dana, marcus], ...routes });
  render(<App />);
}

function follow(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

it("never shows one claim on another's page while that loads", async () => {
  open({ "/api/claims/CLM-1001": detail });
  follow("#/claims/CLM-1001");
  expect(await screen.findByText("Covered by trip delay.")).toBeDefined();
  follow("#/claims/CLM-1002");
  expect(screen.queryByText("Covered by trip delay.")).toBeNull();
});

it("opens the queue, then a claim", async () => {
  open({ "/api/claims": [summary], "/api/claims/CLM-1001": detail });
  expect(await screen.findByText("Claims queue")).toBeDefined();
  follow("#/claims/CLM-1001");
  expect(await screen.findByText("Covered by trip delay.")).toBeDefined();
});

it.each(["Configuration", "Settings"])("opens %s", async (name) => {
  open({});
  window.location.hash = `#/${name.toLowerCase()}`;
  follow(window.location.hash);
  expect(await screen.findByRole("heading", { level: 1, name })).toBeDefined();
  const link = screen.getByRole("link", { name });
  expect(link.getAttribute("aria-current")).toBe("page");
});

it("opens the scoreboard, then an evaluation", async () => {
  window.location.hash = "#/scoreboard";
  open({
    "/api/evaluations": [evaluation],
    "/api/evaluations/4": evaluation,
  });
  expect(await screen.findByRole("link", { name: "4" })).toBeDefined();
  follow("#/scoreboard/4");
  expect(await screen.findByRole("link", { name: "EV4-1002" })).toBeDefined();
});

it("shows who is signed in, with a way out", async () => {
  open({ "/api/claims": [summary] }, marcus.email);
  expect(await screen.findByText("Marcus Oyelaran")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
});

it("turns away an account that isn't a handler's", async () => {
  open({}, "someone@undercover.example");
  expect(await screen.findByText(/isn't a claims handler's/)).toBeDefined();
});

it("says when the backend isn't answering", async () => {
  open({ "/api/handlers": undefined });
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  cleanup();
  render(<App />);
  expect(await screen.findByText(/isn't answering/)).toBeDefined();
});

async function signIn(error: { code: string } | null) {
  auth.session = null;
  auth.signInWithPassword.mockResolvedValue({ error });
  render(<App />);
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: dana.email },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "secret" },
  });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await Promise.resolve();
  });
}

it("signs in with an email address and a password", async () => {
  await signIn(null);
  expect(auth.signInWithPassword).toHaveBeenCalledWith({
    email: dana.email,
    password: "secret",
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each([
  ["invalid_credentials", "password is wrong"],
  ["unexpected_failure", "isn't answering"],
])("says why a sign-in failed: %s", async (code, message) => {
  await signIn({ code });
  expect((await screen.findByRole("alert")).textContent).toContain(message);
});
