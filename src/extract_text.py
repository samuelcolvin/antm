from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path

import polars as pl
from pydantic import BaseModel
from pydantic_ai import Agent, format_as_xml

from .shared import (
    MODEL_LARGE,
    get_cached_file,
    limit_input,
    set_cached_file,
)


class RegexPattern(BaseModel):
    pattern: str
    column_names: list[str]
    description: str


class TextFile(BaseModel):
    path: Path
    type: str
    schema_info: str
    executive_summary: str
    data: list[dict[str, str | None]]

    @staticmethod
    async def build(path: Path) -> TextFile:
        if cached := get_cached_file(path, TextFile):
            return cached

        # Read text content directly
        full_text = path.read_text(encoding='utf-8')
        lines = full_text.split('\n')

        # Get first 200 lines for regex generation
        sample_lines = '\n'.join(lines[:200])

        # Generate regex pattern from sample
        regex_result = await regex_agent.run(sample_lines)
        regex_info = regex_result.output

        # Apply regex to each line and build data
        data: list[dict[str, str | None]] = []
        pattern = re.compile(regex_info.pattern)

        for line in lines:
            if not line.strip():  # Skip empty lines
                continue

            match = pattern.search(line)
            if match:
                # Extract data from named groups or numbered groups
                row: dict[str, str | None] = {}
                if match.groupdict():
                    # Use named groups if available
                    for col_name in regex_info.column_names:
                        row[col_name] = match.group(col_name) if col_name in match.groupdict() else None
                else:
                    # Use numbered groups
                    for i, col_name in enumerate(regex_info.column_names, start=1):
                        try:
                            row[col_name] = match.group(i)
                        except IndexError:
                            row[col_name] = None
                data.append(row)
            else:
                # No match - add row with all None values
                row = {col_name: None for col_name in regex_info.column_names}
                data.append(row)

        # Generate schema info
        schema_info = format_as_xml(
            {
                'columns': regex_info.column_names,
                'regex_pattern': regex_info.pattern,
                'description': regex_info.description,
                'row_count': len(data),
            }
        )

        # Generate executive summary
        summary_input = limit_input(f'{schema_info}\n\n{full_text}', 150_000)
        summary_result = await summary_agent.run(summary_input)

        doc = TextFile(
            path=path,
            type=path.suffix or 'text',
            schema_info=schema_info,
            executive_summary=summary_result.output,
            data=data,
        )
        set_cached_file(path, doc)
        return doc

    @cached_property
    def df(self) -> pl.DataFrame:
        """Convert the extracted data to a polars DataFrame."""
        return pl.DataFrame(self.data)


summary_agent = Agent(
    MODEL_LARGE,
    instructions="""
You will receive the raw text extracted from a text document, summarize it into an
"executive summary" of the document containing <1000 characters.

The executive summary should provide any obvious findings or answers which the document contains
and should include any keywords or phrases that might be useful for searching to match on this document.
""",
)


regex_agent = Agent(
    MODEL_LARGE,
    output_type=RegexPattern,
    instructions="""
You will receive the first 200 lines of a text document.

Analyze the structure and generate a regex pattern that can extract structured data from each line.

Your regex should use named groups for each field you want to extract.
For example: r'(?P<date>\\d{4}-\\d{2}-\\d{2})\\s+(?P<name>\\w+)\\s+(?P<amount>\\d+\\.\\d{2})'

Return:
- pattern: A regex pattern string with named groups
- column_names: A list of the column names (matching the named group names in order)
- description: A brief description of what the regex extracts

The regex should be flexible enough to match most lines in the document, and should capture
all relevant structured information from each line.
""",
)
