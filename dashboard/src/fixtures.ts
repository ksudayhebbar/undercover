import { vi } from "vitest";
import type { ClaimDetail, ClaimSummary } from "./api";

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
  decision: {
    decision: "approve",
    payout: 420,
    reason: "Covered by trip delay.",
    policy_section: "Section 3, Trip Delay",
    decided_at: "2026-12-18T04:35:10Z",
  },
  sign_off: null,
  payment: {
    amount: 420,
    signed_off_by: null,
    signed_off_at: null,
    paid_at: "2026-12-18T04:35:11Z",
  },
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
