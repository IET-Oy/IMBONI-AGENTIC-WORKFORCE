"use client";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ToastProvider } from "./toast";
import { ApiError } from "./api";
import { TwoStep } from "./two-step";

/** Wherever the API asks for a second step, that takes the place of the page. Then the page starts again. */
export function Providers({ children }: { children: ReactNode }) {
  const [asked, setAsked] = useState("");
  const [client] = useState(
    () => {
      const onError = (error: Error) => {
        if (error instanceof ApiError && error.code === "two_step_required") setAsked(error.message);
      };
      return new QueryClient({
        queryCache: new QueryCache({ onError }),
        mutationCache: new MutationCache({ onError }),
        defaultOptions: {
          queries: {
            staleTime: 15_000,
            // Only connection and server failures can succeed on another try.
            retry: (count, error) =>
              count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
          },
        },
      });
    },
  );
  return (
    <QueryClientProvider client={client}>
      <ToastProvider>{asked ? <TwoStep reason={asked} done={() => { client.clear(); setAsked(""); }} /> : children}</ToastProvider>
    </QueryClientProvider>
  );
}
