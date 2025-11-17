import logfire
from pydantic_ai import Agent, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart, format_as_xml
from pydantic_ai.tools import RunContext

from src.extract_pdf import PDFFile
from src.extract_text import TextFile
from src.sql import run_sql_query

from .extract_tabular import TabularFile
from .find_tabular_files import find_files
from .shared import DATA_DIR, MODEL_LARGE, limit_input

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
Your job is to query the files provided to answer the user's question. Always provide an answer even if you are unsure.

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
    files: list[TabularFile | PDFFile | TextFile] = []
    for file in tabular_files:
        path = DATA_DIR / file
        if not path.is_file():
            errors.append(f'File not found: {path}')
        elif path.suffix in ('.csv', '.parquet', '.jsonl'):
            files.append(await TabularFile.build(path))
        elif path.suffix == '.pdf':
            files.append(await PDFFile.build(path))
        elif path.suffix == '.txt':
            files.append(await TextFile.build(path))
        else:
            errors.append(f'Unsupported file type: {path.suffix}')
    if errors:
        return '\n'.join(errors)
    return await run_sql_query(files, query_description)


async def main(query: str) -> str:
    """Main entry point for querying files.

    Args:
        query: The query string to process

    Returns:
        The agent's response as a string
    """
    paths = await find_files(query)
    files = [await TabularFile.build(DATA_DIR / path) for path in paths]
    result = await research_agent.run(query, deps=files)
    return result.output
