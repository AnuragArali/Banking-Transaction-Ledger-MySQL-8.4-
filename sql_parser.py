"""MySQL script parser that splits SQL files with DELIMITER directives cleanly."""

from __future__ import annotations

import re


_DELIMITER_RE = re.compile(r"^\s*DELIMITER\s+(\S+)\s*$", re.IGNORECASE)
_COMMENT_STRIP_RE = re.compile(
    r"/\*[\s\S]*?\*/|(?:--(?:\s|$)[^\n]*)|(?:#[^\n]*)",
    re.MULTILINE,
)


def strip_sql_comments(stmt: str) -> str:
    """Strip SQL block and line comments from a statement."""
    return _COMMENT_STRIP_RE.sub("", stmt).strip()


def _has_executable_sql(stmt: str) -> bool:
    """Return True if the statement contains non-comment SQL tokens."""
    return bool(strip_sql_comments(stmt))


def split_mysql_script(script: str) -> list[str]:
    """Split a MySQL script into executable statements, respecting DELIMITER and quotes.

    MySQL's `DELIMITER //` directive is handled by the parser and omitted from the
    returned statements because MySQL Server only accepts individual statements over
    the wire protocol.
    """
    statements: list[str] = []
    delimiter = ";"
    buf: list[str] = []

    in_single = False
    in_double = False
    in_backtick = False
    in_block_comment = False

    n = len(script)
    i = 0

    def flush_buffer() -> None:
        stmt = "".join(buf).strip()
        buf.clear()
        if stmt and _has_executable_sql(stmt):
            statements.append(stmt)

    while i < n:
        ch = script[i]
        nxt = script[i + 1] if i + 1 < n else ""

        # Handle DELIMITER directive at line boundaries when not inside quotes/comments
        if not (in_single or in_double or in_backtick or in_block_comment):
            at_line_start = i == 0 or script[i - 1] == "\n"
            if at_line_start:
                line_end = script.find("\n", i)
                if line_end == -1:
                    line_end = n
                raw_line = script[i:line_end].rstrip("\r")
                match = _DELIMITER_RE.match(raw_line)
                if match:
                    flush_buffer()
                    delimiter = match.group(1)
                    i = line_end + 1
                    continue

        if in_block_comment:
            buf.append(ch)
            if ch == "*" and nxt == "/":
                buf.append(nxt)
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            if ch == '"':
                if nxt == '"':
                    buf.append(nxt)
                    i += 2
                    continue
                in_double = False
            i += 1
            continue

        if in_backtick:
            buf.append(ch)
            if ch == "`":
                if nxt == "`":
                    buf.append(nxt)
                    i += 2
                    continue
                in_backtick = False
            i += 1
            continue

        # Outside any quote/comment
        if ch == "/" and nxt == "*":
            buf.append(ch)
            buf.append(nxt)
            in_block_comment = True
            i += 2
            continue

        if ch == "#" or (ch == "-" and nxt == "-" and (i + 2 >= n or script[i + 2] in (" ", "\t", "\r", "\n"))):
            line_end = script.find("\n", i)
            if line_end == -1:
                buf.append(script[i:])
                break
            buf.append(script[i : line_end + 1])
            i = line_end + 1
            continue

        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue

        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue

        if ch == "`":
            in_backtick = True
            buf.append(ch)
            i += 1
            continue

        if delimiter and script.startswith(delimiter, i):
            flush_buffer()
            i += len(delimiter)
            continue

        buf.append(ch)
        i += 1

    flush_buffer()
    return statements
