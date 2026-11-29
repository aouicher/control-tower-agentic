# What you can do

Everything you can ask the control tower, in one place. Most of it is your daily work: starting the day, writing up a meeting, keeping track of decisions, risks and tasks. Looking after the kit itself is the smaller part, at the end.

You don't need to remember any of this: in the vault, say **help** (or `/control-tower help`) and Claude lists what your vault can do, with what to type, then offers the actions that fit the moment. For the daily rhythm, with examples by profile, see [Using it every day](daily-use.md).

## Every day

| What you want | What to type | What you get |
|---|---|---|
| Start the day | `/today` | Today's daily note and `cockpit/today.md`: priorities, agenda, the tasks to sort |
| Write up a meeting | `/meeting 1-1 casey`, `/meeting squad`, `/meeting <type>`, then paste your notes or the transcript | A meeting note in `journal/meetings/<type>/` (one-to-ones in a folder per person), named after its date, with decisions filed and each action proposed to the note it belongs to (after your yes) |
| Sort what you captured | `/inbox` | Each note of `_inbox/` filed where it belongs (project, person, decision, risk, library), with its properties and tasks, after your yes |
| Learn about a topic | `/research <topic>` | A sourced note in `library/`, the vault searched before the web |

## Without a command, in your own words

| You say | Claude |
|---|---|
| "note in the inbox: ask finance about the Q1 budget" | Captures it in `_inbox/`, sorted later with `/inbox` |
| "record the decision: we keep the in-house flag service, because..." | A decision note in `work/decisions/` with context, options and outcome |
| "add a risk: the agency may miss the 12/03 deadline, impact high" | A risk note in `work/risks/`, shown on the cockpit |
| "create a project note for the checkout revamp, owner me, due 15/12" | A project note from the template, ready for the dashboards |
| "add a task: send the contract to legal, for Friday" | A task with its due date in the note it belongs to |
| "what do we know about the pricing change?" | An answer from your notes, with links to them |

Ticking a task in Obsidian (`- [x]`) closes it.

## Every week

| What you want | What to type | What you get |
|---|---|---|
| Review the week | `/weekly-review` | Done and open tasks, trends, top 3 for next week, duplicate tasks |
| See where your time went | `/time-review` | Your calendar by category, with a short reading |

## Your profiles

Each profile adds its own commands. A vault has those of the profiles you chose.

| Profile | Command | What it does |
|---|---|---|
| Engineering | `/weekly-digest` | Weekly delivery digest: merged pull requests per team, sprint status, blocked and in-review items |
| Engineering | `/postmortem` | A blameless postmortem with a sourced timeline, root cause, impact and follow-ups |
| Engineering | `/adr` | An architecture decision record in the repository, indexed in the vault |
| Engineering | `/questionnaire-answer` | Answers to a security or due-diligence questionnaire, with evidence and gaps |
| Developer | `/standup` | Yesterday, today and blockers, from git history and closed tickets |
| Developer | `/review-queue` | Pull requests waiting for your review, yours with their review and CI state |
| Developer | `/worklog` | A dated entry in today's note: a decision, a finding, a link |
| Developer | `/debug-journal` | A debugging session turned into a note: symptom, hypotheses, root cause, fix |
| Product | `/discovery-notes` | An anonymised interview note from a transcript: pains, jobs to be done, surprises |
| Product | `/prd-draft` | A requirements note: problem, users, goals, requirements, metrics, open questions |
| Product | `/prioritize` | Opportunities ranked with RICE in `cockpit/roadmap.md` |
| Product | `/product-weekly` | Shipped, in progress, blocked, metric movements, decisions needed |
| Marketing | `/campaign-brief` | A campaign note: audience, message, channels, budget, KPIs, timeline |
| Marketing | `/content-calendar` | The next two weeks of content, with gaps and clashes |
| Marketing | `/weekly-metrics` | Traffic, conversion and campaign results of the week |
| Marketing | `/competitor-watch` | Competitors' recent moves, in a sourced note |

## Your reports

Reports run on their own, at the days and times shown by "check my setup", and write into `journal/reports/`, one folder per kind of report. Their short summaries are on the cockpit. You can also say "run the triage now", "move the triage to 9:00" or "stop the debt review".

## Looking after the kit

| You say | Claude |
|---|---|
| "check my setup" | What is installed, what runs when, what needs your attention |
| "connect Notion" (or any tool) | Adds the connection and has you sign in when the tool allows it |
| "every Monday, sum up my tickets" | Writes a report of your own, tries it with you, schedules it |
| "add the email profile", "write my notes in Deutsch" | Changes your setup after showing what changes |
| "fix my job", or `/job-permissions` | Explains what a report was refused and asks whether to allow it |
| "update the kit", "uninstall" | Updates or removes the kit; your notes are never removed |

All of these go through `/control-tower`, the front desk of the vault.
