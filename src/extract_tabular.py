from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import logfire
import polars as pl
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext, format_as_xml

from .shared import (
    MODEL_LARGE,
    MODEL_SMALL,
    get_cached_file,
    get_cached_regex,
    limit_input,
    set_cached_file,
    set_cached_regex,
)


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
        result = await summary_agent.run(limit_input(info, 150_000))
        file = TabularFile(path=path, schema_info=format_as_xml(schema_dict), executive_summary=result.output)
        set_cached_file(path, file)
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
        result = await search_summary_agent.run(limit_input(matches_xml, 150_000))
        output = result.output

        # Cache the result
        set_cached_regex(self.path, regex, output)
        return output

    async def query(self, query_description: str) -> str:
        # Execute the query and format the results as XML
        with logfire.span('running query on {path}', path=self.path):
            query_result = await sql_agent.run(
                format_as_xml({'schema': self.schema_info, 'query_description': query_description}), deps=Deps(self.df)
            )
            return query_result.output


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
    MODEL_LARGE,
    instructions="""
You will receive information about a tabular dataset including its structure, schema, and sample data.
Your task is to summarize it into an "executive summary" (<2000 characters).

The executive summary should provide any obvious findings or answers which the document contains
and should include any keywords or phrases that might be useful for searching to match on this document.
""",
)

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


@dataclass
class Deps:
    df: pl.DataFrame


class SqlQuery(BaseModel):
    """SQL to run against the dataframe."""

    sql: str


class ClarificationNeeded(BaseModel):
    """Response when there's in sufficient information and more information is need to run the query."""

    problem_summary: str


async def run_query(ctx: RunContext[Deps], output: SqlQuery | ClarificationNeeded) -> str:
    if isinstance(output, ClarificationNeeded):
        return output.problem_summary

    # remove "```sql...```"
    # m = re.search(r'```.*\n([.\n]*?)```', sql)
    m = re.search(r'```\w*\n(.*?)```', output.sql, flags=re.S)
    if m:
        sql = m.group(1).strip()
    else:
        sql = output.sql

    sql_ctx = pl.SQLContext()
    sql_ctx.register('data', ctx.deps.df)  # pyright: ignore[reportUnknownMemberType]

    logfire.info('running {sql}', sql=sql)
    try:
        result = sql_ctx.execute(sql).collect()
    except Exception as e:
        raise ModelRetry(f'Invalid query: {e}') from e
    return format_as_xml(result.to_dicts(), item_tag='row')


sql_agent = Agent(
    MODEL_LARGE,
    deps_type=Deps,
    output_type=run_query,
    retries=5,
    instructions="""
Generate a SQL query based on the provided schema and search query/question.

The table name will always be 'data'.

You should make a best effort to infer what data the user is looking for and generate SQL to find that information.
""",
)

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
