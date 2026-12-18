"""Normalized corpus: the single schema all sources merge into."""

from pydantic import BaseModel, Field

from sales_ops.models.document import Document
from sales_ops.models.ticket import Ticket


class Corpus(BaseModel):
    """The clean, validated collection Sales Ops Research reasons over."""

    documents: list[Document] = Field(default_factory=list)
    tickets: list[Ticket] = Field(default_factory=list)
