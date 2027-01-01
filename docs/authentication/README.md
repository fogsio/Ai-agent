# Authentication and sessions

## Email and password

- Registration validates email and password rules (at least 10 characters, a letter and a digit; common passwords rejected). Passwords are hashed with **Argon2id** (`argon2-cffi` default parameters) and rehashed automatically if parameters change. Plaintext passwords are never stored or logged.
- Email verification tokens and password-reset tokens are random, stored only as SHA-256 hashes, single-use and time-limited. If `SMTP_HOST` is unset, the API returns `debug_token` only in non-production so the flow can be completed locally; with SMTP configured it sends a link to `FRONTEND_URL/verify-email?token=...` or `/reset-password?token=...`. Real SMTP delivery is **unverified** here.
- Login failures return a generic message and are recorded as `login_failed` with no password data. Rate limiting is applied to authentication paths per IP/path bucket (`AUTH_RATE_LIMIT` per `AUTH_RATE_WINDOW_MINUTES`); it is brute-force protection, not a usage quota.
- Forgot password always returns the same response whether or not the email exists (anti-enumeration).
- Password change requires the current password and revokes all other sessions.

## Sessions

- On login, a random opaque token is generated (stored in an HttpOnly, SameSite=Lax cookie; `Secure` when `COOKIE_SECURE=true`). Only the SHA-256 hash is stored in `sessions`. The cookie value is signed with `APP_SECRET_KEY` as a tamper check.
- Sessions have an absolute expiry (`SESSION_TTL_HOURS`, default 168 h). Expired or revoked sessions are rejected. Revocation can happen from the Privacy Center, on password change, on suspension, on account deletion, or by the retention cleanup job (which records `session_expired`).
- Every state-changing API request needs the `X-CSRF-Token` header, which equals the CSRF token returned by login/`/api/auth/me` and is tied to the session. Requests without it get 403.
- Failed authentication attempts, `login_success`, `password_login`, `google_login`, `account_created`, `logout`, `session_created`, `session_revoked`, `session_expired`, `password_changed`, `password_reset`, `account_verified`, `account_deleted` are stored in `authentication_events` with user ID when known, session reference, method, success flag, timestamp, duration when available, device category and app version.
- Logout revokes the session, records `logout`, and clears the cookie. Cookies, passwords, reset/verification tokens and OAuth tokens are never written to activity events or learning records.

## Roles

`user`, `operator`, `admin`. Authorization is enforced in FastAPI dependencies (`require_admin` on `/api/admin/*`, admin checks for built-in skills, promotion/improvement approvals). A user cannot set their own role; the admin API refuses self role change, self suspension and removing the last active administrator. The first administrator is created only by the operator command (`scripts/create_admin.py` or `scripts/bootstrap.py`), with a supplied or generated strong password; there is no default password.

## Google Sign-In (OAuth 2.0 / OpenID Connect)

- Flow: browser calls `GET /api/auth/google/start` → backend creates a state value, stores it in a short-lived signed cookie, redirects to Google's authorization endpoint with scopes `openid email profile` → Google redirects to `GET /api/auth/google/callback?code&state` → backend validates state, exchanges the code at Google's token endpoint using `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_REDIRECT_URI`, fetches userinfo (or verifies ID-token claims with Google's JWKS library helper if used) and requires a verified email → finds or creates the user and an `authentication_identities` row for provider `google` → creates a session and redirects to `FRONTEND_URL/auth/google/callback`, which calls `/api/auth/me` and routes to the app.
- Existing accounts with the same email are linked only after Google reports a verified email; the backend does not trust frontend-supplied identity.
- If credentials are not configured, `/api/auth/google/start` returns HTTP 503 with a clear message, and the UI shows a configuration note instead of a broken button.
- **Verification status:** the unconfigured behavior is covered by tests. A live Google login was **not** verified here because no OAuth credentials were available. Configure and test before claiming it works.

## Production requirements

- HTTPS at the reverse proxy, `COOKIE_SECURE=true`, strong random `APP_SECRET_KEY`.
- Send security headers at the proxy (the bundled Nginx config sets `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
- Set `FRONTEND_URL`, `BACKEND_URL`, `GOOGLE_REDIRECT_URI` to the real HTTPS URLs.
