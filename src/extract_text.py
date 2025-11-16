from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated

from annotated_types import MaxLen
from pydantic import BaseModel
from pydantic_ai import Agent, format_as_xml

from .shared import (
    MODEL_LARGE,
    MODEL_SMALL,
    get_cached_file,
    get_cached_regex,
    limit_input,
    set_cached_file,
    set_cached_regex,
)


class TextFile(BaseModel):
    path: Path
    short_summary: Annotated[str, MaxLen(200)]
    long_summary: Annotated[str, MaxLen(2000)]
    full_text: str

    @staticmethod
    async def build(path: Path) -> TextFile:
        if cached := get_cached_file(path, TextFile):
            return cached

        # Read text content directly
        full_text = path.read_text(encoding='utf-8')

        # Generate summaries from the text
        summary_result = await summary_agent.run(limit_input(full_text, 150_000))
        doc = TextFile(
            path=path,
            short_summary=summary_result.output.short_summary,
            long_summary=summary_result.output.long_summary,
            full_text=full_text,
        )
        set_cached_file(path, doc)
        return doc

    async def search_regex(self, regex: str) -> str | None:
        """
        Search for regex matches across all fields, extract context around matches,
        and return an AI-generated summary of the findings.
        """
        # Check cache first
        cached = get_cached_regex(self.path, regex)
        if cached != 'cache_miss':
            return cached

        pattern = re.compile(regex, re.IGNORECASE)
        matches: list[dict[str, str]] = []

        # Helper to extract context around a match
        def extract_context(text: str, match_obj: re.Match[str], context_size: int = 100) -> str:
            start = max(0, match_obj.start() - context_size)
            end = min(len(text), match_obj.end() + context_size)
            context = text[start:end]
            # Add ellipsis if we're not at the boundaries
            if start > 0:
                context = '...' + context
            if end < len(text):
                context = context + '...'
            return context

        # Search in short_summary
        for match in pattern.finditer(self.short_summary):
            matches.append(
                {
                    'field': 'short_summary',
                    'matched_text': match.group(),
                    'context': extract_context(self.short_summary, match),
                }
            )

        # Search in long_summary
        for match in pattern.finditer(self.long_summary):
            matches.append(
                {
                    'field': 'long_summary',
                    'matched_text': match.group(),
                    'context': extract_context(self.long_summary, match),
                }
            )

        # Search in full_text
        for match in pattern.finditer(self.full_text):
            matches.append(
                {'field': 'full_text', 'matched_text': match.group(), 'context': extract_context(self.full_text, match)}
            )

        if not matches:
            set_cached_regex(self.path, regex, None)
            return None

        # Format matches as XML
        matches_xml = format_as_xml({'matches': matches, 'document_path': str(self.path), 'search_pattern': regex})

        # Use agent to summarize the search results
        result = await search_summary_agent.run(limit_input(matches_xml, 150_000))
        output = result.output

        # Cache the result
        set_cached_regex(self.path, regex, output)
        return output


class BuildSummary(BaseModel):
    short_summary: Annotated[str, MaxLen(200)]
    long_summary: Annotated[str, MaxLen(1000)]


summary_agent = Agent(
    MODEL_LARGE,
    output_type=BuildSummary,
    retries=3,
    instructions="""
You will receive the raw text from a text file (.txt or .log), summarize it into a <200 character summary of it's
contents and relevance and a longer "executive summary" of the document containing <1000 characters.

The short summary should concentrate on providing pointers about which queries this document might be relevant to
answering.

The executive summary should provide any obvious findings or answers which the document contains
and should include any keywords or phrases that might be useful for searching to match on this document.
""",
)

search_summary_agent = Agent(
    MODEL_SMALL,
    instructions="""
You will receive XML-formatted search results showing regex matches found in a text document,
along with context around each match.

Your task is to create a concise summary of the search findings that:
- Identifies the key information found in the matches
- Notes which sections of the document (short_summary, long_summary, full_text) contained matches
- Synthesizes the contextual information to provide meaningful insights
- Highlights any patterns or important details from the matched content

Keep the summary focused and informative, around 2-4 sentences.
""",
)

if __name__ == '__main__':
    import asyncio

    asyncio.run(TextFile.build(Path('raw-data/example.txt')))
