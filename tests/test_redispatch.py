"""Re-dispatch: gateway/CLI choice mapping, narrowing to allowed choices, upstream-drift errors."""

from __future__ import annotations

import pytest

from hermes_cli.approval_transport import ApprovalRequest


def make_request(surface="gateway", allow_session=True, allow_permanent=True):
    return ApprovalRequest.create(
        command="rm -rf /tmp/x", description="recursive delete", pattern_key="rm_recursive",
        pattern_keys=("rm_recursive", "other"), session_key="sess-1", surface=surface,
        allow_session=allow_session, allow_permanent=allow_permanent, timeout_seconds=5)


def make_entry(stash_mod, cli_callback=None, platform=""):
    return stash_mod.StashEntry(session_key="sess-1", surface="transport:tldr", platform=platform,
                                source="", agent_tid=1, cli_callback=cli_callback)


GATEWAY_CASES = [
    ({"resolved": True, "choice": "once"}, "once"),
    ({"resolved": True, "choice": "session"}, "session"),
    ({"resolved": True, "choice": "always"}, "always"),
    ({"resolved": True, "choice": "deny"}, "deny"),
    ({"resolved": True, "choice": None}, "deny"),
    ({"resolved": True, "choice": "once", "cancelled": "interrupted"}, "deny"),
    ({"resolved": False, "choice": "once"}, "deny"),
    ({"resolved": False, "choice": None}, "deny"),
    ({}, "deny"),
]


@pytest.mark.parametrize("decision,expected", GATEWAY_CASES)
def test_gateway_mapping(redispatch_mod, stash_mod, monkeypatch, decision, expected):
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision", lambda sk, cb, data, **kw: decision)
    assert redispatch_mod.redispatch(make_request(), make_entry(stash_mod), "cmd", "desc") == expected


@pytest.mark.parametrize("decision", [{"resolved": False, "choice": None, "notify_failed": True},
                                      {"notify_failed": True, "resolved": True, "choice": "once"}])
def test_gateway_notify_failed_raises_for_builtin_fallback(redispatch_mod, stash_mod, monkeypatch, decision):
    """The card never reached anyone: that is a transport failure, not a user denial."""
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision", lambda sk, cb, data, **kw: decision)
    with pytest.raises(RuntimeError, match="could not be delivered"):
        redispatch_mod.redispatch(make_request(), make_entry(stash_mod), "cmd", "desc")


# (allow_session, allow_permanent, answer) -> what stock Hermes grants for that answer.
NARROWING_CASES = [
    # once/deny card (one-shot request): a wider approval still runs it once; nothing else is consent
    (False, False, "once", "once"), (False, False, "session", "once"), (False, False, "always", "once"),
    (False, False, "deny", "deny"), (False, False, "root", "deny"), (False, False, "ONCE", "deny"),
    (False, False, "", "deny"),
    # no Always tier (Hermes main, approvals.shared_chat_always: false): always settles as session
    (True, False, "once", "once"), (True, False, "session", "session"), (True, False, "always", "session"),
    (True, False, "deny", "deny"),
    # everything offered: nothing is changed
    (True, True, "once", "once"), (True, True, "session", "session"), (True, True, "always", "always"),
    (True, True, "deny", "deny"), (True, True, "root", "deny"),
]


@pytest.mark.parametrize("allow_session,allow_permanent,answer,expected", NARROWING_CASES)
def test_clamp_narrows_like_the_builtin_prompt(redispatch_mod, allow_session, allow_permanent, answer, expected):
    request = make_request(allow_session=allow_session, allow_permanent=allow_permanent)
    result = redispatch_mod.clamp(answer, request.allowed_choices)
    assert result == expected
    assert result in request.allowed_choices  # the host rejects anything else as an invalid transport


def test_gateway_narrows_to_allowed_choices(redispatch_mod, stash_mod, monkeypatch):
    request = make_request(allow_session=False, allow_permanent=False)
    assert request.allowed_choices == ("once", "deny")
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    for answer, expected in (("always", "once"), ("session", "once"), ("once", "once"),
                             ("root", "deny"), ("ONCE", "deny")):
        monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision",
                            lambda sk, cb, data, c=answer, **kw: {"resolved": True, "choice": c})
        assert redispatch_mod.redispatch(request, make_entry(stash_mod), "c", "d") == expected


def test_gateway_data_shape(redispatch_mod, stash_mod, monkeypatch):
    seen = {}
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: seen.setdefault("sk", sk) and (lambda d: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision",
                        lambda sk, cb, data, **kw: (seen.update(data=data, awaited=sk), {"resolved": True, "choice": "once"})[1])
    request = make_request()
    request_id = request.request_id
    redispatch_mod.redispatch(request, make_entry(stash_mod), "DISPLAY CMD", "DISPLAY DESC")
    assert seen["sk"] == seen["awaited"] == "sess-1"
    assert seen["data"] == {"request_id": request_id, "command": "DISPLAY CMD", "description": "DISPLAY DESC",
                            "pattern_key": "rm_recursive", "pattern_keys": ["rm_recursive", "other"],
                            "allow_permanent": True, "allow_session": True}

    request = make_request(allow_session=False, allow_permanent=False)
    redispatch_mod.redispatch(request, make_entry(stash_mod), "c", "d")
    assert seen["data"]["allow_permanent"] is False and seen["data"]["allow_session"] is False
    assert seen["data"]["smart_denied"] is True


def test_gateway_without_notifier_or_cli_raises(redispatch_mod, stash_mod, monkeypatch):
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: None)
    with pytest.raises(RuntimeError):
        redispatch_mod.redispatch(make_request(), make_entry(stash_mod), "c", "d")


def test_gateway_without_notifier_falls_through_to_cli_callback(redispatch_mod, stash_mod, monkeypatch):
    cb = lambda *a, **k: "once"  # noqa: E731
    seen = {}
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: None)
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt",
                        lambda c, d, **kw: (seen.update(kw=kw), "once")[1])
    assert redispatch_mod.redispatch(make_request(), make_entry(stash_mod, cb), "c", "d") == "once"
    assert seen["kw"]["approval_callback"] is cb


CLI_CASES = [("once", "once"), ("session", "session"), ("always", "always"), ("deny", "deny"),
             ("timeout", "deny"), ("cancelled", "deny"), ("", "deny"), (None, "deny"), ("garbage", "deny")]


@pytest.mark.parametrize("raw,expected", CLI_CASES)
def test_cli_mapping(redispatch_mod, stash_mod, monkeypatch, raw, expected):
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt", lambda c, d, **kw: raw)
    assert redispatch_mod.redispatch(make_request("cli"), make_entry(stash_mod), "c", "d") == expected


def test_cli_passes_scopes_and_narrows(redispatch_mod, stash_mod, monkeypatch):
    seen = {}
    cb = lambda *a, **k: None  # noqa: E731
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt", lambda c, d, **kw: (seen.update(args=(c, d), kw=kw), "always")[1])
    request = make_request("cli", allow_session=False, allow_permanent=False)
    assert redispatch_mod.redispatch(request, make_entry(stash_mod, cb), "SHOWN", "WHY") == "once"  # narrowed
    assert seen["args"] == ("SHOWN", "WHY")
    assert seen["kw"] == {"allow_permanent": False, "allow_session": False, "smart_denied": True,
                          "approval_callback": cb}


@pytest.mark.parametrize("robot", [None, "once", "deny"])
def test_gateway_hosted_terminal_asks_the_person(redispatch_mod, stash_mod, monkeypatch, robot):
    """Newer Hermes runs a terminal session's turn inside its background gateway: the request says
    ``cli``, but only the notifier reaches the person. A subagent thread there carries an automatic
    callback (deny, or approve with delegation.subagent_auto_approve) that must never answer."""
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision",
                        lambda sk, cb, data, **kw: {"resolved": True, "choice": "session"})
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt", lambda *a, **k: pytest.fail("nobody is there"))
    entry = make_entry(stash_mod, robot and (lambda *a, **k: robot), platform="local")
    assert redispatch_mod.redispatch(make_request("cli"), entry, "c", "d") == "session"


@pytest.mark.parametrize("surface,platform", [("cli", "local"), ("gateway", "telegram")])
@pytest.mark.parametrize("robot", [None, "once", "deny"])
def test_gateway_session_without_notifier_raises_instead_of_answering(
        redispatch_mod, stash_mod, monkeypatch, surface, platform, robot):
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: None)
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt", lambda *a, **k: pytest.fail("nobody is there"))
    entry = make_entry(stash_mod, robot and (lambda *a, **k: robot), platform=platform)
    with pytest.raises(RuntimeError, match="no notifier"):
        redispatch_mod.redispatch(make_request(surface), entry, "c", "d")


def test_unknown_surface_raises(redispatch_mod, stash_mod):
    with pytest.raises(RuntimeError):
        redispatch_mod.redispatch(make_request("telepathy"), make_entry(stash_mod), "c", "d")


def test_upstream_rename_gives_clear_error(redispatch_mod, monkeypatch, caplog):
    from tools import approval
    monkeypatch.delattr(approval, "_gateway_notify_cb")
    with caplog.at_level("ERROR", logger="plugins.approval-tldr"):
        with pytest.raises(RuntimeError, match="upstream API unavailable"):
            redispatch_mod._hermes_notify_cb("s")
    assert "_gateway_notify_cb" in caplog.text


def test_pinned_upstream_signatures():
    """If Hermes renames/reshapes these, fail here (and fall back at runtime) instead of obscurely."""
    import inspect
    from tools import approval, approval_context, approval_prompt, terminal_tool
    from support import hermes_gateway_wait_module, hermes_interrupt_module
    interrupt = hermes_interrupt_module()
    approval_gateway_wait = hermes_gateway_wait_module()

    assert list(inspect.signature(approval._gateway_notify_cb).parameters) == ["session_key"]
    wait_params = list(inspect.signature(approval_gateway_wait._await_gateway_decision).parameters)
    assert wait_params[:4] == ["session_key", "notify_cb", "approval_data", "surface"]
    # Optional keywords: identity (Hermes main after v0.23.1), coalesce (main after v1.0.8),
    # ended (main after v1.1.2).
    assert set(wait_params[4:]) <= {"identity", "coalesce", "ended"}
    params = inspect.signature(approval_prompt.prompt_dangerous_approval).parameters
    for name in ("allow_permanent", "allow_session", "smart_denied", "approval_callback"):
        assert name in params
    assert callable(terminal_tool._get_approval_callback)
    assert callable(approval_context._get_approval_timeout)
    assert hasattr(interrupt, "acting_for_tid")
    assert list(inspect.signature(approval.resolve_gateway_approval).parameters)[:2] == ["session_key", "choice"]
    assert list(inspect.signature(approval.withdraw_gateway_approval).parameters) == [
        "session_key", "request_id", "cause"]
    assert "timeout_seconds" in params
    assert callable(interrupt.is_interrupted)


# ── S1 adapters / deadline bounding ──
def test_gateway_inner_wait_is_withdrawn_at_deadline(redispatch_mod, stash_mod, monkeypatch):
    import time
    seen = {}
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_withdraw",
                        lambda sk, rid, cause="x": seen.update(w=(sk, rid)) or True)

    def slow_wait(sk, cb, data, **kw):
        time.sleep(0.5)
        return {"resolved": True, "choice": "once"}

    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision", slow_wait)
    request = make_request()
    assert redispatch_mod.redispatch(request, make_entry(stash_mod), "c", "d", remaining_s=0.1) == "once"
    assert seen["w"] == ("sess-1", request.request_id)


def test_gateway_deadline_timer_cancelled_when_wait_returns(redispatch_mod, stash_mod, monkeypatch):
    import time
    seen = []
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_withdraw", lambda *a, **k: seen.append(a) or True)
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision",
                        lambda sk, cb, data, **kw: {"resolved": True, "choice": "deny"})
    redispatch_mod.redispatch(make_request(), make_entry(stash_mod), "c", "d", remaining_s=0.2)
    time.sleep(0.4)
    assert seen == []


def test_cli_prompt_gets_bounded_timeout(redispatch_mod, stash_mod, monkeypatch):
    seen = {}
    monkeypatch.setattr(redispatch_mod, "_hermes_cli_prompt", lambda c, d, **kw: (seen.update(kw=kw), "once")[1])
    redispatch_mod.redispatch(make_request("cli"), make_entry(stash_mod), "c", "d", remaining_s=42.9)
    assert seen["kw"]["timeout_seconds"] == 42
    redispatch_mod.redispatch(make_request("cli"), make_entry(stash_mod), "c", "d")
    assert "timeout_seconds" not in seen["kw"]


def test_withdraw_adapter_calls_upstream_with_cause(redispatch_mod, monkeypatch):
    from tools import approval
    calls = []
    monkeypatch.setattr(approval, "withdraw_gateway_approval", lambda sk, rid, cause: calls.append((sk, rid, cause)) or True)
    assert redispatch_mod._hermes_withdraw("s", "r") is True
    assert calls == [("s", "r", "approval-tldr: host deadline")]


def test_withdraw_adapter_upstream_rename_is_clear(redispatch_mod, monkeypatch):
    from tools import approval
    monkeypatch.delattr(approval, "withdraw_gateway_approval")
    with pytest.raises(RuntimeError, match="upstream API unavailable"):
        redispatch_mod._hermes_withdraw("s", "r")


def test_is_interrupted_adapter_follows_acting_for_tid(redispatch_mod):
    from support import hermes_interrupt_module
    interrupt = hermes_interrupt_module()
    assert redispatch_mod.hermes_is_interrupted() is False
    other = 987654321
    token = redispatch_mod.hermes_bind_interrupt_target(other)
    try:
        interrupt.set_interrupt(True, other)
        assert redispatch_mod.hermes_is_interrupted() is True
        assert redispatch_mod.hermes_acting_for_tid() == other
    finally:
        interrupt.set_interrupt(False, other)
        redispatch_mod.hermes_release_interrupt_target(token)
    assert redispatch_mod.hermes_is_interrupted() is False
    assert redispatch_mod.hermes_acting_for_tid() is None


def test_trust_error_detection(redispatch_mod):
    class PluginLlmTrustError(PermissionError):
        pass

    assert redispatch_mod.hermes_is_llm_trust_error(PluginLlmTrustError("x"))
    assert not redispatch_mod.hermes_is_llm_trust_error(PermissionError("x"))
    assert not redispatch_mod.hermes_is_llm_trust_error(TimeoutError("x"))
    from agent.plugin_llm import PluginLlmTrustError as Real
    assert redispatch_mod.hermes_is_llm_trust_error(Real("nope"))


def test_gateway_identity_is_the_requested_command_not_the_card_text(redispatch_mod, stash_mod, monkeypatch):
    """Identical parallel commands coalesce even though each card carries a different AI summary."""
    seen = []
    monkeypatch.setattr(redispatch_mod, "_hermes_notify_cb", lambda sk: (lambda data: None))
    monkeypatch.setattr(redispatch_mod, "_hermes_await_gateway_decision",
                        lambda sk, cb, data, **kw: (seen.append(kw), {"resolved": True, "choice": "once"})[1])
    request = make_request()
    redispatch_mod.redispatch(request, make_entry(stash_mod), "summary one\nrm -rf /tmp/x", "d")
    redispatch_mod.redispatch(make_request(), make_entry(stash_mod), "summary two\nrm -rf /tmp/x", "d")
    assert seen == [{"identity": request.command}] * 2 == [{"identity": "rm -rf /tmp/x"}] * 2


def test_await_adapter_passes_identity_only_when_host_accepts_it(redispatch_mod, monkeypatch):
    """Hermes main after v0.23.1 takes ``identity``; older hosts must not receive the keyword."""
    from support import hermes_gateway_wait_module
    approval_gateway_wait = hermes_gateway_wait_module()
    calls = []

    def new_host(session_key, notify_cb, approval_data, *, surface="gateway", identity=None):
        calls.append(("new", surface, identity))
        return {}

    def old_host(session_key, notify_cb, approval_data, *, surface="gateway"):
        calls.append(("old", surface))
        return {}

    monkeypatch.setattr(approval_gateway_wait, "_await_gateway_decision", new_host)
    redispatch_mod._hermes_await_gateway_decision("s", None, {}, identity="abc")
    redispatch_mod._hermes_await_gateway_decision("s", None, {})
    monkeypatch.setattr(approval_gateway_wait, "_await_gateway_decision", old_host)
    redispatch_mod._hermes_await_gateway_decision("s", None, {}, identity="abc")
    assert calls == [("new", "gateway", "abc"), ("new", "gateway", None), ("old", "gateway")]


# ── Hermes v1.1's schedule cards stay out of this plugin ──
def test_real_cli_prompt_draws_a_plain_command_card(redispatch_mod):
    """Through Hermes' real prompt function: our question is never drawn as a schedule card or a
    dismissible suggestion (``kind``/``jobs``/``optional``, Hermes v1.1.0 and later)."""
    seen = {}

    def panel(command, description, **kwargs):
        seen.update(kwargs, command=command)
        return "session"

    choice = redispatch_mod._hermes_cli_prompt(
        "ls /tmp", "d", allow_permanent=False, allow_session=True, smart_denied=False,
        approval_callback=panel, timeout_seconds=5)
    assert choice == "session"
    assert seen["command"] == "ls /tmp" and seen["allow_permanent"] is False
    assert not {"kind", "jobs", "optional"} & set(seen)


def test_only_command_and_code_gates_use_a_transport():
    """The adapter leaves ``kind``/``jobs``/``pattern_key``/``coalesce`` at their defaults because Hermes
    sends the cards that need them through the action gate, which skips transports. If that changes,
    those cards would reach the plugin and lose their details: fail here first."""
    from tools import approval
    assert approval._COMMAND_GATE.transport is True
    assert approval._ACTION_GATE.transport is False
