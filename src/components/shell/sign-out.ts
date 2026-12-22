import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

/** Ends the session. Null means signed out; otherwise the reason it failed (the session may still be live). */
export async function signOut(): Promise<string | null> {
  try {
    await api("/auth/logout", { method: "POST" });
    return null;
  } catch (err) {
    const e = err instanceof ApiError ? err : networkError();
    return e.status === 401 ? null : e.detail; // 401: the session had already ended
  }
}
