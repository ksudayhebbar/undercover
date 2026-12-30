import { day, type Source, type Step } from "./api";

interface FileUsed {
  source: Source;
  found: Set<string>;
}

/** Groups what the agent looked up by the file it came from, each once. */
function byFile(steps: Step[]): FileUsed[] {
  const files = new Map<string, FileUsed>();
  for (const step of steps) {
    if (step.kind !== "lookup") continue;
    for (const source of step.detail?.sources ?? []) {
      const used = files.get(source.file) ?? { source, found: new Set() };
      used.found.add(step.content);
      files.set(source.file, used);
    }
  }
  return [...files.values()];
}

export function ContextUsed({ steps }: Readonly<{ steps: Step[] }>) {
  const files = byFile(steps);
  if (files.length === 0) return null;

  return (
    <section className="panel" aria-labelledby="context-used">
      <h2 id="context-used">Context used</h2>
      {files.map(({ source, found }) => (
        <div key={source.file}>
          <h3 className="mono">{source.file}</h3>
          <p className="muted">
            {source.system}. Owner: {source.owner}. Reviewed{" "}
            {day(source.reviewed)}.
          </p>
          <ul className="reads">
            {[...found].map((what) => (
              <li key={what}>{what}</li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
