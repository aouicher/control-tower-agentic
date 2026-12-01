# Packs

A pack is a profile, or an add-on (`"kind": "addon"` in `pack.json`: it is not offered as a profile and goes next to one): it overlays the core vault with extra skills, templates, dashboards, cockpit pages, scheduled jobs and cloud routines. Install one or several; they never collide (this is tested).

| Pack | For | Skills | Jobs | Needs |
|---|---|---|---|---|
| `engineering` | Engineering leaders | weekly-digest, postmortem, adr, questionnaire-answer | morning-triage, service-health, debt-review, weekly-digest | calendar; optional tracker, code, errors, quality, logs, email, docs |
| `developer` | Developers | standup, review-queue, worklog, debug-journal | morning-prs, weekly-wrap | code; optional tracker, errors, calendar, email, docs |
| `product` | Product managers | discovery-notes, prioritize, prd-draft, product-weekly | product-weekly, feedback-digest | calendar; optional tracker, analytics, crm, email, docs |
| `marketing` | Marketing leads | campaign-brief, content-calendar, weekly-metrics, competitor-watch | weekly-metrics, content-reminders | none required; optional analytics, crm, tracker, calendar, email, docs |
| `email` (add-on) | Anyone whose work arrives by email, next to another profile | none | inbox-brief, mail-follow-ups | email (Gmail); optional docs |

The guided install asks for profiles first and offers the email add-on only when you tick Gmail among your tools.

Every role pack except email also ships cloud routines (`daily-note`, `weekly-review`, `morning-brief`; engineering adds `overnight-health`, which only reports the services the local `service-health` job did not cover) in `packs/<id>/routines/`, and a README in its folder. A routine is offered only when its required connectors have a tool; `/install-control-tower routines` creates the ones you choose on claude.ai (see [scheduling](scheduling.md#cloud-routines)).

## Vocabulary

Each pack renames a few words so the vault speaks your language. Marketing, for example, shows *campaigns* instead of *workstreams* and *teammates* instead of *people*. Folder names and property values stay stable, so packs can be mixed.

## Jobs need their tools

A job is installed only if every capability it needs has a tool. Choose `none` for a capability and the jobs that depend on it are skipped; the installer lists them. Skills always install, and work with whatever you paste or connect.

## Changing schedules

Defaults are in each `job.json`. Override at install time with the answers file:

```json
"jobs": {"morning-prs": {"time": "07:15", "days": "mon,wed"}}
```

## Writing your own pack

See [docs/design/pack-spec.md](design/pack-spec.md) and [CONTRIBUTING.md](../CONTRIBUTING.md). A pack is a folder with `pack.json`, `vocabulary.json`, `vault/`, `jobs/` and `routines/`; the test suite checks it automatically.
