"""ASGI app for hosting the server behind uvicorn (Docker Compose runs this).

uv run uvicorn market_mcp.asgi:app --port 8002
"""

import os

from dotenv import find_dotenv, load_dotenv

from market_mcp.server import create_server

# Read .env from the working directory when there is one. Platform variables win.
load_dotenv(find_dotenv(usecwd=True))

app = create_server(fail=os.environ.get("MARKET_FAIL") == "1").http_app(
    stateless_http=True, json_response=True
)
