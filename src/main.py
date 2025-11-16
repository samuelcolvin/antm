import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import logfire
from annotated_types import MaxLen
from pydantic_ai import Agent, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart, format_as_xml

from src.sql import run_sql_query

from .extract_pdf import PDFFile
from .extract_tabular import TabularFile
from .extract_text import TextFile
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
    instructions="""
You are a deep research assistant responsible for investing a complex set of 97k documents to find results for a user.

Use the tools available to find relevant information, then summarise results to answer the user's questions.

Do not search across all files, instead try to find small subsets of files to search within.
""",
    history_processors=[compact],
)


@research_agent.tool_plain
async def list_dir(directory_path: str = './') -> str:
    """List files and folders in the given directory.

    Args:
        file_glob: The glob pattern to match files against, ALWAYS use relative paths like `./`.
    """
    if not directory_path.startswith('./'):
        return 'Directory path must be relative not absolute'

    path = DATA_DIR / directory_path
    if not path.exists():
        return f"Directory '{directory_path}' does not exist."

    items: list[str] = []
    for path in path.iterdir():
        if path.is_dir():
            items.append(f'{path.relative_to(DATA_DIR)}/ [DIR]')
        else:
            items.append(f'{path.relative_to(DATA_DIR)} [FILE]')
    return '\n'.join(items)


@research_agent.tool_plain
async def regex_search(regex_searches: Annotated[list[str], MaxLen(5)], file_glob: str) -> str:
    """Perform up to 5 regex searches for the given terms across a subset of documents.

    Args:
        regex_searches: A list of regex search terms to perform, MAX 5 items
        file_glob: The glob pattern to match files against.
    """
    paths = list(DATA_DIR.glob(file_glob))
    files_globbed = len(paths)
    prefix = f'{files_globbed} files found'
    if files_globbed > 100:
        paths = paths[:100]
        prefix += ' (limited to first 100)'
    results = await asyncio.gather(*[search_file(path, regex_searches) for path in paths])
    flat_results = [item for sublist in results for item in sublist]

    output = f'{prefix}\n\n{format_as_xml(flat_results, item_tag="search_match")}'
    logfire.info('{output_length=}', output_length=len(output))

    if len(output) > 100_000:
        logfire.warn('Output truncated')
        output = output[:100_000] + '...[output truncated]'
    return output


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


@dataclass
class SearchMatch:
    path: str
    match: str
    search_term_regex: str


async def search_file(path: Path, search_terms: list[str]) -> list[SearchMatch]:
    if path.suffix == '.pdf':
        file = await PDFFile.build(path)
    elif path.suffix in ('.txt', '.log'):
        file = await TextFile.build(path)
    elif path.suffix in ('.csv', '.parquet', '.jsonl'):
        file = await TabularFile.build(path)
    else:
        logfire.warn(f'Unsupported file type: {path!r}')
        return []

    results = await asyncio.gather(*[file.search_regex(term) for term in search_terms])
    return [SearchMatch(str(path), match, term) for match, term in zip(results, search_terms) if match is not None]


async def main():
    result = await research_agent.run(
        """
        What is the name of our best-selling product during the 2022 holiday season?
        """
    )
    print(result.output)


if __name__ == '__main__':
    asyncio.run(main())
