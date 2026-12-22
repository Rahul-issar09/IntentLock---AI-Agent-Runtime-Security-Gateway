"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ClipboardCheck, Clock3, ShieldCheck } from "lucide-react";
import { Workspace } from "@/components/workspace";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ApiError, errorMessage } from "@/lib/api";
import { decideReview, reviewDetail, reviewQueue, type ReviewDetail, type ReviewPage } from "@/lib/reviews";

function ReviewWorkspace() {
  const {session} = useSession();
  const [page, setPage] = useState<ReviewPage | null>(null);
  const [detail, setDetail] = useState<ReviewDetail | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [cursor, setCursor] = useState<string | undefined>();
  const [history, setHistory] = useState<(string | undefined)[]>([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [action, setAction] = useState<"approve" | "reject" | null>(null);
  const [remaining, setRemaining] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const inFlight = useRef(false);
  const requestKey = useRef<{signature:string;key:string} | null>(null);
  const canRead = !!session?.roles.includes("REVIEWER") && !!session?.permissions.includes("reviews.read");

  const load = useCallback(async () => {
    if (!canRead) { setLoading(false); return; }
    setLoading(true); setError("");
    try { setPage(await reviewQueue(cursor)); }
    catch (err) { setPage(null); setError(errorMessage(err)); }
    finally { setLoading(false); }
  }, [canRead,cursor]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!selected) { setDetail(null); return; }
    let active = true; setDetailLoading(true); setDetail(null); setError("");
    reviewDetail(selected).then(value => { if(active) { setDetail(value); setRemaining(value.seconds_remaining); } })
      .catch(err => { if(active) setError(err instanceof ApiError && (err.status === 403 || err.status === 404) ? "This review is unavailable." : errorMessage(err)); })
      .finally(() => { if(active) setDetailLoading(false); });
    return () => { active = false; };
  }, [selected]);
  useEffect(() => {
    if (!detail) return;
    const started = performance.now();
    const tick = () => setRemaining(Math.max(0, detail.seconds_remaining - Math.floor((performance.now() - started) / 1000)));
    tick(); const timer = window.setInterval(tick,1000); return () => window.clearInterval(timer);
  }, [detail]);

  function openConfirmation(next: "approve" | "reject") {
    if (inFlight.current || !detail || remaining <= 0) return;
    setAction(next); dialog.current?.showModal();
  }
  async function confirmDecision() {
    if (!action || !detail || !session || inFlight.current || remaining <= 0) return;
    inFlight.current = true; setBusy(true); setError(""); setMessage("");
    const signature = `${detail.proposal_id}:${detail.version}:${action}`;
    if (requestKey.current?.signature !== signature) requestKey.current = {signature,key:crypto.randomUUID()};
    try {
      const result = await decideReview(detail.proposal_id,action,detail.version,session.csrf_token,requestKey.current.key);
      dialog.current?.close(); setAction(null);
      setMessage(result.status === "APPROVED" ? "Approved. No message was sent." : "Rejected. No message was sent.");
      setDetail({...detail,status:result.status,version:result.version,seconds_remaining:0});
      await load();
    } catch (err) {
      dialog.current?.close(); setAction(null);
      setError(err instanceof ApiError && err.status === 410 ? "This proposal has expired." : err instanceof ApiError && err.status === 409 ? "This proposal changed or was already decided. Refresh the queue." : err instanceof ApiError && (err.status === 403 || err.status === 404) ? "You cannot review this proposal." : errorMessage(err));
      if (err instanceof ApiError && (err.status === 410 || err.status === 409)) { setSelected(null); await load(); }
    } finally { inFlight.current = false; setBusy(false); }
  }
  const canApprove = !!session?.permissions.includes("reviews.approve");
  const canReject = !!session?.permissions.includes("reviews.reject");
  return <>
    <div className="page-heading"><div><p className="eyebrow">WORKSPACE / REVIEWS</p><h1>Review queue</h1><p>Independent decisions for proposed replies. Approval does not send a message.</p></div></div>
    {!canRead ? <Card className="empty-panel"><ShieldCheck size={22}/><h2>Review access unavailable</h2><p>Your current membership does not have reviewer access.</p></Card> : <>
      {error && <div className="form-error" role="alert">{error}</div>}
      {message && <div className="review-success" role="status">{message}</div>}
      <div className={`review-layout ${selected ? "has-selection" : ""}`}>
        <Card className="data-panel review-queue"><div className="panel-heading"><div><h2>Pending approvals</h2><p>{loading ? "Loading…" : page ? `${page.pending_count} awaiting review` : "Count unavailable"}</p></div><ClipboardCheck size={18}/></div>
          {loading ? <p role="status">Loading reviews…</p> : !page ? <p className="empty-copy">The review queue could not be loaded.</p> : !page.items.length ? <p className="empty-copy">No pending reviews in this scope.</p> : <div className="case-list">{page.items.map(item => <button type="button" disabled={busy} className={`review-row ${selected === item.proposal_id ? "selected" : ""}`} key={item.proposal_id} onClick={() => {setSelected(item.proposal_id); setMessage("");}}><strong>{item.case_reference}</strong><span>{item.requester}</span><small>Pending review</small></button>)}</div>}
          <div className="review-pagination"><Button variant="outline" disabled={!history.length || loading || busy} onClick={() => {const previous=history.at(-1);setHistory(history.slice(0,-1));setCursor(previous);}}>Previous</Button><Button variant="outline" disabled={!page?.next_cursor || loading || busy} onClick={() => {if(page?.next_cursor){setHistory([...history,cursor]);setCursor(page.next_cursor);}}}>Next</Button></div>
        </Card>
        <Card className="data-panel review-detail">{selected && <button className="review-mobile-back" type="button" disabled={busy} onClick={() => setSelected(null)}>← Back to queue</button>}{detailLoading ? <p role="status">Loading proposal…</p> : !detail ? <div className="empty-panel"><ClipboardCheck size={22}/><h2>{selected ? "Proposal unavailable" : "Select a proposal"}</h2><p>{selected ? "The proposal could not be loaded." : "Review the destination and exact draft before deciding."}</p></div> : <>
          <div className="panel-heading"><div><p className="eyebrow">PROPOSAL / {detail.case_reference}</p><h2>Review proposed reply</h2><p>Requested by {detail.requester} · Agent {detail.agent}</p></div><span className={`review-status ${detail.status.toLowerCase()}`}>{detail.status === "PENDING" && remaining <= 0 ? "EXPIRED" : detail.status}</span></div>
          <div className="review-expiry"><Clock3 size={16}/> {detail.status === "PENDING" ? remaining > 0 ? `Expires in ${Math.floor(remaining / 60)}m ${String(remaining % 60).padStart(2,"0")}s` : "Review has expired" : `Decision status: ${detail.status}`} <span>· Server deadline {new Date(detail.expires_at).toLocaleString()}</span></div>
          <dl className="review-facts"><div><dt>Destination</dt><dd>{detail.destination}</dd></div><div><dt>Policy revision</dt><dd>{detail.policy_revision}</dd></div><div><dt>Created</dt><dd>{new Date(detail.created_at).toLocaleString()}</dd></div></dl>
          <h3>Exact proposed message</h3><div className="review-draft">{detail.draft}</div><p className="review-explanation">{detail.explanation}</p>
          {detail.status === "PENDING" && <div className="review-actions"><Button variant="outline" disabled={!canReject || busy || remaining <= 0} onClick={() => openConfirmation("reject")}>Reject</Button><Button disabled={!canApprove || busy || remaining <= 0} onClick={() => openConfirmation("approve")}>Approve</Button></div>}
        </>}</Card>
      </div>
    </>}
    <dialog ref={dialog} className="review-dialog" aria-labelledby="review-confirm-title" onCancel={event => {if(inFlight.current) event.preventDefault();}} onClose={() => setAction(null)}><h2 id="review-confirm-title">Confirm {action === "approve" ? "approval" : "rejection"}</h2><p>{action === "approve" ? "Approve this exact proposal for the displayed destination? Approval does not send a message." : "Reject this exact proposal? No message will be sent."}</p><div className="review-actions"><Button variant="outline" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</Button><Button disabled={busy || remaining <= 0} onClick={() => void confirmDecision()}>{busy ? "Recording…" : action === "approve" ? "Confirm approval" : "Confirm rejection"}</Button></div></dialog>
  </>;
}

export default function ReviewsPage() { return <Workspace><ReviewWorkspace/></Workspace>; }
