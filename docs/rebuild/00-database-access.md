# 00 Close public access

Status: 2026-12-15 fix step 1 (backend) done in the working tree, not deployed; steps 2 to 5 not started. Nothing applied to the database.

## Flows

- **Database directly:** the browser holds the public (anon) key and can call Supabase without going through Flask. The live frontend needs this only for: own profile (read and update), `is_superuser`, live notifications, avatar upload. `departments` and `user_departments` are read and written by `AuthContext`.
- **API:** Flask uses the service key for most queries, which ignores database rules, so each route must check access itself.

## Failures found

1. **verified** Anyone can read scripts with full text, scene text, profile emails, one PayFast billing token, early-access emails and one report share token.
2. **read** Anyone can send email from your domain: `/api/auth/send-feature-announcement`, `/api/beta/send-launch-email`, `/api/beta/send-bulk-launch-emails`, `/api/email/test`, `/api/auth/welcome-email`.
3. **read** The sent-email log, including recipient addresses, needs no login: `/api/email-analytics/*`. **verified** that `/summary` answers on the live site.
4. **read** Every route in `script_routes.py` needs no login, including AI scene detection (costs money) and a stripboard PDF of any script.
5. **read** `/api/auth/check-payment-status` tells anyone whether an email address has paid.
6. **read** `/api/upload` accepts uploads without login.
7. **read** The Resend webhook accepts unsigned events if `RESEND_WEBHOOK_SECRET` is unset or `RESEND_WEBHOOK_SKIP_VERIFY` is true.

## Assumptions that turned out wrong

- "The backend uses the service key" is only mostly true. The superuser check, the payment checks, admin user list, user detail and health, the feature announcement and the beta routes use the **public** key. Blocking public access without changing these breaks every admin page.
- The superuser check works today only because anyone can read `profiles`.

## Fix order (order matters)

1. Backend: move every public-key query to the service key. Add login and superuser checks to the email, analytics and announcement routes. Delete `script_routes.py` (keep the stripboard PDF only if something calls it, with a login check). Deploy.
2. Run [`sql/00_audit.sql`](sql/00_audit.sql) in the Supabase SQL editor and send me the result.
3. Adjust [`sql/00_lockdown.draft.sql`](sql/00_lockdown.draft.sql) to match, test it on a copy, then apply.
4. Click through login, signup, profile edit, avatar, notifications and an admin page.
5. Treat the PayFast token and share token as exposed: ask PayFast about rotating the token, and re-issue the share link.

## Done in the working tree (2026-12-15, branch `fix/close-public-db-access`, not deployed)

- Server queries use the service key only (`get_supabase_client()` returns the admin client).
- Failures 2 to 6 closed: email, announcement, analytics routes are superuser-only; `welcome-email` and `check-payment-status` use the caller's own email; `/api/upload` and the stripboard PDF need login; `script_routes.py` cut to the stripboard PDF.
- Failure 7 closed: the Resend webhook fails closed and the skip flag is gone. `RESEND_WEBHOOK_SECRET` must be set on Railway before deploying.
- Anonymous `/api/scripts` returns an empty list (it used to list ownerless scripts).
- Guard: `backend/tests/test_route_auth_coverage.py` fails if a route loses login and is not on its allowlist.
- Still open: failure 1 (the database itself), the audit, the SQL lockdown, PayFast token and share link rotation, and the ownerless-script rule.

## Possible gaps still to check

- [ ] Can the public key, or a new signed-up user, write or delete? (audit query)
- [ ] Can a user set their own `is_superuser` or subscription fields? (audit query)
- [ ] Can anyone run `payfast_claim_and_grant`? It was revoked from PUBLIC only. (audit query)
- [ ] Do logged-in routes check that the record belongs to the caller? (file 03)
- [ ] Was any of this used by someone else? (Supabase and Railway logs)

## Questions for you

- [ ] Does another site (landing page, waitlist) use this Supabase project with the public key? The lockdown would stop it.
- [ ] Is any of the beta or announcement email routes still used?
- [ ] Does anyone have personal data rules you must meet (for example POPIA notification)? Worth asking someone qualified.

## Decision (keep, change, drop)

Proposed: database access only through the API, except the few reads and writes listed under Flows.
