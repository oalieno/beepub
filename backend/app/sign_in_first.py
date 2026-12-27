"""Who is asking, before what they sent is read.

FastAPI reads and parses a request's body before it asks a route's
dependencies who is signed in, so without this anyone could have the
server read as much as the route allows. A request that brings a body and
no login this server signed is answered here, with its body unread.

Only the signature is looked at, which needs no database. Whether the
login still stands is, as ever, ``get_current_user``'s to say.
"""

from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from app.deps import claims_of, not_signed_in

# These see to who is asking themselves: signing in and renewing a login,
# KOReader's sync (a name and a key in headers), MCP (a token of its own).
# What they read is kept small instead (body_limits.py). OPDS signs in its
# own way too, and is only ever read from.
# (tests/test_sign_in_first.py holds the routes against this list.)
OWN_CHECK = ("/api/auth/", "/kosync/", "/mcp/")

# No route reads a body that comes with one of these.
READING = {"GET", "HEAD", "OPTIONS"}


class SignInFirst:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self._turned_away(scope):
            refusal = not_signed_in()
            answer = JSONResponse(
                {"detail": refusal.detail},
                status_code=refusal.status_code,
                headers=refusal.headers,
            )
            await answer(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _turned_away(scope: Scope) -> bool:
        if scope["method"] in READING or scope["path"].startswith(OWN_CHECK):
            return False
        request = HTTPConnection(scope)
        brings_a_body = (
            "transfer-encoding" in request.headers
            or request.headers.get("content-length", "0") != "0"
        )
        return brings_a_body and claims_of(request) is None
