/** An API failure in the shape of RFC 9457 problem details (docs/API.md). */
export type Problem = {
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  request_id?: string;
  [key: string]: unknown;
};

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly requestId: string | undefined;
  readonly body: Problem;

  constructor(status: number, code: string, detail: string, body: Problem = {}) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.requestId = body.request_id;
    this.body = body;
  }
}

const FALLBACK: Record<number, string> = {
  0: "Can't reach the server. Check your connection and try again.",
  401: "Your session ended. Sign in again.",
  403: "You don't have access to this.",
  404: "Not found.",
  429: "Too many requests. Wait a moment and try again.",
};

/** Turns any non-2xx response into an ApiError, whatever its body. */
export async function toApiError(res: Response): Promise<ApiError> {
  let body: Problem = {};
  if ((res.headers.get("content-type") ?? "").includes("json")) {
    try {
      body = (await res.json()) as Problem;
    } catch {
      body = {};
    }
  }
  const detail =
    body.detail ?? FALLBACK[res.status] ?? body.title ?? `The server answered ${res.status}.`;
  return new ApiError(res.status, body.code ?? `http_${res.status}`, detail, body);
}

export function networkError(): ApiError {
  return new ApiError(0, "network", FALLBACK[0]);
}
