"""Core business logic for INEI data access.

Every function here is a plain async function that takes an `INEIClient`
and returns a JSON-serializable dict/list. They contain the *only* copy of
the tool logic — both the MCP server (`tools/`) and the CLI (`cli.py`)
call into this layer, so the two front-ends never drift apart.

Domain errors are raised as `INEIError` subclasses (see `exceptions.py`);
callers are responsible for translating them into their own surface
(`ToolError` for MCP, a printed message + exit code for the CLI).
"""
