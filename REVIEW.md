# Review guide

For anyone, person or AI, reviewing a change here. Read `docs/SECURITY.md` first: it says what matters
and what is already accepted.

## Always important

- A path where a command is approved without a person's answer, or more widely than Hermes offered.
- A path where a command is denied or dropped although the person could have been asked.
- The real command, Hermes' reason, or the AI label missing from a card, or text that can imitate them.
- Command text sent, logged or stored anywhere new.
- An exception that escapes a hook, or a wait that can outlast Hermes' deadline.
- A Hermes internal used without all three: an adapter in `tldr/redispatch.py`, a row in
  `scripts/seam_check.py`, and the list in `docs/ARCHITECTURE.md`.
- A workflow action not pinned to a full commit, or event text placed inside a `run:` line.
- A personal name or email address in a file.

## Worth a comment

- Behavior changed with no failing-first test, no `CHANGELOG.md` entry, or a README that is now wrong.
- A claim in the pull request that nothing in it supports, such as "tested" with no version named.

## Skip

- Style, naming and line length.
- Anything under "What we accept" in `docs/SECURITY.md`.
- Private Hermes imports that already have an adapter.

Give the file, the line, and a concrete way the problem happens. If you cannot describe how it goes
wrong, leave it out. Finding nothing is a fine result.
