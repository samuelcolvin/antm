from pathlib import Path

from pydantic import BaseModel

ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / 'raw-data'
CACHE_DIR = ROOT_DIR / 'cache'


def get_cached[T: BaseModel](path: Path, pydantic_model_type: type[T]) -> T | None:
    cache_path = build_cache_path(path)
    if cache_path.exists():
        return pydantic_model_type.model_validate_json(cache_path.read_bytes())
    return None


def set_cached(path: Path, pydantic_model: BaseModel) -> None:
    cache_path = build_cache_path(path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(pydantic_model.model_dump_json())


def build_cache_path(path: Path) -> Path:
    return (CACHE_DIR / path.resolve().relative_to(DATA_DIR)).with_suffix('.json')
