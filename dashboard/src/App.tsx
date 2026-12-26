import { useEffect, useState } from "react";
import { ClaimView } from "./ClaimView";
import { EvaluationView } from "./EvaluationView";
import { Instructions } from "./Instructions";
import { Queue } from "./Queue";
import { Scoreboard } from "./Scoreboard";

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

function Page({ hash }: Readonly<{ hash: string }>) {
  const claim = /^#\/claims\/([\w-]+)$/.exec(hash);
  if (claim?.[1]) return <ClaimView claimId={claim[1]} />;
  const evaluation = /^#\/scoreboard\/(\d+)$/.exec(hash);
  if (evaluation?.[1]) return <EvaluationView runId={evaluation[1]} />;
  if (hash === "#/scoreboard") return <Scoreboard />;
  if (hash === "#/instructions") return <Instructions />;
  return <Queue />;
}

export function App() {
  const hash = useHash();
  return (
    <>
      <header className="topbar">
        <h1>
          <a href="#/">UnderCover</a>
        </h1>
        <p className="tagline">Claims desk</p>
        <nav>
          <a href="#/">Queue</a>
          <a href="#/scoreboard">Scoreboard</a>
          <a href="#/instructions">Instructions</a>
        </nav>
      </header>
      <main>
        <Page hash={hash} />
      </main>
    </>
  );
}
