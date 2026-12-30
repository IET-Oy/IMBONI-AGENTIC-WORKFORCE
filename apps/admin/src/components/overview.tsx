"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Building2, CircleOff, CirclePause, Sparkles, UserRoundX, UsersRound } from "lucide-react";
import { Tile } from "@ui/meter";
import { Badge, Card, EmptyState, Notice, PageHeader } from "@ui/feedback";
import { formatBytes } from "@ui/format";
import { QueryState } from "@ui/query-state";
import { formatDateTime } from "@ui/time";
import { overviewQuery } from "@/lib/api";
import { words, ZONE } from "@/lib/labels";

const LATE_MS = 15 * 60_000; // the worker runs every 5 minutes

export function Overview() {
  const overview = useQuery({ ...overviewQuery(), refetchInterval: 60_000 });
  return (
    <>
      <PageHeader title="Overview" description={overview.data && `Updated ${formatDateTime(overview.data.as_of, ZONE)}`} />
      <QueryState query={overview}>
        {(data) => {
          const tiles = [
            ["Active companies", data.companies_active, "/companies?status=active", Building2],
            ["New in 30 days", data.companies_new_30_days, "/companies", Sparkles],
            ["Suspended companies", data.companies_suspended, "/companies?status=suspended", CirclePause],
            ["Deactivated companies", data.companies_cancelled, "/companies?status=cancelled", CircleOff],
            ["Active accounts", data.accounts_active, "/accounts?status=active", UsersRound],
            ["Suspended accounts", data.accounts_suspended, "/accounts?status=suspended", UserRoundX],
          ] as const;
          const asOf = Date.parse(data.as_of);
          return (
            <>
              <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 md:gap-4">
                {tiles.map(([label, value, href, icon]) => (
                  <li key={label}>
                    <Link href={href} className="glass-card hover:border-control hover:bg-sunken transition-colors block h-full rounded-xl border p-4">
                      <Tile label={label} value={value} icon={icon} />
                    </Link>
                  </li>
                ))}
              </ul>
              {data.trials_ended > 0 && (
                <div className="mt-6">
                  <Notice tone="warn">
                    {data.trials_ended} {data.trials_ended === 1 ? "company has" : "companies have"} passed the end of a trial. Nothing happens automatically until billing is built.
                  </Notice>
                </div>
              )}
              <Card className="mt-6">
                <h2 className="px-4 pt-4 font-semibold">Platform health</h2>
                <p className="text-muted px-4 text-sm">Customers store {formatBytes(data.storage_bytes)} of documents.</p>
                {data.jobs.length === 0 ? (
                  <EmptyState title="The background worker hasn't run yet" />
                ) : (
                  <ul className="divide-line mt-3 divide-y">
                    {data.jobs.map((job) => {
                      const success = job.last_success_at ? Date.parse(job.last_success_at) : 0;
                      const failure = job.last_failure_at ? Date.parse(job.last_failure_at) : 0;
                      const failing = failure > success;
                      const late = asOf - success > LATE_MS;
                      return (
                        <li key={job.name} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                          <div className="min-w-0">
                            <p className="font-medium">{words(job.name)}</p>
                            <p className="text-muted wrap-break-word">
                              {success ? `Last success ${formatDateTime(job.last_success_at!, ZONE)}` : "Has never succeeded"}
                              {failing && job.last_error && `. Last error: ${job.last_error}`}
                            </p>
                          </div>
                          <Badge tone={failing ? "bad" : late ? "warn" : "good"}>{failing ? "Failing" : late ? "Not running" : "Working"}</Badge>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Card>
            </>
          );
        }}
      </QueryState>
    </>
  );
}
