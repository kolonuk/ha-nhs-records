# NHS Records for Home Assistant

<img src="custom_components/nhs_records/brand/icon.png" width="96" align="right" alt="">

See your NHS health record in Home Assistant: test results, appointments, repeat prescriptions, medicines and documents, on a page in the sidebar and as sensors you can use in automations.

Not affiliated with the NHS.

**DO NOT JUST TRUST THIS PROJECT!** Why not? This plugin allows you to import your NHS records in to HA. However, what else does it actually do? ONLY **you** can decide if this is trustworthy, and to do that you need to check the code. You need to make sure that this project doesn't send your data to some third party in China or Russia.

Myself, I know it's safe, because I wrote it for a particular purpose just for me, but you need to have that same confidence.

## What you get

- An **NHS** page in the Home Assistant sidebar, for each person you link. It shows what needs doing, GP and hospital appointments, messages, test results, letters and documents you can open and read, repeat prescriptions and current medicines.
- A **to-do list** that fills itself: cancelled hospital appointments to rebook, new hospital documents, prescriptions to collect and unread messages. Tick an item to clear it: ticking a message marks it as read on the NHS App too, and ticking anything else just hides it.
- A **health calendar** with appointments and test results. A GP appointment that has been cancelled (it's gone from your NHS App list but the surgery's reminder message is still there) shows as *Cancelled*, and gets a rebook item on the to-do list.
- An optional **AI helper**: reads scanned letters, and writes a plain-English review of your record (see below).
- Sensors you can use in automations:

  | Sensor | Shows |
  | --- | --- |
  | Test results | How many, with the list and result text |
  | Latest test result | The newest one |
  | Next appointment | When your next appointment is (GP or hospital) |
  | Unread messages | How many, with all messages and their text. A **Mark all messages as read** button and a `nhs_records.mark_message_read` service clear them |
  | Actions needed | How many things need doing |
  | Repeat prescriptions | Your repeat medicines |
  | Current medicines | What you're currently prescribed |
  | Documents | Letters and documents, with their text where it can be read |
  | Height, Weight, BMI (GP record) | What your GP practice has recorded, with the history |
  | AI review | The AI helper's review (only if you turn it on) |

Letters and documents are read as text when they're web pages, Word files or RTF. PDFs and scanned images need the AI helper (below); without it they're listed but not shown.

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

- Scanned letters and PDFs are read and turned into text, in the background, once each. A local model can take a few minutes a page.
- A **Review with AI** button (on the NHS page, and as a button entity) writes a short plain-English review: what's new, what needs attention, and questions to ask your GP. It's a starting point for a conversation, not medical advice, and it can be wrong.
- You can also pick other sensors (a watch, scales, a sleep machine) to include in that review. For each one it sees today's value and the last few days, and is told when a value hasn't changed for days.

The review has to fit the AI's context window. Ollama defaults to 8192 tokens, and a thinking model uses many of those before it answers, so the review is kept short and the prompt trimmed. If an answer comes back empty, the plugin asks once more; if your model still struggles, give it a larger context window.

Anything the AI is given leaves Home Assistant if the AI is a cloud service, so a local one such as Ollama keeps it on your network. It is off unless you choose one.

## Good to know

- **Text messages.** Only setting up and re-authenticating send a text. A normal refresh never does. If the NHS stops trusting Home Assistant, you'll get a prompt to re-authenticate and enter a new code.
- **Too many texts.** NHS login limits how many codes you can ask for. If you see that message, wait 15 minutes.
- **Wrong password message.** Check you can sign in at [nhsapp.service.nhs.uk](https://www.nhsapp.service.nhs.uk) with the same details. Errors are written to the Home Assistant log (search for `nhs_records`).
- **Updating.** In HACS, update when a new release shows up, then restart Home Assistant.

## Privacy

Your NHS password, a device token and your record (including the text of your letters and documents) are stored by Home Assistant, which doesn't encrypt its storage, so look after your backups. Anyone who can log in to your Home Assistant can see the NHS page and sensors. Nothing is sent anywhere except to NHS servers and, if you turn it on, the AI helper you choose.

## Developers

See [docs/development.md](docs/development.md).

## Licence

MIT. See [LICENSE](LICENSE).
