import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import logfire
from annotated_types import MaxLen
from pydantic_ai import (
    Agent,
    ModelRetry,
    format_as_xml,
)

from .search import load_file, search_regex
from .shared import DATA_DIR, MODEL_LARGE

logfire.configure()
logfire.instrument_pydantic_ai()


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

Stop once you've found 5 files or run out of ideas.
""",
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
    file_type: str
    path: str
    match: str
    search_term_regex: str


async def search_file(path: Path, search_terms: list[str]) -> list[SearchMatch]:
    file_type: str
    file = await load_file(path)
    if file is None:
        return []

    file_type = file.type
    results = await asyncio.gather(*[search_regex(file.path, file.df, term) for term in search_terms])
    return [
        SearchMatch(file_type, str(path), match, term)
        for match, term in zip(results, search_terms)
        if match is not None
    ]


async def find_files(query: str) -> list[str]:
    result = await find_agent.run(query)
    print(result.output)
    return result.output
