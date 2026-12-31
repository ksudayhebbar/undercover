import { supabase } from "./supabase";

export type Status =
  | "waiting"
  | "in_progress"
  | "awaiting_sign_off"
  | "sent_back"
  | "decided"
  | "needs_handler";
export type DecisionKind = "approve" | "decline" | "refer";

export interface ClaimSummary {
  claim_id: string;
  customer_name: string;
  claim_type: string;
  summary: string;
  submitted_on: string;
  amount_claimed: number;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
}

export interface Item {
  description: string;
  category: string;
  amount: number;
}

export interface Document {
  name: string;
  type: string;
  content: string;
}

export interface Calculation {
  lines: { step: string; amount: number }[];
  payout: number;
}

export interface Decision {
  decision: DecisionKind;
  payout: number;
  reason: string;
  section: string;
  calculation: Calculation | null;
  decided_by: string;
  manual_version: string;
  decided_at: string;
}

/** A decision a handler sent back to the agent. */
export interface SentBack extends Decision {
  id: number;
  note: string;
  sent_back_by: string;
  sent_back_at: string;
}

export interface Source {
  file: string;
  system: string;
  owner: string;
  reviewed: string;
}

export interface Step {
  id: number;
  kind:
    | "check"
    | "tool_call"
    | "tool_result"
    | "reply"
    | "lookup"
    | "memory_search"
    | "memory_save"
    | "refusal"
    | "sent_back";
  content: string;
  detail: { result: string; sources: Source[]; by_gateway: boolean } | null;
  created_at: string;
}

export interface Payment {
  amount: number;
  signed_off_by: string | null;
  signed_off_at: string | null;
  paid_at: string;
}

export interface ClaimDetail {
  claim: {
    claim_id: string;
    claim_type: string;
    summary: string;
    story: string;
    submitted_on: string;
    incident_date: string;
    incident_location: string;
    amount_claimed: number;
    items: Item[];
    documents: Document[];
    status: Status;
  };
  policy: {
    policy_id: string;
    plan: string;
    purchased_on: string;
    trip: { destination: string; departs_on: string; returns_on: string };
    travelers: string[];
  };
  plan: { name: string };
  add_ons: { name: string }[];
  customer: {
    name: string;
    customer_since: string;
    previous_claims: {
      claim_id: string;
      filed_on: string;
      summary: string;
      outcome: string;
    }[];
  };
  approval_limit: number;
  run_id: number | null;
  decision: Decision | null;
  payment: Payment | null;
  sent_back: SentBack[];
}

/** The header that says who is signed in. */
export async function signedInHeader(): Promise<{ Authorization: string }> {
  const { data } = await supabase.auth.getSession();
  return { Authorization: `Bearer ${data.session?.access_token ?? ""}` };
}

export async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: await signedInHeader() });
  if (!response.ok)
    throw new Error(`${path} returned ${String(response.status)}`);
  return (await response.json()) as T;
}

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

export function money(amount: number): string {
  return dollars.format(amount);
}

const times = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "short",
});

export function time(value: string): string {
  return times.format(new Date(value));
}

// Dates have no time, so they are read and shown in UTC
const dates = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeZone: "UTC",
});

export function day(value: string): string {
  return dates.format(new Date(value));
}

export const STATUS_LABELS: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  awaiting_sign_off: "Waiting for sign-off",
  sent_back: "Sent back",
  decided: "Decided",
  needs_handler: "Left for a handler",
};

export function label(value: string): string {
  const spaced = value.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function percent(share: number): string {
  return `${String(Math.round(share * 100))}%`;
}

export function grade(score: number | null): string {
  return score === null ? "Not graded" : score.toFixed(2);
}

export function duration(seconds: number | null): string {
  if (seconds === null) return "Not finished";
  const whole = Math.round(seconds);
  if (whole < 60) return `${String(whole)}s`;
  return `${String(Math.floor(whole / 60))}m ${String(whole % 60)}s`;
}

export function modelCost(cost: number): string {
  return `$${cost.toFixed(4)}`;
}

export interface Run {
  run_id: number;
  status: "running" | "finished" | "stopped";
  agents: number;
  model: string;
  effort: string;
  version: number;
  started_at: string;
  cost: number;
  seconds: number | null;
  /** Why it stopped */
  note: string | null;
}

export interface RunClaim {
  claim_id: string;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
  reason: string | null;
  cost: number;
  seconds: number;
}

interface HeldClaim {
  claim_id: string;
  payout: number | null;
}

export interface Dispatch extends Run {
  claims: RunClaim[];
  summary: {
    approved: number;
    declined: number;
    referred: number;
    awaiting_sign_off: HeldClaim[];
    needs_handler: HeldClaim[];
    unfinished: HeldClaim[];
  } | null;
}

export interface Measures {
  decision_accuracy: number;
  accuracy: number;
  /** From 0 for F to 3 for A, or null when the judge graded nothing */
  grade: number | null;
  cost_of_mistakes: number;
  straight_through: number;
  cost_per_claim: number;
  seconds_per_claim: number;
}

export interface Evaluation extends Run {
  claim_set: "evaluation" | "held_out";
  tiny: boolean;
  measures: Measures | null;
  judge_cost: number;
}

export interface Grade {
  score: number;
  letter: "F" | "C" | "B" | "A";
  /** How likely it is, from 0 to 1 */
  same_grounds: number;
  same_section: number;
}

export interface ScoredClaim extends RunClaim {
  grade: Grade | null;
  handler_decision: DecisionKind;
  handler_payout: number;
  decision_right: boolean;
  right: boolean;
  mistake_cost: number;
}

export interface EvaluationDetail extends Evaluation {
  claims: ScoredClaim[];
}

export function setName(evaluation: Evaluation): string {
  const name =
    evaluation.claim_set === "held_out" ? "Held-out set" : "Evaluation set";
  return evaluation.tiny ? `${name}, tiny claims` : name;
}
