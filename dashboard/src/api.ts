export type Status =
  "waiting" | "in_progress" | "awaiting_sign_off" | "decided" | "needs_handler";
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

export interface Decision {
  decision: DecisionKind;
  payout: number;
  reason: string;
  policy_section: string;
  decided_at: string;
}

export interface SignedOff {
  signed_off_by: string;
  signed_off_at: string;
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
  decision: Decision | null;
  sign_off: SignedOff | null;
  payment: Payment | null;
}

export async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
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

export const STATUS_LABELS: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  awaiting_sign_off: "Waiting for sign-off",
  decided: "Decided",
  needs_handler: "Left for a handler",
};

export function label(value: string): string {
  const spaced = value.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export type TodoStatus = "to_do" | "in_progress" | "done" | "left_for_handler";

export interface Run {
  run_id: number;
  cap: number;
  summary: string | null;
  started_at: string;
  finished_at: string | null;
  todos: { content: string; status: TodoStatus }[];
}
