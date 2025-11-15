from __future__ import annotations

from functools import cached_property
from pathlib import Path

import polars as pl
from devtools import debug
from pydantic import BaseModel
from pydantic_ai import Agent, format_as_xml

from .shared import get_cached_file, get_cached_regex, set_cached_file, set_cached_regex


class TabularFile(BaseModel):
    path: Path
    schema_info: str
    executive_summary: str

    @staticmethod
    async def build(path: Path) -> TabularFile:
        if cached := get_cached_file(path, TabularFile):
            return cached

        df = get_df(path)
        # Build column statistics
        column_stats = build_column_stats(df)

        # Format as XML
        schema_dict = {k: v.model_dump(exclude_none=True) for k, v in column_stats.items()}
        info = format_as_xml(
            {
                'schema': schema_dict,
                'first_50': df.head(50).to_dict(),
                'last_50': df.tail(50).to_dict(),
            }
        )
        result = await summary_agent.run(info)
        file = TabularFile(path=path, schema_info=format_as_xml(schema_dict), executive_summary=result.output)
        set_cached_file(path, file)
        debug(file)
        return file

    @cached_property
    def df(self) -> pl.DataFrame:
        return get_df(self.path)

    async def search_regex(self, regex: str) -> str | None:
        """
        Search for regex matches across all text columns in the dataframe,
        extract the first 100 matching rows, and return an AI-generated summary
        of the findings.
        """
        # Check cache first
        cached = get_cached_regex(self.path, regex)
        if cached != 'cache_miss':
            return cached

        # Get all string columns
        text_columns = [col for col in self.df.columns if self.df[col].dtype == pl.String]

        if not text_columns:
            result = 'No text columns found in the dataframe.'
            set_cached_regex(self.path, regex, result)
            return result

        # Create a filter that checks if any text column matches the regex
        # We'll use polars str.contains which supports regex
        match_filter = pl.col(text_columns[0]).str.contains(regex, literal=False)
        for col in text_columns[1:]:
            col_filter = pl.col(col).str.contains(regex, literal=False)
            match_filter = match_filter | col_filter

        # Filter the dataframe to get matching rows
        matching_df = self.df.filter(match_filter).head(100)  # type: ignore[reportUnknownMemberType]

        if matching_df.height == 0:
            set_cached_regex(self.path, regex, None)
            return None

        # Convert to dict for XML formatting
        matches_data = {
            'matching_rows': matching_df.to_dict(as_series=False),
            'total_matches': matching_df.height,
            'searched_columns': text_columns,
            'document_path': str(self.path),
            'search_pattern': regex,
        }

        # Format matches as XML
        matches_xml = format_as_xml(matches_data)

        # Use agent to summarize the search results
        result = await search_summary_agent.run(matches_xml)
        output = result.output

        # Cache the result
        set_cached_regex(self.path, regex, output)
        return output


def get_df(path: Path) -> pl.DataFrame:
    # Load the dataframe based on file extension
    suffix = path.suffix.lower()
    if suffix == '.csv':
        return pl.read_csv(path)
    elif suffix == '.parquet':
        return pl.read_parquet(path)
    elif suffix == '.jsonl':
        return pl.read_ndjson(path)
    else:
        raise ValueError(f'Unsupported file format: {suffix}')


def build_column_stats(df: pl.DataFrame) -> dict[str, Stats]:
    """Build statistics for each column in the dataframe."""
    # Get the describe dataframe
    desc = df.describe()

    # Build a dictionary mapping column name to Stats
    column_stats: dict[str, Stats] = {}
    stats = desc['statistic'].to_list()

    for col_name in df.columns:
        # Get the dtype
        dtype = str(df[col_name].dtype)

        # Extract stats for this column from the describe dataframe
        col_desc = desc[col_name]

        # Helper to safely get stat value as string
        def get_stat(stat_name: str) -> int | None:
            try:
                idx = stats.index(stat_name)
                return col_desc[idx]
            except (ValueError, IndexError):
                return None

        column_stats[col_name] = Stats(
            dtype=dtype,
            count=get_stat('count'),
            null_count=get_stat('null_count'),
            mean=get_stat('mean'),
            std=get_stat('std'),
            min=get_stat('min'),
            percentile_25=get_stat('25%'),
            percentile_50=get_stat('50%'),
            percentile_75=get_stat('75%'),
            max=get_stat('max'),
        )

    return column_stats


class Stats(BaseModel):
    """Statistics for a single column."""

    dtype: str
    count: int | None = None
    null_count: int | None = None
    mean: float | None = None
    std: float | None = None
    min: float | str | None = None
    percentile_25: float | None = None
    percentile_50: float | None = None
    percentile_75: float | None = None
    max: float | str | None = None


summary_agent = Agent(
    'anthropic:claude-sonnet-4-5',
    instructions="""
You will receive information about a tabular dataset including its structure, schema, and sample data.
Your task is to summarize it into an "executive summary" (<2000 characters).

The executive summary should provide any obvious findings or answers which the document contains
and should include any keywords or phrases that might be useful for searching to match on this document.
""",
)

search_summary_agent = Agent(
    'openai:gpt-4.1-mini',
    output_type=str,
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


# class DataFrameContext(BaseModel):
#     model_config = ConfigDict(arbitrary_types_allowed=True)

#     df: pl.DataFrame
#     file_path: str

# @summary_agent.tool
# async def run_sql_query(ctx: RunContext[DataFrameContext], query: str) -> str:
#     """
#     Execute a SQL query against the dataframe.

#     Args:
#         ctx: The context containing the dataframe
#         query: SQL query to execute (use 'df' as the table name)

#     Returns:
#         Query results as a string
#     """
#     try:
#         # Create SQL context and register the dataframe
#         sql_ctx = pl.SQLContext(df=ctx.deps.df)
#         result = sql_ctx.execute(query).collect()
#         return result.write_csv()
#     except Exception as e:
#         return f'Error executing query: {e!s}'


if __name__ == '__main__':
    import asyncio
    import time

    async def main() -> None:
        # Build the tabular file
        file = await TabularFile.build(Path('raw-data/data/item.parquet'))

        # Test search_regex (first run)
        print('\n=== Testing search_regex (first run) ===')
        start = time.time()
        result = await file.search_regex(r'Electronics|Jewelry')
        elapsed = time.time() - start
        print(f'First run took {elapsed:.2f}s')
        print(f'Search result:\n{result}')

        # Test search_regex (second run - should use cache)
        print('\n=== Testing search_regex (second run - cached) ===')
        start = time.time()
        result2 = await file.search_regex(r'Electronics|Jewelry')
        elapsed = time.time() - start
        print(f'Second run took {elapsed:.2f}s (cached)')
        print(f'Results match: {result == result2}')

    asyncio.run(main())
