"""Re-entry into Hermes' own prompt surfaces, plus every private Hermes seam the plugin touches.

Why it exists: the plugin never decides anything — after composing the friendlier text it hands the
question back to the same gateway queue (Telegram/Desktop) or CLI panel Hermes would have used and
relays the human's answer. All the Hermes internals this needs are reached through the tiny
``_hermes_*`` adapters below, so an upstream rename breaks in exactly one place with one clear log
line (and the host then falls back to its built-in prompt) instead of failing obscurely elsewhere.
"""

from __future__ import annotations

import contextvars
import inspect
import logging
import os
import threading
from typing import Any, Callable, Optional

from .stash import StashEntry

logger = logging.getLogger("plugins.approval-tldr")

DEFAULT_APPROVAL_TIMEOUT_S = 300


# ── Adapters: the ONLY place that imports Hermes internals ────────────────────────────────────────

def _upstream_broken(what: str, exc: BaseException) -> RuntimeError:
    logger.error("approval-tldr: Hermes internal API changed or missing (%s): %s — "
                 "the plugin cannot re-dispatch; Hermes will use its built-in prompt", what, exc)
    return RuntimeError(f"approval-tldr: upstream API unavailable: {what}")


def _hermes_notify_cb(session_key: str) -> Optional[Callable[[dict], None]]:
    """tools.approval._gateway_notify_cb(session_key): the gateway's card-sender, or None."""
    try:
        from tools import approval
        return approval._gateway_notify_cb(session_key)
    except (ImportError, AttributeError, TypeError) as exc:
        raise _upstream_broken("tools.approval._gateway_notify_cb", exc) from exc


def _hermes_await_gateway_decision(session_key: str, notify_cb: Callable[[dict], None],
                                   data: dict, identity: Optional[str] = None) -> dict:
    """approval.gateway_wait._await_gateway_decision(...): queue + notify + block.

    Hermes v0.23.6 (upstream ``074383f218``) moved ``tools/approval_gateway_wait.py`` to
    ``approval/gateway_wait.py`` and kept no alias for the old name, so the new home is tried first
    and the old one is the fallback for v0.23.5 and earlier. The signature is unchanged.

    ``identity`` is the host's coalescing key (Hermes main after v0.23.1, upstream ``b73018f424``):
    pending approvals with the same identity share one answer. It is passed only when the installed
    Hermes accepts it, so older hosts keep working unchanged.
    """
    _await_gateway_decision = _hermes_gateway_wait_module_attr("_await_gateway_decision")
    kwargs: dict[str, Any] = {"surface": "gateway"}
    if identity is not None and _accepts_keyword(_await_gateway_decision, "identity"):
        kwargs["identity"] = identity
    return _await_gateway_decision(session_key, notify_cb, data, **kwargs)


def _hermes_gateway_wait_module() -> Any:
    """The module holding Hermes' gateway approval wait loop.

    ``approval.gateway_wait`` on Hermes v0.23.6 and later (upstream ``074383f218``), and
    ``tools.approval_gateway_wait`` on v0.23.5 and earlier. Raises ImportError when neither exists.
    """
    try:
        from approval import gateway_wait
        return gateway_wait
    except ImportError:
        from tools import approval_gateway_wait
        return approval_gateway_wait


def _hermes_gateway_wait_module_attr(name: str) -> Any:
    try:
        return getattr(_hermes_gateway_wait_module(), name)
    except (ImportError, AttributeError) as exc:
        raise _upstream_broken(f"approval.gateway_wait.{name}", exc) from exc


def _accepts_keyword(func: Callable[..., Any], name: str) -> bool:
    """True when *func* can be called with keyword *name* (unknown signature counts as no)."""
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _hermes_cli_prompt(command: str, description: str, *, allow_permanent: bool, allow_session: bool,
                       smart_denied: bool, approval_callback: Optional[Callable[..., Any]],
                       timeout_seconds: Optional[int] = None) -> str:
    """tools.approval_prompt.prompt_dangerous_approval(...): the CLI panel / input() prompt."""
    try:
        from tools.approval_prompt import prompt_dangerous_approval
    except (ImportError, AttributeError) as exc:
        raise _upstream_broken("tools.approval_prompt.prompt_dangerous_approval", exc) from exc
    return prompt_dangerous_approval(
        command, description, timeout_seconds=timeout_seconds, allow_permanent=allow_permanent,
        allow_session=allow_session, smart_denied=smart_denied, approval_callback=approval_callback)


def _hermes_withdraw(session_key: str, request_id: str, cause: str = "approval-tldr: host deadline") -> bool:
    """tools.approval.withdraw_gateway_approval(session_key, request_id, cause): drop one pending card.

    Idempotent: False when the request is no longer pending. The waiter wakes with ``cancelled``.
    """
    try:
        from tools.approval import withdraw_gateway_approval
    except (ImportError, AttributeError) as exc:
        raise _upstream_broken("tools.approval.withdraw_gateway_approval", exc) from exc
    return bool(withdraw_gateway_approval(session_key, request_id, cause))


def _hermes_interrupt_module() -> Any:
    """The module holding Hermes' per-thread interrupt state (``is_interrupted``, ``acting_for_tid``).

    Hermes main after v0.23.5 (upstream ``9c5fe135c6``) folded ``tools/interrupt.py`` into
    ``tools/context.py``; the old name still resolves (to the same module) only once Hermes has
    installed its compat import finder, which a bare import path does not do. Prefer the new home,
    and fall back to the old name on v0.23.5 and earlier.
    """
    try:
        from tools import context
        return context
    except ImportError:
        from tools import interrupt
        return interrupt


def hermes_is_interrupted() -> bool:
    """tools.context.is_interrupted(): True once /stop reached this (bound) worker's agent thread."""
    try:
        return bool(_hermes_interrupt_module().is_interrupted())
    except Exception as exc:
        logger.debug("approval-tldr: interrupt state unreadable (%s)", exc)
        return False


def hermes_acting_for_tid() -> Optional[int]:
    """tools.context.acting_for_tid: the tool-thread this context acts for, if any."""
    try:
        value = _hermes_interrupt_module().acting_for_tid.get()
        return int(value) if value is not None else None
    except Exception:
        return None


def hermes_is_llm_trust_error(exc: BaseException) -> bool:
    """True for agent.plugin_llm.PluginLlmTrustError (task not allowed for this plugin)."""
    try:
        from agent.plugin_llm import PluginLlmTrustError
        if isinstance(exc, PluginLlmTrustError):
            return True
    except Exception:
        pass
    return any(cls.__name__ == "PluginLlmTrustError" for cls in type(exc).__mro__)


def hermes_cli_callback() -> Optional[Callable[..., Any]]:
    """tools.terminal_tool._get_approval_callback(): the CURRENT thread's CLI panel callback."""
    try:
        from tools.terminal_tool import _get_approval_callback
        return _get_approval_callback()
    except (ImportError, AttributeError) as exc:
        logger.warning("approval-tldr: cannot read the CLI approval callback (%s)", exc)
        return None


def hermes_bind_interrupt_target(agent_tid: int) -> Optional[contextvars.Token]:
    """Point tools.context.acting_for_tid at the agent thread so /stop reaches this worker."""
    try:
        return _hermes_interrupt_module().acting_for_tid.set(agent_tid)
    except (ImportError, AttributeError) as exc:
        logger.warning("approval-tldr: /stop propagation unavailable (%s)", exc)
        return None


def hermes_release_interrupt_target(token: Optional[contextvars.Token]) -> None:
    if token is None:
        return
    try:
        _hermes_interrupt_module().acting_for_tid.reset(token)
    except Exception:  # worker thread is ending anyway
        pass


def hermes_session_env(name: str) -> str:
    """gateway.session_context.get_session_env(name): contextvar first, then os.environ."""
    try:
        from gateway.session_context import get_session_env
        return str(get_session_env(name, "") or "").strip().lower()
    except Exception:
        return str(os.getenv(name, "") or "").strip().lower()


def hermes_approval_timeout_s() -> float:
    """tools.approval_context._get_approval_timeout(): approvals.timeout in seconds."""
    try:
        from tools.approval_context import _get_approval_timeout
        return float(_get_approval_timeout())
    except Exception as exc:
        logger.debug("approval-tldr: approvals.timeout unreadable (%s); assuming %ss",
                     exc, DEFAULT_APPROVAL_TIMEOUT_S)
        return float(DEFAULT_APPROVAL_TIMEOUT_S)


# ── Choice normalisation ──────────────────────────────────────────────────────────────────────────

def map_gateway_decision(decision: dict) -> str:
    """Gateway result -> choice. Non-answers are a definite ``deny``; ``notify_failed`` raises."""
    if not isinstance(decision, dict):
        return "deny"
    if decision.get("notify_failed"):
        # The card was never shown, so nobody could answer: that is a failure of this transport,
        # not a user denial. Raise so the host falls back to its built-in prompt.
        raise RuntimeError("approval-tldr: the approval card could not be delivered (notify failed)")
    if decision.get("cancelled") or not decision.get("resolved"):
        return "deny"
    choice = decision.get("choice")
    if choice in (None, "deny"):
        return "deny"
    return str(choice)


def map_cli_choice(choice: Any) -> str:
    """CLI result -> choice. ``timeout`` / ``cancelled`` (Unanswered) / unknown -> ``deny``."""
    text = str(choice) if choice is not None else ""
    if text in ("once", "session", "always"):
        return text
    return "deny"


# Approval tiers from narrowest to widest. ``deny`` and anything unrecognized are not tiers.
_TIERS = ("once", "session", "always")


def clamp(choice: str, allowed: tuple[str, ...] | list[str]) -> str:
    """Never widen scope, and settle an answer the way Hermes' built-in prompt does.

    An approval wider than the host offered (a typed ``/approve always`` on a once/deny card, a
    stale button) is still an approval: Hermes grants it at the widest tier it did offer. Its gate
    runs a one-shot request once and persists nothing, its CLI prompt turns an un-offered ``always``
    into ``session``, and Hermes main (upstream ``68a83f57b55``) narrows the answer in the gateway
    queue before the plugin sees it. So the answer is narrowed, never denied: ``always`` becomes
    ``session`` when offered, otherwise ``once``; ``session`` becomes ``once``. A ``deny`` and any
    answer that is not an approval tier stay a ``deny``.
    """
    if choice in allowed:
        return choice
    if choice in _TIERS:
        for tier in reversed(_TIERS[:_TIERS.index(choice)]):
            if tier in allowed:
                return tier
    return "deny"


# ── The re-dispatch itself ────────────────────────────────────────────────────────────────────────

def build_gateway_data(request: Any, display_command: str, display_description: str) -> dict:
    allowed = tuple(request.allowed_choices)
    data: dict[str, Any] = {
        "request_id": request.request_id,  # lets the host's Desktop path and our withdraw target this card
        "command": display_command,
        "description": display_description,
        "pattern_key": request.pattern_key,
        "pattern_keys": list(request.pattern_keys),
        "allow_permanent": "always" in allowed,
        "allow_session": "session" in allowed,
    }
    if "session" not in allowed:
        data["smart_denied"] = True
    return data


def _withdraw_quietly(session_key: str, request_id: str) -> None:
    try:
        withdrawn = _hermes_withdraw(session_key, request_id)
        if withdrawn:
            logger.info("approval-tldr: withdrew card %s before the host deadline", request_id[:8])
    except Exception as exc:
        logger.debug("approval-tldr: deadline withdraw failed (%s)", exc)


def redispatch(request: Any, entry: StashEntry, display_command: str, display_description: str,
               remaining_s: Optional[float] = None) -> str:
    """Show the composed text on the surface the request came from; return the choice, never wider than offered.

    ``remaining_s`` bounds the inner wait so it ends before the host's own deadline (gateway: a
    daemon timer withdraws the card; CLI: passed as the prompt timeout).
    Raises RuntimeError when no surface can answer (host then uses its built-in prompt).
    """
    allowed = tuple(request.allowed_choices)
    surface = request.surface
    notify_cb = _hermes_notify_cb(entry.session_key) if surface in ("cli", "gateway") else None
    if notify_cb is None and entry.platform:
        # A platform marker means Hermes' gateway runs this turn, so there is no terminal panel in this
        # process. A thread callback here is a subagent's automatic answer, never a person's.
        raise RuntimeError("approval-tldr: no notifier can reach the person in this gateway session")
    if notify_cb is not None:
        # Same order as Hermes' own prompt: the session's notifier first. Newer Hermes also runs
        # terminal sessions inside its background gateway, where the request says "cli".
        surface = "gateway"

    if surface == "gateway":
        if notify_cb is not None:
            data = build_gateway_data(request, display_command, display_description)
            timer: Optional[threading.Timer] = None
            if remaining_s is not None:
                timer = threading.Timer(max(float(remaining_s), 0.0), _withdraw_quietly,
                                        args=(entry.session_key, request.request_id))
                timer.daemon = True
                timer.start()
            try:
                # Coalesce on the command the host asked about, never on the composed card text:
                # the AI summary differs per call, so identical parallel commands would otherwise
                # each raise their own card. The plugin only sees the host-redacted command, so
                # this is the closest it can get to the host's own key (the executed command).
                decision = _hermes_await_gateway_decision(entry.session_key, notify_cb, data,
                                                          identity=request.command)
            finally:
                if timer is not None:
                    timer.cancel()
            return clamp(map_gateway_decision(decision), allowed)
        if entry.cli_callback is None:
            raise RuntimeError("approval-tldr: no gateway notifier and no CLI callback for this session")
        # No gateway notifier but an interactive CLI panel exists: mirror the host's own fall-through.
        surface = "cli"

    if surface == "cli":
        kwargs: dict[str, Any] = dict(
            allow_permanent="always" in allowed, allow_session="session" in allowed,
            smart_denied="session" not in allowed, approval_callback=entry.cli_callback)
        if remaining_s is not None:
            kwargs["timeout_seconds"] = max(int(remaining_s), 1)
        raw = _hermes_cli_prompt(display_command, display_description, **kwargs)
        return clamp(map_cli_choice(raw), allowed)

    raise RuntimeError(f"approval-tldr: unsupported approval surface {surface!r}")
