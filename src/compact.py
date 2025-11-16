"""Message compaction utilities for reducing LLM conversation history."""

import logfire
from pydantic_ai import Agent, ModelMessage, ModelRequest, UserPromptPart, format_as_xml

from .shared import MODEL_SMALL

compaction_agent = Agent(
    MODEL_SMALL,
    instructions="""
Your task is to compact a large set of messages exchanged between an LLM and an agent.

The input will be formatted as XML with separate sections for LLM inputs and outputs.

You should:
1. Preserve all critical information, decisions, and outcomes
2. Remove redundant or verbose explanations
3. Keep key data, tool calls, and results
4. Make your response less than 50% of the original size

Return a plain text summary that captures the essential information from the conversation.
""",
)


async def compact_messages(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Compact a list of messages by extracting inputs/outputs and using an LLM to summarize.

    Args:
        messages: List of ModelMessage objects (ModelRequest and ModelResponse) to compact

    Returns:
        A new list containing a single ModelRequest with the compacted summary
    """
    # Separate inputs and outputs
    llm_inputs: list[str] = []
    llm_outputs: list[str] = []

    for message in messages:
        if isinstance(message, ModelRequest):
            # Extract text from all parts in the request
            parts_text: list[str] = []
            for part in message.parts:
                # Get string representation of the part content
                if hasattr(part, 'content'):
                    content = part.content
                    if isinstance(content, str):
                        parts_text.append(content)
                    else:
                        parts_text.append(str(content))
                else:
                    parts_text.append(str(part))

            if parts_text:
                llm_inputs.append('\n'.join(parts_text))

        else:
            # Use the built-in text property to extract text from response
            response_text = message.text
            if response_text:
                llm_outputs.append(response_text)

    # Build XML representation of the conversation
    conversation_data = {
        'llm_inputs': llm_inputs,
        'llm_outputs': llm_outputs,
        'message_count': len(messages),
        'input_count': len(llm_inputs),
        'output_count': len(llm_outputs),
    }

    conversation_xml = format_as_xml(conversation_data, root_tag='conversation')

    logfire.info(
        'Compacting messages: {message_count=} {xml_length=}',
        message_count=len(messages),
        xml_length=len(conversation_xml),
    )

    # Call the compaction agent to summarize
    result = await compaction_agent.run(conversation_xml)

    logfire.info(
        'Compaction complete: {original_length=} {compacted_length=}',
        original_length=len(conversation_xml),
        compacted_length=len(result.output),
    )

    # Return a new message list with just the summary
    return [ModelRequest(parts=[UserPromptPart(result.output)])]
