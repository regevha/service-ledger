// Not set: the local backend. Set to an empty string: the same address the page
// came from (the deployed image serves the built page and the API together).
const CONFIGURED_API_BASE = import.meta.env.VITE_API_BASE_URL as string | undefined;
export const API_BASE = CONFIGURED_API_BASE === undefined ? 'http://localhost:8000' : CONFIGURED_API_BASE.replace(/\/+$/, '');

// ---------- Fetch plumbing ----------

export class ApiError extends Error {
  status: number;
  /** Set when an upload is refused because the exact file is already on file under a read report. */
  existingReportId?: string;
  constructor(status: number, message: string, existingReportId?: string) {
    super(message);
    this.status = status;
    this.existingReportId = existingReportId;
    this.name = 'ApiError';
  }
}

/** Shared status and error handling for JSON and file responses. */
export async function apiRequest(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: init?.body instanceof FormData ? init.headers : { 'Content-Type': 'application/json', ...init?.headers },
    });
  } catch {
    // The backend hardening work (classification.py/extraction.py) added
    // ClassificationError/ExtractionError for the API's own failures — this
    // catches the layer below that: the request never reached the backend
    // at all (server not running, wrong VITE_API_BASE_URL, CORS/network).
    throw new ApiError(0, `Could not reach the backend at ${API_BASE || 'this address'}. Is it running (uvicorn app.main:app), and is VITE_API_BASE_URL correct?`);
  }

  if (!response.ok) {
    // statusText is empty over HTTP/2, so it can't be the only fallback.
    let detail = response.statusText || `Request failed (${response.status})`;
    let existingReportId: string | undefined;
    let apiAnswered = false;
    try {
      const body = await response.json();
      apiAnswered = true;
      if (typeof body?.existing_report_id === 'string') existingReportId = body.existing_report_id;
      if (typeof body?.detail === 'string') {
        detail = body.detail;
      } else if (Array.isArray(body?.detail) && body.detail.length > 0) {
        // FastAPI's request-validation 422s send `detail` as a list of
        // {loc, msg, ...} entries, not a string — e.g. the template editor
        // saving an enum field with no options, or two fields with the same
        // name. Ignoring the list left the user with a bare "Unprocessable
        // Content" instead of the reason. Pydantic prefixes errors raised
        // from a validator with "Value error, "; drop it so the message
        // reads as written in schemas.py.
        detail = body.detail
          .map((d: { msg?: unknown }) => (typeof d?.msg === 'string' ? d.msg.replace(/^Value error, /, '') : null))
          .filter(Boolean)
          .join('; ') || detail;
      }
    } catch {
      // non-JSON error body — keep the fallback above
    }
    // A stopped backend never reaches the API: the host in front of it (the container app's ingress, a
    // proxy) answers for it, with 502/503/504 or a 404 whose body is not the API's JSON. Report that as
    // "could not reach", not as a bare "Request failed (404)" (and with status 0, so screens do not treat
    // it as "this item does not exist"). A real API 404 has a JSON body and is left alone.
    if ([502, 503, 504].includes(response.status) || (response.status === 404 && !apiAnswered)) {
      throw new ApiError(0, `Could not reach the backend at ${API_BASE || 'this address'}. Is it running?`);
    }
    throw new ApiError(response.status, detail, existingReportId);
  }

  return response;
}

/** Like apiFetch, but also gives back the response headers (a paged list's X-Total-Count). */
export async function apiFetchWithHeaders<T>(path: string, init?: RequestInit): Promise<{ data: T; headers: Headers }> {
  const response = await apiRequest(path, init);
  if (response.status === 204) return { data: undefined as T, headers: response.headers };
  return { data: (await response.json()) as T, headers: response.headers };
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  return (await apiFetchWithHeaders<T>(path, init)).data;
}
