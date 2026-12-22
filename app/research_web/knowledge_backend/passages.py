"""Version-bound local text excerpts. No cache, upstream content transfer or inference."""

import asyncio
import re
from io import StringIO
from pathlib import Path

from core.observability import get_logger

from .intake import _check_source, _exact_parent, _recheck_files, _source_id
from .storage import canonical, digest, fail

log = get_logger(__name__)
PARSER = "text-lines-v1"
HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def segments(text, markdown):
    section = {}
    fence = None
    start = offset = 0
    first = 1
    for line_number, raw in enumerate(StringIO(text, newline=""), 1):
        line = raw.rstrip("\r\n")
        marker = FENCE.fullmatch(line) if markdown else None
        heading = HEADING.fullmatch(line) if markdown and not fence else None
        blank = not fence and not line.strip()
        if heading or blank or (marker and not fence):
            if start < offset:
                yield first, line_number - 1, start, offset, tuple(section.values()), "paragraph"
            first, start = line_number, offset
        offset += len(raw)
        if blank:
            start, first = offset, line_number + 1
            continue
        if heading:
            level = len(heading[1])
            section = {k: v for k, v in section.items() if k < level}
            section[level] = (heading[2] or "").strip()[:160]
            kind = "heading"
        elif marker and not fence:
            fence = marker[1]
            continue
        elif marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = None
            kind = "code"
        else:
            continue
        yield first, line_number, start, offset, tuple(section.values()), kind
        start, first = offset, line_number + 1
    if start < offset:
        yield first, line_number, start, offset, tuple(section.values()), (
            "unclosed_code" if fence else "paragraph"
        )


def _page(raw, body):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail("knowledge_text_encoding_review", 422)
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text) or not text.strip():
        fail("knowledge_text_content_review", 422)
    ref = body.model_dump(include={"source_id", "path", "version", "sha256"})
    items = []
    next_offset = None
    for first, _, start, end, section, kind in segments(text, body.path.lower().endswith(".md")):
        if end <= body.offset:
            continue
        if not items and 0 < body.offset < start:
            fail("knowledge_text_offset_invalid", 422)
        cursor, line = start, first
        while cursor < end:
            stop = min(end, cursor + 4096)
            if text[stop - 1 : stop + 1] == "\r\n":
                stop -= 1
            excerpt = text[cursor:stop]
            breaks = excerpt.count("\n") + excerpt.count("\r") - excerpt.count("\r\n")
            if cursor < body.offset:
                if stop > body.offset:
                    fail("knowledge_text_offset_invalid", 422)
                cursor = stop
                line += breaks
                continue
            if len(items) == body.limit:
                next_offset = cursor
                break
            line_end = line + breaks - int(excerpt.endswith(("\r", "\n")))
            locator = {"start": cursor, "end": stop, "line_start": line, "line_end": line_end}
            items.append(
                {
                    **locator,
                    "section": section,
                    "kind": kind,
                    "text": excerpt,
                    "review_required": kind == "unclosed_code",
                    "passage_id": digest(canonical([ref, PARSER, locator])),
                }
            )
            line += breaks
            cursor = stop
        if next_offset is not None:
            break
    if not items:
        fail("knowledge_text_offset_invalid", 422)
    return {
        **ref,
        "parser": PARSER,
        "level": "L1",
        "historical_eligible": False,
        "items": items,
        "next_offset": next_offset,
    }


def _read_page(sync, body):
    parts = body.path.split("/")
    with _exact_parent(sync.default_root, parts) as fd:
        value = sync._read_at(fd, parts[-1], include_content=True)
    if value["sha256"] != body.sha256:
        fail("knowledge_text_revision_changed")
    return value["signature"], _page(value["content"], body)


def _registered(sync, body):
    rows = sync.store.rows(desired=True, path=body.path, sha256=body.sha256)
    if not rows or rows[0]["tombstone"] or rows[0]["version"] != body.version:
        fail("knowledge_text_revision_changed")


async def parse_text(sync, body):
    config = sync.store.config()
    if not config or config["source_root"] != str(sync.default_root):
        fail("knowledge_intake_source_required")
    await _check_source(sync, config)
    if body.source_id != _source_id(sync, config):
        fail("knowledge_text_source_denied", 403)
    if Path(body.path).suffix.lower() not in {".txt", ".md"}:
        fail("knowledge_text_format_unsupported", 422)
    _registered(sync, body)
    signature, result = await asyncio.to_thread(_read_page, sync, body)
    await _check_source(sync, config)
    _registered(sync, body)
    errors = {}
    _recheck_files(sync, {body.path: {"signature": signature}}, errors)
    if errors:
        fail("knowledge_text_revision_changed")
    log.info("knowledge_text_parsed", parser=PARSER, count=len(result["items"]))
    return result
