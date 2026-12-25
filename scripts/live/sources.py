"""Narrow transport helpers for trusted connectors. No provider-selected hosts or paths."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from urllib.parse import urlsplit

from .connectors import Unavailable


class JsonEndpoint:
    """GET-only HTTPS origin with bounded responses, no ambient proxies or redirects."""

    def __init__(self, origin, headers=None, *, timeout=10, limit=8 << 20):
        site = urlsplit(origin)
        if (
            site.scheme != "https"
            or not site.hostname
            or site.username is not None
            or site.path not in ("", "/")
            or site.query
            or site.fragment
        ):
            raise ValueError("Configure a fixed HTTPS origin.")
        self.site = site
        self.headers = {"Accept": "application/json", **(headers or {})}
        self.timeout, self.limit = timeout, limit

    def _read(self, route, fields=(), binary=False):
        if (
            not route.startswith("/")
            or route.startswith("//")
            or "\\" in route
            or ".." in route.split("?")[0]
        ):
            raise Unavailable("Invalid API path.")
        link = http.client.HTTPSConnection(self.site.hostname, self.site.port, timeout=self.timeout)
        try:
            link.request("GET", route, headers=self.headers)
            reply = link.getresponse()
            if reply.status != 200:
                raise Unavailable(f"Application read returned HTTP {reply.status}.")
            data = reply.read(self.limit + 1)
            if len(data) > self.limit:
                raise Unavailable("Response too large. Request a more specific view.")
            body = data if binary else json.loads(data)
            if fields or binary:
                return body, {name: reply.getheader(name, "") for name in fields}
            return body
        except (ValueError, OSError, http.client.HTTPException):
            raise Unavailable("Could not read the configured application API.") from None
        finally:
            link.close()

    async def get(self, route):
        return await asyncio.to_thread(self._read, route)

    async def with_headers(self, route, fields, *, binary=False):
        """Return only the adapter's named response headers, never the request headers."""
        return await asyncio.to_thread(self._read, route, fields, binary)


async def fixed_ssh(host, identity, command, payload=b"", *, seconds=18, limit=12 << 20):
    """Only call with connector-owned constants. Send parameters on stdin, never in argv."""
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_@.-]+", host):
        raise Unavailable("Invalid SSH target.")
    process = await asyncio.create_subprocess_exec(
        "ssh",
        "-T",
        "-oBatchMode=yes",
        "-oStrictHostKeyChecking=yes",
        "-oIdentitiesOnly=yes",
        "-oConnectTimeout=7",
        "-oClearAllForwardings=yes",
        "-oForwardAgent=no",
        "-oForwardX11=no",
        "-i",
        os.fspath(identity),
        host,
        command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def exchange():
        process.stdin.write(payload)
        await process.stdin.drain()
        process.stdin.close()
        data = bytearray()
        while chunk := await process.stdout.read(65536):
            if len(data) + len(chunk) > limit:
                raise Unavailable("Remote read exceeded the configured limit.")
            data.extend(chunk)
        if await process.wait():
            raise Unavailable("Remote read failed. Check staging access.")
        return bytes(data)

    try:
        return await asyncio.wait_for(exchange(), seconds)
    except (OSError, asyncio.TimeoutError):
        raise Unavailable("Remote read failed or timed out.") from None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.communicate()


_FUNCTIONS = frozenset(
    "abs avg coalesce count date datetime ifnull instr json_array_length json_extract json_type "
    "length lower max min nullif replace round strftime substr substring sum time total trim "
    "upper glob like typeof".split()
)


def select_rows(tables: dict, query: str, *, row_limit: int = 30) -> dict:
    """Execute one model SELECT over a fresh, session-filtered projection in RAM.

    Tables are supplied by the adapter, never by the requester. No disk database is
    attached. Authorize only reads on these tables and cheap built-in functions.
    """
    if (
        not isinstance(query, str)
        or not re.match(r"^\s*select\b", query, re.I)
        or len(query) > 1600
    ):
        raise Unavailable("Use one SELECT of at most 1600 characters.")
    if not hasattr(sqlite3.Connection, "setlimit"):
        raise Unavailable("Bounded SQL needs Python 3.11 or newer.")

    def authorize(action, first, second, database, _source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and first in tables and database in (None, "main"):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in _FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    deadline = time.monotonic() + 2.5
    with closing(sqlite3.connect(":memory:", cached_statements=0)) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        for table, content in tables.items():
            columns = content["columns"]
            if not columns or not all(
                re.fullmatch(r"[a-z][a-z0-9_]*", name) for name in [table, *columns]
            ):
                raise Unavailable("Invalid projection.")
            names = ", ".join(f'"{c}"' for c in columns)
            db.execute(f'CREATE TABLE "{table}" ({names})')
            marks = ", ".join("?" for _ in columns)
            db.executemany(f'INSERT INTO "{table}" VALUES ({marks})', content["rows"])
        db.commit()
        db.execute("PRAGMA query_only=ON")
        for setting, bound in (
            (sqlite3.SQLITE_LIMIT_LENGTH, 524288),
            (sqlite3.SQLITE_LIMIT_COLUMN, 48),
            (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 24),
            (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
            (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 3),
            (sqlite3.SQLITE_LIMIT_VDBE_OP, 5000),
            (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 160),
            (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0),
        ):
            db.setlimit(setting, bound)
        db.set_authorizer(authorize)
        remaining = 1200

        def over_budget():
            nonlocal remaining
            remaining -= 1
            return remaining <= 0 or time.monotonic() >= deadline

        db.set_progress_handler(over_budget, 1000)
        try:
            cursor = db.execute(query)
            result = {
                "columns": [c[0][:80] for c in cursor.description],
                "rows": [],
                "truncated": False,
            }
            size = 0
            for row in cursor:
                cells = [x[:1000] if isinstance(x, str) else x for x in row]
                size += len(json.dumps(cells, allow_nan=False))
                if size > 6000 or len(result["rows"]) >= row_limit:
                    result["truncated"] = True
                    break
                result["rows"].append(cells)
                if cells != list(row):
                    result["truncated"] = True
            return result
        except (sqlite3.Error, OverflowError, TypeError, MemoryError, ValueError):
            raise Unavailable(
                "SELECT refused or over budget. Check the available columns and simplify the query."
            ) from None
