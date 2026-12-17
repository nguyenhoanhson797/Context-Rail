"""The local agent credential: one human setup step, then tokenless calls act."""

from __future__ import annotations

from types import SimpleNamespace

from helpers import as_human, open_test_session, refusal

from context_rail import cli
from context_rail.core.locate import AGENT_TOKEN, local_dir
from context_rail.core.result import is_ok
from context_rail.gateway.execution import caller_identity
from context_rail.gateway.gateway import invoke


def _enable(role_store: SimpleNamespace, seat: str = "local-agent") -> dict:
    with as_human():
        return invoke(
            "agent enable",
            {"bot": seat, "role": "lead", "anchor": "project"},
            store=role_store.store,
            actor=None,
        )


def test_agent_enable_writes_a_credential_that_reads_and_writes(
    role_store: SimpleNamespace,
) -> None:
    enabled = _enable(role_store)

    assert enabled["ok"] is True, enabled
    assert enabled["value"]["enabled"] is True
    assert enabled["value"]["seat"] == "local-agent"
    assert "token" not in enabled["value"]
    token = (local_dir(role_store.store) / AGENT_TOKEN).read_text(encoding="utf-8").strip()
    assert token

    with caller_identity(None, None, session=token):
        mapped = invoke("map", {"max_chars": 4000}, store=role_store.store)
        added = invoke(
            "add",
            {
                "preset": "story",
                "title": "Local agent story",
                "rel": [f"part_of={role_store.orders}"],
            },
            store=role_store.store,
        )

    assert mapped["ok"] is True, mapped
    assert mapped["value"]["total"] >= 3
    assert added["ok"] is True, added


def test_agent_enable_defaults_to_the_only_live_seat(
    role_store: SimpleNamespace,
) -> None:
    with as_human():
        for seat in (role_store.orders_seat, role_store.billing_seat):
            revoked = invoke("seat revoke", {"bot": seat}, store=role_store.store, actor=None)
            assert is_ok(revoked), revoked
        enabled = invoke("agent enable", {}, store=role_store.store, actor=None)

    assert is_ok(enabled), enabled
    assert enabled["value"]["seat"] == role_store.lead
    assert enabled["value"]["role"] == "lead"
    assert enabled["value"]["anchor"] == "project"


def test_agent_enable_refuses_ambiguous_defaults(role_store: SimpleNamespace) -> None:
    with as_human():
        refused = invoke("agent enable", {}, store=role_store.store, actor=None)

    assert refusal(refused) == ("VALIDATION_FAILED", "seat_required")


def test_agent_enable_defaults_the_role_from_a_named_live_seat(
    role_store: SimpleNamespace,
) -> None:
    with as_human():
        enabled = invoke(
            "agent enable", {"bot": role_store.lead}, store=role_store.store, actor=None
        )

    assert is_ok(enabled), enabled
    assert enabled["value"]["role"] == "lead"


def test_agent_show_names_the_seat_without_revealing_the_token(
    role_store: SimpleNamespace,
) -> None:
    _enable(role_store)

    shown = invoke("agent show", {}, store=role_store.store)

    assert shown["ok"] is True, shown
    # The legacy spelling lands on `bot show`; a bound credential resolves the
    # caller to that bot, so the card answers instead of the credential probe.
    assert shown["value"]["seat"] == "local-agent"
    assert shown["value"]["role"] == "lead"
    assert "token" not in shown["value"]


def test_bot_show_without_an_identity_answers_the_local_credential(
    role_store: SimpleNamespace,
) -> None:
    with as_human():
        none_bound = invoke("bot show", {}, store=role_store.store, actor=None)
        assert none_bound["ok"] is True, none_bound
        assert none_bound["value"] == {"enabled": False}

    _enable(role_store)
    with as_human():
        bound = invoke("bot show", {}, store=role_store.store, actor=None)

    assert bound["ok"] is True, bound
    assert bound["value"]["enabled"] is True
    assert bound["value"]["seat"] == "local-agent"
    assert bound["value"]["live"] is True


def test_agent_disable_closes_the_credential_and_its_session(
    role_store: SimpleNamespace,
) -> None:
    _enable(role_store)
    path = local_dir(role_store.store) / AGENT_TOKEN
    token = path.read_text(encoding="utf-8").strip()

    with as_human():
        disabled = invoke("agent disable", {}, store=role_store.store, actor=None)

    assert disabled["ok"] is True, disabled
    assert disabled["value"]["enabled"] is False
    assert not path.exists()
    with caller_identity(None, None, session=token):
        stale = invoke("map", {}, store=role_store.store)
    assert refusal(stale) == ("PERMISSION_DENIED", "session_invalid")


def test_agent_enable_is_human_only(role_store: SimpleNamespace) -> None:
    token = open_test_session(role_store.store, role_store.orders_seat)
    with caller_identity(None, None, session=token):
        refused = invoke(
            "agent enable",
            {"bot": "local-agent", "role": "lead", "anchor": "project"},
            store=role_store.store,
        )

    assert refusal(refused) == ("PERMISSION_DENIED", "ops_human_only")


def test_cli_session_falls_back_to_the_credential_only_off_a_terminal(
    role_store: SimpleNamespace, monkeypatch
) -> None:
    _enable(role_store)
    token = (local_dir(role_store.store) / AGENT_TOKEN).read_text(encoding="utf-8").strip()
    monkeypatch.delenv("RAIL_SESSION", raising=False)

    monkeypatch.setattr(cli, "_terminal", lambda: False)
    assert cli.caller_session(None, role_store.store) == token

    monkeypatch.setattr(cli, "_terminal", lambda: True)
    assert cli.caller_session(None, role_store.store) is None
