import type { Measures } from "./api";
import type { Version } from "./Configuration";

const WIDTH = 440;
const HEIGHT = 190;
const LEFT = 48;
const RIGHT = 20;
const TOP = 22;
const BOTTOM = 30;

interface Point {
  version: Version;
  value: number;
}

export function ScoreChart({
  title,
  versions,
  measure,
  ticks,
  show,
}: Readonly<{
  title: string;
  versions: Version[];
  measure: (scores: Measures) => number | null;
  /** The axis's values, from the lowest to the highest */
  ticks: number[];
  show: (value: number) => string;
}>) {
  const points = versions
    .flatMap((version): Point[] => {
      const scores = version.scores.held_out;
      const value = scores ? measure(scores) : null;
      return value === null ? [] : [{ version, value }];
    })
    .sort((a, b) => a.version.version - b.version.version);
  const top = Math.max(...ticks);
  const step = (WIDTH - LEFT - RIGHT) / Math.max(points.length, 1);
  const x = (index: number) => LEFT + step * (index + 0.5);
  const y = (value: number) =>
    TOP + (HEIGHT - TOP - BOTTOM) * (1 - value / top);
  const kept = points.flatMap(({ version, value }, index) =>
    version.verdict === "kept"
      ? [`${String(x(index))},${String(y(value))}`]
      : [],
  );
  const last = points.length - 1;
  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <svg viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`} role="img">
        <title>
          {`${title}: ${points
            .map(
              ({ version, value }) =>
                `version ${String(version.version)}, ${show(value)}`,
            )
            .join("; ")}`}
        </title>
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              className="chart-grid"
              x1={LEFT}
              x2={WIDTH - RIGHT}
              y1={y(tick)}
              y2={y(tick)}
            />
            <text x={LEFT - 8} y={y(tick) + 4} textAnchor="end">
              {show(tick)}
            </text>
          </g>
        ))}
        <polyline className="chart-line" points={kept.join(" ")} />
        {points.map(({ version, value }, index) => (
          <g key={version.version}>
            <circle
              className={`chart-dot chart-${version.verdict}`}
              cx={x(index)}
              cy={y(value)}
              r={5}
            />
            {(points.length <= 8 || index === last) && (
              <text
                className="chart-value"
                x={x(index)}
                y={y(value) - 11}
                textAnchor="middle"
              >
                {show(value)}
              </text>
            )}
            <text x={x(index)} y={HEIGHT - 8} textAnchor="middle">
              v{version.version}
            </text>
            <rect
              className="chart-target"
              x={x(index) - step / 2}
              y={TOP}
              width={step}
              height={HEIGHT - TOP - BOTTOM}
            >
              <title>
                {`Version ${String(version.version)}: ${show(value)}`}
              </title>
            </rect>
          </g>
        ))}
      </svg>
    </figure>
  );
}
