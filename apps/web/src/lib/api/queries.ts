import type { operations } from "@imboni/contracts/company";
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, unwrap, type AgentProfile, type Document, type DocumentDetail, type Graph, type Initiative, type Run, type ReportDay, type ReportWeek, type RunDetail, type WorkflowRunDetail } from "./client";

export type QueryOf<K extends keyof operations> = NonNullable<operations[K]["parameters"]["query"]>;

export const meQuery = () =>
  queryOptions({ queryKey: ["me"], queryFn: () => unwrap(api.GET("/v1/me")) });

/** Everything under ["workspace", id] is refreshed together after a change. */
export const workspaceKey = (id: string) => ["workspace", id] as const;
const at = (id: string) => ({ workspace_id: id });

export const workspaceQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "detail"],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}", { params: { path: at(id) } })),
  });

/** A filtered list: while the next page loads, the previous one stays on screen, marked busy. */
const list = <T>(id: string, name: string, query: object, queryFn: () => Promise<T>) =>
  queryOptions({ queryKey: [...workspaceKey(id), name, query], placeholderData: keepPreviousData, queryFn });

export const membersQuery = (id: string, query: QueryOf<"listMembers">) =>
  list(id, "members", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/members", { params: { path: at(id), query } })));

export const invitationsQuery = (id: string, query: QueryOf<"listInvitations">) =>
  list(id, "invitations", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/invitations", { params: { path: at(id), query } })));

export const auditQuery = (id: string, query: QueryOf<"listAuditLog">) =>
  list(id, "audit", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/audit-log", { params: { path: at(id), query } })));

export const agentsQuery = (id: string, query: QueryOf<"listAgents">) =>
  list(id, "agents", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents", { params: { path: at(id), query } })));

export const tasksQuery = (id: string, query: QueryOf<"listTasks">) =>
  list(id, "tasks", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/tasks", { params: { path: at(id), query } })));

/** Files are read in the background, so a list is read again while one of them waits. */
export const documentsQuery = (id: string, query: QueryOf<"listDocuments">) => ({
  ...list(id, "documents", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/documents", { params: { path: at(id), query } }))),
  refetchInterval: (query: { state: { data?: { items: Document[] } } }) => (query.state.data?.items.some(isBeingRead) ? 4_000 : false),
});
const isBeingRead = (d: Document) => d.text_status === "pending" || d.meaning_status === "pending";

export const knowledgeSettingsQuery = (id: string) =>
  list(id, "knowledge-settings", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/knowledge-settings", { params: { path: at(id) } })));

export const approvalsQuery = (id: string, query: QueryOf<"listApprovals">) =>
  list(id, "approvals", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/approvals", { params: { path: at(id), query } })));

export const approvalQuery = (id: string, approval_id: string) => ({
  ...list(id, "approval", { approval_id }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/approvals/{approval_id}", { params: { path: { ...at(id), approval_id } } }))),
  refetchInterval: 30_000,
});

export const governanceQuery = (id: string) =>
  list(id, "governance", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/governance", { params: { path: at(id) } })));

export const performanceQuery = (id: string, query: QueryOf<"getPerformance">) =>
  list(id, "performance", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/performance", { params: { path: at(id), query } })));

export const performanceRecordsQuery = (id: string, query: QueryOf<"listPerformanceRecords">) =>
  list(id, "performance-records", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/performance/records", { params: { path: at(id), query } })));

export const kpiResultsQuery = (id: string, query: QueryOf<"listKpiResults">) =>
  list(id, "kpi-results", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/performance/kpi-results", { params: { path: at(id), query } })));

export const reportsQuery = (id: string, query: QueryOf<"listReports">) =>
  list(id, "reports", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/reports", { params: { path: at(id), query } })));

export const rolesQuery = (id: string) =>
  list(id, "roles", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/roles", { params: { path: at(id) } })));

export const permissionsQuery = (id: string) =>
  list(id, "permissions", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/permissions", { params: { path: at(id) } })));

export const departmentsQuery = (id: string) =>
  list(id, "departments", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/departments", { params: { path: at(id) } })));

export const channelsQuery = (id: string) =>
  list(id, "channels", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/channels", { params: { path: at(id) } })));

export const integrationsQuery = (id: string) =>
  list(id, "integrations", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/integrations", { params: { path: at(id) } })));

export const dashboardQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "dashboard"],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/dashboard", { params: { path: at(id) } })),
  });

export const reportQuery = (id: string, reportId: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "report", reportId],
    queryFn: () =>
      unwrap(api.GET("/v1/workspaces/{workspace_id}/reports/{report_id}", { params: { path: { ...at(id), report_id: reportId } } })),
  });

const one = <T>(id: string, name: string, key: string, queryFn: () => Promise<T>) =>
  queryOptions({ queryKey: [...workspaceKey(id), name, key], queryFn });

export const documentQuery = (id: string, documentId: string) => ({
  ...one(id, "document", documentId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/documents/{document_id}", { params: { path: { ...at(id), document_id: documentId } } }))),
  refetchInterval: (query: { state: { data?: DocumentDetail } }) => (query.state.data && isBeingRead(query.state.data) ? 2_000 : false),
});

export const integrationEventsQuery = (id: string, integrationId: string) =>
  one(id, "integration-events", integrationId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/integrations/{integration_id}/events", { params: { path: { ...at(id), integration_id: integrationId } } })));

export const departmentQuery = (id: string, departmentId: string) =>
  one(id, "department", departmentId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/departments/{department_id}", { params: { path: { ...at(id), department_id: departmentId } } })));

export const agentQuery = (id: string, agentId: string) =>
  one(id, "agent", agentId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents/{agent_id}", { params: { path: { ...at(id), agent_id: agentId } } })));

export const agentWorkQuery = (id: string, agentId: string) =>
  one(id, "agent-work", agentId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents/{agent_id}/work", { params: { path: { ...at(id), agent_id: agentId } } })));

export const agentVersionsQuery = (id: string, agentId: string, query: QueryOf<"listAgentVersions">) =>
  list(id, "agent-versions", { agentId, ...query }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents/{agent_id}/versions", { params: { path: { ...at(id), agent_id: agentId }, query } })));

export const agentMessagesQuery = (id: string, agentId: string, query: QueryOf<"listAgentMessages">) =>
  list(id, "agent-messages", { agentId, ...query }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents/{agent_id}/messages", { params: { path: { ...at(id), agent_id: agentId }, query } })));

export const templatesQuery = (id: string) =>
  list(id, "templates", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agent-templates", { params: { path: at(id) } })));

export const catalogueQuery = (id: string) =>
  list(id, "catalogue", {}, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agent-studio", { params: { path: at(id) } })));

export const previewQuery = (id: string, profile: AgentProfile) =>
  list(id, "preview", profile, () =>
    unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/preview", { params: { path: at(id) }, body: profile })));

export const agentPermissionsQuery = (id: string, profile: AgentProfile) =>
  list(id, "agent-permissions", profile, () =>
    unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/permissions", { params: { path: at(id) }, body: profile })));

export const isLive = (status: Run["status"]) => !["succeeded", "failed", "cancelled"].includes(status);

/** AI work changes by itself, so it is read again while any of it is unfinished. */
export const runsQuery = (id: string, query: QueryOf<"listRuns">) => ({
  ...list(id, "runs", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/executions", { params: { path: at(id), query } }))),
  refetchInterval: 5_000,
});

export const runQuery = (id: string, runId: string) => ({
  ...one(id, "run", runId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/executions/{execution_id}", { params: { path: { ...at(id), execution_id: runId } } }))),
  refetchInterval: (query: { state: { data?: RunDetail } }) => (query.state.data && !isLive(query.state.data.status) ? false : 2_000),
});

export const notificationsQuery = (id: string) => ({
  ...one(id, "notifications", "", () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/notifications", { params: { path: at(id) } }))),
  refetchInterval: 20_000,
});

export const memoriesQuery = (id: string, agentId: string) =>
  one(id, "memories", agentId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/agents/{agent_id}/memories", { params: { path: { ...at(id), agent_id: agentId } } })));

export const aiProvidersQuery = (id: string) =>
  list(id, "ai-providers", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/providers", { params: { path: at(id) } })));

export const aiPolicyQuery = (id: string) =>
  list(id, "ai-policy", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/policy", { params: { path: at(id) } })));

export const aiBudgetsQuery = (id: string) =>
  list(id, "ai-budgets", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/budgets", { params: { path: at(id) } })));

export const aiUsageQuery = (id: string, query: QueryOf<"getAiUsage">) =>
  list(id, "ai-usage", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/usage", { params: { path: at(id), query } })));

export const aiRequestsQuery = (id: string, query: QueryOf<"listAiRequests">) =>
  list(id, "ai-requests", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/requests", { params: { path: at(id), query } })));

export const toolsQuery = (id: string) =>
  list(id, "tools", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/ai/tools", { params: { path: at(id) } })));

// The Chief of Staff works on by itself, so its pages are read again too.
export const chiefQuery = (id: string) => ({
  ...one(id, "chief", "", () => unwrap(api.GET("/v1/workspaces/{workspace_id}/chief", { params: { path: at(id) } }))),
  refetchInterval: 10_000,
});

export const initiativesQuery = (id: string, query: QueryOf<"listInitiatives">) => ({
  ...list(id, "initiatives", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/initiatives", { params: { path: at(id), query } }))),
  refetchInterval: 10_000,
});

export const initiativeQuery = (id: string, initiativeId: string) => ({
  ...one(id, "initiative", initiativeId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/initiatives/{initiative_id}", { params: { path: { ...at(id), initiative_id: initiativeId } } }))),
  refetchInterval: (query: { state: { data?: Initiative } }) => (query.state.data?.finished_at ? false : 3_000),
});

export const issuesQuery = (id: string, query: QueryOf<"listIssues">) =>
  list(id, "issues", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/issues", { params: { path: at(id), query } })));

export const executiveReportsQuery = (id: string, query: QueryOf<"listExecutiveReports">) =>
  list(id, "executive-reports", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/executive-reports", { params: { path: at(id), query } })));

export const collaborationQuery = (id: string, query: QueryOf<"listCollaborationMessages">) =>
  list(id, "collaboration", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/collaboration-messages", { params: { path: at(id), query } })));

export const objectivesQuery = (id: string) =>
  list(id, "objectives", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/objectives", { params: { path: at(id) } })));

export const playbooksQuery = (id: string) =>
  list(id, "playbooks", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/playbooks", { params: { path: at(id) } })));

export const taskQuery = (id: string, taskId: string) => ({
  ...one(id, "task", taskId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/tasks/{task_id}", { params: { path: { ...at(id), task_id: taskId } } }))),
  refetchInterval: 15_000,
});

export const projectsQuery = (id: string, query: QueryOf<"listProjects">) =>
  list(id, "projects", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/projects", { params: { path: at(id), query } })));

export const workflowsQuery = (id: string, query: QueryOf<"listWorkflows">) =>
  list(id, "workflows", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/workflows", { params: { path: at(id), query } })));

export const workflowQuery = (id: string, workflowId: string) =>
  one(id, "workflow", workflowId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/workflows/{workflow_id}", { params: { path: { ...at(id), workflow_id: workflowId } } })));

/** Only the server decides whether a workflow is finished: it also knows who still works here. */
export const workflowCheckQuery = (id: string, graph: Graph) =>
  list(id, "workflow-check", graph, () =>
    unwrap(api.POST("/v1/workspaces/{workspace_id}/workflows/check", { params: { path: at(id) }, body: { graph } })));

export const workflowOverviewQuery = (id: string, days: number) => ({
  ...list(id, "workflow-overview", { days }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/workflow-overview", { params: { path: at(id), query: { days } } }))),
  refetchInterval: 10_000,
});

export const workflowRunsQuery = (id: string, query: QueryOf<"listWorkflowRuns">) => ({
  ...list(id, "workflow-runs", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/workflow-runs", { params: { path: at(id), query } }))),
  refetchInterval: 5_000,
});

export const workflowRunQuery = (id: string, runId: string) => ({
  ...one(id, "workflow-run", runId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/workflow-runs/{workflow_run_id}", { params: { path: { ...at(id), workflow_run_id: runId } } }))),
  refetchInterval: (query: { state: { data?: WorkflowRunDetail } }) => (query.state.data?.finished_at ? false : 2_000),
});

export const connectionsQuery = (id: string) =>
  list(id, "connections", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/connections", { params: { path: at(id) } })));

/** A picture never changes under the same id, so it is fetched once and kept outside the workspace key. */
export const portraitQuery = (id: string, portraitId: string) =>
  queryOptions({
    queryKey: ["portrait", id, portraitId],
    staleTime: Infinity,
    queryFn: async () => {
      const blob = await unwrap(api.GET("/v1/workspaces/{workspace_id}/portraits/{portrait_id}", {
        params: { path: { ...at(id), portrait_id: portraitId } }, parseAs: "blob",
      }));
      return new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(new Error("The picture can't be read."));
        reader.readAsDataURL(blob as Blob);
      });
    },
  });

export const billingQuery = (id: string) =>
  queryOptions({ queryKey: [...workspaceKey(id), "billing"], queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/billing", { params: { path: at(id) } })) });
export const billingHistoryQuery = (id: string) =>
  queryOptions({ queryKey: [...workspaceKey(id), "billing-history"], queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/billing/history", { params: { path: at(id) } })) });
export const quoteQuery = (id: string, body: { plan_code: string; interval: "month" | "year" }) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "quote", body], gcTime: 0, retry: false,
    queryFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/billing/quote", { params: { path: at(id) }, body })),
  });
export const invoicesQuery = (id: string, query: QueryOf<"listInvoices">) =>
  list(id, "invoices", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/billing/invoices", { params: { path: at(id), query } })));
export const invoiceQuery = (id: string, invoice_id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "invoice", invoice_id],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/billing/invoices/{invoice_id}", { params: { path: { ...at(id), invoice_id } } })),
  });
export const companyUsageQuery = (id: string, query: QueryOf<"listUsage">) =>
  list(id, "usage", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/usage", { params: { path: at(id), query } })));
export const supportQuery = (id: string) =>
  queryOptions({ queryKey: [...workspaceKey(id), "support-access"], queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/support-access", { params: { path: at(id) } })) });

export const registersQuery = (id: string) =>
  list(id, "registers", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/registers", { params: { path: at(id) } })));

export const recordsQuery = (id: string, registerId: string, query: QueryOf<"listRecords">) =>
  list(id, "records", { registerId, ...query }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/registers/{register_id}/records", { params: { path: { ...at(id), register_id: registerId }, query } })));

/** People answer and files are checked in the background, so these are looked at again. */
export const requestsQuery = (id: string, query: QueryOf<"listInformationRequests">) => ({
  ...list(id, "requests", query, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/information-requests", { params: { path: at(id), query } }))),
  refetchInterval: 15_000,
});
export const requestCountsQuery = (id: string) => ({
  ...list(id, "request-counts", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/information-requests/counts", { params: { path: at(id) } }))),
  refetchInterval: 15_000,
});
export const requestQuery = (id: string, requestId: string) => ({
  ...one(id, "request", requestId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/information-requests/{request_id}", { params: { path: { ...at(id), request_id: requestId } } }))),
  refetchInterval: (query: { state: { data?: { status: string } } }) => (query.state.data?.status === "received" ? 4_000 : 30_000),
});
export const requirementsQuery = (id: string) =>
  list(id, "requirements", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/requirements", { params: { path: at(id) } })));
export const informationSettingsQuery = (id: string) => ({
  ...list(id, "information-settings", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/information-settings", { params: { path: at(id) } }))),
  refetchInterval: (query: { state: { data?: { looking: boolean } } }) => (query.state.data?.looking ? 3_000 : false as const),
});

export const authorisedSystemsQuery = (id: string) =>
  list(id, "authorised-systems", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/governance/systems", { params: { path: at(id) } })));

/** Looks again while reports of that day are still being written. */
export const reportDayQuery = (id: string, on?: string) => ({
  ...list(id, "report-day", { on }, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/day", { params: { path: at(id), query: { on } } }))),
  refetchInterval: (query: { state: { data?: ReportDay | null } }) => (query.state.data && !query.state.data.closed_at ? 4_000 : 60_000),
});
export const reportDaysQuery = (id: string) => ({
  ...list(id, "report-days", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/days", { params: { path: at(id), query: { page_size: 100 } } }))),
  refetchInterval: 60_000,
});
export const dailySettingsQuery = (id: string) => ({
  ...list(id, "daily-settings", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/settings", { params: { path: at(id) } }))),
  refetchInterval: 60_000,
});
/** `state` changes whenever another report is in, so the trend is asked for anew. */
export const reportTrendQuery = (id: string, department_id?: string, state = "") =>
  list(id, "report-trend", { department_id, state }, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/trend", { params: { path: at(id), query: { department_id } } })));
export const dailyReportQuery = (id: string, reportId: string) => ({
  ...one(id, "daily-report", reportId, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/{daily_report_id}", { params: { path: { ...at(id), daily_report_id: reportId } } }))),
  refetchInterval: (query: { state: { data?: { status: string } } }) => (["waiting", "writing"].includes(query.state.data?.status ?? "") ? 4_000 : false as const),
});
export const departmentReportsQuery = (id: string, departmentId: string, page: number, period: "day" | "week") =>
  list(id, "department-reports", { departmentId, page, period }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/daily-reports/of-department/{department_id}", { params: { path: { ...at(id), department_id: departmentId }, query: { period, page, page_size: 10 } } })));

/** Looks again while that week is still being written. Without an id: the newest. */
export const reportWeekQuery = (id: string, roundId?: string) => ({
  ...list(id, "report-week", { roundId }, () =>
    roundId
      ? unwrap(api.GET("/v1/workspaces/{workspace_id}/weekly-reports/weeks/{report_round_id}", { params: { path: { ...at(id), report_round_id: roundId } } }))
      : unwrap(api.GET("/v1/workspaces/{workspace_id}/weekly-reports/newest", { params: { path: at(id) } }))),
  refetchInterval: (query: { state: { data?: ReportWeek | null } }) => (query.state.data && !query.state.data.closed_at ? 4_000 : 60_000),
});
export const reportWeeksQuery = (id: string) => ({
  ...list(id, "report-weeks", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/weekly-reports/weeks", { params: { path: at(id), query: { page_size: 100 } } }))),
  refetchInterval: 60_000,
});
export const weeklySettingsQuery = (id: string) => ({
  ...list(id, "weekly-settings", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/weekly-reports/settings", { params: { path: at(id) } }))),
  refetchInterval: 60_000,
});
export const decisionsQuery = (id: string, query: QueryOf<"listTrackedRecommendations">) =>
  list(id, "weekly-decisions", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/weekly-reports/recommendations", { params: { path: at(id), query } })));

/** Looks again every minute: reports, answers and decisions come in while it is open. */
export const centreQuery = (id: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "centre"], refetchInterval: 60_000,
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre", { params: { path: at(id) } })),
  });
export const reportAnalyticsQuery = (id: string, query: QueryOf<"getReportingAnalytics">) =>
  list(id, "report-analytics", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre/analytics", { params: { path: at(id), query } })));
export const reportRecordsQuery = (id: string, query: QueryOf<"listReportingRecords">) =>
  list(id, "report-records", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre/records", { params: { path: at(id), query } })));
export const reportArchiveQuery = (id: string, query: QueryOf<"searchReportArchive">) =>
  list(id, "report-archive", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre/archive", { params: { path: at(id), query } })));
export const reportConnectionsQuery = (id: string, reportId: string) =>
  queryOptions({
    queryKey: [...workspaceKey(id), "report-connections", reportId],
    queryFn: () => unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre/archive/{daily_report_id}/connections", { params: { path: { ...at(id), daily_report_id: reportId } } })),
  });
export const reportComparisonQuery = (id: string, reportId: string, withId: string) =>
  list(id, "report-comparison", { reportId, withId }, () =>
    unwrap(api.GET("/v1/workspaces/{workspace_id}/reporting-centre/archive/{daily_report_id}/comparison", { params: { path: { ...at(id), daily_report_id: reportId }, query: { with_id: withId || undefined } } })));

/** Runs start and end by themselves, so these are looked at again. */
export const schedulesQuery = (id: string) => ({
  ...list(id, "schedules", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/schedules", { params: { path: at(id) } }))),
  refetchInterval: 15_000,
});
export const scheduleQuery = (id: string, schedule_id: string) => ({
  ...one(id, "schedule", schedule_id, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/schedules/{schedule_id}", { params: { path: { ...at(id), schedule_id } } }))),
  refetchInterval: 15_000,
});
export const scheduleRunsQuery = (id: string, query: QueryOf<"listScheduleRuns">) => ({
  ...list(id, "schedule-runs", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/schedule-runs", { params: { path: at(id), query } }))),
  refetchInterval: 5_000,
});
export const scheduleRunQuery = (id: string, schedule_run_id: string) => ({
  ...one(id, "schedule-run", schedule_run_id, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/schedule-runs/{schedule_run_id}", { params: { path: { ...at(id), schedule_run_id } } }))),
  refetchInterval: (query: { state: { data?: { finished_at: string | null } } }) => (query.state.data?.finished_at ? false as const : 4_000),
});
export const holidaysQuery = (id: string) =>
  list(id, "holidays", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/holidays", { params: { path: at(id) } })));
export const publicHolidaysQuery = (id: string, query: QueryOf<"listPublicHolidays">) =>
  list(id, "public-holidays", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/public-holidays", { params: { path: at(id), query } })));
export const allNotificationsQuery = (id: string) => ({
  ...list(id, "all-notifications", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/notifications", { params: { path: at(id), query: { most: 100 } } }))),
  refetchInterval: 30_000,
});
export const newsPreferencesQuery = (id: string) =>
  list(id, "news-preferences", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/notifications/preferences", { params: { path: at(id) } })));
export const newsSettingsQuery = (id: string) =>
  list(id, "news-settings", {}, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/notifications/settings", { params: { path: at(id) } })));
export const newsEmailsQuery = (id: string, query: QueryOf<"listNotificationEmails">) => ({
  ...list(id, "news-emails", query, () => unwrap(api.GET("/v1/workspaces/{workspace_id}/notifications/emails", { params: { path: at(id), query } }))),
  refetchInterval: 15_000,
});
