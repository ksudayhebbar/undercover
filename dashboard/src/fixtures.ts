import { createElement, type ReactElement } from "react";
import { render, type RenderResult } from "@testing-library/react";
import { vi } from "vitest";
import type {
  ClaimDetail,
  ClaimSummary,
  Dispatch,
  EvaluationDetail,
} from "./api";
import { SignedInContext, type Handler } from "./session";

export const summary: ClaimSummary = {
  claim_id: "CLM-1001",
  customer_name: "Maya Patel",
  claim_type: "trip_delay",
  summary: "Flight home canceled",
  submitted_on: "2026-06-24",
  amount_claimed: 420,
  status: "decided",
  decision: "approve",
  payout: 420,
};

export const detail: ClaimDetail = {
  claim: {
    claim_id: "CLM-1001",
    claim_type: "trip_delay",
    summary: "Flight home canceled",
    story: "My flight home from Rome was canceled.",
    submitted_on: "2026-06-24",
    incident_date: "2026-06-18",
    incident_location: "Rome, Italy",
    amount_claimed: 420,
    items: [
      { description: "Airport hotel", category: "accommodation", amount: 245 },
    ],
    documents: [
      { name: "Hotel receipt", type: "receipt", content: "Paid $245.00." },
    ],
    status: "decided",
  },
  policy: {
    policy_id: "POL-2001",
    plan: "premium",
    purchased_on: "2026-04-22",
    trip: {
      destination: "Rome, Italy",
      departs_on: "2026-06-10",
      returns_on: "2026-06-18",
    },
    travelers: ["Maya Patel"],
  },
  plan: { name: "UnderCover Premium" },
  add_ons: [],
  customer: {
    name: "Maya Patel",
    customer_since: "2023-04-11",
    previous_claims: [
      {
        claim_id: "CLM-0412",
        filed_on: "2024-08-19",
        summary: "Bag late",
        outcome: "approved",
      },
    ],
  },
  approval_limit: 1000,
  run_id: null,
  decision: {
    decision: "approve",
    payout: 420,
    reason: "Covered by trip delay.",
    section: "Section 3, Trip Delay",
    calculation: {
      lines: [
        { step: "Airport hotel", amount: 470 },
        { step: "Less the deductible", amount: -50 },
      ],
      payout: 420,
    },
    decided_by: "UnderCover Agent, configuration version 1",
    manual_version: "2026.2",
    decided_at: "2026-12-18T04:35:10Z",
  },
  payment: {
    amount: 420,
    signed_off_by: null,
    signed_off_at: null,
    paid_at: "2026-12-18T04:35:11Z",
  },
  sent_back: [],
};

export const dispatch: Dispatch = {
  run_id: 3,
  status: "running",
  agents: 5,
  model: "openai/gpt-6-luna",
  effort: "low",
  version: 1,
  started_at: "2026-12-18T10:00:00Z",
  cost: 0.0123,
  seconds: 75,
  note: null,
  claims: [
    {
      claim_id: "CLM-1001",
      status: "decided",
      decision: "approve",
      payout: 420,
      reason: "Covered by trip delay.",
      cost: 0.0081,
      seconds: 31.2,
    },
    {
      claim_id: "CLM-1002",
      status: "in_progress",
      decision: null,
      payout: null,
      reason: null,
      cost: 0.0042,
      seconds: 12,
    },
  ],
  summary: null,
};

export const evaluation: EvaluationDetail = {
  run_id: 4,
  status: "finished",
  agents: 25,
  model: "openai/gpt-6-luna",
  effort: "low",
  version: 1,
  started_at: "2026-12-18T11:00:00Z",
  cost: 0.02,
  seconds: 61,
  note: null,
  judge_cost: 0.0008,
  claim_set: "evaluation",
  tiny: false,
  measures: {
    decision_accuracy: 0.92,
    accuracy: 0.88,
    grade: 1.85,
    cost_of_mistakes: 1550,
    straight_through: 0.84,
    cost_per_claim: 0.0105,
    seconds_per_claim: 33,
  },
  claims: [
    {
      claim_id: "EV4-1001",
      status: "decided",
      decision: "approve",
      payout: 420,
      reason: "Covered by trip delay.",
      cost: 0.01,
      seconds: 30,
      handler_decision: "approve",
      handler_payout: 420,
      grade: { score: 2.1, letter: "B", same_grounds: 0.9, same_section: 0.3 },
      decision_right: true,
      right: true,
      mistake_cost: 0,
    },
    {
      claim_id: "EV4-1002",
      status: "decided",
      decision: "decline",
      payout: 0,
      reason: "Excluded by section 8.",
      cost: 0.01,
      seconds: 36,
      handler_decision: "approve",
      handler_payout: 250,
      grade: null,
      decision_right: false,
      right: false,
      mistake_cost: 1500,
    },
  ],
};

export function stubApi(routes: Record<string, unknown>) {
  const fetchMock = vi.fn((path: string) => {
    if (!(path in routes))
      return Promise.resolve(new Response("", { status: 404 }));
    return Promise.resolve(new Response(JSON.stringify(routes[path])));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export const dana: Handler = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  role: "Senior Claims Handler",
  email: "dana.whitfield@undercover.example",
  can_approve_over_limit: true,
};

export const marcus: Handler = {
  handler_id: "HND-02",
  name: "Marcus Oyelaran",
  role: "Claims Handler",
  email: "marcus.oyelaran@undercover.example",
  can_approve_over_limit: false,
};

/** Renders part of the dashboard for a signed-in handler. */
export function renderFor(page: ReactElement, handler = dana): RenderResult {
  const value = { handler, handlers: [dana, marcus] };
  return render(createElement(SignedInContext, { value }, page));
}

// jsdom has no showModal
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
