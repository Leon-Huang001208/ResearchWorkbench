"""Content, compatibility and offline lookup contracts for the static docs."""

import ast
import base64
import json
import re
import subprocess
import sys
import zlib
from collections import defaultdict
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "outputs/research-web-architecture"
DOCUMENT_PREFIX = "/api/research/documentation/"


def search_entries(content):
    match = re.search(
        r'<script type="application/octet-stream" id="search-data">([A-Za-z0-9+/=]+)</script>',
        content,
    )
    assert match
    return json.loads(zlib.decompress(base64.b64decode(match.group(1), validate=True)))


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []
        self.operations = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])
        if tag == "h3" and "ep" in attrs.get("class", "").split():
            self.operations.append(attrs["id"])


def approved_names():
    source = ast.parse((ROOT / "app/research_web/documentation.py").read_text())
    declaration = next(
        node
        for node in source.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "DOCUMENT_NAMES"
            for target in node.targets
        )
    )
    return {node.value + ".html" for node in declaration.value.args[0].generators[0].iter.elts}


MCP_SUBPAGES = (
    "stock",
    "fund",
    "index",
    "bond",
    "docs",
    "economic",
    "analytics",
    "derivatives",
    "industry-alt",
    "quant-factor",
    "search-assets",
    "get-trading-calendar",
    "get-stock-quote",
    "get-stock-kline",
    "get-stock-profile",
    "get-stock-financials",
    "get-stock-holders-events",
    "get-stock-flow-margin",
    "get-stock-board",
    "get-stock-consensus",
    "get-stock-risk-metrics",
    "get-fund-quote",
    "get-fund-kline",
    "get-fund-detail",
    "get-index-quote",
    "get-index-kline",
    "get-index-profile",
    "get-index-constituents",
    "get-industry-classification",
    "get-bond-market-data",
    "get-bond-basicinfo",
    "get-bond-issuer-financials",
    "search-announcements",
    "get-financial-news",
    "get-intel-feed",
    "search-research-reports",
    "read-research-report",
    "get-earnings-transcript",
    "search-wechat-articles",
    "get-economic-series",
    "get-economic-calendar",
    "get-macro-allocation-signals",
    "get-database-schema",
    "query-database-table",
    "query-external-dataset",
    "get-futures-kline",
    "get-futures-positions",
    "get-option-chain",
    "get-commodity-spot",
    "get-commodity-fundamentals",
    "get-industry-chain-metrics",
    "get-prediction-market-odds",
    "get-global-fund-flows",
    "search-quant-factors",
    "get-quant-factor-values",
    "get-risk-model",
    "get-quant-portfolios-signals",
    "search-quant-papers",
)


def skill_category_names():
    from scripts.documentation_ci_scope import documentation_paths

    return {
        Path(path).name
        for path in documentation_paths()
        if Path(path).name.startswith("reference-skills-")
    }


def center_names():
    registry = json.loads((ROOT / "docs/manual/navigation.json").read_text())
    snapshot = json.loads((ROOT / "docs/manual/api-reference.json").read_text())
    return (
        {"index.html", "api-manual.html", "architecture.html"}
        | {page["slug"] + ".html" for page in registry["pages"]}
        | {"reference-api-" + domain["slug"] + ".html" for domain in snapshot["domains"]}
        | {"reference-datahub-tools-" + name + ".html" for name in MCP_SUBPAGES}
        | skill_category_names()
    )


def document(name):
    parsed = Document()
    parsed.feed((ARTIFACTS / name).read_text())
    return parsed


def test_center_pages_are_finite_readable_and_registered():
    assert center_names() <= approved_names()
    for name in center_names():
        content = (ARTIFACTS / name).read_text()
        assert len(content.encode()) <= 4 * 1024 * 1024
        if name != "architecture.html":
            assert 'aria-label="面包屑"' in content
            assert 'aria-label="本页目录"' in content
            assert 'href="/"' in content
            ids = document(name).ids
            assert len(ids) == len(set(ids)), name


def test_header_and_sidebar_follow_document_sections():
    content = (ARTIFACTS / "glossary.html").read_text()
    header = content.split('<header class="top">', 1)[1].split("</header>", 1)[0]
    sidebar = content.split('<aside class="sidebar"', 1)[1].split("</aside>", 1)[0]
    sections = header.split('aria-label="文档栏目">', 1)[1].split("</nav>", 1)[0]
    shortcuts = header.split('aria-label="文档快捷入口">', 1)[1].split("</nav>", 1)[0]
    assert '<nav class="top-links" id="doc-sections"' in header
    assert 'aria-controls="doc-sections"' in header
    assert re.findall(r"<summary>(.*?)</summary>", sections) == [
        "快速开始",
        "使用指南",
        "参考手册",
        "系统架构",
        "安装与排错",
    ]
    reference_section = '<details class="current-section"><summary>参考手册</summary>'
    reference = sections.split(reference_section, 1)[1].split("</details>", 1)[0]
    assert re.findall(r"<a [^>]+>([^<]+)</a>", reference) == [
        "HTTP API",
        "数据字段与口径",
        "数据源清单",
        "Skills（研究技能）",
        "数据工具（DataHub Tools）",
        "术语表",
    ]
    assert 'href="glossary.html" aria-current="page">术语表</a>' in reference
    assert 'aria-current="page" href="glossary.html">术语表</a>' in sidebar
    assert " / 参考手册 / 术语表</nav>" in content
    assert shortcuts.count("<a ") == 1
    assert 'href="/">返回 Research Web</a>' in shortcuts
    assert 'href="documentation-version.html"' in header
    assert 'href="documentation-version.html"' in sections
    assert 'href="design-weknora-datahub.html"' in sections


def test_home_lists_task_entry_points_without_reference_subpages():
    homepage = (ARTIFACTS / "index.html").read_text()
    body = homepage.split('<ul class="catalogue">', 1)[1].split("<footer", 1)[0]
    assert '<h2 id="reference">参考手册</h2>' in body
    for slug in (
        "getting-started",
        "guide-data",
        "guide-skills",
        "guide-mcp",
        "reference-api",
        "reference-data",
        "reference-data-sources",
        "reference-skills",
        "reference-datahub-tools",
        "glossary",
        "architecture-guide",
        "operations-guide",
        "troubleshooting",
    ):
        assert f'href="{slug}.html"' in body
    assert not re.search(r'href="reference-(?:api|skills|mcp)-[^"#]+\.html"', body)
    assert 'href="design-weknora-datahub.html"' in body
    assert 'href="documentation-version.html"' in body


def test_rewritten_guides_keep_published_heading_fragments():
    fragments = {
        "architecture-guide.html": {
            "从哪个问题开始",
            "保留的设计资料",
            "接口与源码定位",
            "系统与流程",
            "设计限制",
        },
        "documentation-version.html": {"如何更新", "本版内容", "正在开发的接口", "结构定义的来源"},
        "getting-started.html": {"一个小任务示例", "前置条件", "最短路径", "要完成什么"},
        "guide-data.html": {"前置条件", "最小可运行示例", "要完成什么", "预期结果"},
        "guide-mcp.html": {"前置条件", "最小工具调用", "要完成什么", "连接步骤", "预期结果"},
        "guide-skills.html": {
            "使用路径",
            "前置条件",
            "常见错误",
            "最小可运行示例",
            "要完成什么",
            "预期结果",
        },
        "operations-guide.html": {"安装前确认", "相关内容"},
    }
    for name, anchors in fragments.items():
        missing = anchors - set(document(name).ids)
        assert not missing, (name, sorted(missing))


def test_mcp_pages_publish_complete_tool_contracts():
    all_tools = MCP_SUBPAGES[10:]
    assert len(all_tools) == 48
    for slug in all_tools:
        content = (ARTIFACTS / f"reference-datahub-tools-{slug}.html").read_text()
        for section in ("输入参数", "返回字段", "调用示例", "底层已接入数据源"):
            assert section in content, (slug, section)
        assert content.count("<table>") == 3, slug
        assert content.count("<pre>") == 2, slug
        columns = [
            header.count("</th>")
            for header in re.findall(r"<table>\s*<tr>(.*?)</tr>", content, re.DOTALL)
        ]
        assert columns == [5, 4, 6], slug


def test_skill_categories_open_from_index_sidebar_search_and_direct_reader():
    from fastapi.testclient import TestClient

    from app.research_web.capabilities.models import data_preflight
    from app.research_web.capabilities.seeds import (
        RECEIPT_GATED_SKILLS,
        builtin_initial_status,
        seed_packages,
    )
    from app.research_web.main import create_app

    expected = defaultdict(dict)
    source = (ROOT / "docs/manual/skill-reference.md").read_text()
    entries = json.loads(source.split("```json\n", 1)[1].rsplit("```", 1)[0])
    packages = seed_packages()
    assert len(packages) == 179
    assert entries.keys() == {cid for cid, _ in packages}
    empty_catalog = {"sources": [], "bindings": []}
    missing_contract_cids = set()
    for cid, package in packages:
        metadata = package["metadata"]
        entry = entries[cid]
        assert entry["kind"] == package["kind"], cid
        assert entry["initial_status"] == builtin_initial_status(cid), cid
        expected_readiness = data_preflight(metadata, empty_catalog)
        assert entry["data_readiness"] == expected_readiness, cid
        if any(
            isinstance(item, dict) and item.get("code") == "data_contract_missing"
            for item in expected_readiness.get("missing", [])
        ):
            missing_contract_cids.add(cid)
        for key in (
            "name",
            "category",
            "inputs",
            "required_tools",
            "default_formats",
            "data_requirements",
        ):
            assert entry[key] == metadata.get(key, []), (cid, key)
        schema = ROOT / "app/research_web/skills" / cid / "references/input-schema.json"
        if schema.is_file():
            contract = json.loads(schema.read_text())
            assert entry["file_fields"] == contract["required"], cid
            params = contract["properties"].get("parameters", {}).get("properties", {})
            assert entry["parameters"] == list(params), cid
        if "method_spec" in package:
            assert entry["procedure"] == package["method_spec"]["procedure"], cid
        if package["steps"]:
            assert entry["steps"] == [
                {key: step[key] for key in ("title", "tools", "skill_id") if key in step}
                for step in package["steps"]
            ], cid
        expected[metadata["category"]][cid] = entry

    assert missing_contract_cids == set(RECEIPT_GATED_SKILLS)
    assert len(missing_contract_cids) == 9

    parent = "reference-skills.html"
    index = (ARTIFACTS / parent).read_text()
    skill_count = sum(entry["kind"] == "skill" for entry in entries.values())
    assert f"{skill_count} 项，其中投资大师 33 项" in index
    assert f"{len(entries)} 项" in index
    assert "Workflow（4 项）" in index
    assert "Method（10 项）" in index
    assert {
        "内置技能分类",
        "研究流程与推理方法",
        "skill-的输入与依赖",
        "状态与版本",
        "输出与质量判断",
        "开发与管理入口",
        "相关指南",
    } <= set(document(parent).ids)
    main = index.split('<main id="content">', 1)[1].split("</main>", 1)[0]
    rows = dict(re.findall(r'<td><a href="(reference-skills-[^"]+)">([^<]+)</a></td>', main))
    assert rows.keys() == skill_category_names()
    assert len(rows) == len(expected) and set(rows.values()) == expected.keys()
    by_href = {entry["href"]: entry["text"] for entry in search_entries(index)}
    oneil = by_href["reference-skills-investors-international.html#william-oneil-perspective"]
    assert "CAN SLIM" in oneil and "欧奈尔" in oneil
    client = TestClient(create_app())
    for filename, title in rows.items():
        response = client.get(f"/api/research/documentation/{filename}")
        assert response.status_code == 200, filename
        assert "sandbox allow-scripts;" in response.headers["content-security-policy"]
        content = response.text
        assert "计算器默认停用，实际运行前须验证字段映射" not in content, filename
        assert f"<h1>{title}</h1>" in content
        assert f'aria-current="page" href="{filename}">{title}</a>' in content
        assert (
            '<details class="nav-branch" open><summary><a href="reference-skills.html">' in content
        )
        assert f'<a href="{parent}">Skills（研究技能）</a> / {title}' in content
        body = content.split('<h2 id="分类条目">', 1)[1].split('<nav class="pager"', 1)[0]
        listing, *sections = re.split(r'<h2 id="([-a-z0-9]+)">', body)
        assert dict(re.findall(r'<a href="#([-a-z0-9]+)">([^<]+)</a>', listing)) == {
            cid: entry["name"] for cid, entry in expected[title].items()
        }, filename
        assert set(sections[::2]) == expected[title].keys(), filename
        for cid, detail in zip(sections[::2], sections[1::2]):
            entry = expected[title][cid]
            assert unescape(detail.split("</h2>", 1)[0]) == entry["name"], cid
            if cid in missing_contract_cids:
                assert "data_contract_missing" in detail, cid
                row_pattern = re.search(
                    rf'<a href="#{re.escape(cid)}">.*?</tr>', listing, re.DOTALL
                )
                assert row_pattern and "data_contract_missing" in row_pattern.group(0), cid
            if cid == "chanlun":
                assert "data_contract_missing" not in detail
                assert "默认停用" not in detail
                row_pattern = re.search(r'<a href="#chanlun">.*?</tr>', listing, re.DOTALL)
                assert row_pattern
                assert "data_contract_missing" not in row_pattern.group(0)
                assert "默认停用" not in row_pattern.group(0)
            for label in ("用途", "输入字段", "使用示例", "输出与核对", "工具依赖", "适用限制"):
                assert f"<strong>{label}</strong>" in detail, (cid, label)
            for key in [
                *entry["required_tools"],
                *entry["default_formats"],
                *entry.get("parameters", []),
            ]:
                assert f"<code>{key}</code>" in detail, (cid, key)
            indexed = by_href[f"{filename}#{cid}"]
            assert entry["name"] in indexed and cid in indexed and entry["example"] in indexed, cid


def test_retired_stock_mcp_pages_are_unpublished():
    retired = {
        "reference-datahub-tools-get-stock-market-sample.html",
        "reference-datahub-tools-get-stock-research-data.html",
        "reference-datahub-tools-get-stock-activity.html",
        "reference-datahub-tools-get-industry-snapshot.html",
    }
    assert retired.isdisjoint(approved_names())
    assert retired.isdisjoint(center_names())
    for name in retired:
        assert not (ARTIFACTS / name).exists()


def test_every_fixed_document_has_a_navigation_path_from_home():
    homepage = (ARTIFACTS / "index.html").read_text()
    sections = homepage.split('id="doc-sections"', 1)[1].split("</nav>", 1)[0]
    first_level = Document()
    first_level.feed(sections)
    # Desktop home hides the sidebar. Each first-level link is visible through
    # the global section menu. Its sidebar exposes that section's descendants.
    start_pages = {urlsplit(href).path for href in first_level.links}
    reached = {"index.html"} | start_pages
    for name in start_pages:
        page = (ARTIFACTS / name).read_text()
        sidebar = page.split('id="doc-sidebar"', 1)[1].split("</aside>", 1)[0]
        section_links = Document()
        section_links.feed(sidebar)
        reached.update(
            urlsplit(href).path.removeprefix(DOCUMENT_PREFIX) for href in section_links.links
        )
    assert reached == approved_names()


def test_center_links_and_legacy_fragments_have_destinations():
    failures = []
    for name in center_names():
        for target in document(name).links:
            url = urlsplit(target)
            if url.scheme or url.netloc:
                continue
            path = unquote(url.path)
            if path.startswith("/") and not path.startswith(DOCUMENT_PREFIX):
                continue
            filename = path.removeprefix(DOCUMENT_PREFIX) or name
            if filename not in approved_names():
                failures.append((name, target, "unregistered"))
            elif not (ARTIFACTS / filename).is_file():
                failures.append((name, target, "missing"))
            elif url.fragment and unquote(url.fragment) not in document(filename).ids:
                failures.append((name, target, "fragment"))
    assert failures == []
    aliases = {
        "overview",
        "deployment",
        "subsystems",
        "flows",
        "details",
        "modules",
        "module-frameworks",
        "module-integrations",
    }
    assert aliases <= set(document("index.html").ids) & set(document("architecture.html").ids)


def test_project_task_authentication_in_api_manual():
    snapshot = json.loads((ROOT / "docs/manual/api-reference.json").read_text())
    markdown = next(d["markdown"] for d in snapshot["domains"] if d["slug"] == "sessions")
    sections = {
        block.splitlines()[0]: block.splitlines()
        for block in markdown.split("\n### ")
        if block.startswith(("GET /api/research/project-tasks", "POST /api/research/project-tasks"))
    }
    harness = {
        "GET /api/research/project-tasks/queue",
        "POST /api/research/project-tasks/claim",
        "POST /api/research/project-tasks/submit",
    }
    assert len(sections) == 10 and harness <= sections.keys()
    for operation, lines in sections.items():
        expected = (
            "指定的 Harness 授权连接（通过 `/mcp/harness` 调用）"
            if operation in harness
            else "账号会话"
        )
        assert [line for line in lines if line.startswith("- 认证：")] == [
            f"- 认证：{expected}"
        ], operation


def test_one_snapshot_preserves_all_operation_anchors():
    from app.research_web.main import create_app

    snapshot = json.loads((ROOT / "docs/manual/api-reference.json").read_text())
    spec = create_app().openapi()
    live_ops = set()
    live_params = 0
    for path, item in spec["paths"].items():
        if path.startswith("/static/"):
            continue
        for method, operation in item.items():
            if method.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}:
                live_ops.add(f"{method.upper()} {path}")
                live_params += len(operation.get("parameters") or [])

    operations = []
    snapshot_ops = set()
    for domain in snapshot["domains"]:
        anchors = document("reference-api-" + domain["slug"] + ".html").operations
        assert len(anchors) == domain["operations"]
        operations.extend(anchors)
        headers = re.findall(
            r"^### (GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) ([^\n]+)$",
            domain["markdown"],
            re.MULTILINE,
        )
        assert len(headers) == domain["operations"]
        for method, path in headers:
            snapshot_ops.add(f"{method} {path}")

    assert len(operations) == 1012
    assert snapshot_ops == live_ops
    assert {
        "GET /api/research/research-drafts/sources",
        "POST /api/research/research-drafts/uploads",
        "GET /api/research/research-drafts/local-catalog",
        "POST /api/research/research-drafts/local-catalog/import",
        "GET /api/research/research-drafts/sources/upload/{version}/preview",
        "POST /api/research/research-drafts/{draft_id}/rsi/reproduction/sensitivity",
        "GET /api/research/research-drafts/{draft_id}/rsi/backtest/vehicles",
        "POST /api/research/research-drafts/{draft_id}/rsi/backtest/plan",
        "POST /api/research/research-drafts/preview",
        "GET /api/research/research-drafts",
        "POST /api/research/research-drafts",
        "GET /api/research/research-drafts/{draft_id}",
        "PATCH /api/research/research-drafts/{draft_id}",
        "GET /api/research/research-drafts/review-inbox",
        "GET /api/research/research-drafts/review-inbox/{assignment_id}",
        "POST /api/research/research-drafts/review-inbox/{assignment_id}",
        "GET /api/research/research-drafts/rsi-admin/grants",
        "POST /api/research/research-drafts/rsi-admin/grants/extraction",
        "DELETE /api/research/research-drafts/rsi-admin/grants/extraction/{grant_id}",
        "POST /api/research/research-drafts/rsi-admin/grants/data-binding",
        "DELETE /api/research/research-drafts/rsi-admin/grants/data-binding/{binding_id}",
        "GET /api/research/research-drafts/rsi-controls",
        "POST /api/research/research-drafts/rsi-controls",
        "GET /api/research/research-drafts/{draft_id}/rsi",
        "POST /api/research/research-drafts/{draft_id}/rsi",
        "GET /api/research/research-drafts/{draft_id}/rsi/pages/{page}",
        "GET /api/research/research-drafts/{draft_id}/rsi/pages/{page}/image",
        "GET /api/research/projects/{project_id}/plan",
        "PUT /api/research/projects/{project_id}/plan",
        "GET /api/research/analytics/metrics",
        "GET /api/research/analytics/metrics/{metric_id}",
        "POST /api/research/analytics/splits",
        "POST /api/research/analytics/compare",
        "POST /api/research/analytics/factors/review",
        "POST /api/research/analytics/impact",
        "POST /api/research/analytics/scores/trace",
        "POST /api/research/analytics/scores/replay",
        "POST /api/research/analytics/nav-history/drawdown",
        "POST /api/research/analytics/trials/audit",
        "POST /api/research/analytics/roe/trace",
        "POST /api/research/delivery-center/notifications/summary",
        "POST /api/research/delivery-center/tracking/status",
        "POST /api/research/report-runs/{run_id}/deliveries/presend-verify",
        "POST /api/research/report-runs/{run_id}/deliveries/tracking",
        "POST /api/research/report-runs/{run_id}/deliveries/correction-plan",
        "POST /api/research/report-runs/{run_id}/deliveries/notifications/summary",
        "GET /api/research/discovery/news-center",
        "POST /api/research/strategy-experiments/runs",
        "POST /api/research/report-runs/handoffs/drafts",
    } <= snapshot_ops
    sessions = next(d for d in snapshot["domains"] if d["slug"] == "sessions")
    assert "### GET /api/research/delivery-center\n" in sessions["markdown"]
    detail = sessions["markdown"].split("### GET /api/research/delivery-center/{task_id}\n", 1)[1]
    assert "已撤权时统一返回 404" in detail.split("\n### ", 1)[0]
    assert "POST /api/research/logic/discovery-claims" in live_ops
    for route in (
        "PUT /api/research/report-runs/{run_id}/citations",
        "POST /api/research/report-runs/{run_id}/corrections/apply",
    ):
        heading = f"### {route}\n"
        domain = next(d for d in snapshot["domains"] if heading in d["markdown"])
        operation = domain["markdown"].split(heading, 1)[1].split("\n### ", 1)[0]
        assert "X-Research-User-Action: ?1" in operation and "403" in operation
    for slug, route in (
        ("sessions", "discovery/candidates"),
        ("sessions", "discovery/candidates/{event_id}/actions"),
        ("frameworks", "logic/claims/{claim_id}/condition"),
        ("frameworks", "logic/claims/{claim_id}/review"),
    ):
        domain = next(d for d in snapshot["domains"] if d["slug"] == slug)
        section = domain["markdown"].split(f"### POST /api/research/{route}\n", 1)[1]
        operation = section.split("\n### ", 1)[0]
        assert "X-Research-User-Action: ?1" in operation and "403" in operation
    automation = next(d for d in snapshot["domains"] if d["slug"] == "automation")
    retry = (
        automation["markdown"]
        .split("### POST /api/research/automations/events/{event_id}/{subscriber}/retry\n", 1)[1]
        .split("\n### ", 1)[0]
    )
    for requirement in ("X-Research-User-Action: ?1", "attempt", "202", "409"):
        assert requirement in retry
    frameworks = next(d for d in snapshot["domains"] if d["slug"] == "frameworks")
    claim = frameworks["markdown"].split("### POST /api/research/logic/discovery-claims\n", 1)[1]
    for requirement in ("X-Research-User-Action: ?1", "discovery_claim_link_pending"):
        assert requirement in claim.split("\n### ", 1)[0]
    section = frameworks["markdown"].split("### POST /api/research/analytics/scores/preview\n", 1)[
        1
    ]
    for requirement in ("X-Research-User-Action: ?1", "Content-Length", "64 KiB"):
        assert requirement in section.split("\n### ", 1)[0]
    assert snapshot["summary"] == {
        "operations": 1012,
        "parameters": live_params,
        "named_response_schemas": 9,
        "untyped_response_operations": 1003,
    }
    datahub_domain = next(d for d in snapshot["domains"] if d["slug"] == "datahub")
    for route in (
        "GET /api/research/data/registry",
        "GET /api/research/data/local-store/status",
        "GET /api/research/data/local-store/datasets/{dataset_id}/gaps",
        "GET /api/research/data/local-store/datasets/{dataset_id}/preview",
        "POST /api/research/data/local-store/sync",
    ):
        assert f"### {route}" in datahub_domain["markdown"]
    assert operations == document("api-manual.html").operations
    api_manual = (ARTIFACTS / "api-manual.html").read_text()
    assert (
        f"{live_params} 个业务参数说明与 9 个已登记命名 2xx 响应结构；其余 1003 个操作的响应结构尚未登记"
        in api_manual
    )


def test_design_routes_legacy_anchors_to_short_topics():
    snapshot = (ROOT / "docs/manual/design-weknora-datahub.md").read_text()
    source = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from documentation_markdown import render; print(render(sys.stdin.read()))",
        ],
        input=snapshot.split("\n", 1)[1],
        text=True,
        cwd=ROOT / "scripts",
        capture_output=True,
        check=True,
    ).stdout
    old_headings = set(re.findall(r'<h[2-6] id="([^"]+)">', source))
    assert len(old_headings) == 104
    content = (ARTIFACTS / "design-weknora-datahub.html").read_text()
    body = content.split('<main id="content">', 1)[1].split("</main>", 1)[0]
    headings = re.findall(r'<h2 id="([^"]+)">', body)
    assert len(headings) == 6
    assert old_headings <= set(document("design-weknora-datahub.html").ids)
    for anchor, topic in (
        ("41-工具面", "工具目录与技能"),
        ("12-工具输入契约12-个", "工具目录与技能"),
        ("17-资产观察首条接入的源码候选", "架构与职责"),
    ):
        assert re.search(rf'<a id="{anchor}"></a>(?:<a id="[^"]+"></a>)*<h2 id="{topic}">', body)
    assert "docs/manual/design-weknora-datahub.md" in body
    assert "get_stock_activity" not in re.sub(r"<[^>]+>", "", body)


def test_data_source_page_uses_repository_inventory_and_maintenance_rules():
    name = "reference-data-sources.html"
    page = document(name)
    assert {"怎么选源", "行情数据", "文本数据", "维护规则"} <= set(page.ids)
    assert {"#行情数据", "#文本数据"} <= set(page.links)
    assert (
        "https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/"
        "docs/research-web-datahub.md#查询与来源"
    ) in page.links
    assert name in document("guide-data.html").links
    assert name in document("reference-data.html").links


def test_data_source_catalog_has_offline_filters_and_responsive_table_css():
    artifact = (ARTIFACTS / "reference-data-sources.html").read_text()
    catalog = json.loads((ROOT / "docs/manual/data-sources-catalog.json").read_text())
    assert 'id="ds-catalog"' in artifact
    assert 'id="ds-toolbar"' in artifact
    assert 'id="ds-filter-input"' in artifact
    assert 'class="ds-legacy-group" id="ds-legacy-group"' in artifact
    assert artifact.count('<article class="ds-card"') == len(catalog["items"])
    assert ".nw,.nw code{white-space:nowrap;overflow-wrap:normal}" in artifact
    assert "td:first-child{white-space:nowrap" not in artifact
    script = artifact.split("<script>")[-1].split("</script>")[0]
    assert "applyDsFilter" in script
    for network_call in ("fetch(", "XMLHttpRequest", "WebSocket", "localStorage"):
        assert network_call not in script


def test_search_is_inline_and_includes_body_fields_and_tools():
    content = (ARTIFACTS / "index.html").read_text()
    entries = search_entries(content)
    for query in ("rwb_dataset_read", "idempotency-key", "query_id", "callable"):
        assert any(query in entry["text"].lower() for entry in entries), query
    assert all(urlsplit(entry["href"]).path in center_names() for entry in entries)
    script = content.split("<script>")[-1].split("</script>")[0]
    for network_call in ("fetch(", "XMLHttpRequest", "WebSocket", "localStorage"):
        assert network_call not in script


def test_guide_routes_match_registered_http_operations():
    from app.research_web.main import create_app

    paths = create_app().openapi()["paths"]
    for path in (
        "/api/research/data/catalog",
        "/api/research/capabilities",
        "/api/research/capabilities/{cid}",
    ):
        assert "get" in paths[path]
    data = (ROOT / "docs/manual/pages/guide-data.md").read_text()
    skills = (ROOT / "docs/manual/pages/guide-skills.md").read_text()
    assert 'fetch("/api/research/data/catalog")' in data
    assert 'fetch("/api/research/capabilities?kind=skill")' in skills


def test_a_share_source_table_links_to_the_business_tool_pages():
    artifact = (ARTIFACTS / "reference-data.html").read_text()
    for slug in (
        "get-stock-board",
        "get-stock-kline",
        "get-stock-quote",
        "get-stock-financials",
        "get-stock-profile",
        "get-stock-holders-events",
        "get-industry-classification",
        "search-announcements",
        "search-wechat-articles",
    ):
        assert f'href="reference-datahub-tools-{slug}.html"' in artifact
    for text in (
        "view=sina_recent",
        "dataset=count_history",
        "东财 F10 经营分析",
        "投研公众号文章（知丘）",
    ):
        assert text in artifact


def test_a_share_migration_targets_and_holder_count_references_match_live_tools():
    from app.research_web.datahub.task_contracts import TASKS, business_query

    docs = ROOT / "docs"
    facade = (docs / "research-web-mcp-facade.md").read_text()
    table = facade.split("| 旧工具 |", 1)[1].split("\n\n", 1)[0]
    targets = re.findall(r"(?m)^\| `[^`]+` \| [^|]+ \| `(\w+)` \|", table)
    assert "get_stock_holders_events" in targets
    assert set(targets) <= TASKS.keys()

    for path in (
        "DATA_SOURCES.md",
        "manual/data-sources-catalog.json",
        "research-web-mcp-datahub.md",
    ):
        text = (docs / path).read_text()
        assert "get_stock_holders_events(dataset=count_history)" in text, path
    contract = (docs / "research-web-business-tools.md").read_text()
    history = contract.split("### 股东户数历史", 1)[1].split("\n## ", 1)[0]
    assert "`get_stock_holders_events`" in history and "`dataset=count_history`" in history
    _, query = business_query(
        "get_stock_holders_events",
        {"request_id": "holder-history", "asset": "002242.SZ", "dataset": "count_history"},
    )
    assert query.source == "ext_eastmoney"
    assert query.parameters["dataset"] == "stock-holder-count-history"


def test_mcp_reference_names_match_the_released_tool_definitions():
    source = ast.parse((ROOT / "app/research_web/mcp_facade/tools.py").read_text())
    names = {
        node.name
        for node in ast.walk(source)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("rwb_")
    }
    reference = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text()
    documented = set(re.findall(r"\b(rwb_[a-z_]+)\b", reference))
    assert documented == names

    controls = {name for name in names if name.startswith("rwb_datahub_")}
    assert len(controls) == 6
    for path in (
        "manual/pages/guide-mcp.md",
        "manual/pages/glossary.md",
        "research-web-mcp-datahub.md",
        "architecture/research-web/01-system.md",
        "architecture/research-web/07-capabilities.md",
    ):
        text = (ROOT / "docs" / path).read_text()
        assert "rwb.data.configured" in text, path
        missing = controls - set(re.findall(r"`(rwb_datahub_[a-z_]+)`", text))
        assert not missing, (path, missing)


def test_mcp_reference_all_json_examples_validate_against_business_query():
    from app.research_web.datahub.domains import DOMAINS
    from app.research_web.datahub.task_contracts import business_query

    md = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text()
    sections = re.split(r"(?m)^(?=### )", md)
    tool_sections = {
        match.group(1): match.group(2)
        for sec in sections[1:]
        if (match := re.match(r"^### ([a-z0-9_]+)\s*\n(.*)", sec, re.DOTALL))
    }
    tools = [tool for domain in DOMAINS for tool in domain.tools]
    assert len(tools) == 48
    snapshot = (ROOT / "docs/manual/design-weknora-datahub.md").read_text()
    assert f"{len(DOMAINS)} 域 {len(tools)} 个业务工具" in snapshot.split("Status:", 1)[0]
    assert f"除 {len(tools)} 个十域业务工具外" in md
    for tool_name in tools:
        assert tool_name in tool_sections, tool_name
        example_block = tool_sections[tool_name].split("#### 调用示例", 1)[1].split("#### ", 1)[0]
        json_match = re.search(r"```json\n(.*?)\n```", example_block, re.DOTALL)
        assert json_match, tool_name
        payload = json.loads(json_match.group(1))
        args = (
            dict(payload["arguments"])
            if isinstance(payload, dict) and "arguments" in payload and "name" in payload
            else dict(payload)
        )
        args.setdefault("request_id", "11111111-1111-1111-1111-111111111111")
        _req_id, query = business_query(tool_name, args)
        assert query.capability, tool_name


def test_static_tool_docs_exclude_host_only_alphadesk(monkeypatch):
    from app.research_web.datahub import task_contracts
    from app.research_web.datahub.catalog import build_catalog

    tool = "query_external_dataset"
    catalog = build_catalog(environ={}, connection_statuses={})
    source = next(s for s in catalog["sources"] if s["id"] == "ext_alphadesk")
    monkeypatch.setattr("app.research_web.datahub.catalog.build_catalog", lambda **kw: catalog)
    for allowed in (True, False):
        source["readiness"]["allowed"] = allowed
        static = task_contracts.tool_availability_detail(tool)
        runtime = task_contracts.tool_availability_detail(tool, _catalog=catalog)
        for key in ("implemented_sources", "credential_sources"):
            assert "ext_alphadesk" not in static[key]
            assert ("ext_alphadesk" in runtime[key]) is allowed
            assert [sid for sid in runtime[key] if sid != "ext_alphadesk"] == static[key]


def test_datahub_tools_catalog_and_mcp_docs_match_live_availability_and_sources():
    from app.research_web.datahub.broker import DIRECT_CAPABILITY_ROUTES
    from app.research_web.datahub.catalog import IMPLEMENTED_BINDINGS, build_catalog
    from app.research_web.datahub.domains import DOMAINS, domain_availability
    from app.research_web.datahub.task_contracts import (
        _STOCK_RESEARCH_DATASETS,
        _STOCK_SAMPLE_ROUTES,
        tool_availability,
        tool_availability_detail,
    )

    catalog = json.loads((ROOT / "docs/manual/datahub-tools-catalog.json").read_text())
    assert catalog["summary"] == {"domains": 10, "tools": 48}
    assert [item["id"] for item in catalog["domains"]] == [item.id for item in DOMAINS]

    badge_classes = {
        "available": "mcp-badge--live",
        "credential_required": "mcp-badge--cred",
        "qa_only": "mcp-badge--adapter",
        "planned": "mcp-badge--planned",
    }

    md = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text()
    sections = re.split(r"(?m)^(?=### )", md)
    tool_sections = {
        match.group(1): match.group(2)
        for sec in sections[1:]
        if (match := re.match(r"^### ([a-z0-9_]+)\s*\n(.*)", sec, re.DOTALL))
    }

    implemented_pairs = set(IMPLEMENTED_BINDINGS)
    for binding in build_catalog(environ={}, connection_statuses={})["bindings"]:
        if binding.get("implemented"):
            implemented_pairs.add((binding["source_id"], binding["capability_id"]))
    for cap, source_id in DIRECT_CAPABILITY_ROUTES.items():
        implemented_pairs.add((source_id, cap))
    for route_info in _STOCK_SAMPLE_ROUTES.values():
        implemented_pairs.add((route_info[0], "external_data"))
    for _ in _STOCK_RESEARCH_DATASETS.values():
        implemented_pairs.add(("ext_eastmoney", "external_data"))
    all_implemented_sources = {source for source, _ in implemented_pairs}

    for domain_entry, domain_obj in zip(catalog["domains"], DOMAINS):
        assert domain_entry["status"] == domain_availability(domain_obj.id)
        assert [t["name"] for t in domain_entry["tools"]] == list(domain_obj.tools)
        for tool_entry in domain_entry["tools"]:
            tool_name = tool_entry["name"]
            detail = tool_availability_detail(tool_name)
            assert tool_entry["availability"] == detail["status"] == tool_availability(tool_name)
            assert tool_entry["badge_label"] == detail["badge_label"]
            assert tool_entry["implemented_sources"] == detail["implemented_sources"]
            assert tool_entry["public_sources"] == detail["public_sources"]
            assert tool_entry["credential_sources"] == detail["credential_sources"]
            assert tool_entry["supports_qa"] == detail["supports_qa"]

            html_page = (
                ARTIFACTS / f"reference-datahub-tools-{tool_name.replace('_', '-')}.html"
            ).read_text()
            expected_cls = badge_classes[detail["status"]]
            assert (
                f'<span class="mcp-badge {expected_cls}">{detail["badge_label"]}</span>'
                in html_page
            ), tool_name

            src_block = (
                tool_sections[tool_name].split("#### 底层已接入数据源", 1)[1].split("\n## ", 1)[0]
            )
            doc_sources = {
                line.split("|")[2].strip().strip("`")
                for line in src_block.splitlines()
                if line.startswith("|")
                and not line.startswith("| ---")
                and not line.startswith("| 优先级")
            }
            if detail["status"] == "planned":
                assert doc_sources == {"planned"}, tool_name
            else:
                allowed_sources = set(detail["implemented_sources"]) | (
                    {"ext_finance_mcp"} if detail["supports_qa"] else set()
                )
                assert doc_sources <= allowed_sources, (tool_name, doc_sources, allowed_sources)
                assert set(detail["implemented_sources"]) <= doc_sources, (
                    tool_name,
                    detail["implemented_sources"],
                    doc_sources,
                )
                assert doc_sources <= all_implemented_sources | {"ext_finance_mcp"}, tool_name


def test_mcp_docs_hygiene_covers_protocol_tools_and_two_tier_oauth_scopes():
    reference_mcp = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text()
    guide_mcp = (ROOT / "docs/manual/pages/guide-mcp.md").read_text()
    expected_tools = {
        "rwb_capabilities_list",
        "rwb_datasets_list",
        "rwb_dataset_read",
        "rwb_source_read",
        "rwb_datahub_catalog",
        "rwb_datahub_status",
        "rwb_datahub_cancel",
        "rwb_datahub_browse_domains",
        "rwb_datahub_describe_tool",
        "rwb_datahub_execute_tool",
    }
    for name in expected_tools:
        assert name in reference_mcp, name
    for doc_root in (ROOT / "docs/manual", ROOT / "scripts"):
        for file in doc_root.rglob("*"):
            if file.is_file() and file.suffix in {".md", ".py", ".mjs", ".json"}:
                text = file.read_text(encoding="utf-8", errors="ignore")
                for forbidden in (
                    "rwb.job.status",
                    "rwb.job.cancel",
                    "rwb_job_status",
                    "rwb_job_cancel",
                ):
                    assert forbidden not in text, (file, forbidden)
    assert "rwb.data.configured" in reference_mcp
    assert "rwb.data.configured" in guide_mcp
    assert "rwb.data.query" not in guide_mcp
    # Any mention of rwb.data.query in reference-datahub-tools.md is strictly a legacy-alias note, never primary scope.
    for line in reference_mcp.splitlines():
        if "rwb.data.query" in line:
            assert "别名" in line or "已废弃" in line, line


def test_builder_consumes_one_json_line_without_waiting_for_pipe_eof(tmp_path):
    legacy = {"outputs/research-web-architecture/index.html": '<h1 id="overview">Architecture</h1>'}
    with (tmp_path / "generated.json").open("wb") as output:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "scripts/documentation_center.py"), str(ROOT)],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            process.stdin.write(json.dumps(legacy) + "\n")
            process.stdin.flush()
            assert process.wait(timeout=20) == 0, process.stderr.read()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            process.stdin.close()
            process.stderr.close()
    generated = json.loads((tmp_path / "generated.json").read_text())
    assert "guide-data.html" in generated


def test_four_channel_unification_and_cli_examples_documented():
    reference_mcp = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text()
    reference_html = (ARTIFACTS / "reference-datahub-tools.html").read_text()
    for channel_marker in (
        "/api/research/data/tools",
        "/mcp",
        "datahub-tools-schema.json",
        "./rwb data",
    ):
        assert channel_marker in reference_mcp, channel_marker
        assert channel_marker in reference_html, channel_marker

    for subcommand in (
        "./rwb data domains",
        "./rwb data tools",
        "./rwb data describe",
        "./rwb data run",
        "./rwb data catalog",
    ):
        assert subcommand in reference_mcp, subcommand
        assert subcommand in reference_html, subcommand

    assert "cli-调用入口rwb-data" in set(document("reference-datahub-tools.html").ids)
    sample_tool_html = (ARTIFACTS / "reference-datahub-tools-get-fund-detail.html").read_text()
    assert 'href="reference-datahub-tools.html#cli-调用入口rwb-data"' in sample_tool_html

    glossary = (ROOT / "docs/manual/pages/glossary.md").read_text()
    guide_data = (ROOT / "docs/manual/pages/guide-data.md").read_text()
    ops_guide = (ROOT / "docs/manual/pages/operations-guide.md").read_text()
    design_guide_md = (ROOT / "docs/manual/pages/design-weknora-datahub.md").read_text()
    for text in (glossary, guide_data, ops_guide, design_guide_md):
        assert "./rwb data" in text

    data_sources_md = (ROOT / "docs/DATA_SOURCES.md").read_text()
    assert "datahub_get_external_data" not in data_sources_md

    app_cli_md = (ROOT / "docs/modules/app_cli.md").read_text()
    for sub in ("domains", "tools", "describe", "run", "catalog"):
        assert sub in app_cli_md


def test_skill_reference_has_no_legacy_datahub_tool_dependencies():
    source = (ROOT / "docs/manual/skill-reference.md").read_text()
    entries = json.loads(source.split("```json\n", 1)[1].rsplit("```", 1)[0])
    for cid, entry in entries.items():
        for tool in entry.get("required_tools", []):
            assert not tool.startswith("datahub_"), (cid, tool)
        for step in entry.get("steps", []):
            for tool in step.get("tools", []):
                assert not tool.startswith("datahub_"), (cid, tool)


def test_navigation_json_and_summary_pages_match_live_counts_and_fail_on_drift(
    tmp_path, monkeypatch
):
    """R13: navigation.json & summary pages stay synced with live truth and fail on drift."""
    import shutil

    scripts_dir = str(ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import documentation_center as doc_center

    report = doc_center.check(ROOT)
    assert report["ok"] is True, json.dumps(report["drifts"], ensure_ascii=False, indent=2)
    assert report["drifts"] == []

    nav_text = (ROOT / "docs/manual/navigation.json").read_text(encoding="utf-8")
    for stale in ("841 个 HTTP 操作", "933 个参数说明", "454 个", "433 个", "99 项", "73 工具"):
        assert stale not in nav_text, stale
    for live in ("1012 个 HTTP 操作", "1079 个参数说明", "179 项内置能力", "10 域 48 工具契约"):
        assert live in nav_text, live

    # Verify --check catches stale hardcoded counts when navigation.json drifts.
    sandbox = tmp_path / "doc_sandbox"
    shutil.copytree(ROOT / "docs/manual", sandbox / "docs/manual")
    tools_dst = sandbox / "app/research_web/mcp_facade/tools.py"
    tools_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "app/research_web/mcp_facade/tools.py", tools_dst)

    nav_file = sandbox / "docs/manual/navigation.json"
    drifted = json.loads(nav_file.read_text(encoding="utf-8"))
    for page in drifted["pages"]:
        if page["slug"] == "reference-api":
            page["summary"] = "按 18 个业务域查 454 个 HTTP 操作、433 个参数说明和已登记响应结构。"
    nav_file.write_text(json.dumps(drifted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    live_api = json.loads((ROOT / "docs/manual/api-reference.json").read_text(encoding="utf-8"))
    live_tools = json.loads(
        (ROOT / "docs/manual/datahub-tools-catalog.json").read_text(encoding="utf-8")
    )
    monkeypatch.setattr(doc_center, "generate_api_reference_snapshot", lambda _r: live_api)
    monkeypatch.setattr(doc_center, "generate_datahub_tools_catalog", lambda _r: live_tools)

    drift_report = doc_center.check(sandbox)
    assert drift_report["ok"] is False
    assert any(
        d.get("file") == "docs/manual/navigation.json" and d.get("slug") == "reference-api"
        for d in drift_report["drifts"]
    )


def test_r31_7_executable_doc_examples_member_and_admin_roles(tmp_path):
    """R31.7: Execute documented manual examples via live gateway as both member and admin."""
    import asyncio
    from types import SimpleNamespace

    import httpx
    from fastapi.testclient import TestClient

    from app.research_web.main import create_app
    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.multiuser.gateway import create_gateway
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    # 1. Extract real documented HTTP paths directly from checked-in manual guides.
    guide_data = (ROOT / "docs/manual/pages/guide-data.md").read_text(encoding="utf-8")
    guide_skills = (ROOT / "docs/manual/pages/guide-skills.md").read_text(encoding="utf-8")
    ref_tools = (ROOT / "docs/manual/pages/reference-datahub-tools.md").read_text(encoding="utf-8")

    data_catalog_match = re.search(r'fetch\("(/api/research/data/catalog)"\)', guide_data)
    skills_list_match = re.search(
        r'fetch\("(/api/research/capabilities\?kind=skill)"\)', guide_skills
    )
    assert data_catalog_match and skills_list_match
    assert "/api/research/data/tools" in ref_tools
    data_catalog_path = data_catalog_match.group(1)
    skills_list_path = skills_list_match.group(1)

    class _StubNative:
        async def rpc(self, method, _payload):
            if method == "host.describe":
                return {"version": "fixture", "provider": "fixture", "cwd": None}
            if method == "credentials.describe":
                return {"credentials": {}}
            return {"items": [], "entries": [], "skills": [], "accepted": True}

        async def history(self, _sid):
            return []

        async def close(self):
            return None

        async def frames(self, _channel):
            yield {"type": "connected", "channel": _channel}
            await asyncio.Event().wait()

    class _InProcessPool:
        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, _user_id):
            return None

        async def close(self):
            return None

    class _MemKeyring:
        def __init__(self):
            self._data = {}

        def get_password(self, service, account):
            return self._data.get((service, account))

        def set_password(self, service, account, password):
            self._data[(service, account)] = password

        def delete_password(self, service, account):
            self._data.pop((service, account), None)

    backend_service = ResearchService(
        _StubNative(), Store(tmp_path / "backend"), mcp_keyring_backend=_MemKeyring()
    )
    backend_app = create_app(backend_service)
    accounts = AccountStore(tmp_path / "gateway")
    accounts.create_user("admin_doc", "a safe admin password", role="admin")
    accounts.create_user("member_doc", "a safe member password", role="user")

    upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=backend_app))
    gateway_app = create_gateway(
        accounts, _InProcessPool(), origin="http://localhost", upstream=upstream
    )

    def _login(client, username, password):
        res = client.post(
            "/api/server/login",
            json={"username": username, "password": password},
            headers={"Origin": "http://localhost"},
        )
        assert res.status_code == 200, res.text
        client.headers["X-RWB-Page-User"] = res.json()["user"]["id"]
        return res.json()["user"]

    with TestClient(backend_app), TestClient(gateway_app, base_url="http://localhost") as browser:
        # --- Member role (`user`) execution ---
        member_user = _login(browser, "member_doc", "a safe member password")
        assert member_user["role"] == "user"

        cat_res = browser.get(data_catalog_path)
        assert cat_res.status_code == 200, cat_res.text
        cat_body = cat_res.json()
        assert isinstance(cat_body.get("sources"), list) and cat_body["sources"]
        first_src = cat_body["sources"][0]
        assert {"id", "name", "readiness"} <= set(first_src)
        assert {"callable", "allowed", "integration_state"} <= set(first_src["readiness"])

        skills_res = browser.get(skills_list_path)
        assert skills_res.status_code == 200, skills_res.text
        skills_items = skills_res.json().get("items") or []
        assert len(skills_items) >= 100
        selected = skills_items[0]
        assert {"id", "name", "category", "status"} <= set(selected)
        detail_res = browser.get(f"/api/research/capabilities/{selected['id']}")
        assert detail_res.status_code == 200, detail_res.text
        assert detail_res.json()["id"] == selected["id"]

        tools_res = browser.get("/api/research/data/tools")
        assert tools_res.status_code == 200, tools_res.text
        tools_body = tools_res.json()
        assert len(tools_body.get("domains") or []) == 10

        # Admin-only endpoints MUST reject member with 403 (zero privilege leak).
        for admin_path in (
            "/api/server/users",
            "/api/server/security/overview",
            "/api/server/security/alerts",
        ):
            denied = browser.get(admin_path)
            assert denied.status_code == 403, (admin_path, denied.status_code, denied.text)

        # --- Admin role execution ---
        admin_user = _login(browser, "admin_doc", "a safe admin password")
        assert admin_user["role"] == "admin"

        assert browser.get(data_catalog_path).status_code == 200
        assert browser.get(skills_list_path).status_code == 200
        assert browser.get("/api/research/data/tools").status_code == 200

        users_res = browser.get("/api/server/users")
        assert users_res.status_code == 200, users_res.text
        users_payload = users_res.json()
        users_list = users_payload.get("items") or users_payload.get("users") or []
        usernames = {u["username"] for u in users_list}
        assert {"admin_doc", "member_doc"} <= usernames

        sec_res = browser.get("/api/server/security/overview")
        assert sec_res.status_code == 200, sec_res.text

        alerts_res = browser.get("/api/server/security/alerts")
        assert alerts_res.status_code == 200, alerts_res.text


def test_r31_7_executable_doc_examples_revoked_access_and_correction_provenance(tmp_path):
    """R31.7: Verify documented correction & revoked-access flows preserve provenance and block reads."""
    import asyncio
    import hashlib

    from fastapi.testclient import TestClient

    from app.research_web.main import create_app
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    class _StubNative:
        async def rpc(self, method, _payload):
            if method == "host.describe":
                return {"version": "fixture", "provider": "fixture", "cwd": None}
            if method == "credentials.describe":
                return {"credentials": {}}
            return {"items": [], "entries": [], "skills": [], "accepted": True}

        async def history(self, _sid):
            return []

        async def close(self):
            return None

        async def frames(self, _channel):
            yield {"type": "connected", "channel": _channel}
            await asyncio.Event().wait()

    principal_box = {"id": "alice_owner", "groups": ("research",), "is_admin": False}
    revoked = {"flag": False}

    def _source_checker(*, principal, source_kind, source_run_id):
        if revoked["flag"]:
            return {"allowed": False, "code": "correction_source_revoked"}
        return {"allowed": True}

    class _MemKeyring:
        def __init__(self):
            self._data = {}

        def get_password(self, service, account):
            return self._data.get((service, account))

        def set_password(self, service, account, password):
            self._data[(service, account)] = password

        def delete_password(self, service, account):
            self._data.pop((service, account), None)

    service = ResearchService(
        _StubNative(), Store(tmp_path / "correction_state"), mcp_keyring_backend=_MemKeyring()
    )
    app = create_app(service)
    app.state.report_principal_resolver = lambda _req: {
        "principal_id": principal_box["id"],
        "principal_groups": list(principal_box["groups"]),
        "is_admin": bool(principal_box["is_admin"]),
        "auth_source": "app_resolver",
    }
    app.state.report_source_access_checker = _source_checker

    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        # Create draft owned by alice_owner
        created = client.post(
            "/api/research/report-runs/editor/create",
            json={
                "mode": "template",
                "title": "R31.7 文档可执行校验周报",
                "period": "2026-W51",
                "template_title": "周报模板",
                "template_content": (
                    "# 一、核心数据\n"
                    "本期 ETF 净流入 12.5亿元，资金面偏暖。\n"
                    "# 二、研究结论\n"
                    "维持高配建议。\n"
                ),
            },
        )
        assert created.status_code == 201, created.text
        run_id = created.json()["id"]
        wf_id = created.json()["workflow"]

        pol = client.put(
            f"/api/research/report-workflows/{wf_id}/access-policy",
            json={"space_type": "personal", "owner_id": "alice_owner"},
        )
        assert pol.status_code == 200, pol.text

        doc = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
        flow_para = next(
            it for it in doc["items"] if it["kind"] == "text" and "12.5亿元" in it["value"]
        )

        # Documented requirement in api-reference.json: PUT citations without X-Research-User-Action -> 403.
        no_hdr = client.put(
            f"/api/research/report-runs/{run_id}/citations",
            json={"citations": []},
        )
        assert no_hdr.status_code == 403

        cit_res = client.put(
            f"/api/research/report-runs/{run_id}/citations",
            json={
                "citations": [
                    {
                        "filename": "report.docx",
                        "object_id": flow_para["id"],
                        "target_kind": "paragraph",
                        "section_label": "一、核心数据",
                        "source_kind": "data",
                        "source_id": "etf_flow_series",
                        "source_version": "2026-12-18T18:00",
                        "captured_value": "12.5亿元",
                    }
                ]
            },
            headers=headers,
        )
        assert cit_res.status_code == 200, cit_res.text

        # Submit and finalize original Friday report
        sub = client.post(
            f"/api/research/report-runs/{run_id}/editor/submit",
            json={"report.docx": doc["revision"]},
        )
        assert sub.status_code == 200, sub.text
        rev = client.post(
            f"/api/research/report-runs/{run_id}/review",
            json={
                "decision": "approve",
                "notes": "周五正式定稿",
                "expected_updated_at": sub.json()["updated"],
            },
        )
        assert rev.status_code == 200, rev.text
        assert rev.json()["run"]["finalization_status"] == "finalized"

        orig_path, _ = service.report_workflows.harness.artifact_file(run_id, "report.docx")
        orig_sha = hashlib.sha256(orig_path.read_bytes()).hexdigest()

        # Monday correction arrives -> analyze & apply (must require X-Research-User-Action: ?1)
        ana = client.post(
            f"/api/research/report-runs/{run_id}/corrections/analyze",
            json={
                "correction_id": "corr_r31_7",
                "source_kind": "data",
                "source_id": "etf_flow_series",
                "old_version": "2026-12-18T18:00",
                "new_version": "2026-12-21T09:00",
                "old_value": "12.5亿元",
                "new_value": "6.0亿元",
                "diff_summary": "周一交易所修正公告",
            },
        )
        assert ana.status_code == 200, ana.text
        impact = ana.json()["impacts"][0]
        assert impact["is_finalized"] is True
        assert impact["original_finalized_preserved"] is True

        no_hdr_apply = client.post(
            f"/api/research/report-runs/{run_id}/corrections/apply",
            json={
                "analysis_id": impact["analysis_id"],
                "selected_target_ids": [impact["targets"][0]["target_id"]],
            },
        )
        assert no_hdr_apply.status_code == 403

        applied = client.post(
            f"/api/research/report-runs/{run_id}/corrections/apply",
            json={
                "analysis_id": impact["analysis_id"],
                "selected_target_ids": [impact["targets"][0]["target_id"]],
            },
            headers=headers,
        )
        assert applied.status_code == 200, applied.text
        applied_body = applied.json()
        assert applied_body["created_new_version"] is True
        assert applied_body["target_run_id"] != run_id
        assert applied_body["original_finalized_preserved"] is True
        assert applied_body["auto_delivery_triggered"] is False
        # Original Friday report artifact bytes are untouched (traceable provenance).
        assert hashlib.sha256(orig_path.read_bytes()).hexdigest() == orig_sha

        # Unauthorized member (bob_member) MUST NOT access Alice's personal report or leak title.
        principal_box.update({"id": "bob_member", "groups": ("other",), "is_admin": False})
        global_bob = client.post(
            "/api/research/report-runs/corrections/analyze",
            json={
                "source_kind": "data",
                "source_id": "etf_flow_series",
                "new_value": "6.0亿元",
            },
        )
        assert global_bob.status_code == 200
        assert global_bob.json()["affected_run_count"] == 0
        assert "R31.7 文档可执行校验周报" not in global_bob.text
        assert run_id not in global_bob.text

        direct_bob = client.post(
            f"/api/research/report-runs/{run_id}/corrections/analyze",
            json={"source_kind": "data", "source_id": "etf_flow_series"},
        )
        assert direct_bob.status_code == 403
        assert "R31.7 文档可执行校验周报" not in direct_bob.text

        # Grant bob_member read-only access -> can analyze, CANNOT apply correction (403).
        principal_box.update({"id": "alice_owner", "groups": ("research",), "is_admin": False})
        grant = client.post(
            f"/api/research/report-runs/{run_id}/shares",
            json={
                "principal_type": "user",
                "principal_id": "bob_member",
                "role_preset": "custom",
                "actions": ["read"],
                "resource_scope": "report_body",
            },
        )
        assert grant.status_code == 201, grant.text
        principal_box.update({"id": "bob_member", "groups": ("other",), "is_admin": False})
        bob_ana = client.post(
            f"/api/research/report-runs/{run_id}/corrections/analyze",
            json={
                "source_kind": "data",
                "source_id": "etf_flow_series",
                "old_value": "12.5亿元",
                "new_value": "6.0亿元",
            },
        )
        assert bob_ana.status_code == 200
        bob_apply = client.post(
            f"/api/research/report-runs/{run_id}/corrections/apply",
            json={
                "analysis_id": bob_ana.json()["impacts"][0]["analysis_id"],
                "selected_target_ids": [bob_ana.json()["impacts"][0]["targets"][0]["target_id"]],
            },
            headers=headers,
        )
        assert bob_apply.status_code == 403
        assert bob_apply.json()["error"]["code"] == "report_edit_denied"

        # Revoking source access blocks both analyze and apply fail-closed (403) while original stays intact.
        principal_box.update({"id": "alice_owner", "groups": ("research",), "is_admin": False})
        revoked["flag"] = True
        rev_ana = client.post(
            f"/api/research/report-runs/{run_id}/corrections/analyze",
            json={"source_kind": "data", "source_id": "etf_flow_series"},
        )
        assert rev_ana.status_code == 403
        assert "R31.7 文档可执行校验周报" not in rev_ana.text
        rev_apply = client.post(
            f"/api/research/report-runs/{run_id}/corrections/apply",
            json={
                "analysis_id": impact["analysis_id"],
                "selected_target_ids": [impact["targets"][0]["target_id"]],
            },
            headers=headers,
        )
        assert rev_apply.status_code == 403
        # Owner's original Friday artifact remains intact and traceable.
        assert hashlib.sha256(orig_path.read_bytes()).hexdigest() == orig_sha
