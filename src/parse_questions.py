import json
import re
from pathlib import Path

from pydantic import BaseModel

# Handle both direct execution and module import
try:
    from .shared import ROOT_DIR
except ImportError:
    from shared import ROOT_DIR


class Question(BaseModel):
    """A validation question with its expected observation fields."""

    id: str
    question_text: str
    observation_fields: dict[str, str]


def parse_question_file(file_path: Path) -> list[Question]:
    """Parse a question markdown file and extract all questions with their observation fields.

    Args:
        file_path: Path to the markdown file containing questions

    Returns:
        List of Question objects parsed from the file
    """
    content = file_path.read_text()
    questions: list[Question] = []

    # Split by ## headers (question sections)
    sections = re.split(r'\n## ', content)

    for section in sections[1:]:  # Skip first empty section before first ##
        # Extract question ID from header
        lines = section.split('\n')
        question_id = lines[0].strip()

        # Extract question text
        question_match = re.search(r'\*\*Question:\*\* (.+?)(?=\n\n|\*\*)', section, re.DOTALL)
        if not question_match:
            continue
        question_text = question_match.group(1).strip()

        # Extract observation fields from JSON schema
        json_match = re.search(r'```json\n(\{.+?\})\n```', section, re.DOTALL)
        if not json_match:
            continue

        try:
            observation_schema = json.loads(json_match.group(1))
            # Remove 'difficulty' and 'question' fields as requested
            observation_fields = {
                key: value for key, value in observation_schema.items() if key not in ('difficulty', 'question')
            }

            questions.append(
                Question(id=question_id, question_text=question_text, observation_fields=observation_fields)
            )
        except json.JSONDecodeError:
            print(f'Failed to parse JSON for question: {question_id}')
            continue

    return questions


def build_all_questions() -> list[Question]:
    """Build a combined list of all questions from the three round files.

    Returns:
        List of all Question objects from round-1, round-2, and round-3 question files
    """
    question_files = [
        ROOT_DIR / 'round-1-questions.md',
        ROOT_DIR / 'round-2-questions.md',
        ROOT_DIR / 'round-3-questions.md',
    ]

    all_questions: list[Question] = []
    for file_path in question_files:
        if file_path.exists():
            questions = parse_question_file(file_path)
            all_questions.extend(questions)
            print(f'Parsed {len(questions)} questions from {file_path.name}')
        else:
            print(f'Warning: {file_path.name} not found')

    return all_questions


def main() -> None:
    """Main entry point - parse all questions and output as JSON."""
    all_questions = build_all_questions()

    print(f'\nTotal questions parsed: {len(all_questions)}')
    print('\n' + '=' * 80)
    print('Combined Questions List:')
    print('=' * 80 + '\n')

    # Output as formatted JSON
    questions_data = [q.model_dump() for q in all_questions]
    print(json.dumps(questions_data, indent=2))

    # Optionally save to file
    output_path = ROOT_DIR / 'combined_questions.json'
    output_path.write_text(json.dumps(questions_data, indent=2))
    print(f'\n\nSaved to: {output_path}')


if __name__ == '__main__':
    main()
