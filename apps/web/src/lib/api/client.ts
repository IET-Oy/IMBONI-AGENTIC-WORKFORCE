import createClient, { type Middleware } from "openapi-fetch";
import { env } from "@/lib/env";
import { supabase } from "@/lib/supabase/browser";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Me = Schemas["Me"];
export type Workspace = Schemas["WorkspaceDetail"];
export type Member = Schemas["Member"];
export type Invitation = Schemas["Invitation"];
export type CreatedInvitation = Schemas["CreatedInvitation"];
export type AuditEntry = Schemas["AuditEntry"];
export type Role = Schemas["Role"];
export type Permission = Schemas["Permission"];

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

export const api = createClient<paths>({ baseUrl: env.apiUrl });
api.use(withToken);

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Turn a failed response into an exception, so it can never be shown as success. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok) return data as T;
  const detail = (error as { error?: { code?: string; message?: string } } | undefined)?.error;
  throw new ApiError(
    detail?.message ?? "Something went wrong. Try again.",
    detail?.code ?? "unknown",
    response.status,
  );
}
