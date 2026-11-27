# Host Infiniti OpsTwin on Render and Supabase

This configuration serves the FastAPI backend and browser interface at the same HTTPS origin on Render. Supabase PostgreSQL stores the CRM and authentication records. OpsTwin manages its own accounts and roles. Employee onboarding uses invitation links from the owner workspace.

## 1. Prepare the Supabase database

Create a PostgreSQL project. In its SQL Editor, create a dedicated login role and a schema owned by that role. Replace the placeholder with a strong database password of your own. This is separate from the administrator's app password. Install the app tables through the service startup migrations.

```sql
CREATE ROLE opstwin_app LOGIN NOSUPERUSER NOBYPASSRLS
    PASSWORD 'REPLACE_WITH_A_DATABASE_PASSWORD';
GRANT opstwin_app TO postgres;
CREATE SCHEMA opstwin AUTHORIZATION opstwin_app;
```

Keep `opstwin` out of the schemas exposed through Supabase's Data API. In **Connect**, select **Session pooler**. Copy its URI, change the username from `postgres.<project-ref>` to `opstwin_app.<project-ref>` and enter the database role's URL-encoded password. Add `sslmode=require` as a connection option. Use a direct TLS connection instead if your hosting environment supports it. Reference [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres) and [custom role usernames](https://supabase.com/kb/troubleshooting/tenant-or-user-not-found).

## 2. Deploy the web service

1. Put the extracted contents of `infiniti-opstwin` at the root of a private Git repository you control. Commit `render.yaml` and the application files. Keep local databases and credentials outside Git.
2. In Render, create a Blueprint from the repository. The included blueprint specifies a Python web service, the Free instance plan, the install and start commands, and the health check.
3. Add the startup settings in Render's dashboard.

| Setting | Value |
| --- | --- |
| `OPSTWIN_DATABASE_URL` | Supabase PostgreSQL URI for `opstwin_app` |
| `OPSTWIN_POSTGRES_SCHEMA` | `opstwin`, set by the included blueprint |
| `OPSTWIN_BOOTSTRAP_PASSWORD` | Initial OpsTwin administrator password. Enter it as a secret |
| `OPSTWIN_ORIGIN` | Leave unset for the default Render HTTPS URL. If you attach a custom domain, set this to its exact HTTPS origin, without a path |

On the first successful startup, migrations prepare the database and the service creates the workspace and owner `admin@infiniticodetech.com`. The service can start without the bootstrap secret once the account exists. A repeated boot never replaces an existing owner's password. After confirming the login, remove `OPSTWIN_BOOTSTRAP_PASSWORD` from Render. Refer to [Render's FastAPI deployment docs](https://render.com/docs/deploy-fastapi) and [environment variable docs](https://render.com/docs/configure-environment-variables).

## 3. Validate the online service

1. Open `/api/v1/health` on the web-service URL and confirm it returns `{"status":"ok"}`.
2. Open the home page and sign in as `admin@infiniticodetech.com`. Confirm the company is **Infiniti Code Technologies** and **Team & access** is available.
3. Add a test customer, then sign out and sign in again. Confirm the customer remains and remove it when done.
4. Use **Team & access** to create one-time invitation links for staff. Test an invitation in a private browser window and verify the intended role.

The packaged live release is intended for an invite-only workspace. It includes in-app reminders and manually shared invitation links. Configure your provider's backups and test restore before relying on the hosted database for business records.
