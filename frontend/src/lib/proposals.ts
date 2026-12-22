import { api } from "./api.ts";

export type DraftResult = { draft: string; provider: "simulation" };
export type ProposalResult = {
  proposal_id: string;
  decision: "REVIEW";
  reason: "REVIEW_REQUIRED";
  status: "PENDING";
  expires_at: string;
};

export async function generateDraft(caseId: string, csrf: string): Promise<DraftResult> {
  const result = await api<DraftResult>("/drafts", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify({ case_id: caseId, task: "draft_reply" }),
  });
  if (result.provider !== "simulation" || typeof result.draft !== "string") {
    throw new Error("Invalid draft response");
  }
  return result;
}

export async function submitProposal(
  caseId: string,
  draft: string,
  csrf: string,
  requestKey: string,
): Promise<ProposalResult> {
  const result = await api<ProposalResult>("/proposals", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      "Idempotency-Key": requestKey,
    },
    body: JSON.stringify({ case_id: caseId, draft }),
  });
  if (result.decision !== "REVIEW" || result.reason !== "REVIEW_REQUIRED" ||
      result.status !== "PENDING" || typeof result.proposal_id !== "string" ||
      !result.proposal_id || typeof result.expires_at !== "string" ||
      !Number.isFinite(Date.parse(result.expires_at))) {
    throw new Error("Invalid proposal response");
  }
  return result;
}
