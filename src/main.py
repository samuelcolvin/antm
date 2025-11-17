import asyncio
import json
from typing import Any

import logfire

from .parse_questions import Question
from .query_files import main as query_files_main
from .shared import ROOT_DIR

logfire.configure(console=False)
logfire.instrument_pydantic_ai()


def format_question_prompt(question: Question) -> str:
    """Format a question with its required observation fields for the agent.

    Args:
        question: The Question object with text and observation fields

    Returns:
        A formatted prompt string with the question and expected output format
    """
    fields_description = '\n'.join(
        [f'  - {field}: {field_type}' for field, field_type in question.observation_fields.items()]
    )

    return f"""
Question ID: {question.id}

{question.question_text}

Please provide the answer in JSON format with the following fields:
{fields_description}
""".strip()


async def process_question(question: Question) -> dict[str, Any]:
    """Process a single question using the query_files agent.

    Args:
        question: The Question object to process

    Returns:
        A dictionary with the question ID, text, and result
    """
    logfire.info('Processing question: {question_id}', question_id=question.id)

    prompt = format_question_prompt(question)

    try:
        # Note: query_files_main prints output, but we could modify it to return the result
        result = await query_files_main(prompt)
        return {'id': question.id, 'question': question.question_text, 'result': result, 'status': 'success'}
    except Exception as e:
        logfire.error('Error processing question {question_id}: {error}', question_id=question.id, error=str(e))
        return {'id': question.id, 'question': question.question_text, 'error': str(e), 'status': 'error'}


async def process_all_questions() -> list[dict[str, Any]]:
    """Load and process all questions from combined_questions.json.

    Returns:
        List of results for each question
    """
    questions_file = ROOT_DIR / 'combined_questions.json'

    if not questions_file.exists():
        raise FileNotFoundError(f'Questions file not found: {questions_file}')

    logfire.info('Loading questions from {file}', file=str(questions_file))
    questions_data = json.loads(questions_file.read_text())
    questions = [Question(**q) for q in questions_data]

    logfire.info('Processing {count} questions', count=len(questions))

    results: list[dict[str, Any]] = []
    for i, question in enumerate(questions, 1):
        if i <= 7:
            continue
        logfire.info('Question {i}/{total}', i=i, total=len(questions))
        result = await process_question(question)
        results.append(result)

        print('\n' + '=' * 80)
        print(f'Question {i}/{len(questions)}: {question.id}')
        print('=' * 80)
        print(f'Status: {result["status"]}')
        if result['status'] == 'success':
            print(f'Result: {result.get("result", "N/A")}')
        else:
            print(f'Error: {result.get("error", "N/A")}')
        print('\n')

    return results


async def main() -> None:
    """Main entry point - process all questions and save results."""
    results = await process_all_questions()

    # Save results to file
    output_file = ROOT_DIR / 'question_results.json'
    output_file.write_text(json.dumps(results, indent=2))

    logfire.info('Results saved to {file}', file=str(output_file))
    print(f'\n\nAll results saved to: {output_file}')

    # Print summary
    success_count = sum(1 for r in results if r['status'] == 'success')
    error_count = sum(1 for r in results if r['status'] == 'error')

    print('\nSummary:')
    print(f'  Total questions: {len(results)}')
    print(f'  Successful: {success_count}')
    print(f'  Errors: {error_count}')


if __name__ == '__main__':
    asyncio.run(main())
