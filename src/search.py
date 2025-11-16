from pathlib import Path

import logfire
import polars as pl
from pydantic_ai import Agent, format_as_xml

from src.extract_pdf import PDFFile
from src.extract_tabular import TabularFile
from src.extract_text import TextFile
from src.shared import MODEL_SMALL, get_cached_regex, limit_input, set_cached_regex


async def load_file(path: Path):
    if path.suffix == '.pdf':
        return await PDFFile.build(path)
    elif path.suffix in ('.txt', '.log'):
        return await TextFile.build(path)
    elif path.suffix in ('.csv', '.parquet', '.jsonl'):
        return await TabularFile.build(path)
    else:
        logfire.warn(f'Unsupported file type: {path!r}')
        return None


async def search_regex(path: Path, df: pl.DataFrame, regex: str) -> str | None:
    """
    Search for regex matches across all text columns in the dataframe,
    extract the first 100 matching rows, and return an AI-generated summary
    of the findings.
    """
    # Check cache first
    cached = get_cached_regex(path, regex)
    if cached != 'cache_miss':
        return cached

    # Get all string columns
    text_columns = [col for col in df.columns if df[col].dtype == pl.String]

    if not text_columns:
        result = 'No text columns found in the dataframe.'
        set_cached_regex(path, regex, result)
        return result

    # Create a filter that checks if any text column matches the regex
    # We'll use polars str.contains which supports regex
    match_filter = pl.col(text_columns[0]).str.contains(regex, literal=False)
    for col in text_columns[1:]:
        col_filter = pl.col(col).str.contains(regex, literal=False)
        match_filter = match_filter | col_filter

    # Filter the dataframe to get matching rows
    matching_df = df.filter(match_filter).head(100)  # type: ignore[reportUnknownMemberType]

    if matching_df.height == 0:
        set_cached_regex(path, regex, None)
        return None

    # Convert to dict for XML formatting
    matches_data = {
        'matching_rows': matching_df.to_dict(as_series=False),
        'total_matches': matching_df.height,
        'searched_columns': text_columns,
        'document_path': str(path),
        'search_pattern': regex,
    }

    # Format matches as XML
    matches_xml = format_as_xml(matches_data)

    # Use agent to summarize the search results
    result = await search_summary_agent.run(limit_input(matches_xml, 150_000))
    output = result.output

    # Cache the result
    set_cached_regex(path, regex, output)
    return output


search_summary_agent = Agent(
    MODEL_SMALL,
    instructions="""
You will receive XML-formatted search results showing regex matches found in a tabular dataset,
along with the matching rows from the dataframe.

Your task is to create a concise summary of the search findings that:
- Identifies the key information found in the matching rows
- Notes which columns contained matches
- Synthesizes the data to provide meaningful insights
- Highlights any patterns or important details from the matched content

Keep the summary focused and informative, around 2-4 sentences.
""",
)
