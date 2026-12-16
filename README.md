# NHS Records for Home Assistant

Brings your NHS test results into Home Assistant, so you can see them on a dashboard without opening the NHS App.

It's a normal custom integration: install it, add it from Settings, type in the text message code once. There's no extra container, no browser and no add-on.

It's early. Test results work and have been checked against a real NHS account. Appointments, repeat prescriptions and letters are next.

## What it does, and what it doesn't

You log in with your own NHS login. The integration signs in the way the NHS App website does, then reads your record using the same requests the website makes. It doesn't get around any security: it needs your own email, password and text message code, and it only ever sees your own record.

It is not made, endorsed or supported by the NHS. The NHS can change how its website works at any time and that could break it. Please check this is acceptable under the terms of your own NHS account before relying on it.

## What you get

For each person you link:

- `sensor.nhs_<name>_test_results`: how many results are on record, with the list (date, description and the result text) in the `results` attribute.
- `sensor.nhs_<name>_latest_test_result`: the newest result.
- An example dashboard in `dashboards/`.

It refreshes once a day by default. You can change that (1 to 168 hours) under Configure on the integration.

## Install

With [HACS](https://hacs.xyz): HACS, three-dot menu, Custom repositories, add `https://github.com/kolonuk/ha-nhs-records` as an Integration, then download it and restart Home Assistant.

By hand: copy `custom_components/nhs_records` into your Home Assistant `custom_components` folder and restart.

Then go to Settings, Devices & services, Add integration, NHS Records. Pick the person, enter their NHS login email and password, then the 6-digit code NHS texts you. You only do this once per person; after that Home Assistant is trusted for about a year and signs in with just the password. Full steps and troubleshooting are in [docs/install.md](docs/install.md).

## How the login works

NHS login can trust a device after you enter a text message code once. It hands back a "remember this device" cookie, and it swaps that cookie for a new one every time it's used. So on every refresh the integration signs in, receives the new cookie, and stores it straight away. It never asks for a text message on its own: if NHS stops trusting the device, Home Assistant shows a re-authentication prompt instead, and you enter a new code there.

NHS login limits how many text message codes can be requested in a short time. If you hit that, wait 15 minutes.

## Privacy

Your NHS password, the device cookie and your results are kept by Home Assistant in its `.storage` folder, which Home Assistant doesn't encrypt. Look after your backups. The integration only talks to NHS servers, and nothing is sent anywhere else.

## Development

```
./tests/run.sh
```

runs the unit tests in a container. Most of what matters here can only be checked against the real NHS service, so there is also a live test in `tests/live`. It is skipped unless you give it your own credentials and a trusted device cookie, and it needs the Home Assistant pytest plugin switched off (`-p no:homeassistant`) so it's allowed to use the network. NHS replaces the device cookie on every use, so the test writes the new one to a file you name.

## Releases

Versions are `MAJOR.MM`, for example `0.01`, `0.02` up to `0.99`, then `1.00`. A release is made by running the Release workflow by hand from the Actions tab: leave the version blank for the next minor, or type a version such as `1.00` to start a new major one. HACS installs from releases, so commits to `main` only reach people once a release is published.

## Licence

MIT. See [LICENSE](LICENSE).
