import { ApiError, networkError, toApiError } from "./problem";

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function csrfToken(): string | undefined {
  const match = document.cookie.match(/(?:^|;\s*)helix_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : undefined;
}

type Init = RequestInit & { json?: unknown };

/** Browser call to the same-origin API: CSRF on writes, problem details as ApiError. */
export async function api<T>(path: string, init: Init = {}): Promise<T> {
  const { json, ...rest } = init;
  const method = (rest.method ?? "GET").toUpperCase();
  const headers = new Headers(rest.headers);
  if (json !== undefined) headers.set("content-type", "application/json");
  const token = UNSAFE.has(method) ? csrfToken() : undefined;
  if (token) headers.set("X-CSRF-Token", token);
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      ...rest,
      method,
      headers,
      credentials: "same-origin",
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw networkError();
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export { ApiError };
