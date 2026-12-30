import type { APIRequestContext } from "@playwright/test";

interface Calculation {
  payout: number;
  calculation: { step: string; amount: number }[];
}

async function calculate(
  request: APIRequestContext,
  claimId: string,
  amount: number,
): Promise<Calculation> {
  const line = { description: "A bill", quantity: 1, nights: 0, hours: 0 };
  const response = await request.post(`/api/claims/${claimId}/payout`, {
    data: {
      benefit: "emergency_medical",
      lines: [{ ...line, kind: "expense", amount }],
      paid_by_others: 0,
    },
  });
  return (await response.json()) as Calculation;
}

/** Records a decision as the agent does, with the calculation an approval needs. */
export async function decide(
  request: APIRequestContext,
  claimId: string,
  made: {
    decision: string;
    payout: number;
    reason: string;
    section: string;
  },
) {
  if (made.decision === "approve") {
    const { payout } = await calculate(request, claimId, made.payout);
    await calculate(request, claimId, made.payout + made.payout - payout);
  }
  await request.post(`/api/claims/${claimId}/decision`, {
    data: { ...made, decided_by: "UnderCover Agent, configuration version 1" },
  });
}
