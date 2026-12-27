import type { Measures } from "./api";
import type { Setup } from "./Configuration";
import type { DiffLine } from "./Diff";

export type Stage =
  | "first_evaluations"
  | "improver_working"
  | "change_waiting"
  | "evaluations"
  | "recipe_waiting"
  | "finished"
  | "stopped";

interface Proposed {
  number: number;
  reason: string;
  changes: DiffLine[];
}

export interface ChangeProposal extends Proposed {
  kind: "change";
  model: string;
  effort: string;
  from: Setup;
}

export interface RecipeProposal extends Proposed {
  kind: "recipe";
}

export type Proposal = ChangeProposal | RecipeProposal;

export interface RoundDecision {
  id: number;
  kind: Proposal["kind"];
  decision: "approve" | "reject";
  reason: string;
  decided_by: string;
  decided_at: string;
}

export interface RoundEvaluation {
  run_id: number;
  version: number;
  claim_set: "evaluation" | "held_out";
  status: "running" | "finished" | "stopped";
}

export interface Round {
  round_id: number;
  stage: Stage;
  recipe_version: number;
  base_version: number;
  version: number | null;
  /** The version this round tried, with the improver's reason */
  tried: { reason: string } | null;
  proposal: Proposal | null;
  verdict: "kept" | "rolled_back" | null;
  why: string | null;
  before: Measures | null;
  after: Measures | null;
  note: string | null;
  settings: { spending_limit: number };
  started_by: string;
  started_at: string;
  finished_at: string | null;
  evaluations: RoundEvaluation[];
  decisions: RoundDecision[];
  costs: { improver: number; evaluations: number; judge: number };
  cost: number;
}

export interface Recipe {
  version: number;
  recipe: string;
  reason: string;
  round_id: number | null;
  approved_by: string | null;
  created_at: string;
  changes: DiffLine[] | null;
}

export function isOpen(round: Round): boolean {
  return round.stage !== "finished" && round.stage !== "stopped";
}
