import asyncio

import logfire
from pydantic_ai import Agent, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart, format_as_xml
from pydantic_ai.tools import RunContext

from src.sql import run_sql_query

from .extract_tabular import TabularFile
from .find_tabular_files import find_files
from .shared import DATA_DIR, MODEL_LARGE, limit_input

logfire.configure()
logfire.instrument_pydantic_ai()


compaction_agent = Agent(
    'openai:gpt-5.1',
    instructions="""
Your task is to compact a large set of messages exchanged between an LLM and an agent.

You should keep only core information and make your response less than 50000 tokens.
""",
)


async def compact(messages: list[ModelMessage]) -> list[ModelMessage]:
    messages_json = ModelMessagesTypeAdapter.dump_json(messages)
    logfire.info(
        '{message_json_length=} {message_count=}', message_json_length=len(messages_json), message_count=len(messages)
    )
    if len(messages_json) > 200_000:
        summary_result = await compaction_agent.run(limit_input(messages_json.decode(), 200_000))
        logfire.info('{summary_length=}', summary_length=len(summary_result.output))
        return [ModelRequest(parts=[UserPromptPart(summary_result.output)])]
    else:
        return messages


research_agent = Agent(
    MODEL_LARGE,
    retries=5,
    deps_type=list[TabularFile],
    instructions="""
Your job is to query the files provided to answer the user's question, or provide details needed to answer the question.

Use the run_tabular_query tool to execute a query on a tabular files. You main run queries on multiple files
at the same time, the run_tabular_query tool is able to execute queries on multiple files at the same time.
""",
    history_processors=[compact],
)


@research_agent.instructions
def add_file_details(ctx: RunContext[list[TabularFile]]) -> str:
    return format_as_xml({str(f.path): f.model_dump(exclude={'path'}) for f in ctx.deps})


@research_agent.tool_plain
async def run_tabular_query(tabular_files: list[str], query_description: str) -> str:
    """Execute a query on a tabular file and return the results as XML.

    Args:
        tabular_files: The paths to the tabular files needed in the query.
        query_description: Human readable description of the data needed, this will be used to generate SQL to query the data.

    Returns:
        The results of the query as XML.
    """
    errors: list[str] = []
    files: list[TabularFile] = []
    for file in tabular_files:
        path = DATA_DIR / file
        if not path.is_file():
            errors.append(f'File not found: {path}')
        elif path.suffix not in ('.csv', '.parquet', '.jsonl'):
            errors.append(f'Unsupported file type: {path.suffix}')
        else:
            files.append(await TabularFile.build(path))
    if errors:
        return '\n'.join(errors)
    return await run_sql_query(files, query_description)


async def main():
    query = """
Store #5's November 2022 revenue dropped from $500K in October to $300K. Investigate which warehouse experienced an inventory shortage that affected Store #5, and identify which product category was most impacted by this shortage. What was the revenue impact in dollars for this specific warehouse-category combination?

I need `warehouse_sk`, `category`, `revenue_impact`
"""
    paths = await find_files(query)
    files = [await TabularFile.build(DATA_DIR / path) for path in paths]
    result = await research_agent.run(query, deps=files)
    print(result.output)


if __name__ == '__main__':
    asyncio.run(main())
