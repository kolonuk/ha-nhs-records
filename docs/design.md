# NHS Records for Home Assistant - design

## Intent
Pull each household member's NHS record (test results first; then appointments, actions, prescriptions, letters) into Home Assistant, refreshed daily, so it can feed a combined health dashboard. Several people can be linked in one Home Assistant.

## How the login works (verified against the real service)
1. `GET auth.login.nhs.uk/authorize` (OIDC, PKCE) starts a journey and sets a JSON cookie holding a `session_id`. Some aiohttp releases drop that cookie, so the id is read from the raw `Set-Cookie` header.
2. `POST api.login.nhs.uk/login/user-sign-in` with header `session_id` and `{email, password, rmd_token: null}`. If the `remember_my_device` cookie is valid the answer is `AUTHENTICATED` with a redirect URI; otherwise `VERIFIED`, which needs a text message code.
3. Untrusted: `login/passkey`, `login/trigger-otp`, `login/otp` (returns an `id_token`), `login/remember-my-device`, then `POST auth.login.nhs.uk/authcode` (header `authorization: <id_token>`) returns a `Location` holding the code. Trusted: following the redirect URI by hand yields the code.
4. `POST api.nhsapp.service.nhs.uk/v1/session` exchanges the code for the NHS App session (cookie plus a CSRF token and patient session id).
5. The GP record needs a second silent round trip: `asserted-login-identity`, an authorize call with `prompt=none` that redirects back with a code, then `PUT /v1/session/gp-session-on-demand`.
6. `GET /v1/patient/my-record` and `GET /v1/patient/test-result?testResultId=` return the data.

The `remember_my_device` cookie is single use: each trusted sign-in returns a new one and the old one stops working. It is therefore stored immediately after sign-in, before anything else can fail. The NHS App session idles out after 10 minutes, so every refresh signs in afresh.

## Goals
- Config flow: choose which Home Assistant person the record belongs to, enter email and password, enter the text message code once.
- Daily refresh by default, configurable per person.
- A background refresh never requests a text message. If a code is needed, re-authentication is raised and the user enters it.
- Multi-user: one config entry per person, entities grouped under one device per person.
- No external services: no browser, no add-on, no container.

## Non-goals (this phase)
Letters and OCR, AI review, prescription ordering, appointments (the endpoint is not yet verified), writing anything back to NHS, the combined health dashboard.

## Anti-goals
Hammering NHS login (it limits text message requests: HTTP 429); storing anything world-readable; silently texting the account owner.

## Testing approach
No mocked NHS. Deterministic code is unit tested (PKCE against the RFC 7636 vector). Everything that talks to NHS is verified against the real service with `tests/live` and by running the integration in a real Home Assistant.
