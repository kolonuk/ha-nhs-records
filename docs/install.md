# Install and use NHS Records

NHS Records shows your NHS test results in Home Assistant. It signs in to the NHS App website for you, once a day, and reads your GP record.

## Terms used here

- **Login service**: a small container that signs in to NHS login using a headless browser (a browser with no window). Home Assistant has no browser, so it asks this service to sign in. It runs only during a sign-in.
- **Security code**: the 6-digit code NHS login sends by text message.
- **Trusted device**: after you enter the code once, NHS login remembers the login service for about a year. Later sign-ins need only your password.
- **Session**: the short-lived sign-in the NHS App gives back. It expires after 10 minutes of silence, so each daily refresh signs in again.
- **Re-authentication**: Home Assistant asking you for a new security code because NHS login stopped trusting the device.
- **Person**: a Home Assistant `person` entity. Each NHS account is linked to one person.

## Set up

1. Start the login service on the same Docker network as Home Assistant. Build it with `docker build -t nhs-login-sidecar sidecar` and run it as a container named `nhs-login` (port 8099; do not publish the port outside the network).
2. Copy `custom_components/nhs_records` into your Home Assistant `custom_components` folder, then restart Home Assistant.
3. Go to Settings, Devices & services, Add integration, NHS Records.
4. Choose the person, enter that person's NHS login email and password, and leave the login service URL as `http://nhs-login:8099` unless you named the container differently.
5. When asked, enter the security code from the text message. It is asked once; the device is then trusted.
6. Repeat steps 3 to 5 for each person. Each gets their own device and sensors.

## Use it

- Sensors per person: `sensor.nhs_<name>_test_results` (number of results, list in the `results` attribute) and `sensor.nhs_<name>_latest_test_result`.
- Dashboard: copy `dashboards/nhs-test-results.yaml` and replace `alex` with the person's name.
- Change how often it refreshes: Settings, Devices & services, NHS Records, Configure. Default is every 24 hours (allowed 1 to 168).

## When something goes wrong

- **A "NHS Records" repair or notification asks for a code**: NHS login stopped trusting the device. Open the integration and choose Re-authenticate, then enter the new code.
- **"NHS login has limited text message requests"**: wait 15 minutes. Do not retry repeatedly; every attempt can send a text.
- **Sensors say unavailable**: check the login service is running (`docker logs nhs-login`).

## Privacy and security

- Your NHS password, the session cookies and your results are stored by Home Assistant in its `.storage` folder, which is not encrypted at rest. Protect backups accordingly.
- Nothing is sent anywhere except to NHS servers. There is no cloud service and no AI in this version.
- The login service never logs credentials or cookies.
