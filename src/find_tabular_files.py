import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import logfire
from annotated_types import MaxLen
from pydantic_ai import (
    Agent,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelRetry,
    UserPromptPart,
    format_as_xml,
)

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


async def files_exist(tabular_files: list[str]) -> list[str]:
    errors: list[str] = []
    for file in tabular_files:
        path = DATA_DIR / file
        if not path.is_file():
            errors.append(f'File not found: {path}')
        elif path.suffix not in ('.csv', '.parquet', '.jsonl'):
            errors.append(f'Unsupported file type: {path.suffix}')
    if errors:
        raise ModelRetry('\n'.join(errors))

    return tabular_files


find_agent = Agent(
    MODEL_LARGE,
    retries=5,
    output_type=files_exist,
    instructions="""
Your only job is to find the 1 to 20 tabular files needed to answer the user's questions.

You should return a list of those files only.
""",
    history_processors=[compact],
)


@find_agent.tool_plain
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


@find_agent.tool_plain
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


@dataclass
class SearchMatch:
    file_type: Literal['text', 'pdf', 'tabular']
    path: str
    match: str
    search_term_regex: str


async def search_file(path: Path, search_terms: list[str]) -> list[SearchMatch]:
    file_type: Literal['text', 'pdf', 'tabular']
    if path.suffix == '.pdf':
        file = await PDFFile.build(path)
        file_type = 'pdf'
    elif path.suffix in ('.txt', '.log'):
        file = await TextFile.build(path)
        file_type = 'text'
    elif path.suffix in ('.csv', '.parquet', '.jsonl'):
        file = await TabularFile.build(path)
        file_type = 'tabular'
    else:
        logfire.warn(f'Unsupported file type: {path!r}')
        return []

    results = await asyncio.gather(*[file.search_regex(term) for term in search_terms])
    return [
        SearchMatch(file_type, str(path), match, term)
        for match, term in zip(results, search_terms)
        if match is not None
    ]


async def main():
    result = await find_agent.run(
        """
        What is the name of our best-selling product during the 2022 holiday season?

        I need the `item_sk` of the item.
        """
    )
    print(result.output)


if __name__ == '__main__':
    asyncio.run(main())
