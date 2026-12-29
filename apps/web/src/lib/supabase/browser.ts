import { createBrowserClient } from "@supabase/ssr";
import { env } from "@/lib/env";

/** Used for sign-in only. Business data always goes through the API. */
export const supabase = () => createBrowserClient(env.supabaseUrl, env.supabaseKey);
