# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a retail data analysis project that uses AI agents to extract and summarize information from PDFs and structured data. The project includes warehouse, inventory, sales, and customer data in parquet format, along with various PDF documents (annual reports, receipts, shipping manifests, etc.).

## Development Commands

**Code Quality:**
- `make format` - Format code with ruff
- `make lint` - Lint code with ruff (check only)
- `make typecheck` - Run basedpyright type checks

**Running the Code:**
- `uv run python src/...`

## Project Architecture

**Data Structure:**
- `raw-data/data/`: Core parquet files with retail data schema (sales, inventory, customers, stores, warehouses, items, etc.)
- `raw-data/*/pdf/`: Various PDF documents organized by type (receipts, reports, manifests, etc.)
- `training-questions.md`: Validation questions with answer keys for testing data analysis capabilities

**Code Quality Standards:**
- Strict type checking with basedpyright (Python 3.13+)
- Ruff formatting with single quotes, max line length 120
- Pre-commit hooks enforced
- All code must pass format, lint, and typecheck before committing

## Important Notes

ALWAYS before writing any code, research any similar functions in `src/` and follow practices and techniques already used.

ALWAYS run `make format` and `make typecheck` after writing code.
