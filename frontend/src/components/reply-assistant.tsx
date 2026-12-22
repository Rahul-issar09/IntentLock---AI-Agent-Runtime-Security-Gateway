"use client";

import { useState } from "react";
import { ApiError, errorMessage } from "@/lib/api";
import { generateDraft, submitProposal, type ProposalResult } from "@/lib/proposals";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

export function ReplyAssistant({ caseId }: { caseId: string }) {
  const { session } = useSession();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [key, setKey] = useState<string | null>(null);
  const [proposal, setProposal] = useState<ProposalResult | null>(null);
  const canDraft = session?.permissions.includes("drafts.create") ?? false;
  const canPropose = session?.permissions.includes("proposals.create") ?? false;
  const length = Array.from(draft).length;

  function explain(err: unknown) {
    if (err instanceof ApiError && err.status === 409) return "This request conflicts with an earlier submission. Edit the draft to create a new request.";
    if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return "You cannot perform this action for this case.";
    if (err instanceof ApiError && err.status === 422) return "Check the draft and try again.";
    return errorMessage(err);
  }

  async function generate() {
    if (!session || busy) return;
    setBusy(true); setError("");
    try {
      const result = await generateDraft(caseId, session.csrf_token);
      setDraft(result.draft); setKey(null); setProposal(null);
    } catch (err) { setError(explain(err)); }
    finally { setBusy(false); }
  }

  async function submit() {
    if (!session || busy || !draft.trim() || length > 2000) return;
    const requestKey = key ?? crypto.randomUUID();
    setKey(requestKey); setBusy(true); setError("");
    try { setProposal(await submitProposal(caseId, draft, session.csrf_token, requestKey)); }
    catch (err) { setError(explain(err)); }
    finally { setBusy(false); }
  }

  return <Card className="data-panel detail-panel reply-assistant">
    <div className="panel-heading"><div><h2>AI reply assistant</h2><p>Simulation · no message is sent</p></div></div>
    {!canDraft ? <p>You do not have permission to generate drafts.</p> : <>
      <Button type="button" onClick={generate} disabled={busy}>{busy ? "Working…" : "Generate draft"}</Button>
      <label htmlFor="assistant-draft">Draft reply</label>
      <textarea id="assistant-draft" value={draft} onChange={(event) => { setDraft(event.target.value); setKey(null); setProposal(null); }} rows={8} aria-describedby="draft-count" />
      <p id="draft-count">{length} / 2,000 characters</p>
      <Button type="button" onClick={submit} disabled={busy || !canPropose || !draft.trim() || length > 2000}>Submit for review</Button>
      {!canPropose && <p>You do not have permission to submit proposals.</p>}
    </>}
    {error && <p role="alert">{error}</p>}
    {proposal && <div role="status"><p>Decision: {proposal.decision} · {proposal.reason}</p><p>Independent human review is required. This proposal is pending until {new Date(proposal.expires_at).toLocaleString()}.</p></div>}
  </Card>;
}
