# Prompt 9: Production readiness and quality assurance

Sent by the product owner on 30 December 2026.

Conduct a full production-readiness implementation and verification programme for the platform.

1. Security

Verify:

- Authentication and session security.
- Tenant isolation and RLS.
- Backend authorization.
- Role and permission enforcement.
- Secure secret storage.
- API validation and rate limiting.
- File upload security.
- Prompt-injection protections.
- Agent tool restrictions.
- Approval enforcement.
- Audit integrity.

2. Reliability

Implement monitoring, logging, backups, disaster recovery, background-job recovery, provider failure handling, retry policies, timeouts and idempotency.

3. Performance

Test concurrent users, agent executions, document processing, workflows and reporting workloads. Identify database bottlenecks and optimize queries.

4. Testing

Create:

- Unit tests.
- API tests.
- Integration tests.
- End-to-end tests.
- Tenant-isolation tests.
- Permission tests.
- Workflow tests.
- AI execution tests.
- Responsive UI tests.
- Failure and recovery tests.

5. Operational monitoring

Provide a system health dashboard with API health, database health, worker status, scheduled-job status, provider availability, queue depth, latency, errors and resource usage.

6. Release readiness

Document deployment, environment variables, migrations, secrets, backups, recovery, monitoring, incident response and operational procedures.

7. Acceptance criteria

Produce a production-readiness report that distinguishes passed, failed, partially implemented and untested requirements. Do not label the platform production-ready while critical security, reliability or tenant-isolation issues remain.
