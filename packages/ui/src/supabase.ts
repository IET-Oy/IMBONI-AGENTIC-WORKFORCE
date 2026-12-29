import { createBrowserClient } from "@supabase/ssr";
import { env } from "./env";

/** Used for sign-in only. Business data always goes through the API. */
export const supabase = () => 
  createBrowserClient(env.supabaseUrl, env.supabaseKey, { cookieOptions: env.cookieOptions });
