"""Read the configured AlphaDesk interview collection as the signed-in Feishu user."""

import asyncio
import json
import os
import re
from pathlib import Path

from core.observability import get_logger

from .external_sources import local_research_allowed
from .providers import ProviderError, Result

log = get_logger(__name__)
KINDS = ("著作", "访谈逐字稿", "社媒", "二手整理")


async def _cli(*args):
    binary = Path.home() / ".local/bin/lark-cli"
    if not binary.is_file():
        raise ProviderError("lark_cli_not_installed")
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR") if k in os.environ}
    env.update(LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1")
    p = await asyncio.create_subprocess_exec(
        str(binary), *args, "--as", "user", env=env, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(7):
            output, _ = await p.communicate()
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    if p.returncode or len(output) > 2 * 1024 * 1024:
        raise ProviderError("lark_read_unavailable")
    obj = json.loads(output)
    if obj.get("ok") is not True:
        raise ProviderError("lark_read_unavailable")
    return obj["data"]


async def _nodes(space, parent=None):
    params = ["wiki", "+node-list", "--space-id", space, "--page-size", "50"]
    if parent:
        params.extend(["--parent-node-token", parent])
    data = await _cli(*params)
    return [row for row in data.get("items", data.get("nodes", []))
            if row.get("node_type", "origin") == "origin"
            and re.fullmatch("[a-zA-Z0-9]{8,64}", row.get("node_token", ""))]


async def wiki_result(query, text):
    home = Path(os.environ.get("RWB_DEV_PREVIEW_HOME") or os.environ.get("RESEARCH_HOME")
                or Path.home() / ".research-workbench-dev")
    config = home / "run/fingpt-wiki.json"
    if (not local_research_allowed() or query.source != "ext_alphadesk" or not config.is_file()
            or config.is_symlink() or config.stat().st_mode & 0o077 or config.stat().st_size > 65536):
        raise ProviderError("blocked_config")
    settings = json.loads(config.read_text(encoding="utf-8"))
    space = settings["space"]
    if not re.fullmatch("[0-9]{12,25}", space):
        raise ProviderError("blocked_config")
    args = json.loads(query.parameters.get("arguments_json") or "{}")
    if not isinstance(args, dict) or set(args) - {"person", "kind", "q", "limit"}:
        raise ProviderError("external_parameters_forbidden")
    name, term, limit = args.get("person", ""), args.get("q", ""), args.get("limit", 5)
    if (not isinstance(name, str) or not re.fullmatch(r"[\w·. -]{0,40}", name)
            or not isinstance(term, str) or not re.fullmatch(r"[\w· -]{0,64}", term)
            or type(limit) is not int or not 1 <= limit <= 20
            or args.get("kind", "著作") not in KINDS):
        raise ProviderError("external_parameters_invalid")
    approved = settings.get("nodes", {})
    roots = [{"title": k, "node_token": v} for k, v in approved.items()
             if re.fullmatch("[a-zA-Z0-9]{8,64}", v)]
    if name:
        matches = [r for r in roots if name in r["title"]]
        if len(matches) != 1:
            raise ProviderError("desk_person_ambiguous")
        name = matches[0]["title"]
    rows = []
    for root in roots:
        person = root["title"]
        if name and name != person:
            continue
        if not name:
            rows.append({"title": text(person, 100), "kind": "面对面人物目录"})
            continue
        categories = await _nodes(space, root["node_token"])
        async def branches(category):
            children = await _nodes(space, category["node_token"])
            return [(category["title"], c) for c in children if c["title"].startswith(category["title"])]
        branches_found = await asyncio.gather(*(branches(c) for c in categories if c.get("has_child") and c["title"] in KINDS
                                                and c["title"] == args.get("kind", c["title"])))
        parts = [item for group in branches_found for item in group]
        async def excerpt(kind, node, person=person):
            try:
                doc = await _cli("docs", "+fetch", "--doc", node["node_token"], "--doc-format", "markdown")
            except (ProviderError, TimeoutError):
                log.warning("fingpt_wiki_part_unavailable")
                return []
            document = doc.get("document", doc)
            body = document.get("markdown") or document.get("content") or ""
            hits = []
            for chunk in re.split(r"(?m)^###\s+", body):
                if not chunk.strip() or (term and term.lower() not in chunk.lower()):
                    continue
                pos = max(0, chunk.lower().find(term.lower()) - 180)
                hits.append({"title": text(f"{person} · {kind} · {chunk.strip().splitlines()[0]}", 150),
                             "content": text(chunk[pos:pos+660], 660), "kind": kind,
                             "publisher": "飞书 · AlphaDesk 面对面", "location": text(node["title"], 100),
                             "revision": document.get("revision_id"),
                             "coverage": "历史资料节选，二手整理不可视为本人原话"})
            return hits[:limit]
        for i in range(0, min(len(parts), 12), 3):
            batch = await asyncio.gather(*(excerpt(kind, node) for kind, node in parts[i:i+3]))
            rows.extend(hit for group in batch for hit in group)
            if len(rows) >= limit:
                break
        break
    rows = rows[:limit]
    raw = json.dumps(rows, ensure_ascii=False).encode()
    log.info("fingpt_wiki_read", people=len(roots), matches=len(rows))
    return Result(provider_id=query.source, status="snapshot" if rows else "empty", rows=rows,
                  raw=[raw], raw_bytes=len(raw), pages_fetched=1, source_url="local://research-workbench/desk-wiki",
                  limitations=["仅检索指定人物的飞书资料。最多查询十二个分卷，未命中不代表没有相关内容。"])
