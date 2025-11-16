from __future__ import annotations

from functools import cached_property
from pathlib import Path

import polars as pl
from pydantic import BaseModel
from pydantic_ai import Agent, BinaryContent

from .shared import MODEL_LARGE, MODEL_SMALL, get_cached_file, limit_input, set_cached_file


class PDFFile(BaseModel):
    path: Path
    type: str
    schema_info: str
    executive_summary: str
    sections: list[str]

    @staticmethod
    async def build(path: Path) -> PDFFile:
        if cached := get_cached_file(path, PDFFile):
            return cached

        content = path.read_bytes()
        pdf_result = await extract_agent.run([BinaryContent(content, media_type='application/pdf')])
        summary_result = await summary_agent.run(limit_input('\n\n'.join(pdf_result.output), 150_000))
        doc = PDFFile(
            path=path,
            type='pdf',
            schema_info='very simple one column table with `section` as the column name of type str',
            executive_summary=summary_result.output,
            sections=pdf_result.output,
        )
        set_cached_file(path, doc)
        return doc

    @cached_property
    def df(self) -> pl.DataFrame:
        return pl.DataFrame({'section': self.sections})


extract_agent = Agent(
    MODEL_SMALL,
    output_type=list[str],
    instructions="""
Extract the text from the PDF file, include as much information as possible about the
layout of the data that might be relevant to understanding the document.

If you find tables, return them as pseudo XML with rows and columns, with the xml tag as the column name.

DO NOT include any markdown tables in the output EVER!

You should return a list of strings for each paragraph or logical section of the document.
""",
)

summary_agent = Agent(
    MODEL_LARGE,
    instructions="""
You will receive the raw text extracted from a PDF document, summarize it into an
"executive summary" of the document containing <1000 characters.

The executive summary should provide any obvious findings or answers which the document contains
and should include any keywords or phrases that might be useful for searching to match on this document.
""",
)
