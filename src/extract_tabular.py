from pathlib import Path
from typing import Annotated

import polars as pl
from annotated_types import MaxLen
from devtools import debug
from pydantic import BaseModel, ConfigDict
from pydantic_ai import Agent, RunContext, format_as_xml


class Summary(BaseModel):
    short_summary: Annotated[str, MaxLen(200)]
    long_summary: Annotated[str, MaxLen(2000)]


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


class DataFrameContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    df: pl.DataFrame
    file_path: str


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


async def summarise_tabular(path: Path) -> Summary:
    """Summarize a tabular data file (csv, parquet, or jsonl)."""
    # Load the dataframe based on file extension
    suffix = path.suffix.lower()
    if suffix == '.csv':
        df = pl.read_csv(path)
    elif suffix == '.parquet':
        df = pl.read_parquet(path)
    elif suffix == '.jsonl':
        df = pl.read_ndjson(path)
    else:
        raise ValueError(f'Unsupported file format: {suffix}')

    # Build column statistics
    column_stats = build_column_stats(df)

    # Format as XML
    info = format_as_xml({k: v.model_dump(exclude_none=True) for k, v in column_stats.items()})
    print(f'Loaded {path.name}:\n{info}\n')

    # Run analysis and summary with SQL tool
    ctx = DataFrameContext(df=df, file_path=str(path))
    summary_result = await summary_agent.run(info, deps=ctx)
    debug(summary_result.output)
    return summary_result.output


summary_agent = Agent(
    'openai:gpt-4.1',
    output_type=Summary,
    deps_type=DataFrameContext,
    instructions="""
You will receive information about a tabular dataset including its structure, schema, and sample data.
Your task is to summarize it into a <200 character summary and a longer "executive summary" (<1000 characters).

You have access to a SQL query tool that allows you to run SQL queries against the dataframe to explore
the data more deeply before creating your summary.

The short summary should concentrate on providing pointers about which queries this document might be relevant to
answering - focus on the key entities, metrics, and dimensions in the data.

The executive summary should provide:
- What type of data this is and its scope
- Key columns and relationships
- Data quality observations (nulls, completeness)
- Any obvious patterns, trends, or insights from the data
- Potential use cases or analysis opportunities
""",
)


@summary_agent.tool
async def run_sql_query(ctx: RunContext[DataFrameContext], query: str) -> str:
    """
    Execute a SQL query against the dataframe.

    Args:
        ctx: The context containing the dataframe
        query: SQL query to execute (use 'df' as the table name)

    Returns:
        Query results as a string
    """
    try:
        # Create SQL context and register the dataframe
        sql_ctx = pl.SQLContext(df=ctx.deps.df)
        result = sql_ctx.execute(query).collect()
        return result.write_csv()
    except Exception as e:
        return f'Error executing query: {e!s}'


if __name__ == '__main__':
    import asyncio

    asyncio.run(summarise_tabular(Path('raw-data/data/item.parquet')))
