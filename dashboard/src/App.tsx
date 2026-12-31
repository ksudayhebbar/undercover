import { useEffect, useState } from "react";
import { ClaimView } from "./ClaimView";
import { Configuration } from "./Configuration";
import { EvaluationView } from "./EvaluationView";
import { Improvement } from "./Improvement";
import { Queue } from "./Queue";
import { Scoreboard } from "./Scoreboard";
import {
  listHandlers,
  SignedInContext,
  useAccount,
  type Handler,
} from "./session";
import { Settings } from "./Settings";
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

const PAGES = [
  { hash: "#/", label: "Queue" },
  { hash: "#/scoreboard", label: "Scoreboard" },
  { hash: "#/configuration", label: "Configuration" },
  { hash: "#/improvement", label: "Improvement" },
  { hash: "#/settings", label: "Settings" },
];

function Navigation({ hash }: Readonly<{ hash: string }>) {
  const open =
    PAGES.slice(1).find((page) => hash.startsWith(page.hash)) ?? PAGES[0];
  return (
    <nav aria-label="Pages">
      {PAGES.map((page) => (
        <a
          key={page.hash}
          href={page.hash}
          aria-current={page === open ? "page" : undefined}
        >
          {page.label}
        </a>
      ))}
    </nav>
  );
}

function Page({ hash }: Readonly<{ hash: string }>) {
  const claim = /^#\/claims\/([\w-]+)$/.exec(hash);
  // A key each, so one claim never shows on another's page while that loads
  if (claim?.[1]) return <ClaimView key={claim[1]} claimId={claim[1]} />;
  const evaluation = /^#\/scoreboard\/(\d+)$/.exec(hash);
  if (evaluation?.[1])
    return <EvaluationView key={evaluation[1]} runId={evaluation[1]} />;
  if (hash === "#/scoreboard") return <Scoreboard />;
  const version = /^#\/configuration(?:\/(\d+))?$/.exec(hash);
  if (version) return <Configuration selected={version[1]} />;
  if (hash === "#/improvement") return <Improvement />;
  if (hash === "#/settings") return <Settings />;
  return <Queue />;
}

function Dashboard({ handler }: Readonly<{ handler: Handler }>) {
  const hash = useHash();
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <p className="brand">
            <a href="#/">UnderCover</a>
          </p>
          <p className="tagline">Claims desk</p>
          <Navigation hash={hash} />
          <p className="account">
            {handler.name}
            <span className="muted">{handler.role}</span>
          </p>
          <button type="button" className="secondary" onClick={signOut}>
            Sign out
          </button>
        </div>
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
