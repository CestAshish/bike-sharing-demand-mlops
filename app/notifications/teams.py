from __future__ import annotations

from typing import Any

import requests


ADAPTIVE_CARD_CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"
ADAPTIVE_CARD_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"


def build_adaptive_card(
    title: str,
    text: str,
    facts: dict[str, Any] | None = None,
    link_url: str | None = None,
    link_title: str = "Open report",
    color: str = "Attention",
) -> dict[str, Any]:
    """Build a Teams Workflows webhook message with one Adaptive Card.

    Office 365 connectors (MessageCard payloads) were retired in May 2026;
    the "Post to a channel when a webhook request is received" workflow
    expects this message/attachments envelope instead.
    """
    body: list[dict[str, Any]] = [
        {
            "type": "TextBlock",
            "text": title,
            "weight": "Bolder",
            "size": "Medium",
            "color": color,
            "wrap": True,
        },
        {"type": "TextBlock", "text": text, "wrap": True},
    ]
    if facts:
        body.append(
            {
                "type": "FactSet",
                "facts": [
                    {"title": str(name), "value": str(value)}
                    for name, value in facts.items()
                ],
            }
        )
    card: dict[str, Any] = {
        "$schema": ADAPTIVE_CARD_SCHEMA,
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }
    if link_url:
        card["actions"] = [
            {"type": "Action.OpenUrl", "title": link_title, "url": link_url}
        ]
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": ADAPTIVE_CARD_CONTENT_TYPE,
                "contentUrl": None,
                "content": card,
            }
        ],
    }


def post_to_teams(
    webhook_url: str,
    message: dict[str, Any],
    timeout: int = 10,
) -> requests.Response:
    response = requests.post(webhook_url, json=message, timeout=timeout)
    response.raise_for_status()
    return response
