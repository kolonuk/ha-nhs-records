# NHS Records for Home Assistant

<img src="custom_components/nhs_records/brand/icon.png" width="96" align="right" alt="">

See your NHS health record in Home Assistant: GP record, test results, appointments, messages, letters and prescriptions, on a page in the sidebar and as sensors you can use in automations. [docs/sources.md](docs/sources.md) lists where the data comes from, and what's planned.

Not affiliated with the NHS.

**DO NOT JUST TRUST THIS PROJECT!** Why not? This plugin allows you to import your NHS records in to HA. However, what else does it actually do? ONLY **you** can decide if this is trustworthy, and to do that you need to check the code. You need to make sure that this project doesn't send your data to some third party in China or Russia.

Myself, I know it's safe, because I wrote it for a particular purpose just for me, but you need to have that same confidence.

## What you get

- An **NHS** page in the Home Assistant sidebar, for each person you link. From the top: the AI review, what needs doing, appointments, prescriptions and medicines, test results, then one list of documents, messages, letters and GP visits, newest first.
- A **to-do list** that fills itself: cancelled hospital appointments to rebook, hospital documents that need a response, and prescriptions to collect. Tick an item to hide it.
- A **health calendar** with appointments and test results. A GP appointment that has been cancelled (it's gone from your NHS App list but the surgery's reminder message is still there) shows as *Cancelled*, and gets a rebook item on the to-do list.
- An optional **AI helper**: reads scanned letters, and writes a plain-English review of your record (see below).
- Sensors you can use in automations:

  | Sensor | Shows |
  | --- | --- |
  | Test results | How many, with the newest 200 and their text. Includes earlier years, as far back as your practice allows |
  | Latest test result | The newest one |
  | Next appointment | When your next appointment is (GP or hospital) |
  | Messages | How many messages and letters you have from the NHS App and any third-party services, with their text |
  | Latest message or letter | When the newest one arrived, from any source, including your GP and hospital records |
  | Actions needed | How many things need doing |
  | Repeat prescriptions | Your repeat medicines |
  | Current medicines | What you're currently prescribed |
  | GP visits | Dated entries in your GP record: who you saw, where, and what was written down. Includes phone calls and notes the practice made. Lists the newest 200. Only from practices that use SystmOne |
  | Documents | Letters and documents, with their text where it can be read |
  | Height, Weight, BMI (GP record) | What your GP practice has recorded, with the history |
  | AI review | The AI helper's review (only if you turn it on) |

Letters and documents are read as text when they're web pages, Word files (.doc and .docx), RTF or PDFs that contain text. Scanned PDFs and images need the AI helper (below); without it they're listed but not shown.

Every medicine shows when it was prescribed. Repeat medicines are current; a one-off course counts as current for 30 days and is then listed as finished. Anything prescribed in the last two weeks appears on the to-do list as something to collect (the NHS App doesn't say whether it has been collected).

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

## Optional: AI helper

Open the integration, select Configure, and choose an **AI helper**: any AI task you already have in Home Assistant, such as Claude or Ollama. With it on:

- Scanned letters are read and turned into text, in the background, once each. A local model can take a few minutes a page.
- A short plain-English **review** of your record is written for you: what's new, what needs attention, and questions to ask your GP. It's a starting point for a conversation, not medical advice, and it can be wrong.

Choose when it's written under **Write an AI review**:

| Choice | When |
| --- | --- |
| When something has changed (the default) | After a refresh, if your record has changed or a sensor reading is unusual. At least once a week |
| After every refresh | At most once a day |
| Only when I press the button | Never by itself |

You can also press **Review with AI** at any time. If the AI can't be reached, an automatic review is tried again every hour, up to six times. After a failure the **AI review** sensor shows *Failed*, and the last good review is kept.

### Add your own data to the review

1. Open the integration and select **Configure**.
2. Choose an **AI helper**.
3. Under **Other health sensors for the AI review**, pick sensors from your watch, scales, blood pressure monitor, CPAP machine and so on.

- The AI sees each sensor's name, value and unit, so give sensors clear names.
- Sensors with long-term statistics also show the last three days, the last week and the month before. Readings that are unusual for you, or haven't changed for days, are pointed out.
- Only sensors can be picked. For anything else, such as a number helper, make a template sensor first.

### How much fits

An AI can only read so much at once (its *context window*). For Ollama this is read from its settings in Home Assistant, and cloud services are assumed to read 200,000 tokens. Anything else is treated as small. Your whole record is sent if it fits, leaving room for the answer. If it doesn't, the oldest letters, results and visits are left out first and long ones are shortened. Cloud services charge by length, so a long record costs more with each review. If your sensors don't all fit, the most unusual ones are kept.

To give Ollama more room, open its integration, configure the AI task, and raise **Context window size**. This uses more memory, and too much makes it slow.

### Check what is sent

On the NHS page, select **Check what is sent to the AI**. It shows the exact text, how much room is used, and problems such as sensors with no value. Nothing is sent. The same check is available as the `nhs_records.preview_ai_prompt` action, under Developer tools.

Anything the AI is given leaves your control if the AI is a cloud service, so a local one such as Ollama keeps it on your network.

### Get told when something arrives

The **New message or letter** event fires for each new message or letter, whichever source it came from: the NHS App, your GP or hospital record, or a third-party service. It has the source, sender, title and date, but not the text. What is already there when you first set up a source doesn't fire it.

For a phone notification, make an automation with the event entity as a state trigger, and use its `source` and `sender` attributes in the message.

## Optional: third-party services

Some GP practices and hospitals send messages and letters through other services. Open the integration, select **Configure**, and turn on the ones you use under **Third-party services**:

- **Accurx**: messages and attachments from GP practices and hospitals ([accurx.nhs.uk](https://accurx.nhs.uk)).
- **DrDoctor**: letters from hospitals ([my.drdoctor.co.uk](https://my.drdoctor.co.uk)).

Everything from them appears with your NHS App messages, marked with where it came from. If the same message arrives by two routes, it's shown once.

Before you turn one on, sign in to its website once yourself with the **NHS login** button and check your messages are there. Your NHS login must have full identity checks (proof of ID). DrDoctor only shows that button on some hospitals' pages, so use the link your hospital gave you.

- They use the NHS login you've already set up, so there's nothing else to enter, and they never send a text message.
- The plugin opens every message and downloads each attachment once, so the sender may see them as read.
- If you use an AI helper, it is given their text.
- DrDoctor's letters are read from its web pages, so that can stop working if they change. If a service fails, the NHS page and the `errors` attribute of the **Messages** sensor say why, and everything else still updates.
- This isn't made or approved by Accurx or DrDoctor.

## Seeing more of your GP record

Many practices only show entries from a certain date. If your older results, visits or documents are missing in the NHS App too, ask your practice for full online access to your record, including historic entries.

Once they turn it on, older test results appear by themselves: straight away if older visits appear in your record too, otherwise within a week. A long history arrives in stages, because the text of at most 60 results is fetched at each refresh.

## Missing parts: help wanted

These aren't in the plugin yet. The current developer has no data in these sections, so can't see what the NHS sends or check that it works. They need someone who **does** have data there to develop and test them.

- Allergies, health problems and vaccinations
- GP visits for practices that don't use SystmOne, such as EMIS
- Hospital referrals, waiting times and patient-initiated follow-up
- DrDoctor appointments and forms

[docs/sources.md](docs/sources.md) has the full list for each source, and ideas for new ones.

The rest of the plugin has only been tested with a practice that uses SystmOne. Reports from people at EMIS practices are welcome, whether it works or not.

**To help:** check that you can see the section in the NHS App or on DrDoctor's website, then [open an issue](https://github.com/kolonuk/ha-nhs-records/issues) saying which one, or send a pull request. [docs/development.md](docs/development.md) explains how the plugin is put together.

**Never post your own health data, NHS number, password or cookies.** To show what the data looks like, share only the field names, with made-up values.

## Good to know

- **Text messages.** Only setting up and re-authenticating sends a 2FA text message. If the NHS stops trusting Home Assistant, you'll get a prompt to re-authenticate and enter a new code.
- **Too many texts.** NHS login limits how many codes you can ask for in a 15 minute cycle.
- **Wrong password message.** Check you can sign in at [nhsapp.service.nhs.uk](https://www.nhsapp.service.nhs.uk) with the same details. Errors are written to the Home Assistant log (search for `nhs_records`).
- **Updating.** In HACS, update when a new release shows up, then restart Home Assistant.

## Privacy

Your NHS password, a device token and your record (including the text of your letters and documents) are stored by Home Assistant, which doesn't encrypt its storage, so look after your backups. Anyone who can log in to your Home Assistant can see the NHS page and sensors.

## Developers

See [docs/development.md](docs/development.md).

## Licence

MIT. See [LICENSE](LICENSE).
