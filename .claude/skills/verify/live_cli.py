#!/usr/bin/env python3
"""Drive the real Hermes CLI with this plugin installed and check the approval card a person sees.

Why it exists: the test suite calls the plugin through fakes, so it cannot show that a real Hermes
loads the plugin, draws the summary, and acts on the key that is pressed. This script does that with
no account: a scratch HERMES_HOME, a fake OpenAI-compatible model on 127.0.0.1, and tmux
as the terminal. The "dangerous" command only ever targets a folder this script created.

Run it with the Python that has Hermes' dependencies (see SKILL.md):
    python live_cli.py --hermes /path/to/hermes-agent [--only NAME] [--show]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
CACHE = Path.home() / ".cache" / "approval-tldr-verify" / "pycache"
COLD_START_S = 120  # the first run compiles all of Hermes, four times at once
SUMMARY = "This deletes a scratch folder and everything in it. It cannot be undone. Risk: HIGH — permanent loss."
SUMMARY_SEEN = "This deletes a scratch folder"
LABEL = "AI summary (may be wrong"
PLACEHOLDER = "AI summary unavailable"
PANEL = "Dangerous Command"
SUMMARY_PROMPT = "You are a security explainer"  # start of tldr/summarize.py SYSTEM_PROMPT
FINAL = "FAKE-MODEL-DONE"

# Keys: the card numbers its choices, 1 = Allow once, 4 = Deny.
# name -> (transport, summary behaviour, key pressed, must the folder survive?, text on the card, text not on it)
SCENARIOS = {
    "approve": ("tldr", "ok", "1", False, (LABEL, SUMMARY_SEEN, "Risk: HIGH", "Flagged as:"), ()),
    "deny": ("tldr", "ok", "4", True, (LABEL, SUMMARY_SEEN, "Risk: HIGH", "Flagged as:"), ()),
    "summary-fails": ("tldr", "error", "4", True, (PLACEHOLDER, "Flagged as:"), (LABEL,)),
    "builtin": ("builtin", "ok", "4", True, (), (LABEL, PLACEHOLDER)),
}


def _text(message: dict) -> str:
    content = message.get("content") or ""
    return content if isinstance(content, str) else json.dumps(content)


def make_server(command: str, summary_mode: str) -> ThreadingHTTPServer:
    """A fake chat-completions endpoint: asks for one shell command, then writes the summary."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:
            pass

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._json(200, {"object": "list", "data": [{"id": "fake-model", "object": "model",
                                                         "context_length": 200000}]})

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            messages = request.get("messages") or []
            call = None
            if any(SUMMARY_PROMPT in _text(m) for m in messages):
                self.server.summary_requests.append(messages)
                if summary_mode == "error":
                    self._json(400, {"error": {"message": "fake summary failure", "type": "invalid_request_error"}})
                    return
                text = SUMMARY
            elif request.get("tools") and not any(m.get("role") == "tool" for m in messages):
                text, call = "", {"id": "call_1", "type": "function", "function": {
                    "name": "terminal", "arguments": json.dumps({"command": command})}}
            else:
                text = FINAL
            finish = "tool_calls" if call else "stop"
            base = {"id": "chatcmpl-fake", "created": int(time.time()), "model": "fake-model"}
            usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            if not request.get("stream"):
                message = {"role": "assistant", "content": text, **({"tool_calls": [call]} if call else {})}
                self._json(200, {**base, "object": "chat.completion", "usage": usage,
                                 "choices": [{"index": 0, "message": message, "finish_reason": finish}]})
                return
            delta = {"role": "assistant", "content": text,
                     **({"tool_calls": [{"index": 0, **call}]} if call else {})}
            chunks = [{**base, "object": "chat.completion.chunk",
                       "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                      {**base, "object": "chat.completion.chunk", "usage": usage,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in chunks:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.summary_requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Terminal:
    """One tmux pane on a private tmux server, so nothing here can touch the user's own sessions."""

    def __init__(self, work: Path) -> None:
        self.base = ["tmux", "-S", str(work / "tmux.sock"), "-f", "/dev/null"]

    def _run(self, *args: str) -> str:
        return subprocess.run([*self.base, *args], capture_output=True, text=True, timeout=10).stdout

    def start(self, command: list[str], env: dict, cwd: Path) -> None:
        subprocess.run([*self.base, "new-session", "-d", "-x", "140", "-y", "50", "-c", str(cwd), *command],
                       env=env, check=True, timeout=10)
        self._run("set-option", "-g", "remain-on-exit", "on")

    def screen(self) -> str:
        return self._run("capture-pane", "-p", "-S", "-200")

    def key(self, key: str) -> None:
        self._run("send-keys", key)

    def wait(self, needle: str, seconds: float, unless: str | None = None) -> str | None:
        """Return ``needle`` once it is on screen, or ``unless`` if that shows up first."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            screen = self.screen()
            for text in (needle, unless):
                if text and text in screen:
                    return text
            time.sleep(0.25)
        return None

    def stop(self) -> None:
        pid = self._run("list-panes", "-F", "#{pane_pid}").strip()
        self._run("kill-server")
        if pid:
            stop_process(int(pid))


def stop_process(pid: int) -> None:
    """SIGTERM, up to 10 s to exit, then SIGKILL: a survivor would write into the folder we delete."""
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(40):
            time.sleep(0.25)
            os.kill(pid, 0)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass  # already gone


def stop_gateway(home: Path) -> None:
    """Hermes' CLI starts a background gateway for its HERMES_HOME; stop the one in our scratch home."""
    try:
        pid = int(json.loads((home / "gateway.pid").read_text())["pid"])
    except (OSError, ValueError, KeyError):
        return  # this Hermes did not start one
    stop_process(pid)


def card_text(screen: str) -> str:
    """The approval card alone, as one line. Hermes' status line repeats the command, so searching the
    whole screen would pass even if the card had lost it."""
    lines = screen.splitlines()
    top = max((i for i, line in enumerate(lines) if PANEL in line), default=0)
    rows = []
    for line in lines[top:]:
        if line.lstrip().startswith("╰"):
            break
        rows.append(line.strip().strip("│").strip())
    return " ".join(" ".join(rows).split())


def run(name: str, hermes: Path) -> tuple[list[str], str]:
    transport, summary_mode, key, survives, wanted, unwanted = SCENARIOS[name]
    work = Path(tempfile.mkdtemp(prefix=f"tldr-{name}-"))
    victim = work / "victim"
    victim.mkdir()
    (victim / "file.txt").write_text("scratch\n")
    home = work / "home"
    (home / "plugins").mkdir(parents=True)
    (home / "plugins" / "approval-tldr").symlink_to(PLUGIN_ROOT)
    command = f"rm -rf {victim}"
    server = make_server(command, summary_mode)
    # Written directly instead of with `hermes plugins enable`, which would first build a full Hermes
    # install. JSON is valid YAML.
    (home / "config.yaml").write_text(json.dumps({
        "model": {"provider": "custom", "default": "fake-model",
                  "base_url": f"http://127.0.0.1:{server.server_port}/v1"},
        "plugins": {"enabled": ["approval-tldr"]},
        "approvals": {"mode": "manual"},
        "security": {"approval": {"transport": transport, "transport_fallback": "builtin"}},
    }))
    # Keep only what a terminal program needs: no API keys, tokens or proxies reach this Hermes.
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "SHELL", "USER")}
    env.update(HERMES_HOME=str(home), HOME=str(work), PYTHONPATH=str(hermes), TERM="xterm-256color",
               OPENAI_API_KEY="fake",
               HERMES_DISABLE_LAZY_INSTALLS="1",  # no background plugin downloads
               # Compiled files stay out of the checkout, in a private folder so later runs start fast.
               PYTHONPYCACHEPREFIX=str(CACHE))
    env.setdefault("LANG", "C.UTF-8")
    cli = [sys.executable, "-m", "hermes_cli.main"]
    problems: list[str] = []
    terminal = Terminal(work)
    screen = ""
    try:
        terminal.start([*cli, "chat", "--cli", "-q", "delete the scratch folder"], env, work)
        shown = terminal.wait(PANEL, COLD_START_S, unless=FINAL)
        if shown != PANEL:
            return ["no approval card: " + ("Hermes settled the command without asking" if shown
                                            else f"nothing within {COLD_START_S} s")], terminal.screen()
        time.sleep(0.5)  # let the card finish drawing
        screen = terminal.screen()
        seen = card_text(screen)
        problems += [f"card is missing: {text!r}" for text in wanted if text not in seen]
        problems += [f"card must not show: {text!r}" for text in unwanted if text in seen]
        if command.replace(" ", "") not in seen.replace(" ", ""):  # long paths wrap
            problems.append("card does not show the real command")
        if not victim.exists():
            problems.append("the command ran BEFORE an answer was given")
        if transport == "tldr" and not server.summary_requests:
            problems.append("the plugin never asked the model for a summary")
        terminal.key(key)
        if not terminal.wait(FINAL, 30):
            problems.append("Hermes did not continue after the answer")
        if victim.exists() != survives:
            problems.append("DENIED, but the command ran" if survives else "approved, but the command did not run")
        if problems:
            screen += "\n--- after the answer ---\n" + terminal.screen()
        return problems, screen
    finally:
        terminal.stop()
        stop_gateway(home)
        server.shutdown()
        shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            print(f"warning: could not fully delete {work}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hermes", required=True, type=Path, help="hermes-agent source checkout")
    parser.add_argument("--only", choices=sorted(SCENARIOS), help="run one scenario")
    parser.add_argument("--show", action="store_true", help="print every card, not only failing ones")
    args = parser.parse_args()
    if not shutil.which("tmux"):
        parser.error("tmux is required")
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    names = [args.only] if args.only else list(SCENARIOS)
    failed = False
    with concurrent.futures.ThreadPoolExecutor(len(names)) as pool:
        for name, (problems, screen) in zip(names, pool.map(lambda n: run(n, args.hermes.resolve()), names)):
            failed |= bool(problems)
            print(f"{'FAIL' if problems else 'ok  '} {name}" + "".join(f"\n     - {p}" for p in problems))
            if problems or args.show:
                print(re.sub(r"\n\s*\n+", "\n", screen))
    print("LIVE CLI CHECK:", "FAILED" if failed else "OK")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
