import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { api, ApiError, errorMessage } from "../src/lib/api.ts";
import { generateDraft, submitProposal } from "../src/lib/proposals.ts";
import { decideReview, reviewQueue } from "../src/lib/reviews.ts";

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; delete (globalThis as {window?: unknown}).window; });

test("login is sent to the same-origin session API", async () => {
  globalThis.fetch = async (input, init) => {
    assert.equal(input, "/api/v1/session");
    assert.equal(init?.method, "POST");
    assert.equal(init?.credentials, "same-origin");
    assert.equal(init?.cache, "no-store");
    assert.deepEqual(JSON.parse(String(init?.body)), { login: "fictional", password: "synthetic", tenant: "north" });
    return Response.json({ tenant: "north" });
  };
  assert.deepEqual(await api("/session", { method:"POST", body:JSON.stringify({login:"fictional",password:"synthetic",tenant:"north"}) }), { tenant:"north" });
});

test("logout forwards the session-bound CSRF header", async () => {
  globalThis.fetch = async (input, init) => {
    assert.equal(input, "/api/v1/session");
    assert.equal(init?.method, "DELETE");
    assert.equal(new Headers(init?.headers).get("X-CSRF-Token"), "synthetic-csrf");
    return Response.json({status:"signed_out"});
  };
  assert.deepEqual(await api("/session", { method:"DELETE", headers:{"X-CSRF-Token":"synthetic-csrf"} }), {status:"signed_out"});
});

test("protected 401 announces session expiration without exposing response text", async () => {
  const target=new EventTarget(); let expired=false;
  Object.defineProperty(globalThis,"window",{value:target,configurable:true});
  target.addEventListener("intentlock:session-expired",()=>{expired=true});
  globalThis.fetch = async () => new Response("PRIVATE_TEST_42",{status:401});
  await assert.rejects(api("/cases"), (err:unknown) => err instanceof ApiError && err.status===401 && !err.message.includes("PRIVATE_TEST_42"));
  assert.equal(expired,true);
});

test("unavailable network and rate limits produce safe errors", async () => {
  globalThis.fetch = async () => { throw new Error("sensitive details"); };
  await assert.rejects(api("/cases"), (err:unknown) => err instanceof ApiError && err.status===0 && !errorMessage(err).includes("sensitive"));
  globalThis.fetch = async () => new Response("",{status:429,headers:{"Retry-After":"30"}});
  await assert.rejects(api("/session", {method:"POST"}), (err:unknown) => err instanceof ApiError && err.status===429 && err.retryAfter==="30");
});

test("draft and proposal requests contain only authorized client fields", async () => {
  const calls: { path: string; headers: Headers; body: unknown }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ path: String(input), headers: new Headers(init?.headers), body: JSON.parse(String(init?.body)) });
    return String(input).endsWith("/drafts")
      ? Response.json({draft:"Synthetic",provider:"simulation"})
      : Response.json({proposal_id:"opaque-id",decision:"REVIEW",reason:"REVIEW_REQUIRED",status:"PENDING",expires_at:"2026-12-22T00:05:00Z"});
  };
  await generateDraft("case-id", "csrf-token");
  await submitProposal("case-id", "Bonjour ☕", "csrf-token", "request-id");
  assert.equal(calls[0].path, "/api/v1/drafts");
  assert.deepEqual(calls[0].body, {case_id:"case-id",task:"draft_reply"});
  assert.equal(calls[0].headers.get("x-csrf-token"), "csrf-token");
  assert.equal(calls[1].path, "/api/v1/proposals");
  assert.deepEqual(calls[1].body, {case_id:"case-id",draft:"Bonjour ☕"});
  assert.equal(calls[1].headers.get("idempotency-key"), "request-id");
  assert.equal(calls[1].headers.get("x-csrf-token"), "csrf-token");
});

test("malformed proposal responses cannot be shown as pending review", async () => {
  globalThis.fetch = async () => Response.json({proposal_id:"opaque-id",decision:"ALLOW",reason:"REVIEW_REQUIRED",status:"PENDING",expires_at:"2026-12-22T00:05:00Z"});
  await assert.rejects(submitProposal("case-id", "Hello", "csrf", "request-id"), /Invalid proposal response/);
});

test("review decisions send only the decision, expected version, CSRF and retry key", async () => {
  globalThis.fetch = async (input, init) => {
    assert.equal(input,"/api/v1/reviews/proposal-id/decision");
    assert.deepEqual(JSON.parse(String(init?.body)),{decision:"approve",expected_version:1});
    assert.equal(new Headers(init?.headers).get("x-csrf-token"),"synthetic-csrf");
    assert.equal(new Headers(init?.headers).get("idempotency-key"),"review-key");
    return Response.json({proposal_id:"proposal-id",decision:"approve",status:"APPROVED",version:2,decided_at:"2026-12-22T00:00:00Z"});
  };
  assert.equal((await decideReview("proposal-id","approve",1,"synthetic-csrf","review-key")).status,"APPROVED");
});

test("review client rejects mismatched decision responses and uses bounded queue requests", async () => {
  globalThis.fetch = async input => {
    if (String(input).startsWith("/api/v1/reviews?")) {
      assert.match(String(input),/limit=25/);
      return Response.json({items:[],next_cursor:null,pending_count:0});
    }
    return Response.json({proposal_id:"proposal-id",decision:"approve",status:"REJECTED",version:2,decided_at:"2026-12-22T00:00:00Z"});
  };
  assert.equal((await reviewQueue()).pending_count,0);
  await assert.rejects(decideReview("proposal-id","approve",1,"csrf","key"),/Invalid review response/);
});
