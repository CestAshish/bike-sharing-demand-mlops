from __future__ import annotations

from unittest.mock import Mock

import pytest

from app.notifications import teams


def test_card_without_facts_or_link_has_only_text_blocks() -> None:
    message = teams.build_adaptive_card("Title", "Body")
    card = message["attachments"][0]["content"]
    assert [block["type"] for block in card["body"]] == [
        "TextBlock",
        "TextBlock",
    ]
    assert "actions" not in card
    assert card["version"] == "1.4"


def test_facts_are_rendered_as_strings() -> None:
    message = teams.build_adaptive_card("T", "B", facts={"rows": 3})
    facts = message["attachments"][0]["content"]["body"][2]["facts"]
    assert facts == [{"title": "rows", "value": "3"}]


def test_post_to_teams_raises_on_http_error(monkeypatch) -> None:
    response = Mock()
    response.raise_for_status.side_effect = RuntimeError("400")
    monkeypatch.setattr(teams.requests, "post", Mock(return_value=response))
    with pytest.raises(RuntimeError):
        teams.post_to_teams("https://example.test/hook", {})
