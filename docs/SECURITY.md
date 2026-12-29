# Threat model

What this plugin defends, against whom, and what we accept. Use it to judge a change or a review
finding. To report a vulnerability, use the root [SECURITY.md](../SECURITY.md).

Items marked *(inferred)* were worked out from the code and past decisions, not stated by the
maintainer.

## What we protect, most important first

1. **Real consent.** A flagged command runs only if a person chose that, and only as widely as Hermes offered.
2. **An honest card.** The person sees the real command, and can tell it from the AI's words.
3. **The command text.** It may hold private data. It goes only to the AI provider set up in Hermes.
4. **A working prompt.** If the plugin breaks, the person still gets asked.

## Who might attack

| Source | Trusted? | Why |
|---|---|---|
| The command, script and description | **No** | A web page or file may have steered the agent that wrote them |
| The AI's summary | **No** | The command can try to steer it |
| Hermes, and the person answering | Yes | Hermes owns detection, permission and execution |
| Other plugins in the same Hermes | Yes | They share the process, so we cannot defend against them |
| Pull requests and workflow inputs | **No** | The repository is public |

## Threats and defenses

| Threat | Defense | Where |
|---|---|---|
| The plugin approves by itself or too widely | Only an answer from Hermes' own prompt becomes an approval, and in a gateway session a subagent's automatic callback is never used. `clamp()` narrows it to what Hermes offered. Anything unrecognized is a deny. | `tldr/redispatch.py` |
| A command tells the AI to call it safe | Shell comments are removed, the text sits inside a random tag, and the AI is told to ignore instructions in it. The real command is always shown. | `tldr/summarize.py` |
| The end of a long command is hidden from the AI | The AI is told the text was cut and that risk must not be LOW | `tldr/summarize.py` |
| The summary imitates the card or carries `/approve` | Control and invisible characters, and chat commands are removed. In the Desktop box, look-alike dividers are flattened. | `tldr/summarize.py`, `tldr/compose.py` |
| The AI warning disappears | A blank label falls back to the default | `__init__.py` |
| A late card catches the next answer | The card is withdrawn before Hermes' deadline, on `/stop`, and when Hermes has decided | `__init__.py`, `tldr/redispatch.py` |
| The plugin denies without asking | An undelivered card raises an error, so Hermes can show its own prompt. The `verify` skill checks a real terminal session. | `tldr/redispatch.py` |
| Secrets reach the AI provider | Hermes redacts the text first. This is best effort, and the README says so. | Hermes |
| A bad change enters through GitHub | Protected `main`, actions pinned to a full commit, no secrets for forks, no `pull_request_target` | `.github/` |

## Which way to fail

- **The person was asked and did not answer, or the wait was cancelled:** deny. Silence is not consent.
- **The person could not be asked:** raise an error, never deny. With `transport_fallback: builtin`
  (install step 3) Hermes then shows its own prompt.
- **The summary failed:** show the card without it.

## What we accept

These are known and are not findings by themselves:

- A summary can be wrong. It is labeled, and the command is there. Only a summary that hides or imitates
  the command is a security bug.
- The plugin uses private Hermes functions. Hermes offers no public way to do this. A daily check watches them.
- The plugin runs inside Hermes with no sandbox. Hermes requires that for approval plugins.
- The redacted command goes to the person's AI provider. That is the feature.
- Someone who already controls the person's computer, chat account or Hermes settings can approve
  commands without us *(inferred)*.
- A typed `/approve` answers the oldest waiting approval, and on older Hermes so does a Telegram button.
  That is how Hermes works.
- In a terminal session that Hermes runs without its gateway, a subagent gets Hermes' own automatic answer
  (`delegation.subagent_auto_approve`), the same as without this plugin.

## Changes that need the maintainer first

Anything that adds an answer the person did not give, sends data somewhere new, adds a dependency,
hides the command or the AI label, adds a repository secret, or widens a workflow's permissions.
