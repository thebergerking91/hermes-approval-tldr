---
name: verify
description: Use when a change to this plugin needs checking before a commit, pull request or release, when Hermes ships a new version, or when asked whether approval-tldr still works on the CLI, Telegram or Desktop.
---

# Verify approval-tldr

Passing tests are not enough here. The suite calls the plugin through fakes, so it once passed on
every Hermes version while real terminal sessions denied every command without showing a card. The
live check is what catches that.

Everything below runs in a cloud session. It needs no account, API key or Hermes install.
Hermes tries to reach its own website; a refused connection there is harmless.

## 1. Set up once per session (about 1 minute)

```bash
W=$HOME/.cache/approval-tldr-verify; mkdir -p -m 700 "$W"; rm -rf "$W/stable" "$W/main"
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=advice.detachedHead GIT_CONFIG_VALUE_0=false
R=https://github.com/NousResearch/hermes-agent
TAG=$(git ls-remote --tags $R | sed 's|.*tags/||' | grep -E '^v[0-9]{1,2}\.[0-9]+\.[0-9]+$' | sort -V | tail -1)
git clone -q --depth 1 --branch "$TAG" $R "$W/stable" & git clone -q --depth 1 $R "$W/main" & wait
uv venv -q --clear --python 3.14 "$W/venv"
VIRTUAL_ENV="$W/venv" uv pip install -q -r "$W/stable/pyproject.toml" pytest
```

Clone with `--depth 1`: the full history takes minutes. Hermes pins its packages for Python 3.14
only, so an older Python installs almost nothing. The live check also needs `tmux`.

## 2. Run all four checks on both versions

`stable` is what users have. `main` is an early warning.
The first run takes about 3 minutes because Hermes compiles; later runs take about 1.5.

```bash
W=$HOME/.cache/approval-tldr-verify
export PYTHONDONTWRITEBYTECODE=1 COLUMNS=200
for v in stable main; do
  (export PYTHONPATH="$W/$v"; py="$W/venv/bin/python"; h() { HERMES_HOME=$(mktemp -d) "$@"; }
   { h $py -m pytest tests -q; h $py scripts/seam_check.py
     h $py -m hermes_cli.main plugins validate .; h $py -m hermes_cli.main plugins doctor . --ci
   } > "$W/$v.log" 2>&1) &
done; wait
grep -E "passed|failed|^FAILED|SEAM CHECK|Validation|hook\(s\)" "$W"/{stable,main}.log
for v in stable main; do "$W/venv/bin/python" .claude/skills/verify/live_cli.py --hermes "$W/$v"; done
```

| Check | Good result |
|---|---|
| Tests | `N passed`, none failed |
| Seam check | `SEAM CHECK: OK` |
| Validate | `Validation passed.` One warning about private core imports is expected. |
| Doctor | `2 hook(s)` |
| Live check | `LIVE CLI CHECK: OK` |

`live_cli.py` starts the real Hermes CLI in tmux with a fake local model, reads the card off the
screen, presses a key, and checks whether the command really ran. It covers approve, deny, a failed
summary, and Hermes' built-in prompt as a control. Add `--show` to see the cards.

## 3. Read a failure

- **`builtin` fails too:** Hermes or this environment changed, not the plugin. Run with `--show`.
- **"settled the command without asking":** the plugin answered for the person. Treat it as the most
  serious bug this plugin can have.
- **Only `main` fails:** follow "When upstream changes" in `docs/ARCHITECTURE.md`.
- **A behavior change passes everything:** add a test or a live scenario that fails without it.

## 4. Report what was not covered

The live check does not start a subagent; tests cover that path. No check here draws a real Telegram, Discord or Desktop card. The tests use Hermes' real approval
queue for those, with a fake card. If the change touches `tldr/compose.py`, `tldr/redispatch.py` or
the hooks, say that those cards were not seen live and ask the maintainer to try one:
`python -c "print(1)"` from that app is enough to raise a card.

Report the Hermes versions used, each result, and anything skipped with the reason.
