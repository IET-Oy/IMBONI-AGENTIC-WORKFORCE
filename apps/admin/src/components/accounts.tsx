"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@ui/button";
import { Badge, Card, EmptyState, PageHeader } from "@ui/feedback";
import { SelectField, TextArea } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { Pagination } from "@ui/pagination";
import { QueryState } from "@ui/query-state";
import { SearchField } from "@ui/search-field";
import { formatDate } from "@ui/time";
import { useSave, type FormValues } from "@ui/use-save";
import { useUrlState } from "@ui/use-url-state";
import { accountsQuery, api, PLATFORM, unwrap, type Account } from "@/lib/api";
import { ACCOUNT_STATUS, known, toOptions, ZONE } from "@/lib/labels";

const PAGE_SIZE = 25;

export function Accounts() {
  const url = useUrlState();
  const [changing, setChanging] = useState<Account>();
  const [unlocking, setUnlocking] = useState<Account>();
  const status = known(url.get("status"), ACCOUNT_STATUS);
  const accounts = useQuery(accountsQuery({ q: url.get("q") || undefined, status, page: url.page, page_size: PAGE_SIZE }));
  return (
    <>
      <PageHeader title="Accounts" description="Everyone who can sign in to Imboni." />
      <div className="glass-plate mb-4 rounded-xl p-4 grid gap-3 sm:grid-cols-[2fr_1fr]">
        <SearchField label="Search by name or email" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        <SelectField label="Status" placeholder="Any status" options={toOptions(ACCOUNT_STATUS)} value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })} />
      </div>
      <Card>
        <QueryState query={accounts}>
          {(data) => data.items.length === 0 ? <EmptyState title="No accounts match" /> : (
            <>
              <ul className="divide-line divide-y">
                {data.items.map((account) => (
                  <li key={account.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1 basis-60">
                      <p className="font-medium wrap-break-word">{account.full_name || account.email}</p>
                      <p className="text-muted wrap-break-word">
                        {account.full_name && `${account.email} · `}{account.company_count} {account.company_count === 1 ? "company" : "companies"} · since {formatDate(account.created_at, ZONE)}
                      </p>
                    </div>
                    {account.is_staff && <Badge>Administrator</Badge>}
                    <Badge tone={ACCOUNT_STATUS[account.status].tone}>{ACCOUNT_STATUS[account.status].label}</Badge>
                    {account.has_two_step && <Button variant="quiet" aria-label={`Lost phone… ${account.email}`} onClick={() => setUnlocking(account)}>Lost phone…</Button>}
                    {!account.is_staff && (
                      <Button variant="quiet" aria-label={`${account.status === "active" ? "Suspend" : "Reactivate"} ${account.email}`} onClick={() => setChanging(account)}>
                        {account.status === "active" ? "Suspend" : "Reactivate"}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
              <Pagination page={url.page} pageSize={PAGE_SIZE} total={data.total} onChange={(page) => url.set({ page })} />
            </>
          )}
        </QueryState>
      </Card>
      {unlocking && <LostPhoneDialog account={unlocking} onClose={() => setUnlocking(undefined)} />}
      {changing && <StatusDialog account={changing} onClose={() => setChanging(undefined)} />}
    </>
  );
}

function LostPhoneDialog({ account, onClose }: { account: Account; onClose: () => void }) {
  const save = useSave({
    save: (values: FormValues) => unwrap(api.POST("/v1/accounts/{account_id}/remove-second-step", {
      params: { path: { account_id: account.id } }, body: { reason: values.text("reason") },
    })),
    message: `The second step of ${account.email} was removed`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title="Remove the second step?" submit="Remove" tone="danger" saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm wrap-break-word"><strong>First make sure that it is really them</strong>, for example by calling a number you already know. After this, the password alone opens {account.email}, and they are signed out everywhere.</p>
      <TextArea label="Reason" name="reason" minLength={3} maxLength={500} hint="Kept in the platform audit log. Say how you checked who they are." required />
    </FormDialog>
  );
}

function StatusDialog({ account, onClose }: { account: Account; onClose: () => void }) {
  const suspend = account.status === "active";
  const save = useSave({
    save: (values: FormValues) => unwrap(api.PUT("/v1/accounts/{account_id}/status", {
      params: { path: { account_id: account.id } }, body: { status: suspend ? "suspended" : "active", reason: values.text("reason") },
    })),
    message: `${account.email} was ${suspend ? "suspended" : "reactivated"}`,
    refresh: PLATFORM,
    onDone: onClose,
  });
  return (
    <FormDialog title={`${suspend ? "Suspend" : "Reactivate"} this account?`} submit={suspend ? "Suspend" : "Reactivate"} tone={suspend ? "danger" : undefined} saving={save} onSubmit={(values) => save.mutate(values)} onClose={onClose}>
      <p className="text-sm wrap-break-word">{account.email} {suspend ? "will lose access to every company immediately." : "will be able to use Imboni again."}</p>
      <TextArea label="Reason" name="reason" minLength={3} maxLength={500} hint="Kept in the platform audit log." required />
    </FormDialog>
  );
}
