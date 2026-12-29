# Development

```
./tests/run.sh
```

runs the tests in a container (the Home Assistant image plus pytest). Most cover the deterministic parts: the PKCE maths and how NHS data is reshaped. `tests/test_setup.py` sets the integration up in a real Home Assistant with a stand-in client (`tests/standin.py`) to check our own behaviour: what is saved and when, re-authentication, and that a background refresh never texts a code. The stand-in does not copy the NHS website, so nothing there can pass while the real NHS has changed; that is what `tests/live` is for.

Anything that talks to the NHS is checked against the real service instead. `tests/live` does that, and is skipped unless you provide `NHS_EMAIL`, `NHS_PASSWORD`, `NHS_DEVICE_COOKIE` (from an earlier login) and `NHS_DEVICE_FILE`. Run it with the Home Assistant plugin off so it may use the network: `pytest -p no:homeassistant tests/live`. NHS replaces the device cookie on every use, so the new one is written to `NHS_DEVICE_FILE`.

## Layout

- `custom_components/nhs_records/nhs_client.py`: the NHS login and API calls, plain `aiohttp`.
- `ai.py`: the optional AI helper. It uses Home Assistant's own `ai_task` entities, so there is no AI configuration of its own. Scans are handed over through the media folder (written for the call, deleted straight after). `ai.build_review` shares a prompt budget between sections by weight; `ai.context_tokens` works out the budget from the AI's own settings. After each refresh one background task (`coordinator._work`) reads new scans and then writes a review if `_review_due` says so. `coordinator.py` keeps downloaded scan pictures in memory and reads them in a background task, so no second NHS login is ever made (a login replaces the device cookie).
- `normalise.py`: reshapes responses into flat lists and works out the to-do items. `documents.py`: the one place every document is read, whichever service it came from (`documents.read`). HTML, RTF and Word (`.doc`, `.docx`) use the standard library, and PDFs are read with `pypdfium2`, which also draws the pages of scanned ones for the AI to read; files are identified by their first bytes because the NHS's own file type label is unreliable.
- `portal.py`: what third-party services share: signing in through NHS login, and the one shape every message has. `drdoctor.py` reads a web page and `accurx.py` uses the site's JSON data. Data that doesn't look as expected raises an error; it is never treated as "no messages". `normalise.merge_messages` joins every source into one list and `normalise.inbox` adds the record's documents for the event and the latest sensor.
- `coordinator.py`: the refresh. `sensor.py`, `calendar.py`: the entities. `config_flow.py`: setup, re-authentication, options.
- `frontend/nhs-records-panel.js`: the sidebar page, plain JavaScript, reads the sensors.

## How the login works

1. `GET auth.login.nhs.uk/authorize` (OIDC with PKCE) starts a journey. The session id comes back in a JSON cookie that some `aiohttp` versions refuse to store, so it is read from the raw `Set-Cookie` header.
2. `POST api.login.nhs.uk/login/user-sign-in` with the email and password. If the `remember_my_device` cookie is valid the reply is `AUTHENTICATED` with a redirect that yields the code. Otherwise it is `VERIFIED` and a text message code is needed (`login/trigger-otp`, `login/otp`, `login/remember-my-device`, then `auth.login.nhs.uk/authcode`).
3. `POST api.nhsapp.service.nhs.uk/v1/session` swaps the code for an NHS App session.
4. The GP record needs a second silent round trip (`asserted-login-identity`, an authorize call with `prompt=none`, `gp-session-on-demand`).
5. Data: `my-record`, `test-result`, `patient/appointments`, `patient/courses`, `v2/api/users/me/messages` (full text in the list), hospital appointments from `secondarycareadapterapi.nhsapp.service.nhs.uk/v1/SecondaryCare/summary/`, and documents (`POST v1/documents/<id>` then `/download`). Messages and the hospital service also want the session's `accessToken` as a Bearer header.

The `remember_my_device` cookie is single use: every trusted sign-in returns a new one and the old one stops working, so the new value is stored immediately. Every sign-in reads the cookie from storage (`device.py`) and never from memory, because each service signs in separately and replaces it. Sign-ins for one person must not overlap: do them while holding `_login_lock`. The NHS App session idles out after 10 minutes, so every refresh signs in afresh. A background refresh passes `send_code=False` so it can never text anyone.

## Releases

Versions are `MAJOR.MM` (`0.01` to `0.99`, then `1.00`). Run the Release workflow from the Actions tab: leave the version blank for the next minor, or type one such as `1.00`. It runs the tests, sets the version in the manifest, tags and publishes. HACS installs from releases.
