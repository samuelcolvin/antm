import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from pydantic_core import to_json

ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / 'raw-data'
CACHE_DIR = ROOT_DIR / 'cache'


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
