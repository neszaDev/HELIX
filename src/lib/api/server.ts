import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { toApiError } from "./problem";

/**
 * Server-component read from the API with the visitor's cookies. Request-time work: call it
 * inside <Suspense>. Server fetches can't use the browser's /api rewrite, so this goes straight
 * to API_ORIGIN.
 */
export async function serverApi<T>(path: string): Promise<T> {
  const jar = await cookies();
  const res = await fetch(`${process.env.API_ORIGIN}/api/v1${path}`, {
    headers: { cookie: jar.toString(), accept: "application/json" },
    cache: "no-store",
  });
  if (res.status === 401) redirect("/login");
  if (!res.ok) throw await toApiError(res);
  return (await res.json()) as T;
}
