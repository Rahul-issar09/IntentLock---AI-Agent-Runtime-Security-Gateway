import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { api, ApiError, errorMessage } from "../src/lib/api.ts";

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
