"""Domain report for the Sales Operations Research brief (CB-03)."""

import re
from typing import Any

from sales_ops.models import Corpus

_STAKEHOLDER_RE = re.compile(r"\b(stakeholder|champion|sponsor|decision maker|executive)\b", re.I)
_RISK_RE = re.compile(r"\b(risk|threat|blocker|delay|budget|security|competitive)\b", re.I)
_NEXT_RE = re.compile(r"\b(next|follow|schedule|confirm|send|review)\b", re.I)


def _matches(text: str, pattern: re.Pattern[str]) -> list[str]:
    return [m.group(0) for m in pattern.finditer(text)]


def build_report(corpus: Corpus) -> dict[str, Any]:
    """Build a defensible account briefing pack from the corpus."""
    accounts: dict[str, dict[str, Any]] = {}
    for ticket in corpus.tickets:
        account = ticket.title.split()[0] if ticket.title else ticket.id
        entry = accounts.setdefault(
            account,
            {
                "ticket_ids": [],
                "requesters": set(),
                "stakeholders": set(),
                "risks": set(),
                "next_steps": set(),
            },
        )
        entry["ticket_ids"].append(ticket.id)
        entry["requesters"].add(ticket.requester)
        text = f"{ticket.title} {ticket.description}"
        entry["stakeholders"].update(_matches(text, _STAKEHOLDER_RE))
        entry["risks"].update(_matches(text, _RISK_RE))
        entry["next_steps"].update(_matches(text, _NEXT_RE))

    briefing = []
    for account, data in sorted(accounts.items()):
        briefing.append(
            {
                "account": account,
                "ticket_ids": data["ticket_ids"],
                "requesters": sorted(data["requesters"]),
                "stakeholders": sorted(data["stakeholders"]),
                "risks": sorted(data["risks"]),
                "next_steps": sorted(data["next_steps"]) or ["Schedule discovery call"],
            }
        )

    return {
        "product": "Sales Operations Research",
        "account_count": len(briefing),
        "document_count": len(corpus.documents),
        "sources": [d.id for d in corpus.documents],
        "briefing_pack": briefing,
        "method": "CRM tickets + corpus documents; public sources are placeholders.",
    }
