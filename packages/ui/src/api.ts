import createClient, { type Middleware } from "openapi-fetch";
import { env } from "./env";
import { supabase } from "./supabase";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
  ) {
    super(message);
  }
}

const withToken: Middleware = {
  async onRequest({ request }) {
    const { data } = await supabase().auth.getSession();
    if (data.session) request.headers.set("Authorization", `Bearer ${data.session.access_token}`);
    return request;
  },
  onError() {
    return new ApiError("Can't reach Imboni. Check your connection and try again.", "network", 0);
  },
};

export function createApi<Paths extends object>() {
  const api = createClient<Paths>({ baseUrl: env.apiUrl });
  api.use(withToken);
  return api;
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Turn a failed response into an exception, so it can never be shown as success. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok) return data as T;
  const detail = (error as { error?: { code?: string; message?: string } } | undefined)?.error;
  // With this, support can find what happened in the logs.
  const reference = response.status >= 500 ? response.headers.get("X-Request-ID") : null;
  throw new ApiError(
    (detail?.message ?? "Something went wrong. Try again.") + (reference ? ` Reference: ${reference}` : ""),
    detail?.code ?? "unknown",
    response.status,
  );
}
