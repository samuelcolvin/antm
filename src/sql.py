from __future__ import annotations

import re
from dataclasses import dataclass

import logfire
import polars as pl
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext, format_as_xml

from src.extract_pdf import PDFFile
from src.extract_tabular import TabularFile
from src.extract_text import TextFile

from .shared import MODEL_LARGE


async def run_sql_query(files: list[TabularFile | PDFFile | TextFile], query_description: str) -> str:
    sql_ctx: pl.SQLContext[pl.LazyFrame] = pl.SQLContext()
    tables: set[str] = set()
    schemas: dict[str, str] = {}
    for file in files:
        table_name = file.path.stem
        while table_name in tables:
            table_name += '_'
        tables.add(table_name)
        sql_ctx.register(table_name, file.df)  # pyright: ignore[reportUnknownMemberType]
        schemas[table_name] = file.schema_info

    schemas_xml = format_as_xml(schemas)
    result = await sql_agent.run(query_description, deps=Deps(sql_context=sql_ctx, schemas=schemas_xml))
    return result.output


@dataclass
class Deps:
    sql_context: pl.SQLContext[pl.LazyFrame]
    schemas: str


class SqlQuery(BaseModel):
    """SQL to run against the dataframe."""

    sql: str


class ClarificationNeeded(BaseModel):
    """Response when there's in sufficient information and more information is need to run the query."""

    problem_summary: str


async def _run_query(ctx: RunContext[Deps], output: SqlQuery | ClarificationNeeded) -> str:
    if isinstance(output, ClarificationNeeded):
        return output.problem_summary

    # remove "```sql...```"
    # m = re.search(r'```.*\n([.\n]*?)```', sql)
    m = re.search(r'```\w*\n(.*?)```', output.sql, flags=re.S)
    if m:
        sql = m.group(1).strip()
    else:
        sql = output.sql

    sql_ctx = ctx.deps.sql_context
    logfire.info('running {sql}', sql=sql)
    try:
        result = sql_ctx.execute(sql).collect()
    except Exception as e:
        raise ModelRetry(f'Invalid query: {e}') from e
    return format_as_xml(result.to_dicts(), item_tag='row')


sql_agent = Agent(
    MODEL_LARGE,
    deps_type=Deps,
    output_type=_run_query,
    retries=5,
    instructions="""
Generate a SQL query based on the provided schema and search query/question.

You should make a best effort to infer what data the user is looking for and generate SQL to find that information.
""",
)


@sql_agent.instructions
def add_schema(ctx: RunContext[Deps]) -> str:
    return f'Table Schemas:\n\n{ctx.deps.schemas}'
