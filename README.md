# NHS Records for Home Assistant

A custom integration that pulls your NHS test results into Home Assistant, so you can see them on a dashboard without logging in to the NHS App each time.

It's early. Right now it handles test results for one or more people. Appointments, repeat prescriptions and letters are next.

## What it is, and what it isn't

You log in to the NHS App on the web with your own NHS login. This integration does the same thing a browser does: it signs in as you, then asks the NHS App website for the same data the website shows you. It uses the calls that website already makes. Nothing here bypasses security, guesses passwords or touches anyone else's data. You can only see your own record, and only with your own credentials and text message code.

It's an unofficial project. It isn't made, endorsed or supported by the NHS, and the NHS can change how its website works at any time, which could break it. Check that this is okay with the terms for your NHS account before you rely on it. The NHS login service also limits how many text message codes you can request, so please don't hammer it.

## How it works

NHS login sits behind a bot check that only a real browser passes, so a plain script can't sign in. The project has two parts:

- **The login service** (`sidecar/`): a small container with a headless browser. It signs in, handles the text message code, and hands back the browser session. It only runs a browser while a login is in progress.
- **The integration** (`custom_components/nhs_records/`): runs inside Home Assistant. After a login it reads your record over plain HTTP, once a day by default. When the session runs out (it only lasts ten minutes), it asks the login service for a new one.

NHS login can "trust this device" after you enter a text message code once, so later logins should only need your password. If NHS ever asks for a new code, Home Assistant shows a re-authenticate prompt and you enter it there.

Each person in your household is linked to a Home Assistant `person`, so several people can use one Home Assistant.

## Status

- Config flow (pick a person, email and password, text message code, re-authenticate, refresh interval): done and tested.
- Test results sensors, cached result text, example dashboard: done and tested.
- Silent session renewal with the trusted device: working in the original experiments, but not yet confirmed end to end in the containerised login service. This is the part I'm still checking.

## Install

See [docs/install.md](docs/install.md).

## Privacy

Your NHS password, the login session and your results are kept by Home Assistant in its `.storage` folder. Home Assistant doesn't encrypt that folder, so look after your backups. Data is only sent to NHS servers. There's no cloud service and no AI in this version.

## Development

```
./tests/run.sh                          # Python tests, in a container
cd sidecar && npm test                  # login service tests
```

## Licence

MIT. See [LICENSE](LICENSE).
