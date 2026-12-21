export type ApiHealth = { ok: boolean; db: "ok" | "error" | "unknown" };

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** Reads the API readiness probe. Never throws: an unreachable API is a state, not a crash. */
export async function getApiHealth(
  fetchImpl: FetchLike = fetch,
  origin: string | undefined = process.env.API_ORIGIN,
): Promise<ApiHealth> {
  if (!origin) return { ok: false, db: "unknown" };
  try {
    const res = await fetchImpl(`${origin}/api/v1/health/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    const body = (await res.json()) as { db?: string };
    const db = body.db === "ok" || body.db === "error" ? body.db : "unknown";
    return { ok: res.ok && db === "ok", db };
  } catch {
    return { ok: false, db: "unknown" };
  }
}
