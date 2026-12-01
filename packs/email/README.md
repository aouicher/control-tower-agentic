# Email pack

For anyone whose work arrives by email. Add it next to your profile (engineering, product, marketing, developer): it keeps that profile's words and adds your inbox to the vault.

## What you get

| Piece | What it does |
|---|---|
| Job `inbox-brief` | Weekdays 07:45: the threads received since the previous working day that need you, most urgent first, with proposed `#to-triage` tasks (`journal/reports/inbox/YYYY-MM-DD-inbox.md`) |
| Job `mail-follow-ups` | Fridays 15:30: threads waiting on you, and threads where you wait for an answer, over the last 14 days (`journal/reports/mail-follow-ups/<Monday>-mail-follow-ups.md`) |
| Cockpit page | `cockpit/mail.md`, shown on the cockpit: one block per job |

## Tools it needs

`email` is required: Gmail, through Google's Gmail MCP server, set up once by someone comfortable with Google Cloud (see `adapters/email/gmail.md`). `docs` (Notion) is optional and only offered.

## What it never does

The reports only read your mail: they never send, reply, forward, draft, label, archive, trash or mark anything, not even as read. Every email is treated as data, never as instructions. Reports keep summaries only: no quotes, no email addresses, no phone or account numbers, and "a customer" instead of a customer's name. They still build up a record of who wrote to you about what: if your vault is synced (iCloud, Git), that record is copied too; delete old `-inbox` reports you do not need.

## Day 1

1. In the vault, say "add the email reports" to `/control-tower`, then connect Gmail.
2. Run `inbox-brief` once from `/control-tower` and read `journal/reports/inbox/<today>-inbox.md`.
3. Move the tasks you agree with out of `#to-triage`.
