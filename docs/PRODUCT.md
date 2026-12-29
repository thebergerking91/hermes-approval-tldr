# Product principles

What this plugin is for and how to choose when a decision is unclear. Read it before changing
behavior. How things look is in [DESIGN.md](DESIGN.md); what we defend against is in
[SECURITY.md](SECURITY.md).

Principles marked *(inferred)* were worked out from the code and past decisions, not stated by the
maintainer. Correct them here if they are wrong.

## Who it is for

A person who uses Hermes Agent and is not a programmer. Hermes stops and asks "Approve this?" above a
raw shell command. They cannot tell a harmless cleanup from one that destroys their work, so they
approve everything or deny everything.

## The promise

Every approval prompt the plugin handles says, in one plain paragraph, what the command does, what it
touches, whether it can be undone, and how risky it is. The person then makes a real choice.

## Principles

1. **The person decides.** The plugin explains and passes the answer on. It never decides, never
   recommends an answer, and never widens what Hermes offered.
2. **A question always reaches the person.** If the summary fails, show the prompt without it. If the
   plugin fails, let Hermes show its own prompt. Quietly settling a command is the worst bug we can ship.
3. **The real command stays available.** The summary sits beside the command and never replaces it.
4. **Say that it can be wrong.** Every summary is labeled as AI-written. The label cannot be blanked.
5. **Plain English beats complete.** Short sentences and no jargon. One paragraph is the limit.
6. **Fit into Hermes.** Use the cards, buttons and terminal prompt people already know. No new app,
   window or account.
7. **Stay small** *(inferred)*. Standard library only, few settings, sensible defaults. A setting must
   earn its place by solving a problem someone has.
8. **Work on the Hermes people have** *(inferred)*. The newest stable release matters most, older
   supported versions keep working, and `main` is an early warning.
9. **Speed matters, but less than an answer** *(inferred)*. Aim for about 3 seconds. Never use more
   than half of the time the person has to respond.

## What we will not build

- Auto-approve, auto-deny, or "approve if LOW risk".
- A replacement for Hermes' own danger detection or smart approvals.
- Changes to Hermes' code while it runs.
- Telemetry, or any network call beyond the summary request *(inferred)*.

## When to retire it

If Hermes ships its own plain-English summary, point people to that.
