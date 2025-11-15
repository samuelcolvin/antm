from __future__ import annotations

from pathlib import Path
from typing import Annotated

from annotated_types import MaxLen
from pydantic import BaseModel
from pydantic_ai import Agent, BinaryContent

from .shared import get_cached, set_cached


class PDFDocument(BaseModel):
    path: Path
    short_summary: Annotated[str, MaxLen(200)]
    long_summary: Annotated[str, MaxLen(2000)]
    full_text: str

    @staticmethod
    async def build(path: Path) -> PDFDocument:
        if cached := get_cached(path, PDFDocument):
            return cached

        content = path.read_bytes()
        pdf_result = await extract_agent.run([BinaryContent(content, media_type='application/pdf')])
        print(pdf_result.output)
        summary_result = await summary_agent.run(pdf_result.output)
        doc = PDFDocument(
            path=path,
            short_summary=summary_result.output.short_summary,
            long_summary=summary_result.output.long_summary,
            full_text=pdf_result.output,
        )
        set_cached(path, doc)
        return doc


extract_agent = Agent(
    'anthropic:claude-haiku-4-5',
    # 'openai:gpt-4.1-mini',
    instructions="""
Extract the text from the PDF file, include as much information as possible about the
layout of the data that might be relevant to understanding the document.

If you find tables, return them as pseudo XML with rows and columns, with the xml tag as the column name.

DO NOT include any markdown tables in the output EVER!
""",
)


class BuildSummary(BaseModel):
    short_summary: Annotated[str, MaxLen(200)]
    long_summary: Annotated[str, MaxLen(1000)]


summary_agent = Agent(
    'openai:gpt-4.1',
    output_type=BuildSummary,
    instructions="""
You will receive the raw text extracted from a PDF document, summarize it into a <200 character summary of it's
contents and relevance and a longer "executive summary" of the document containing <1000 characters.

The short summary should concentrate on providing pointers about which queries this document might be relevant to
answering.

The executive summary should provide any obvious findings or answers which the document contains.
""",
)

if __name__ == '__main__':
    import asyncio

    asyncio.run(PDFDocument.build(Path('raw-data/inventory_receiving/pdf/RRTXN_02027.pdf')))
