import { api } from "./api.ts";

export type ReviewSummary = { proposal_id: string; case_reference: string; requester: string; expires_at: string; status: string; version: number; seconds_remaining: number };
export type ReviewPage = { items: ReviewSummary[]; next_cursor: string | null; pending_count: number };
export type ReviewDetail = ReviewSummary & { agent: string; destination: string; draft: string; policy_revision: number; created_at: string; explanation: string };
export type ReviewResult = { proposal_id: string; status: "APPROVED" | "REJECTED"; decision: "approve" | "reject"; version: number; decided_at: string };

export function reviewQueue(cursor?: string): Promise<ReviewPage> {
  const query = new URLSearchParams({limit:"25"});
  if (cursor) query.set("cursor",cursor);
  return api<ReviewPage>(`/reviews?${query}`);
}

export function reviewDetail(id: string): Promise<ReviewDetail> {
  return api<ReviewDetail>(`/reviews/${encodeURIComponent(id)}`);
}

export async function decideReview(id: string, decision: "approve" | "reject", version: number,
                                   csrf: string, requestKey: string): Promise<ReviewResult> {
  const result = await api<ReviewResult>(`/reviews/${encodeURIComponent(id)}/decision`, {
    method:"POST", headers:{"Content-Type":"application/json", "X-CSRF-Token":csrf, "Idempotency-Key":requestKey},
    body: JSON.stringify({decision, expected_version:version}),
  });
  const expectedStatus = decision === "approve" ? "APPROVED" : "REJECTED";
  if (result.proposal_id !== id || result.decision !== decision || result.status !== expectedStatus ||
      result.version !== version + 1 || typeof result.decided_at !== "string" || !Number.isFinite(Date.parse(result.decided_at))) {
    throw new Error("Invalid review response");
  }
  return result;
}
