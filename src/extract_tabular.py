from __future__ import annotations

from functools import cached_property
from pathlib import Path

import polars as pl
from pydantic import BaseModel
from pydantic_ai import Agent, format_as_xml

from .shared import MODEL_LARGE, get_cached_file, limit_input, set_cached_file


class TabularFile(BaseModel):
    path: Path
    type: str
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
        file = TabularFile(
            path=path, type=path.suffix, schema_info=format_as_xml(schema_dict), executive_summary=result.output
        )
        set_cached_file(path, file)
        return file

    @cached_property
    def df(self) -> pl.DataFrame:
        return get_df(self.path)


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
    mean: float | str | None = None
    std: float | str | None = None
    min: float | str | None = None
    percentile_25: float | str | None = None
    percentile_50: float | str | None = None
    percentile_75: float | str | None = None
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
