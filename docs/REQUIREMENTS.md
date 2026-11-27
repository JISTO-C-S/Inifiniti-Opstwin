# Blueprint requirements implemented

Based on *Infiniti OpsTwin Product Blueprint v1.0*, pages 9, 11, 13–15, 17, 22–23 and 32–33. The scope is the Person 1 work package and its project handoff.

| Requirement | Implementation |
| --- | --- |
| Company onboarding | Owner registration creates the workspace and owner membership in one transaction. Existing users can create or join multiple workspaces |
| Workspace administration | Owner-managed company name, time zone and currency. Authorized memberships are available in the workspace switcher |
| Invitations and team management | Single-use, seven-day invitations, role assignment, revocation, membership deactivation and workspace-specific session revocation |
| Identity and permissions | Password login and logout, expiring sessions, server-side role checks and assigned-record access |
| Tenant isolation | Server-resolved workspace on every authenticated request, scoped database queries and composite foreign keys for tenant-owned links. PostgreSQL adds forced row-level policies on CRM records and audit events |
| Customers and leads | Customer and primary contact maintenance, lead creation and assignment, four lead stages, search, filters and pagination |
| Follow-ups and record timelines | Schedule reminders against a customer or a lead, view due and overdue items, record outcomes and review an activity timeline |
| CRM-to-project | Won-only conversion creates one project per lead. Customer and source lead IDs are linked in the database, and primary contact details are copied into the project handoff. A project manager can be assigned |
| Audit records | Workspace creation and changes, sign-ins, invitations, access changes, CRM changes and project handoffs are recorded |
| Delivery | Branded responsive UI, migration scripts, OpenAPI contract and unit, integration and browser test source |

## Data relationships

```mermaid
erDiagram
    ORGANIZATION ||--o{ MEMBERSHIP : provides
    USER ||--o{ MEMBERSHIP : holds
    ROLE ||--o{ MEMBERSHIP : defines
    MEMBERSHIP ||--o{ SESSION : authorizes
    ORGANIZATION ||--o{ INVITATION : issues
    ORGANIZATION ||--o{ CUSTOMER : owns
    CUSTOMER ||--o{ LEAD : relates
    MEMBERSHIP o|--o{ LEAD : assigned
    LEAD ||--o| PROJECT : converts
    CUSTOMER ||--o{ PROJECT : linked
    CUSTOMER ||--o{ FOLLOW_UP : tracks
    LEAD o|--o{ FOLLOW_UP : schedules
    ORGANIZATION ||--o{ ACTIVITY : audits
    CUSTOMER o|--o{ ACTIVITY : records
```

The workspace currency defaults to INR and the time zone defaults to Asia/Kolkata. One customer may have many leads and one primary contact in this release. Customer and lead deletion archives the records and removes their open reminders from active views. The linked project and handoff snapshot remain available to authorized delivery users. The handoff covers project creation and manager assignment. Project tasks, finance, approvals and AI are separate blueprint work packages.
