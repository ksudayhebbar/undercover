import { useState, type SubmitEvent } from "react";
import { supabase } from "./supabase";

export function SignIn() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);

  const signIn = async () => {
    setBusy(true);
    const { error } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    setBusy(false);
    if (!error) return;
    setProblem(
      error.code === "invalid_credentials"
        ? "The email address or password is wrong. Check both and try again."
        : "The sign-in service isn't answering. Try again in a minute.",
    );
  };

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    void signIn();
  };

  return (
    <main className="sign-in">
      <form className="panel" onSubmit={submit}>
        <h1>UnderCover</h1>
        <p className="tagline">Claims desk</p>
        <h2>Sign in</h2>
        <label className="field">
          Email address
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
            }}
          />
        </label>
        <label className="field">
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
            }}
          />
        </label>
        <button type="submit" disabled={busy}>
          Sign in
        </button>
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
      </form>
    </main>
  );
}
