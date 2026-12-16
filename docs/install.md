# Install and use NHS Records

NHS Records shows your NHS test results in Home Assistant. It signs in to the NHS App website for you once a day and reads your GP record.

## Terms used here

- **Security code**: the 6-digit code NHS login sends by text message.
- **Trusted device**: after you enter the code once, NHS login remembers this Home Assistant for about a year. Later sign-ins need only your password.
- **Device cookie**: the small token NHS gives Home Assistant to remember it. NHS replaces it every time it is used; the integration stores the new one automatically.
- **Re-authentication**: Home Assistant asking you for a new security code because NHS stopped trusting it.
- **Person**: a Home Assistant `person` entity. Each NHS account is linked to one person.

## Install

1. In HACS, open the three-dot menu, choose Custom repositories, add `https://github.com/kolonuk/ha-nhs-records` as an Integration, then download NHS Records. Or copy `custom_components/nhs_records` into your Home Assistant `custom_components` folder.
2. Restart Home Assistant.
3. Go to Settings, Devices & services, Add integration, NHS Records.
4. Choose the person and enter that person's NHS login email and password.
5. Enter the security code from the text message when asked.
6. Repeat steps 3 to 5 for each person. Each gets their own device and sensors.

## Use it

- Sensors per person: `sensor.nhs_<name>_test_results` (the count, with the list in the `results` attribute) and `sensor.nhs_<name>_latest_test_result`. `<name>` is the person's name as it appears in the device name, lower case.
- Dashboard: copy `dashboards/nhs-test-results.yaml` and replace `alex` with the person's name.
- Refresh interval: Settings, Devices & services, NHS Records, Configure. Default 24 hours, allowed 1 to 168.

## When something goes wrong

- **A notification or repair says NHS Records needs a code**: choose Re-authenticate on the integration and enter the new code.
- **"NHS login has limited text message requests"**: wait 15 minutes. Every attempt that reaches the code step sends a text, so don't retry repeatedly.
- **Cannot connect**: check Home Assistant can reach the internet. The reason is in the Home Assistant log (search for `nhs_records`).
- **Wrong email or password**: re-enter them; the stored ones are used on every refresh.

## Privacy and security

- Your NHS password, the device cookie and your results are stored by Home Assistant in its `.storage` folder, which is not encrypted at rest. Protect backups accordingly.
- Nothing is sent anywhere except to NHS servers. There is no cloud service and no AI in this version.
