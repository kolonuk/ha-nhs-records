# NHS Records for Home Assistant

<img src="custom_components/nhs_records/brand/icon.png" width="96" align="right" alt="">

See your NHS health record in Home Assistant: test results, appointments, repeat prescriptions, medicines and documents, on a page in the sidebar and as sensors you can use in automations.

It signs in to the NHS App website with your own NHS login and reads your own record, the same way the website does. It's a normal integration: no add-on, no extra container.

> Unofficial. Not made, endorsed or supported by the NHS, and the NHS can change its website at any time. Check this is fine under the terms of your own NHS account before you rely on it.

## What you get

- An **NHS** page in the Home Assistant sidebar with everything below, for each person you link.
- Sensors for each person:

  | Sensor | Shows |
  | --- | --- |
  | Test results | How many, with the list and result text |
  | Latest test result | The newest one |
  | Next appointment | When your next GP appointment is |
  | Repeat prescriptions | Your repeat medicines and when they're next due |
  | Current medicines | What you're currently prescribed |
  | Documents | Letters and documents on your record |

- A **health calendar** for each person with appointments and test results in Home Assistant's calendar.

Several people can be linked, each to their own Home Assistant person.

## Install

**With [HACS](https://hacs.xyz):** open HACS, then the three-dot menu, then Custom repositories. Add `https://github.com/kolonuk/ha-nhs-records` as type Integration. Search for NHS Records, download it, and restart Home Assistant.

**By hand:** copy `custom_components/nhs_records` into your Home Assistant `custom_components` folder and restart.

## Set up

1. Go to Settings, Devices & services, Add integration, NHS Records.
2. Pick the person, then enter their NHS login email and password.
3. Enter the 6-digit code NHS texts to that person's phone.

That's it. You enter the code once per person: after that Home Assistant is trusted by the NHS for about a year, and signs in with just the password.

It refreshes once a day. To change that, open the integration and select Configure; you can pick anything from every hour to once a week.

## Good to know

- **Text messages.** Only setting up and re-authenticating send a text. A normal refresh never does. If the NHS stops trusting Home Assistant, you'll get a prompt to re-authenticate and enter a new code.
- **Too many texts.** NHS login limits how many codes you can ask for. If you see that message, wait 15 minutes.
- **Wrong password message.** Check you can sign in at [nhsapp.service.nhs.uk](https://www.nhsapp.service.nhs.uk) with the same details. Errors are written to the Home Assistant log (search for `nhs_records`).
- **Updating.** In HACS, update when a new release shows up, then restart Home Assistant.

## Privacy

Your NHS password, a device token and your record are stored by Home Assistant, which doesn't encrypt its storage, so look after your backups. Anyone who can log in to your Home Assistant can see the NHS page and sensors. Nothing is sent anywhere except to NHS servers.

## Developers

See [docs/development.md](docs/development.md).

## Licence

MIT. See [LICENSE](LICENSE).
