import { useEffect, useState } from "react";
import { ClaimView } from "./ClaimView";
import { Queue } from "./Queue";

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
        </nav>
      </header>
      <main>
        <Page hash={hash} />
      </main>
    </>
  );
}
