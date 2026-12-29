# Sources

Where the plugin gets its data, what it retrieves, and what still needs building or testing.

"Needs testing" means the current developer has no data there, so someone who does needs to check it.

## Current sources

### NHS App

| | |
| --- | --- |
| **Website** | [nhsapp.service.nhs.uk](https://www.nhsapp.service.nhs.uk) |
| **Login** | NHS login: email, password and a one-time text message code |
| **On by default** | Yes. The plugin needs it |
| **Format** | JSON |

**Retrieves**

- GP record: test results (every year your practice allows), visits and notes, medicines, documents, height, weight, BMI and blood pressure
- GP appointments and repeat prescriptions
- Hospital appointments and documents
- NHS App messages

**To add**

- Allergies
- Health problems and conditions
- Vaccinations
- Hospital referrals, waiting times and patient-initiated follow-up
- GP surgery messages, which are separate from NHS App messages and only work if the practice turns them on

**Needs testing**

- Practices that don't use SystmOne, such as EMIS. Visits, measurements and test values only work with SystmOne at the moment
- Test results from earlier years

**Good to know:** your practice decides how much of your GP record you can see, and how far back it goes.

### Accurx

| | |
| --- | --- |
| **Website** | [accurx.nhs.uk](https://accurx.nhs.uk) |
| **Login** | The same NHS login |
| **On by default** | No |
| **Format** | JSON |

**Retrieves:** messages from GP practices and hospitals, with their attachments.

**To add**

- Questionnaires and booking links, shown as things to do

**Needs testing**

- Conversations with replies
- Messages from hospitals

**Good to know:** Accurx doesn't list every message it sends. Some only arrive as a text or in the NHS App.

### DrDoctor

| | |
| --- | --- |
| **Website** | [my.drdoctor.co.uk](https://my.drdoctor.co.uk) |
| **Login** | The same NHS login |
| **On by default** | No |
| **Format** | Web page for the list, PDF for the letters |

**Retrieves:** hospital letters, with their text.

**To add**

- Appointments
- Forms
- Text message login, for people without NHS login. It needs a new code each time, so it can't refresh by itself

**Needs testing**

- People with letters from more than one hospital

**Good to know:** the letters list is read from a web page, so a redesign can break it.

### Home Assistant sensors

| | |
| --- | --- |
| **Login** | None |
| **On by default** | No |

**Retrieves:** any sensors you choose, such as a watch, scales or a blood pressure monitor. They're only used in the AI review.

## Possible future sources

| Source | Login | What it could add | What's known |
| --- | --- | --- | --- |
| [SystmOnline](https://systmonline.tpp-uk.com) | Its own username and password | Messages from SystmOne practices | Most of the rest is already in the NHS App. NHS login only reaches its request forms |
| [Patients Know Best](https://my.patientsknowbest.com) | NHS login | Hospital results, letters and care plans | Only useful if your hospital uses it. Needs someone with an account |
| Graphnet (myCareCentric) | NHS login | A shared GP and hospital record | Each area decides whether patients get access |
| [Patient Access](https://www.patientaccess.com) | NHS login or its own account | The GP record at EMIS practices | Probably overlaps with the NHS App |
| MyChart | Differs by hospital | Results, letters and appointments from hospitals that use Epic | Each hospital has its own website |
| Other hospital portals, such as Netcall, Zesty and Dedalus | Differs by hospital | Letters, appointments and questionnaires | The NHS App links to them. Not looked at yet |
| Import folder | None | Records a hospital or practice sends you as files | The plugin can already read PDF, Word and scanned files |

The best sources to add use NHS login, and hold something the NHS App doesn't.

## Help with a source

If you have data in something listed under "To add" or "Needs testing", or an account with a possible future source, please [open an issue](https://github.com/kolonuk/ha-nhs-records/issues). [docs/development.md](docs/development.md) explains how sources are built.
