import { useEffect, useState } from "react";
import { ClaimView } from "./ClaimView";
import { EvaluationView } from "./EvaluationView";
import { Instructions } from "./Instructions";
import { Queue } from "./Queue";
import { Scoreboard } from "./Scoreboard";
import {
  listHandlers,
  SignedInContext,
  useAccount,
  type Handler,
} from "./session";
import { SignIn } from "./SignIn";
import { supabase } from "./supabase";

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const update = () => {
      setHash(window.location.hash);
    };
    window.addEventListener("hashchange", update);
    return () => {
      window.removeEventListener("hashchange", update);
    };
  }, []);
  return hash;
}

function signOut() {
  void supabase.auth.signOut({ scope: "local" });
}

function Page({ hash }: Readonly<{ hash: string }>) {
  const claim = /^#\/claims\/([\w-]+)$/.exec(hash);
  if (claim?.[1]) return <ClaimView claimId={claim[1]} />;
  const evaluation = /^#\/scoreboard\/(\d+)$/.exec(hash);
  if (evaluation?.[1]) return <EvaluationView runId={evaluation[1]} />;
  if (hash === "#/scoreboard") return <Scoreboard />;
  if (hash === "#/instructions") return <Instructions />;
  return <Queue />;
}

function Dashboard({ handler }: Readonly<{ handler: Handler }>) {
  const hash = useHash();
  return (
    <>
      <header className="topbar">
        <p className="brand">
          <a href="#/">UnderCover</a>
        </p>
        <p className="tagline">Claims desk</p>
        <nav>
          <a href="#/">Queue</a>
          <a href="#/scoreboard">Scoreboard</a>
          <a href="#/instructions">Instructions</a>
        </nav>
        <p className="account">
          {handler.name}
          <span className="muted">{handler.role}</span>
        </p>
        <button type="button" className="secondary" onClick={signOut}>
          Sign out
        </button>
      </header>
      <main>
        <Page hash={hash} />
      </main>
    </>
  );
}

export function App() {
  const account = useAccount();
  const [handlers, setHandlers] = useState<Handler[]>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!account) return;
    listHandlers()
      .then(setHandlers)
      .catch(() => {
        setFailed(true);
      });
  }, [account]);

  if (account === null) return <SignIn />;
  if (failed)
    return (
      <main className="sign-in">
        <p className="error">
          The backend isn't answering. Reload the page in a minute.
        </p>
      </main>
    );
  if (!account || !handlers)
    return <main className="sign-in muted">Loading the claims desk</main>;
  const handler = handlers.find((found) => found.email === account);
  if (!handler)
    return (
      <main className="sign-in">
        <p>
          The account <span className="mono">{account}</span> isn't a claims
          handler's.
        </p>
        <button type="button" onClick={signOut}>
          Sign out
        </button>
      </main>
    );
  return (
    <SignedInContext value={{ handler, handlers }}>
      <Dashboard handler={handler} />
    </SignedInContext>
  );
}
