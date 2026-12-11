# Loadcast

(Formerly SGR Mailer. The name shown on the site comes from `PRODUCT_NAME`.)

A website for emailing carriers at a chosen port from your own Gmail. It's the multi-user version
of Carrier Mailer: several people use it at the same time, each with their own data.

- **Who gets in:** Google Workspace accounts at `sgrlogistics.us` get in straight away. Outside
  people get in if an admin invites their address, or if they sign in, ask for access and an
  admin approves them. An admin can switch anyone off, and that takes effect immediately.
- **Everything is per user:** carrier list (with undo), templates and the files attached to them,
  signature, do-not-email list, bounced list, sending history, and daily limit. No one can see
  anyone else's data, admins included. Admins manage access only.
- **Sending:** every user connects their own Gmail. Emails go out from their mailbox, one at a time,
  in the background, so they can close the page. Copies appear in their Gmail "Sent" folder.

## How it is built

| Part | What |
|---|---|
| `backend/` | Python 3.13+, FastAPI, SQLAlchemy. Uses SQLite by default; any SQLAlchemy database works through `DATABASE_URL` |
| `backend/app/core/` | Shared logic moved over from Carrier Mailer: HTML cleaning, template fields, Excel/CSV import, bounce detection, Google sign-in and Gmail |
| `backend/app/services/` | Per-user carrier list, templates, lists, campaigns, background sender, access rules |
| `backend/app/routers/` | The JSON API (`/api`), admin API (`/api/admin`) and Google sign-in (`/auth`) |
| `frontend/` | React + TypeScript (Vite). The built pages are served by the backend |
| `Dockerfile`, `docker-compose.yml`, `Caddyfile` | One container for the app, plus Caddy for automatic HTTPS |

Security: sign-in goes through Google (OAuth with PKCE), so the site never sees passwords. Sessions
are signed cookies (HttpOnly, SameSite=Lax, Secure on HTTPS), every change needs a CSRF token, and
Gmail sign-ins are stored encrypted with a key derived from `SECRET_KEY`. Email HTML is cleaned on the
server, previews show in a sandboxed frame, and a domain address only counts as a company address
when Google confirms it belongs to your Workspace.

## 1. Set up Google (one time, about 20 minutes)

Do this signed in as a Google Workspace admin, or as someone allowed to create Cloud projects.

1. Go to <https://console.cloud.google.com>, create a project called `SGR Mailer`.
2. **APIs & Services > Library:** search for **Gmail API** and click **Enable**.
3. **Google Auth Platform > Branding:** set the app name `SGR Mailer`, a support email, your logo,
   the home page `https://mailer.sgrlogistics.us`, a privacy policy link, and under
   **Authorized domains** add `sgrlogistics.us`.
4. **Audience:** choose **External**, because people outside your Workspace must be able to sign
   in. Leave it in **Testing** for now, and under **Test users** add each outside person's Google
   address (up to 100).
5. **Data access:** add the scopes `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`,
   `.../auth/gmail.send`, and, if you want bounce checking, `.../auth/gmail.readonly`.
6. **Clients > Create client > Web application.** Under **Authorized redirect URIs** add
   `https://mailer.sgrlogistics.us/auth/google/callback`. Copy the **Client ID** and **Client secret**.
7. Optional, for your own staff: in the **Google Workspace admin console**, go to **Security > API
   controls > App access control** and mark the client ID as **Trusted**. `@sgrlogistics.us` users
   then don't see the "unverified app" warning.

### Google verification: what "Testing" means and how to go live

- While the app is in **Testing**, only the listed test users can connect Gmail, and Google ends their
  Gmail connection **every 7 days**. They then click **Connect Gmail** again on the Settings page.
  That's fine for trying it out with 2–3 people.
- To remove both limits, click **Publish app** and submit it for verification. `gmail.send` is a
  "sensitive" permission: Google checks your privacy policy, your domain and a short video of the sign-in.
  This usually takes a few days to a few weeks, and there is no fee.
- `gmail.readonly`, which bounce checking needs, is a **"restricted"** permission. Publishing with it
  requires a yearly third-party security assessment (CASA), which costs money. To avoid that, set
  `ALLOW_BOUNCE_CHECKING=false` and remove that scope before you submit. Addresses that Gmail refuses
  outright are still caught automatically, and users can paste bounced addresses into the
  do-not-email list.

## 2. Put it online

You need a small Linux server (any cloud provider; 1 CPU and 1 GB of memory is plenty for a few users)
with Docker installed, and a DNS name pointing to it.

1. DNS: add an **A record** `mailer.sgrlogistics.us` pointing to the server's IP address.
2. On the server, copy this folder there (or `git clone` it), then:
   ```
   cp .env.example .env
   nano .env        # fill in SECRET_KEY, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, ADMIN_EMAILS
   docker compose up -d --build
   ```
3. Open `https://mailer.sgrlogistics.us`. Caddy gets the HTTPS certificate on its own; give it a
   minute the first time. Sign in with an address from `ADMIN_EMAILS`. You are an admin, and the
   **Users & access** tab appears.
4. Back up the `mailer-data` Docker volume (it holds the database), for example nightly:
   `docker compose exec app python -c "import sqlite3; s=sqlite3.connect('/data/sgrmailer.db'); s.backup(sqlite3.connect('/data/backup.db'))"`
   and copy `backup.db` somewhere safe.

Keep `SECRET_KEY` safe and unchanged. Changing it signs everyone out and they must connect Gmail again.

Run **one** app container with **one** worker. Sending runs in background threads inside the app.
To serve many more users, move sending to a job queue first.

Updating: `git pull && docker compose up -d --build`. The database tables are created on start; new
columns in future versions will need a migration step (add Alembic when that happens).

## Public version: selling it to other companies

Set `SIGNUP_MODE=public`. Then:

- **Sign-up:** anyone with a verified Google account gets in straight away, with a team of their own on the
  **Free** plan (1 person, 50 emails a day). The **Team & billing** page lets the owner set the company name and
  mailing address, upgrade to **Pro** (per seat, up to 2,000 emails a day each) and invite teammates. Each
  person still keeps their own carriers, templates and history. Site admins (`ADMIN_EMAILS`) still see
  everyone on **Users & access** and can switch anyone off.
- **Every email** gets a footer with an unsubscribe link and the team's mailing address, plus
  `List-Unsubscribe` headers, so Gmail shows its own one-click "Unsubscribe". Clicking adds the address to
  the sender's do-not-email list. Sending stays off until the mailing address is filled in (CAN-SPAM).
- **Abuse protection:** a user whose failed and bounced addresses in the last 7 days are over 10% of what
  they sent (after 50 emails) cannot send until that falls (`MAX_BAD_RATE`).
- **Terms and privacy** are at `/terms` and `/privacy`, filled in from `OPERATOR_NAME`, `OPERATOR_ADDRESS`
  and `SUPPORT_EMAIL`. They are a starting point: **have a lawyer review them** before you charge anyone.
  Use the `/privacy` link in Google's Branding page; it includes Google's "Limited Use" statement.
- **Your data:** Settings has **Download my data** and **Delete my account** (also cancels the Stripe
  subscription of a team that is left empty).

### Stripe (about 15 minutes)

1. In Stripe, create a Product **Pro** with a **recurring, per-unit, monthly** price (e.g. $29). Copy its
   price ID into `STRIPE_PRICE_PRO`, and set `PRO_PRICE_LABEL` to match.
2. **Settings > Billing > Customer portal:** turn it on, and allow changing quantity, updating payment
   methods and cancelling.
3. **Developers > Webhooks > Add endpoint:** `https://<your site>/stripe/webhook`, with the events
   `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated` and
   `customer.subscription.deleted`. Copy the signing secret into `STRIPE_WEBHOOK_SECRET`.
4. Put the secret key into `STRIPE_SECRET_KEY` (start with the `sk_test_...` key and test card 4242 4242 4242 4242).
5. Turn on **Stripe Tax** if you need to charge sales tax.

### Before many customers

Sending still runs in threads inside one server process. Before you have dozens of teams sending at once,
move to PostgreSQL (`DATABASE_URL`) and a job queue so you can run more than one copy of the app.

## Free deployment: Render + Neon (good for trying it out)

Costs nothing. The app runs on Render's free plan, and the data lives in a free Neon Postgres database,
because Render's free plan erases local files whenever the app restarts. `render.yaml` sets up Render.

1. **Database (Neon):** sign up at <https://neon.tech>, create a project called `loadcast` in a US region,
   and copy the **connection string** (`postgresql://...?sslmode=require`).
2. **App (Render):** sign up at <https://render.com> with your GitHub account, then **New > Blueprint** and
   pick this repository. Fill in the values it asks for:
   - `DATABASE_URL`: the Neon connection string
   - `APP_URL`: `https://<service-name>.onrender.com` (Render shows the address; no trailing slash)
   - `ADMIN_EMAILS`, `SUPPORT_EMAIL`: your own address
   - `OPERATOR_ADDRESS`: your business mailing address
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`: from step 3 (you can come back and add them)
3. **Google sign-in:** follow "1. Set up Google" above, but use `https://<service-name>.onrender.com` as the
   home page, `https://<service-name>.onrender.com/auth/google/callback` as the redirect address, and leave
   out `gmail.readonly` (`ALLOW_BOUNCE_CHECKING` is already off). Add each person who will try it as a
   **test user**.
4. **Keep it awake (optional):** free Render apps fall asleep after 15 minutes without visitors, and the
   first visit then takes about a minute. A free monitor at <https://uptimerobot.com> that opens
   `https://<service-name>.onrender.com/healthz` every 5 minutes keeps it awake.

Every push to `main` deploys again on its own.

**Limits of the free set-up.** Google keeps the app in "Testing": only listed test users (up to 100) can
sign in, and they reconnect Gmail every 7 days. Removing that needs Google's verification, which needs a
domain you own. Render can restart a free app at any time; a send that was running then stops, and sending
the same campaign again carries on where it stopped. Billing stays off until the Stripe settings are filled
in. Move to a paid plan and your own domain before real customers depend on it.

## 3. Run it on your own computer (for development)

```
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
cd ..\frontend
npm install
npm run build
```

Create `backend\.env` for local testing (no Google needed; emails are only recorded, not sent):

```
APP_URL=http://localhost:8077
SECRET_KEY=any-long-random-text-of-at-least-32-characters
DATABASE_URL=sqlite:///backend/data/dev.db
ADMIN_EMAILS=admin@sgrlogistics.us
DEV_LOGIN=true
MAIL_BACKEND=fake
```

Start it from the project folder, then open <http://localhost:8077>:

```
backend\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8077
```

With `DEV_LOGIN=true` the sign-in page lets you type any address. Addresses at `ALLOWED_DOMAINS`
act like Workspace accounts, and any other address goes through the request-access flow.
`MAIL_BACKEND=fake` records emails instead of sending them; an address containing `invalid`
fails like a refused address does. Both settings are refused unless `APP_URL` is localhost.

To work on the pages with live reload, run `npm run dev` in `frontend` (port 5173, passes API calls
to port 8077) and set `APP_URL=http://localhost:5173`.

Tests: `cd backend` then `.venv\Scripts\python -m pytest`.

## Moving data over from the desktop Carrier Mailer

Each user signs in, then:

- **Carrier list:** on the old screen use **Download my list**, and on the new site upload that file
  with **Replace my whole list**.
- **Templates and signature:** open each old template and copy its text into the new editor. Pictures
  paste in too. The four starter templates are already there.
- **Do-not-email list:** paste the addresses from `unsubscribes.txt`.
- Bounced addresses: paste the `removed` addresses from `bad_emails.csv` into the do-not-email list.
