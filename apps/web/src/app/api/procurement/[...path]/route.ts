import { NextRequest } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { readRequestBody, RequestBodyTooLarge } from "@/lib/request-body";

// Research runs on Render; this gateway streams persisted events and supports reconnects.
export const maxDuration = 300;

async function forward(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  if (path[0] !== "api" || path[1] !== "v1" || path.some(p => p === "." || p === ".." || /[\\/]/.test(p))) {
    return Response.json({ detail: "Unknown API route" }, { status: 404 });
  }
  const mutating = !["GET", "HEAD"].includes(request.method);
  // Route handlers may use an internal origin; compare to the public Host instead.
  const expectedOrigin = process.env.APP_ORIGIN || `${request.nextUrl.protocol}//${request.headers.get("host") || request.nextUrl.host}`;
  let sameOrigin = false;
  try { sameOrigin = new URL(request.headers.get("origin") || "").origin === new URL(expectedOrigin).origin; } catch { /* Missing origins cannot mutate cookie-authenticated data. */ }
  if (mutating && !sameOrigin) {
    return Response.json({ detail: "Cross-site request rejected" }, { status: 403 });
  }
  const publicRead = !mutating && ["api/v1/health", "api/v1/benchmarks/demo"].includes(path.join("/"));
  if ((path.join("/") === "api/v1/suppliers/local" || path.join("/") === "api/v1/suppliers/local/details") && request.headers.get("x-sourcepilot-credit-consent") !== "true") {
    return Response.json({ detail: "Confirm the credit cost before local supplier discovery" }, { status: 403 });
  }
  if (/^api\/v1\/projects\/[^/]+\/plans\/[^/]+\/screenshots$/.test(path.join("/")) && request.headers.get("x-sourcepilot-credit-consent") !== "true") {
    return Response.json({ detail: "Confirm the credit cost before capturing visual proofs" }, { status: 403 });
  }
  // Private GET utilities can spend credits too; reject cross-site browser navigation.
  if (!publicRead && (request.headers.get("sec-fetch-site") === "cross-site" || (request.headers.has("origin") && !sameOrigin))) {
    return Response.json({ detail: "Cross-site request rejected" }, { status: 403 });
  }
  let token: string | undefined;
  if (!publicRead) {
    try {
      const supabase = await createClient();
      const { data: user, error } = await supabase.auth.getUser();
      if (error || !user.user || user.user.is_anonymous) return Response.json({ detail: "Sign in to continue" }, { status: 401 });
      const { data } = await supabase.auth.getSession();
      token = data.session?.access_token;
      if (!token) return Response.json({ detail: "Your session expired" }, { status: 401 });
    } catch { return Response.json({ detail: "Login service unavailable. Try again." }, { status: 503 }); }
  }
  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const cursor = request.headers.get("last-event-id");
  if (cursor) headers.set("Last-Event-ID", cursor);
  let body: ArrayBuffer | undefined;
  if (mutating) {
    // Leave headroom below Vercel's default 4.5 MB request cap, including multipart fields.
    const limit = 4_400_000;
    if (Number(request.headers.get("content-length")) > limit) return Response.json({ detail: "Upload too large" }, { status: 413 });
    try { body = await readRequestBody(request.body, limit); }
    catch (error) {
      return error instanceof RequestBodyTooLarge
        ? Response.json({ detail: "Upload too large" }, { status: 413 })
        : Response.json({ detail: "Upload interrupted. Select the file and try again." }, { status: 400 });
    }
  }
  try {
    const configuredBase = process.env.API_INTERNAL_URL;
    if (!configuredBase && process.env.NODE_ENV === "production") {
      return Response.json({ detail: "Procurement API is not configured." }, { status: 503 });
    }
    const base = (configuredBase || "http://127.0.0.1:8000").replace(/\/$/, "");
    const target = new URL(`${base}/${path.map(encodeURIComponent).join("/")}`);
    target.search = request.nextUrl.search;
    const upstream = await fetch(target, { method: request.method, headers, body, cache: "no-store", signal: request.signal, redirect: "error" });
    const resultHeaders = new Headers({ "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" });
    for (const name of ["content-type", "content-disposition", "x-credits-consumed", "x-request-id"]) {
      const value = upstream.headers.get(name); if (value) resultHeaders.set(name, value);
    }
    if (upstream.headers.get("content-type")?.includes("text/event-stream")) resultHeaders.set("X-Accel-Buffering", "no");
    return new Response(upstream.body, { status: upstream.status, headers: resultHeaders });
  } catch { return Response.json({ detail: "Procurement API unavailable. Try again." }, { status: 503 }); }
}

export { forward as GET, forward as POST, forward as PUT, forward as PATCH, forward as DELETE, forward as HEAD };
