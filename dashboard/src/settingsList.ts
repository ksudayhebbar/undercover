import { money } from "./api";

type Unit = "dollars" | "percent" | "points" | "grade" | "agents";

export interface Setting {
  name: string;
  label: string;
  help: string;
  unit: Unit;
}

export const UNITS: Record<Unit, { name: string; scale: number }> = {
  dollars: { name: "US dollars", scale: 1 },
  percent: { name: "percent", scale: 100 },
  points: { name: "percentage points", scale: 100 },
  grade: { name: "grade points, from 0 for F to 3 for A", scale: 1 },
  agents: { name: "claim agents, from 1 to 25", scale: 1 },
};

const MEASURES = [
  { key: "accuracy", label: "Accuracy", unit: "points" },
  { key: "grade", label: "Grade", unit: "grade" },
  { key: "cost_per_claim", label: "Cost per claim", unit: "percent" },
  { key: "seconds_per_claim", label: "Time per claim", unit: "percent" },
] as const;

export const GROUPS: { title: string; help: string; settings: Setting[] }[] = [
  {
    title: "Payouts",
    help: "What the claim agent can pay by itself.",
    settings: [
      {
        name: "approval_limit",
        label: "Approval limit",
        help: "A payout over this waits for a handler's sign-off. A new limit applies to the decisions recorded after it.",
        unit: "dollars",
      },
    ],
  },
  {
    title: "Business objectives",
    help: "A new version of the claim agent is kept only if it reaches both on the held-out set.",
    settings: [
      {
        name: "objective.accuracy",
        label: "Lowest accuracy",
        help: "The share of claims with the right decision and payout.",
        unit: "percent",
      },
      {
        name: "objective.grade",
        label: "Lowest grade",
        help: "The judge's average grade for the agent's explanations, from 0 for F to 3 for A.",
        unit: "grade",
      },
    ],
  },
  {
    title: "Noise",
    help: "How much better a measure must get before we count it. At least one must.",
    settings: MEASURES.map(({ key, label, unit }) => ({
      name: `noise.${key}`,
      label: `${label} noise`,
      help: `Smaller gains in ${label.toLowerCase()} could be chance.`,
      unit,
    })),
  },
  {
    title: "Tolerance",
    help: "How much worse a measure may get in a version that improves another.",
    settings: MEASURES.map(({ key, label, unit }) => ({
      name: `tolerance.${key}`,
      label: `${label} tolerance`,
      help: `A version whose ${label.toLowerCase()} gets worse by more is rolled back.`,
      unit,
    })),
  },
  {
    title: "Improvement rounds",
    help: "A round keeps the settings it started with.",
    settings: [
      {
        name: "spending_limit",
        label: "Spending limit",
        help: "What one round may spend on its evaluations, the judge and the improver.",
        unit: "dollars",
      },
      {
        name: "agents",
        label: "Agents at once",
        help: "How many claim agents work at the same time in a round's evaluations.",
        unit: "agents",
      },
    ],
  },
];

export const BY_NAME: Partial<Record<string, Setting>> = Object.fromEntries(
  GROUPS.flatMap((group) =>
    group.settings.map((setting) => [setting.name, setting]),
  ),
);

// 0.15 * 100 is 15.000000000000002
function tidy(value: number): number {
  return Number(value.toFixed(6));
}

export function show({ unit }: Setting, value: number): string {
  const scaled = String(tidy(value * UNITS[unit].scale));
  switch (unit) {
    case "dollars":
      return money(value);
    case "percent":
      return `${scaled}%`;
    case "points":
      return `${scaled} pts`;
    case "grade":
      return value.toFixed(2);
    case "agents":
      return scaled;
  }
}

export function toInput({ unit }: Setting, value: number): string {
  return String(tidy(value * UNITS[unit].scale));
}

export function fromInput({ unit }: Setting, entered: string): number {
  return tidy(Number(entered) / UNITS[unit].scale);
}
