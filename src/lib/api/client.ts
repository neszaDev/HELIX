import { ApiError, networkError, toApiError } from "./problem";

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function csrfToken(): string | undefined {
  const match = document.cookie.match(/(?:^|;\s*)helix_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : undefined;
}

type Init = RequestInit & { json?: unknown };

/** Same-origin fetch with CSRF on writes; a non-2xx becomes ApiError. */
async function send(path: string, init: Init): Promise<Response> {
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
  return res;
}

/** Browser call to the same-origin API: CSRF on writes, problem details as ApiError. */
export async function api<T>(path: string, init: Init = {}): Promise<T> {
  const res = await send(path, init);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** POST (GET when `json` is null) that answers text/event-stream; returns the body for parseSSE. */
export async function apiStream(path: string, json: unknown, signal?: AbortSignal): Promise<ReadableStream<Uint8Array>> {
  const init = json === null ? { method: "GET" } : { method: "POST", json };
  const res = await send(path, { ...init, signal, headers: { Accept: "text/event-stream" } });
  if (!res.body) throw new ApiError(res.status, "empty_stream", "The server sent no stream.");
  return res.body;
}

export { ApiError };
