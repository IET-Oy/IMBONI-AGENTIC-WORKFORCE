# PROMPT 1: SAAS FOUNDATION AND MULTI-TENANCY

> Supplied by the product owner on 2026-12-29. Wording is unchanged.

Implement the foundational infrastructure for Imboni AI Workforce according to Prompt 0.

## 1. Application foundation

Create the application structure using Next.js, React, TypeScript, FastAPI and Supabase PostgreSQL.

Separate frontend, backend, shared types, database migrations, background workers, AI services, integrations and tests into maintainable modules.

## 2. Authentication and onboarding

Implement:

* Company registration.
* User registration and login.
* Email verification and password recovery.
* Secure session handling.
* Company creation and onboarding.
* Invitations to join a company.
* User roles and permissions.
* Company profile and settings.
* Account suspension and deactivation.

Support multiple users per company.

## 3. Roles

Provide configurable role-based access control with default roles:

* Platform Super Administrator.
* Company Owner/CEO.
* Company Administrator.
* Department Manager.
* Supervisor.
* Employee.
* Read-only user.

Allow company administrators to define additional roles and permissions.

## 4. Tenant isolation

Design the database around tenant ownership. Add tenant IDs to all applicable business records.

Implement PostgreSQL RLS and backend tenant authorization. Test that users cannot access another tenant's agents, messages, documents, reports, integrations, subscriptions or tasks by changing URLs or API parameters.

## 5. Company workspace

Create an operational company workspace with:

* Company profile.
* Departments.
* AI employee directory.
* Workforce dashboard.
* Tasks and workflows.
* Communication centre.
* Knowledge and documents.
* Reports and approvals.
* Integrations.
* Settings.

## 6. Platform administration

Create a separate IET platform administration environment. Platform administrators should be able to manage registered companies, accounts, subscriptions, platform health and service configuration without automatically accessing customer business content.

IET Oy must also have a normal company workspace, separate from the platform administration environment.

## 7. Database and API

Create migrations, indexes, constraints, typed API contracts, input validation, error handling and audit foundations.

Include tables for tenants, users, memberships, roles, permissions, company settings, subscriptions, usage records and audit events.

## 8. Acceptance criteria

Demonstrate company registration, onboarding, multiple users, role permissions, tenant isolation and separate IET platform administration and company workspaces. Provide tests and document the architecture.
