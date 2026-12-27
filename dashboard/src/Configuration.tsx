import {
  duration,
  grade,
  modelCost,
  percent,
  time,
  type Measures,
} from "./api";
import { Diff, type DiffLine } from "./Diff";
import { PageHeader } from "./PageHeader";
import { useHandlerName } from "./session";
import { usePolling } from "./usePolling";

export interface Setup {
  version: number;
  model: string;
  effort: string;
}

export interface Version extends Setup {
  instructions: string;
  reason: string;
  verdict: "kept" | "rolled_back" | "testing";
  current: boolean;
  round_id: number | null;
  approved_by: string | null;
  created_at: string;
  scores: Partial<Record<"evaluation" | "held_out", Measures>>;
  changes: { from: Setup; instructions: DiffLine[] } | null;
}

const VERDICTS: Record<Version["verdict"], string> = {
  kept: "Kept",
  rolled_back: "Rolled back",
  testing: "Being tested",
};

function VersionBadge({ version }: Readonly<{ version: Version }>) {
  if (version.current)
    return <span className="badge badge-current">Current</span>;
  return (
    <span className={`badge badge-${version.verdict}`}>
      {VERDICTS[version.verdict]}
    </span>
  );
}

export function ScoreCells({
  scores,
}: Readonly<{ scores: Measures | undefined }>) {
  if (!scores)
    return (
      <td colSpan={4} className="muted">
        Not tested in a round yet
      </td>
    );
  return (
    <>
      <td className="number">{percent(scores.accuracy)}</td>
      <td className="number">{grade(scores.grade)}</td>
      <td className="number">{modelCost(scores.cost_per_claim)}</td>
      <td className="number">{duration(scores.seconds_per_claim)}</td>
    </>
  );
}

function VersionRow({
  version,
  open,
}: Readonly<{ version: Version; open: boolean }>) {
  return (
    <tr className={open ? "selected" : undefined}>
      <td>
        <a
          href={`#/configuration/${String(version.version)}`}
          aria-current={open ? "true" : undefined}
        >
          Version <span className="mono">{version.version}</span>
        </a>
      </td>
      <td>
        <VersionBadge version={version} />
      </td>
      <td>
        <span className="mono">{version.model}</span>
        <br />
        <span className="muted">Effort {version.effort}</span>
      </td>
      <ScoreCells scores={version.scores.held_out} />
    </tr>
  );
}

export function SetupChange({
  before,
  after,
}: Readonly<{
  before: Omit<Setup, "version">;
  after: Omit<Setup, "version">;
}>) {
  const same = before.model === after.model && before.effort === after.effort;
  return (
    <dl>
      <dt>Model and effort before</dt>
      <dd>
        <span className="mono">{before.model}</span>, {before.effort}
      </dd>
      <dt>Model and effort after</dt>
      <dd>
        <span className="mono">{after.model}</span>, {after.effort}
        {same && <span className="muted"> (no change)</span>}
      </dd>
    </dl>
  );
}

function VersionDetail({ version }: Readonly<{ version: Version }>) {
  const nameOf = useHandlerName();
  const { changes } = version;
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>
          Version <span className="mono">{version.version}</span>
        </h2>
        <VersionBadge version={version} />
      </div>
      <dl>
        <dt>Reason</dt>
        <dd>{version.reason}</dd>
        <dt>Proposed by</dt>
        <dd>
          {version.round_id === null
            ? "Our team"
            : `The improver, in round ${String(version.round_id)}`}
        </dd>
        {version.approved_by && (
          <>
            <dt>Approved by</dt>
            <dd>{nameOf(version.approved_by)}</dd>
          </>
        )}
        <dt>Made</dt>
        <dd>{time(version.created_at)}</dd>
      </dl>
      {changes && (
        <>
          <h3>
            What it changed from version{" "}
            <span className="mono">{changes.from.version}</span>
          </h3>
          <SetupChange before={changes.from} after={version} />
          <Diff
            lines={changes.instructions}
            label="Changes to the instructions"
          />
        </>
      )}
      <details open={!changes}>
        <summary>The instructions in full</summary>
        <pre className="instructions">{version.instructions}</pre>
      </details>
    </section>
  );
}

export function Configuration({
  selected,
}: Readonly<{ selected: string | undefined }>) {
  const { data, error } = usePolling<Version[]>("/api/configurations");
  const open =
    data?.find((version) => String(version.version) === selected) ??
    data?.find((version) => version.current);
  return (
    <>
      <PageHeader title="Configuration">
        The claim agent's instructions, model and reasoning effort, in versions.
        Every dispatch uses the current version.
      </PageHeader>
      {!data && !error && (
        <p className="panel muted">Loading the configuration</p>
      )}
      {!data && error && (
        <p className="panel error">
          Could not load the configuration. This page tries again every few
          seconds.
        </p>
      )}
      {data && (
        <section className="panel">
          <h2>Versions</h2>
          <p className="muted">
            The scores are averages over the held-out set, from the evaluations
            our improvement rounds ran.
          </p>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Model</th>
                  <th className="number">Accuracy</th>
                  <th className="number">
                    Grade, <span className="nowrap">0 to 3</span>
                  </th>
                  <th className="number">Cost per claim</th>
                  <th className="number">Time per claim</th>
                </tr>
              </thead>
              <tbody>
                {data.map((version) => (
                  <VersionRow
                    key={version.version}
                    version={version}
                    open={version === open}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {open && <VersionDetail key={open.version} version={open} />}
    </>
  );
}
