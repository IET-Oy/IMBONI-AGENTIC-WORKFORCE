"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ArrowUpDown, Copy, UserPlus } from "lucide-react";
import { useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Badge, Card, EmptyState, ErrorState, Loading, Notice, PageHeader } from "@/components/ui/feedback";
import { SelectField, TextField } from "@/components/ui/field";
import { Pagination } from "@/components/ui/pagination";
import { SearchField } from "@/components/ui/search-field";
import { useToast } from "@/components/ui/toast";
import { api, unwrap, type CreatedInvitation, type Invitation, type Member, type Role } from "@/lib/api/client";
import { invitationsQuery, membersQuery, workspaceKey } from "@/lib/api/queries";
import { INVITABLE_ROLES, ROLE_ORDER, ROLES } from "@/lib/labels";
import { formatDate } from "@/lib/time";
import { useUrlState } from "@/lib/use-url-state";

const PAGE_SIZE = 20;
const SORTS = ["name", "-name", "role", "-role", "joined", "-joined"] as const;
const oneOf = <T extends string>(value: string, allowed: readonly T[]) => allowed.find((item) => item === value);
const roleOptions = (roles: readonly Role[]) => roles.map((value) => ({ value, label: ROLES[value].label }));
const cell = "px-4 py-3 text-left align-middle";

export function People() {
  const { can } = useWorkspace();
  const url = useUrlState();
  const [inviting, setInviting] = useState(false);
  const manage = can("members.manage");
  const showInvitations = manage && url.get("view") === "invitations";
  return (
    <>
      <PageHeader
        title="People"
        description="Who can use this workspace, and what they can do."
        action={manage && (
          <Button onClick={() => setInviting(true)}><UserPlus aria-hidden className="size-4" /> Invite someone</Button>
        )}
      />
      {manage && (
        <div role="group" aria-label="View" className="bg-sunken mb-4 inline-flex rounded-lg p-1">
          {[["", "Members"], ["invitations", "Invitations"]].map(([view, label]) => (
            <button
              key={label} type="button" aria-pressed={showInvitations === (view === "invitations")}
              onClick={() => url.set({ view, q: "", role: "", status: "", sort: "" })}
              className="text-muted aria-pressed:bg-surface aria-pressed:text-ink min-h-11 rounded-md px-4 text-sm font-semibold aria-pressed:shadow-sm"
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {showInvitations ? <Invitations /> : <Members />}
      {inviting && <InviteDialog onClose={() => setInviting(false)} />}
    </>
  );
}

function SortHeader({ field, label, sort, onSort, className = "" }: {
  field: string;
  label: string;
  sort: string;
  onSort: (sort: string) => void;
  className?: string;
}) {
  const direction = sort === field ? "ascending" : sort === `-${field}` ? "descending" : "none";
  const Icon = { ascending: ArrowUp, descending: ArrowDown, none: ArrowUpDown }[direction];
  return (
    <th scope="col" aria-sort={direction} className={`px-1 ${className}`}>
      <button
        type="button" onClick={() => onSort(direction === "ascending" ? `-${field}` : field)}
        className="hover:bg-sunken flex min-h-11 items-center gap-1.5 rounded-lg px-3 font-semibold"
      >
        {label} <Icon aria-hidden className="size-3.5" />
      </button>
    </th>
  );
}

function Members() {
  const { workspace, me, can } = useWorkspace();
  const url = useUrlState();
  const [managing, setManaging] = useState<Member>();
  const sort = oneOf(url.get("sort"), SORTS) ?? "name";
  const filters = {
    q: url.get("q") || undefined,
    role: oneOf(url.get("role"), ROLE_ORDER),
    status: oneOf(url.get("status"), ["active", "suspended"] as const),
  };
  const members = useQuery(membersQuery(workspace.id, { ...filters, sort, page: url.page, page_size: PAGE_SIZE }));

  return (
    <>
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-[2fr_1fr_1fr]">
        <div className="max-sm:col-span-2">
          <SearchField label="Search by name or email" value={url.get("q")} onSearch={(q) => url.set({ q })} />
        </div>
        <SelectField label="Role" placeholder="All roles" options={roleOptions(ROLE_ORDER)} value={filters.role ?? ""} onChange={(e) => url.set({ role: e.target.value })} />
        <SelectField
          label="Status" placeholder="Any status" value={filters.status ?? ""} onChange={(e) => url.set({ status: e.target.value })}
          options={[{ value: "active", label: "Active" }, { value: "suspended", label: "Suspended" }]}
        />
      </div>
      <Card>
        {members.error ? (
          <ErrorState error={members.error} retry={() => members.refetch()} />
        ) : !members.data ? (
          <Loading />
        ) : members.data.items.length === 0 ? (
          <EmptyState title="No one matches">Try a different search or filter.</EmptyState>
        ) : (
          <>
            <table className="w-full table-fixed text-sm" aria-busy={members.isPlaceholderData}>
              <caption className="sr-only">Members</caption>
              <thead className="border-line border-b">
                <tr>
                  <SortHeader sort={sort} onSort={(next) => url.set({ sort: next })} field="name" label="Name" />
                  <SortHeader sort={sort} onSort={(next) => url.set({ sort: next })} field="role" label="Role" className="w-28 sm:w-36" />
                  <SortHeader sort={sort} onSort={(next) => url.set({ sort: next })} field="joined" label="Joined" className="hidden w-40 md:table-cell" />
                  {can("members.manage") && <th scope="col" className="w-24 sm:w-28"><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-line divide-y">
                {members.data.items.map((member) => (
                  <tr key={member.id}>
                    <td className={cell}>
                      <p className="font-medium wrap-break-word">
                        {member.full_name || member.email} {member.user_id === me.id && <span className="text-muted font-normal">(you)</span>}
                      </p>
                      {member.full_name && <p className="text-muted wrap-break-word">{member.email}</p>}
                      {member.status === "suspended" && <Badge tone="bad">Suspended</Badge>}
                    </td>
                    <td className={cell}>{ROLES[member.role].label}</td>
                    <td className={`${cell} hidden md:table-cell`}>{formatDate(member.joined_at, workspace.timezone)}</td>
                    {can("members.manage") && (
                      <td className="px-2 text-right">
                        {(member.role !== "owner" || can("owners.manage")) && (
                          <Button variant="quiet" className="px-3!" onClick={() => setManaging(member)} aria-label={`Manage ${member.full_name || member.email}`}>
                            Manage
                          </Button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            <Pagination page={url.page} pageSize={PAGE_SIZE} total={members.data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </Card>
      {managing && <ManageDialog member={managing} onClose={() => setManaging(undefined)} />}
    </>
  );
}

function ManageDialog({ member, onClose }: { member: Member; onClose: () => void }) {
  const { workspace, me, can } = useWorkspace();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [role, setRole] = useState<Role>(member.role);
  const [removing, setRemoving] = useState(false);
  const name = member.full_name || member.email;
  const params = { path: { workspace_id: workspace.id, member_id: member.id } };
  const isMe = member.user_id === me.id;

  const change = useMutation({
    mutationFn: async (action: { role?: Role; status?: "active" | "suspended" } | "remove") => {
      if (action === "remove") {
        await unwrap(api.DELETE("/v1/workspaces/{workspace_id}/members/{member_id}", { params }));
        return `${name} was removed`;
      }
      const saved = await unwrap(api.PATCH("/v1/workspaces/{workspace_id}/members/{member_id}", { params, body: action }));
      if (action.role) return `${name} is now ${ROLES[saved.role].label}`;
      return saved.status === "active" ? `${name} was reactivated` : `${name} was suspended`;
    },
    onSuccess: async (message) => {
      toast(message);
      onClose();
      await queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) });
    },
  });
  const suspended = member.status === "suspended";
  return (
    <Dialog title={removing ? `Remove ${name}?` : name} onClose={onClose}>
      <div className="space-y-5">
        {change.error && <Notice tone="error">{change.error.message}</Notice>}
        {removing ? (
          <>
            <p className="text-sm">They lose access to {workspace.name} immediately. Their past activity stays in the audit log. To come back, they need a new invitation.</p>
            <div className="flex flex-wrap justify-end gap-3">
              <Button variant="secondary" onClick={() => setRemoving(false)}>Keep them</Button>
              <Button variant="danger" busy={change.isPending} onClick={() => change.mutate("remove")}>Remove</Button>
            </div>
          </>
        ) : (
          <>
            <SelectField
              label="Role" value={role} hint={ROLES[role].description} onChange={(e) => setRole(e.target.value as Role)}
              options={roleOptions(can("owners.manage") ? ROLE_ORDER : INVITABLE_ROLES)}
            />
            <Button busy={change.isPending} disabled={role === member.role} onClick={() => change.mutate({ role })}>Save role</Button>
            {isMe ? (
              <p className="text-muted text-sm">To leave this workspace, go to Settings.</p>
            ) : (
              <div className="border-line flex flex-wrap gap-3 border-t pt-5">
                <Button variant="secondary" disabled={change.isPending} onClick={() => change.mutate({ status: suspended ? "active" : "suspended" })}>
                  {suspended ? "Reactivate" : "Suspend access"}
                </Button>
                <Button variant="danger" disabled={change.isPending} onClick={() => setRemoving(true)}>Remove…</Button>
              </div>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}

const INVITATION_STATUS = {
  pending: { label: "Pending", tone: "warn" },
  accepted: { label: "Accepted", tone: "good" },
  revoked: { label: "Withdrawn", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
} as const;
const STATUS_KEYS = Object.keys(INVITATION_STATUS) as (keyof typeof INVITATION_STATUS)[];

function Invitations() {
  const { workspace } = useWorkspace();
  const url = useUrlState();
  const queryClient = useQueryClient();
  const toast = useToast();
  const status = oneOf(url.get("status"), STATUS_KEYS);
  const invitations = useQuery(invitationsQuery(workspace.id, { status, page: url.page, page_size: PAGE_SIZE }));
  const revoke = useMutation({
    mutationFn: (invitation: Invitation) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/invitations/{invitation_id}/revoke", {
        params: { path: { workspace_id: workspace.id, invitation_id: invitation.id } },
      })),
    onSuccess: (_, invitation) => toast(`Invitation for ${invitation.email} was withdrawn`),
    onSettled: () => queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) }),
  });
  return (
    <>
      <div className="mb-4 sm:max-w-xs">
        <SelectField
          label="Status" placeholder="Any status" value={status ?? ""} onChange={(e) => url.set({ status: e.target.value })}
          options={STATUS_KEYS.map((value) => ({ value, label: INVITATION_STATUS[value].label }))}
        />
      </div>
      {revoke.error && <div className="mb-4"><Notice tone="error">{revoke.error.message}</Notice></div>}
      <Card>
        {invitations.error ? (
          <ErrorState error={invitations.error} retry={() => invitations.refetch()} />
        ) : !invitations.data ? (
          <Loading />
        ) : invitations.data.items.length === 0 ? (
          <EmptyState title={status ? "No invitations with this status" : "No invitations yet"}>
            {!status && "Invite colleagues to work with you here."}
          </EmptyState>
        ) : (
          <>
            <ul className="divide-line divide-y">
              {invitations.data.items.map((invitation) => (
                <li key={invitation.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                  <div className="min-w-0 flex-1 basis-60">
                    <p className="font-medium wrap-break-word">{invitation.email}</p>
                    <p className="text-muted">
                      {ROLES[invitation.role].label} · invited by {invitation.invited_by_name ?? "a former member"}
                      {invitation.status === "pending" && ` · expires ${formatDate(invitation.expires_at, workspace.timezone)}`}
                    </p>
                  </div>
                  <Badge tone={INVITATION_STATUS[invitation.status].tone}>{INVITATION_STATUS[invitation.status].label}</Badge>
                  {invitation.status === "pending" && (
                    <Button
                      variant="quiet" className="px-3!" aria-label={`Withdraw invitation for ${invitation.email}`}
                      busy={revoke.isPending && revoke.variables.id === invitation.id} onClick={() => revoke.mutate(invitation)}
                    >
                      Withdraw
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            <Pagination page={url.page} pageSize={PAGE_SIZE} total={invitations.data.total} onChange={(page) => url.set({ page })} />
          </>
        )}
      </Card>
    </>
  );
}

function InviteDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useWorkspace();
  const queryClient = useQueryClient();
  const [role, setRole] = useState<(typeof INVITABLE_ROLES)[number]>("member");
  const [created, setCreated] = useState<CreatedInvitation>();
  const invite = useMutation({
    mutationFn: (email: string) =>
      unwrap(api.POST("/v1/workspaces/{workspace_id}/invitations", {
        params: { path: { workspace_id: workspace.id } }, body: { email, role },
      })),
    onSuccess: async (invitation) => {
      setCreated(invitation);
      await queryClient.invalidateQueries({ queryKey: workspaceKey(workspace.id) });
    },
  });
  if (created) return <ShareLink invitation={created} onClose={onClose} />;
  return (
    <Dialog title="Invite someone" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          invite.mutate(String(new FormData(event.currentTarget).get("email")));
        }}
      >
        {invite.error && <Notice tone="error">{invite.error.message}</Notice>}
        <TextField label="Email" name="email" type="email" autoComplete="off" maxLength={254} required />
        <SelectField
          label="Role" options={roleOptions(INVITABLE_ROLES)} value={role} hint={ROLES[role].description}
          onChange={(e) => setRole(e.target.value as typeof role)}
        />
        <Button type="submit" busy={invite.isPending} className="w-full">Create invitation</Button>
      </form>
    </Dialog>
  );
}

function ShareLink({ invitation, onClose }: { invitation: CreatedInvitation; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [copied, setCopied] = useState<"yes" | "failed">();
  return (
    <Dialog title="Share the invitation link" onClose={onClose}>
      <div className="space-y-5">
        <Notice tone="warn">Imboni can&apos;t send email yet, so no message has been sent. Copy this link and send it yourself.</Notice>
        <TextField
          label="Invitation link" readOnly value={invitation.accept_url} onFocus={(e) => e.target.select()}
          hint={`Only ${invitation.email} can use it, once, until ${formatDate(invitation.expires_at, workspace.timezone)}. It won't be shown again.`}
        />
        <div className="flex flex-wrap items-center justify-end gap-3">
          <p role="status" className="text-muted mr-auto text-sm">
            {copied === "yes" && "Copied"}
            {copied === "failed" && "Couldn't copy. Select the link and copy it."}
          </p>
          <Button variant="secondary" onClick={onClose}>Done</Button>
          <Button onClick={async () => {
            try {
              await navigator.clipboard.writeText(invitation.accept_url);
              setCopied("yes");
            } catch {
              setCopied("failed");
            }
          }}>
            <Copy aria-hidden className="size-4" /> Copy link
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
