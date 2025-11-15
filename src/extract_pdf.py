from pathlib import Path

from pydantic_ai import Agent, BinaryContent


async def summarise_pdf(path: Path):
    content = path.read_bytes()
    result = await extract_agent.run([BinaryContent(content, media_type='application/pdf')])
    print(result.output)
    return result.output


extract_agent = Agent(
    'openai:gpt-4.1-mini',
    instructions="""
Extract the text from the PDF file, include as much information as possible about the
layout of the data that might be relevant to understanding the document.

If you find tables, return them as pseudo XML with rows and columns, with the xml tag as the column name.
""",
)

extract_agent = Agent(
    'google-vertex:gemini-2.5-flash',
    instructions="""
Extract the text from the PDF file, include as much information as possible about the
layout of the data that might be relevant to understanding the document.

If you find tables, return them as pseudo XML with rows and columns, with the xml tag as the column name.
""",
)

if __name__ == '__main__':
    import asyncio

    asyncio.run(summarise_pdf(Path('raw-data/inventory_receiving/pdf/RRTXN_02027.pdf')))
