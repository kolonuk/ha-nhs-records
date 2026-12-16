# NHS Records for Home Assistant - design

## Intent
Pull each household member's NHS record (test results first; then appointments, actions, prescriptions, letters) into Home Assistant, refreshed daily, so it can feed a later combined health dashboard. Several people can be linked in one HA instance.

## Findings that drive the design (verified 2026-12-16)
- NHS login sits behind an AWS WAF challenge: login must use a real browser. Headless Chromium passes it.
- Login = email + password + SMS code, then "Trust this device". After trusting, the `remember_my_device` cookie (valid ~1 year) lets later logins skip the SMS: password only. Verified.
- After login, the NHS App API works with plain HTTP: cookie `NHSO-Session-Id` plus headers `x-csrf-token` (= `csrfToken`) and `nhso-patient-id` (= `patientSessionId`), both read from the `nhso.session` cookie (URL-encoded JSON). Verified with `requests`.
- API session idle timeout is 600 s, so every daily run needs a fresh session: password-only headless login, then HTTP.
- `GET /v1/patient/my-record` returns test results, medications, documents, consultations in one call. `GET /v1/patient/test-result?testResultId=` returns result detail. `GET /v1/SecondaryCare/summary/` returns upcoming/historical hospital appointments and action-required items. GP system is TPP (SystmOne).

## Goals
- Config flow: choose which HA person the record belongs to, enter NHS login email/password, enter the SMS code once, tick trust-device automatically.
- Daily refresh by default; interval configurable per person in options.
- Expiry handling: session expiry is renewed silently (password-only login). If NHS asks for an SMS code again (trust expired), HA raises a re-auth request and asks for the code.
- Multi-user: one config entry per person; entities grouped under a device per person.
- First deliverable: test results (sensor with latest result + list, detail text cached, dashboard card).

## Non-goals (this phase)
Letters/OCR, AI review, prescription ordering, writing anything back to NHS, the combined health dashboard (Garmin, ResMed, Etekcity, BMI), anything that sends data off the host.

## Anti-goals
Hammering NHS login (it rate-limits OTP requests: 429, 15 min lockout); storing session tokens anywhere world-readable; keeping a browser running idle.

## Approaches considered
1. **Browser in the HA container**: HA image has no Chromium. Rejected.
2. **Always-on browser sidecar doing all fetching**: simple, but a heavy idle browser and a second place holding medical data. Rejected.
3. **Thin login sidecar + HTTP fetching inside the integration** (chosen): the sidecar is a small Node service that launches Chromium only during a login and returns the session cookies; the integration does all data fetching over aiohttp. Browser runs a few seconds per person per day.

## Decisions
- Layout: `custom_components/nhs_records/` (the HA integration) and `sidecar/` (the login service container).
- Sidecar API (internal network only): `POST /login` {email, password, state?} -> `{status: "ok", cookies}` | `{status: "needs_code", login_id}`; `POST /login/{id}/code` {code}; auto-expires pending logins after 10 min; one login at a time per email.
- Credentials and session cookies live in the HA config entry / `.storage`. HA does not encrypt these at rest; documented plainly.
- Entities per person: sensor (latest result, count, attributes list), calendar (appointments), todo (action-required items). Details of entity naming are the builder's call.
- Testing: pytest with sanitised recorded responses; expiry simulated by forcing 401 and by returning `needs_code`.

## Builder's calls
Exact sensor attributes, calendar/todo wiring in a later phase, cache location for result detail text.
