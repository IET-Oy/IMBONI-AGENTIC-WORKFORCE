# Prompt 16: Workforce scheduler and notification engine

Sent by the product owner on 1 January 2027.

Build the shared scheduling and notification infrastructure used across the AI Workforce platform.

## 1. Scheduling requirements
Support:

* Weekday daily departmental reports.
* Sunday weekly reports.
* Daily, weekly, monthly and quarterly information requests.
* Custom schedules.
* Event-triggered tasks.
* Document reminders.
* Overdue escalations.
* Custom reports.
* Scheduled workflows.
* Agent maintenance and monitoring jobs.

## 2. Tenant configuration
Every tenant must have its own timezone, working calendar, working days, holidays, reporting times and reminder policies.
Use Europe/Helsinki for IET Oy.

## 3. Reliable execution
Implement a reliable scheduler with persistent execution records and background workers.
Use Supabase Cron or an equivalent scheduler where appropriate. Ensure long-running tasks execute in durable workers rather than depending on a browser session.

## 4. Execution records
Each scheduled execution must record:

* Tenant.
* Agent.
* Schedule definition.
* Timezone.
* Scheduled execution time.
* Actual execution time.
* Status.
* Retry count.
* Result reference.
* Delivery status.
* Error information.

## 5. Reliability controls
Implement:

* Idempotency and duplicate prevention.
* Retries and backoff.
* Failure recovery.
* Missed-run detection.
* Monitoring.
* Execution logs.
* Pause, resume, edit and deactivate.
* Schedule version history.

A retry must not create duplicate reports, reminders or external actions.

## 6. Notifications
Implement in-app notifications and optional connected email delivery.
Notify users about new agent messages, document requests, reminders, overdue requests, report submissions, pending approvals, failures and escalations.
Allow user notification preferences and tenant-level policies.

## 7. Acceptance criteria
Demonstrate scheduled weekday reports, Sunday weekly reports, document reminders, timezone handling, retries, failure recovery, duplicate prevention and notification delivery.
