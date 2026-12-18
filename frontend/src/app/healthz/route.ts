/**
 * GET /healthz: liveness/readiness probe for Kubernetes (V54).
 *
 * Answers without a session (the middleware matcher skips it) and without
 * calling the backend, so a backend restart doesn't take the frontend's pods
 * out of service too. It only says the Next.js server is up.
 */

export const dynamic = "force-dynamic";

export function GET() {
  return Response.json({ status: "ok" }, { headers: { "Cache-Control": "no-store" } });
}
