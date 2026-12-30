# PROMPT 6: KNOWLEDGE, MEMORY AND INTEGRATIONS

> Supplied by the product owner on 2026-12-30. Wording is unchanged.

Build the knowledge management, document processing, agent memory and external integration modules.

## 1. Document management

Support PDF, DOCX, XLSX, CSV, TXT, Markdown and image-based documents. Add OCR where appropriate.

Implement:

- Secure uploads.
- File metadata and ownership.
- Version management.
- Text extraction.
- Chunking and embeddings.
- Vector search using pgvector.
- Document classification.
- Access control.
- Retention and deletion.
- Processing status and error handling.

## 2. Knowledge scopes

Separate:

- Company knowledge.
- Department knowledge.
- Individual agent knowledge.
- Task-specific documents.
- Conversation attachments.

Allow administrators to decide which agents can access each knowledge source.

## 3. Memory

Implement persistent memory with tenant separation, permission-aware retrieval and configurable retention. Avoid treating every conversation or uploaded file as permanent knowledge.

## 4. Integration registry

Create a secure, extensible integration framework. Prepare connectors for:

- Gmail and Outlook.
- Google and Microsoft calendars.
- Slack and Microsoft Teams.
- Google Drive and OneDrive.
- HubSpot and Salesforce.
- Accounting systems.
- Shopify.
- Stripe.
- REST APIs and webhooks.

Implement OAuth or secure credential management, scoped permissions, connection status, test actions, error logs and disconnection.

## 5. Integration truthfulness

Do not claim an integration is operational until credentials are connected and the relevant action has been tested successfully. Clearly label planned, disconnected, authenticated and operational integrations.

## 6. Acceptance criteria

Demonstrate uploading and processing documents, assigning them to selected agents, permission-aware knowledge retrieval, document versioning and at least one working authenticated integration or a clearly labelled integration setup flow.
