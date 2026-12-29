import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ErrorState, Loading } from "./feedback";

/** One place for the loading and error states. A failed refresh never shows old data as current. */
export function QueryState<T>({ query, children }: { query: UseQueryResult<T, Error>; children: (data: T) => ReactNode }) {
  if (query.error) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  if (query.data === undefined) return <Loading />;
  return <div aria-busy={query.isPlaceholderData || undefined}>{children(query.data)}</div>;
}
