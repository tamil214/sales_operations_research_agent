"""Tests for the CB-03 sales domain report."""

from sales_ops.domain import build_report
from sales_ops.models import Corpus, Document, Ticket


def test_build_report_creates_briefing_pack() -> None:
    corpus = Corpus(
        documents=[
            Document(
                id="D1",
                title="Account Playbook",
                source_uri="file:///playbook.md",
                content="Research accounts.",
            )
        ],
        tickets=[
            Ticket(
                id="T1",
                title="Acme renewal",
                requester="ae@x.com",
                description="champion and budget risk",
            ),
            Ticket(
                id="T2",
                title="Globex briefing",
                requester="sdr@x.com",
                description="schedule next steps",
            ),
        ],
    )
    report = build_report(corpus)
    assert report["product"] == "Sales Operations Research"
    assert report["account_count"] == 2
    assert report["briefing_pack"]
    assert report["sources"] == ["D1"]
