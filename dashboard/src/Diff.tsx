export interface DiffLine {
  kind: "added" | "removed" | "same" | "gap";
  text: string;
}

const MARKS: Record<DiffLine["kind"], string> = {
  added: "+",
  removed: "−",
  same: "",
  gap: "…",
};

const SPOKEN: Partial<Record<DiffLine["kind"], string>> = {
  added: "Added: ",
  removed: "Removed: ",
};

export function Diff({
  lines,
  label,
}: Readonly<{ lines: DiffLine[]; label: string }>) {
  if (lines.length === 0)
    return <p className="muted">No change to the text.</p>;
  const count = (kind: DiffLine["kind"]) =>
    lines.filter((line) => line.kind === kind).length;
  return (
    <>
      <p className="muted">
        {count("added")} {count("added") === 1 ? "line" : "lines"} added,{" "}
        {count("removed")} removed
      </p>
      <ol className="diff" aria-label={label}>
        {lines.map((line, index) => (
          // A diff's lines never move, and the same line can come twice
          <li
            key={`${String(index)}-${line.text}`}
            className={`diff-${line.kind}`}
          >
            <span className="diff-mark" aria-hidden="true">
              {MARKS[line.kind]}
            </span>
            <span>
              {SPOKEN[line.kind] && (
                <span className="visually-hidden">{SPOKEN[line.kind]}</span>
              )}
              {line.text}
            </span>
          </li>
        ))}
      </ol>
    </>
  );
}
