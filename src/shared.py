import hashlib
from pathlib import Path
from typing import Literal

import tiktoken
from pydantic import BaseModel
from pydantic_core import to_json

ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / 'raw-data'
CACHE_DIR = ROOT_DIR / 'cache'
# MODEL_SMALL = 'openrouter:anthropic/claude-haiku-4.5'
MODEL_SMALL = 'anthropic:claude-haiku-4-5'
# MODEL_LARGE = 'openrouter:anthropic/claude-sonnet-4.5'
MODEL_LARGE = 'anthropic:claude-sonnet-4-5'


def get_cached_file[T: BaseModel](path: Path, pydantic_model_type: type[T]) -> T | None:
    cache_path = build_cache_file_path(path)
    if cache_path.exists():
        return pydantic_model_type.model_validate_json(cache_path.read_bytes())
    return None


def set_cached_file(path: Path, pydantic_model: BaseModel) -> None:
    cache_path = build_cache_file_path(path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(pydantic_model.model_dump_json())


def build_cache_file_path(path: Path) -> Path:
    return (CACHE_DIR / path.resolve().relative_to(DATA_DIR)).with_suffix('.json')


class RegexCache(BaseModel):
    data: str | None


def get_cached_regex(path: Path, regex: str) -> str | None | Literal['cache_miss']:
    cache_path = build_cache_regex_path(path, regex)
    if cache_path.exists():
        return RegexCache.model_validate_json(cache_path.read_bytes()).data
    return 'cache_miss'


def set_cached_regex(path: Path, regex: str, data: str | None) -> None:
    cache_path = build_cache_regex_path(path, regex)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(RegexCache(data=data).model_dump_json())


def build_cache_regex_path(path: Path, regex: str) -> Path:
    h = hashlib.md5(to_json({'path': path, 'regex': regex})).hexdigest()
    return (CACHE_DIR / 'regex' / h).with_suffix('.json')


def limit_input(input: str, limit: int) -> str:
    """Limit the input string to a maximum number of tokens using tiktoken.

    Args:
        input: The input string to limit
        limit: Maximum number of tokens allowed

    Returns:
        The input string truncated to fit within the token limit
    """
    encoding = tiktoken.get_encoding('cl100k_base')
    tokens = encoding.encode(input)

    if len(tokens) <= limit:
        return input

    truncated_tokens = tokens[:limit]
    return encoding.decode(truncated_tokens) + '...[INPUT TRUNCATED]'
