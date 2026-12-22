"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowLeft, FileText } from "lucide-react";
import { api, ApiError, errorMessage, type Case } from "@/lib/api";
import { Workspace } from "@/components/workspace";
import { Card } from "@/components/ui/card";
import { StatusBadge } from "@/components/status";
import { ReplyAssistant } from "@/components/reply-assistant";
function Detail(){ const {id}=useParams<{id:string}>(); const [item,setItem]=useState<Case | null>(null); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
 useEffect(()=>{let active=true;setLoading(true);api<Case>(`/cases/${encodeURIComponent(id)}`).then(data=>{if(active)setItem(data)}).catch(err=>{if(active)setError(err instanceof ApiError && (err.status===403 || err.status===404 || err.status===422) ? "This case is unavailable." : errorMessage(err))}).finally(()=>{if(active)setLoading(false)});return ()=>{active=false}},[id]);
 return <><Link href="/cases" className="back-link"><ArrowLeft size={16}/> Back to cases</Link>{loading ? <Card className="data-panel detail-panel"><div className="skeleton-lines" aria-label="Loading case"><i/><i/><i/></div></Card> : error || !item ? <Card className="data-panel detail-panel"><h1>Case unavailable</h1><p>{error || "This case is unavailable."}</p></Card> : <><div className="page-heading detail-heading"><div><p className="eyebrow">CASE / {item.reference}</p><h1>{item.title}</h1><p>Public case information</p></div><div className="detail-badges"><StatusBadge value={item.priority}/><StatusBadge value={item.status}/></div></div><div className="detail-grid"><Card className="data-panel detail-panel"><div className="panel-heading"><div><h2>Case description</h2><p>Visible to your current membership</p></div><FileText size={18}/></div><p className="case-description">{item.public_description}</p></Card><Card className="data-panel detail-panel"><div className="panel-heading"><div><h2>Case details</h2><p>Current record</p></div></div><dl className="detail-list"><div><dt>Reference</dt><dd>{item.reference}</dd></div><div><dt>Status</dt><dd><StatusBadge value={item.status}/></dd></div><div><dt>Priority</dt><dd><StatusBadge value={item.priority}/></dd></div><div><dt>Version</dt><dd>{item.version}</dd></div></dl></Card></div><ReplyAssistant key={id} caseId={id}/></>}</>; }
export default function CaseDetail(){return <Workspace><Detail/></Workspace>}
