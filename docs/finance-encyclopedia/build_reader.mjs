#!/usr/bin/env node
/**
 * Build a standalone offline searchable HTML reader for docs/finance-encyclopedia/.
 * Zero external runtime dependencies required; works via direct file:// open.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = __dirname;
const OUTPUT_FILE = path.join(ROOT_DIR, "reader.html");

const CATEGORIES = [
  { key: "index", label: "总览与学习路线图", short: "总览" },
  { key: "01-macro-and-monetary", label: "01 · 宏观经济与货币信用", short: "宏观货币" },
  { key: "02-market-sentiment-and-risk", label: "02 · 全球情绪、跨资产与微结构", short: "情绪风险" },
  { key: "03-fundamentals-and-valuation", label: "03 · 财务分析、估值与排雷", short: "财务估值" },
  { key: "04-industry-cycles-and-commodities", label: "04 · 行业周期与大宗商品", short: "行业周期" },
  { key: "05-technical-and-microstructure", label: "05 · 技术指标、筹码与量价", short: "技术筹码" },
  { key: "06-quant-and-ai-investing", label: "06 · 量化投资与 AI 投研", short: "量化 AI" },
];

function parseFrontmatter(raw) {
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!match) return { meta: {}, body: raw };
  const fmLines = match[1].split(/\r?\n/);
  const meta = {};
  let currentKey = null;
  for (const line of fmLines) {
    const listMatch = line.match(/^\s*-\s+(.+)$/);
    if (listMatch && currentKey) {
      if (!Array.isArray(meta[currentKey])) meta[currentKey] = [];
      meta[currentKey].push(listMatch[1].trim().replace(/^["']|["']$/g, ""));
      continue;
    }
    const kvMatch = line.match(/^([A-Za-z0-9_]+):\s*(.*)$/);
    if (kvMatch) {
      currentKey = kvMatch[1];
      const val = kvMatch[2].trim();
      meta[currentKey] = val ? val.replace(/^["']|["']$/g, "") : [];
    }
  }
  return { meta, body: match[2].trim() };
}

function collectMarkdownFiles(dir, base = dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name.startsWith(".")) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectMarkdownFiles(full, base));
    } else if (entry.isFile() && entry.name.endsWith(".md")) {
      results.push(path.relative(base, full).replaceAll("\\", "/"));
    }
  }
  return results.sort((a, b) => {
    if (a === "README.md") return -1;
    if (b === "README.md") return 1;
    return a.localeCompare(b);
  });
}

function buildDataset() {
  const relFiles = collectMarkdownFiles(ROOT_DIR);
  const docs = relFiles.map((relPath) => {
    const raw = fs.readFileSync(path.join(ROOT_DIR, relPath), "utf8");
    const { meta, body } = parseFrontmatter(raw);
    const titleMatch = body.match(/^#\s+(.+)$/m);
    const title = meta.title || (titleMatch ? titleMatch[1].trim() : relPath);
    const category = meta.category || (relPath.includes("/") ? relPath.split("/")[0] : "index");
    const id = meta.id || relPath.replace(/\.md$/, "").replaceAll("/", "_");
    const plainText = body
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/[#>*`|[\]()]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    return {
      id,
      relPath,
      title,
      category,
      difficulty: meta.difficulty || "intermediate",
      updatedAt: meta.updated_at || "",
      relatedIds: Array.isArray(meta.related_ids) ? meta.related_ids : [],
      body,
      searchText: `${title} ${id} ${plainText}`.toLowerCase(),
    };
  });
  return docs;
}

function generateHtml(docs) {
  const payload = JSON.stringify({ categories: CATEGORIES, docs }).replace(/<\//g, "<\\/");
  return `<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>RWB 金融、经济、量化与 AI 投研个人百科</title>
  <style>
    :root {
      --bg: #f8fafc;
      --surface: #ffffff;
      --surface-muted: #f1f5f9;
      --text: #0f172a;
      --text-muted: #475569;
      --border: #e2e8f0;
      --accent: #2563eb;
      --accent-soft: #eff6ff;
      --code-bg: #f1f5f9;
      --quote-bg: #f8fafc;
      --badge-beg-bg: #dcfce7;
      --badge-beg-fg: #166534;
      --badge-int-bg: #dbeafe;
      --badge-int-fg: #1e40af;
      --badge-adv-bg: #f3e8ff;
      --badge-adv-fg: #6b21a8;
      --shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
    }
    [data-theme="dark"] {
      --bg: #0b1120;
      --surface: #111827;
      --surface-muted: #1e293b;
      --text: #e2e8f0;
      --text-muted: #94a3b8;
      --border: #1f2937;
      --accent: #60a5fa;
      --accent-soft: rgba(96, 165, 250, 0.14);
      --code-bg: #1e293b;
      --quote-bg: #0f172a;
      --badge-beg-bg: rgba(34, 197, 94, 0.18);
      --badge-beg-fg: #86efac;
      --badge-int-bg: rgba(59, 130, 246, 0.2);
      --badge-int-fg: #93c5fd;
      --badge-adv-bg: rgba(168, 85, 247, 0.2);
      --badge-adv-fg: #d8b4fe;
      --shadow: 0 1px 2px rgba(0, 0, 0, 0.35);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.72;
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }
    header {
      height: 56px;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 0 18px;
      flex-shrink: 0;
      box-shadow: var(--shadow);
      z-index: 10;
    }
    .brand {
      font-weight: 700;
      font-size: 15px;
      letter-spacing: -0.01em;
      white-space: nowrap;
      cursor: pointer;
    }
    .brand span { color: var(--accent); }
    .search-box {
      flex: 1;
      max-width: 480px;
      position: relative;
    }
    .search-box input {
      width: 100%;
      height: 34px;
      padding: 0 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-muted);
      color: var(--text);
      font-size: 13.5px;
      outline: none;
    }
    .search-box input:focus { border-color: var(--accent); background: var(--surface); }
    .controls { display: flex; align-items: center; gap: 8px; margin-left: auto; }
    select, button {
      height: 32px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      padding: 0 10px;
      font-size: 12.5px;
      cursor: pointer;
    }
    button:hover, select:hover { border-color: var(--accent); }
    .layout {
      display: grid;
      grid-template-columns: 296px minmax(0, 1fr) 220px;
      flex: 1;
      min-height: 0;
    }
    aside.sidebar {
      background: var(--surface);
      border-right: 1px solid var(--border);
      overflow-y: auto;
      padding: 14px 12px 28px;
    }
    .cat-group { margin-bottom: 14px; }
    .cat-title {
      font-size: 11.5px;
      font-weight: 700;
      color: var(--text-muted);
      text-transform: uppercase;
      padding: 6px 8px;
      letter-spacing: 0.02em;
    }
    .nav-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 7px 10px;
      border-radius: 7px;
      font-size: 13px;
      color: var(--text);
      text-decoration: none;
      cursor: pointer;
      margin-bottom: 2px;
    }
    .nav-item:hover { background: var(--surface-muted); }
    .nav-item.active {
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
    }
    .nav-item-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    main.content {
      overflow-y: auto;
      padding: 28px 42px 64px;
    }
    article {
      max-width: 860px;
      margin: 0 auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 32px 38px;
      box-shadow: var(--shadow);
    }
    .meta-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      margin-bottom: 14px;
      font-size: 12px;
      color: var(--text-muted);
    }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
    }
    .badge-beginner { background: var(--badge-beg-bg); color: var(--badge-beg-fg); }
    .badge-intermediate { background: var(--badge-int-bg); color: var(--badge-int-fg); }
    .badge-advanced { background: var(--badge-adv-bg); color: var(--badge-adv-fg); }
    article h1 { margin-top: 0; font-size: 26px; line-height: 1.3; letter-spacing: -0.02em; }
    article h2 {
      margin-top: 30px;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
      font-size: 18.5px;
    }
    article h3 { margin-top: 20px; font-size: 15.5px; }
    article blockquote {
      margin: 14px 0;
      padding: 10px 14px;
      border-left: 3px solid var(--accent);
      background: var(--quote-bg);
      border-radius: 0 8px 8px 0;
      color: var(--text-muted);
    }
    article code {
      background: var(--code-bg);
      padding: 1.5px 5px;
      border-radius: 4px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 12.5px;
    }
    article pre {
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 14px;
      overflow-x: auto;
      font-size: 12.5px;
      line-height: 1.55;
    }
    article pre code { background: transparent; padding: 0; }
    article table {
      width: 100%;
      border-collapse: collapse;
      margin: 16px 0;
      font-size: 13px;
      display: block;
      overflow-x: auto;
    }
    article th, article td {
      border: 1px solid var(--border);
      padding: 8px 10px;
      text-align: left;
      vertical-align: top;
    }
    article th { background: var(--surface-muted); font-weight: 600; white-space: nowrap; }
    article a { color: var(--accent); text-decoration: none; }
    article a:hover { text-decoration: underline; }
    .mermaid-box {
      background: var(--quote-bg);
      border: 1px dashed var(--border);
      border-radius: 8px;
      padding: 12px 14px;
      margin: 14px 0;
    }
    .mermaid-label {
      font-size: 11px;
      font-weight: 700;
      color: var(--accent);
      margin-bottom: 6px;
      text-transform: uppercase;
    }
    .related-section {
      margin-top: 32px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
    }
    .related-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .chip {
      padding: 5px 10px;
      border-radius: 8px;
      background: var(--surface-muted);
      color: var(--accent);
      font-size: 12.5px;
      cursor: pointer;
      border: 1px solid var(--border);
    }
    .chip:hover { border-color: var(--accent); background: var(--accent-soft); }
    aside.toc {
      border-left: 1px solid var(--border);
      background: var(--bg);
      overflow-y: auto;
      padding: 20px 14px;
      font-size: 12px;
    }
    .toc-title { font-weight: 700; color: var(--text-muted); margin-bottom: 8px; }
    .toc a {
      display: block;
      color: var(--text-muted);
      text-decoration: none;
      padding: 4px 0;
      line-height: 1.4;
    }
    .toc a:hover { color: var(--accent); }
    .toc a.toc-h3 { padding-left: 12px; font-size: 11.5px; }
    .empty-state { color: var(--text-muted); font-size: 13px; padding: 12px 8px; }
    .stat-pill { font-size: 12px; color: var(--text-muted); white-space: nowrap; }
    @media (max-width: 1120px) {
      .layout { grid-template-columns: 260px minmax(0, 1fr); }
      aside.toc { display: none; }
    }
    @media (max-width: 780px) {
      .layout { grid-template-columns: 1fr; }
      aside.sidebar { display: none; }
      main.content { padding: 16px; }
      article { padding: 20px; }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand" id="brandHome">RWB <span>金融与量化百科</span></div>
    <div class="search-box">
      <input id="searchInput" type="search" placeholder="全文检索指标、公式、模型或 RWB 工具（如 RankIC、VIX、剪刀差、Barra）…" />
    </div>
    <div class="controls">
      <span class="stat-pill" id="statPill"></span>
      <select id="diffFilter" aria-label="按难度筛选">
        <option value="all">全部难度</option>
        <option value="beginner">入门 (Beginner)</option>
        <option value="intermediate">进阶 (Intermediate)</option>
        <option value="advanced">高阶 (Advanced)</option>
      </select>
      <button id="themeToggle" type="button">深浅色</button>
    </div>
  </header>
  <div class="layout">
    <aside class="sidebar" id="sidebar"></aside>
    <main class="content" id="contentPane">
      <article id="articleRoot"></article>
    </main>
    <aside class="toc" id="tocRoot"></aside>
  </div>

  <script>
    const DATA = ${payload};
    const docsById = new Map(DATA.docs.map(d => [d.id, d]));
    const docsByPath = new Map(DATA.docs.map(d => [d.relPath, d]));
    let activeId = "encyclopedia_index";

    const diffLabel = { beginner: "入门", intermediate: "进阶", advanced: "高阶" };

    function escHtml(str) {
      return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function resolveRelPath(fromPath, href) {
      if (/^(https?:|mailto:)/i.test(href)) return null;
      const clean = href.split("#")[0];
      if (!clean.endsWith(".md")) return null;
      const baseParts = fromPath.includes("/") ? fromPath.split("/").slice(0, -1) : [];
      for (const seg of clean.split("/")) {
        if (!seg || seg === ".") continue;
        if (seg === "..") baseParts.pop();
        else baseParts.push(seg);
      }
      return baseParts.join("/");
    }

    function renderInline(text, currentPath) {
      let s = escHtml(text);
      s = s.replace(/\`([^\`]+)\`/g, "<code>$1</code>");
      s = s.replace(/\\*\\*([^*]+)\\*\\*/g, "<strong>$1</strong>");
      s = s.replace(/\\*([^*]+)\\*/g, "<em>$1</em>");
      s = s.replace(/\\[([^\\]]+)\\]\\(([^)]+)\\)/g, (_, label, href) => {
        const resolved = resolveRelPath(currentPath, href);
        if (resolved && docsByPath.has(resolved)) {
          const target = docsByPath.get(resolved);
          return '<a href="#' + target.id + '" data-doc-id="' + target.id + '">' + label + "</a>";
        }
        if (/^https?:/i.test(href)) {
          return '<a href="' + href + '" target="_blank" rel="noopener noreferrer">' + label + "</a>";
        }
        return "<code>" + label + " (" + href + ")</code>";
      });
      return s;
    }

    function renderMarkdown(md, currentPath) {
      const lines = md.split(/\\r?\\n/);
      const out = [];
      const toc = [];
      let i = 0;
      while (i < lines.length) {
        const line = lines[i];
        if (line.startsWith("\`\`\`")) {
          const lang = line.slice(3).trim().toLowerCase();
          const codeLines = [];
          i++;
          while (i < lines.length && !lines[i].startsWith("\`\`\`")) {
            codeLines.push(lines[i]);
            i++;
          }
          i++;
          if (lang === "mermaid") {
            out.push('<div class="mermaid-box"><div class="mermaid-label">Mermaid 因果传导图</div><pre class="mermaid">' + escHtml(codeLines.join("\\n")) + "</pre></div>");
          } else {
            out.push("<pre><code>" + escHtml(codeLines.join("\\n")) + "</code></pre>");
          }
          continue;
        }
        if (line.trim().startsWith("$$")) {
          const mathLines = [line.trim()];
          if (line.trim() === "$$") {
            i++;
            while (i < lines.length && lines[i].trim() !== "$$") {
              mathLines.push(lines[i]);
              i++;
            }
            if (i < lines.length) mathLines.push("$$");
          }
          i++;
          out.push("<pre><code>" + escHtml(mathLines.join("\\n")) + "</code></pre>");
          continue;
        }
        if (/^---+$/.test(line.trim())) {
          out.push("<hr />");
          i++;
          continue;
        }
        const hMatch = line.match(/^(#{1,4})\\s+(.+)$/);
        if (hMatch) {
          const level = hMatch[1].length;
          const text = hMatch[2].trim();
          const slug = "sec-" + toc.length;
          if (level === 2 || level === 3) toc.push({ level, text, slug });
          out.push("<h" + level + ' id="' + slug + '">' + renderInline(text, currentPath) + "</h" + level + ">");
          i++;
          continue;
        }
        if (line.startsWith(">")) {
          const qLines = [];
          while (i < lines.length && lines[i].startsWith(">")) {
            qLines.push(lines[i].replace(/^>\\s?/, ""));
            i++;
          }
          out.push("<blockquote>" + qLines.map(l => renderInline(l, currentPath)).join("<br />") + "</blockquote>");
          continue;
        }
        if (line.includes("|") && i + 1 < lines.length && /^\\s*\\|?[\\s:-]+\\|[\\s|:-]*$/.test(lines[i + 1])) {
          const parseRow = r => r.trim().replace(/^\\|/, "").replace(/\\|$/, "").split("|").map(c => c.trim());
          const headers = parseRow(line);
          i += 2;
          const rows = [];
          while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
            rows.push(parseRow(lines[i]));
            i++;
          }
          let tbl = "<table><thead><tr>" + headers.map(h => "<th>" + renderInline(h, currentPath) + "</th>").join("") + "</tr></thead><tbody>";
          for (const row of rows) {
            tbl += "<tr>" + headers.map((_, idx) => "<td>" + renderInline(row[idx] || "", currentPath) + "</td>").join("") + "</tr>";
          }
          tbl += "</tbody></table>";
          out.push(tbl);
          continue;
        }
        if (/^\\s*[-*]\\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\\s*[-*]\\s+/.test(lines[i])) {
            items.push(lines[i].replace(/^\\s*[-*]\\s+/, ""));
            i++;
          }
          out.push("<ul>" + items.map(it => "<li>" + renderInline(it, currentPath) + "</li>").join("") + "</ul>");
          continue;
        }
        if (/^\\s*\\d+\\.\\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\\s*\\d+\\.\\s+/.test(lines[i])) {
            items.push(lines[i].replace(/^\\s*\\d+\\.\\s+/, ""));
            i++;
          }
          out.push("<ol>" + items.map(it => "<li>" + renderInline(it, currentPath) + "</li>").join("") + "</ol>");
          continue;
        }
        if (!line.trim()) {
          i++;
          continue;
        }
        const pLines = [];
        while (i < lines.length && lines[i].trim() && !/^(#{1,4}\\s|>|\`\`\`|---+$|\\s*[-*]\\s+|\\s*\\d+\\.\\s+)/.test(lines[i])) {
          pLines.push(lines[i]);
          i++;
        }
        out.push("<p>" + pLines.map(l => renderInline(l, currentPath)).join(" ") + "</p>");
      }
      return { html: out.join("\\n"), toc };
    }

    function renderSidebar() {
      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const diff = document.getElementById("diffFilter").value;
      const sidebar = document.getElementById("sidebar");
      const matched = DATA.docs.filter(d => {
        if (diff !== "all" && d.difficulty !== diff && d.id !== "encyclopedia_index") return false;
        if (!q) return true;
        return d.searchText.includes(q);
      });
      const entryCount = matched.filter(d => d.id !== "encyclopedia_index").length;
      document.getElementById("statPill").textContent = "词条 " + entryCount + " / " + (DATA.docs.length - 1);

      let html = "";
      for (const cat of DATA.categories) {
        const items = matched.filter(d => d.category === cat.key);
        if (!items.length) continue;
        html += '<div class="cat-group"><div class="cat-title">' + escHtml(cat.label) + " (" + items.length + ")</div>";
        for (const item of items) {
          const cls = "nav-item" + (item.id === activeId ? " active" : "");
          const badge = item.id === "encyclopedia_index" ? "" : '<span class="badge badge-' + item.difficulty + '">' + (diffLabel[item.difficulty] || item.difficulty) + "</span>";
          html += '<div class="' + cls + '" data-doc-id="' + item.id + '"><span class="nav-item-title" title="' + escHtml(item.title) + '">' + escHtml(item.title) + "</span>" + badge + "</div>";
        }
        html += "</div>";
      }
      if (!html) html = '<div class="empty-state">未找到匹配词条，请尝试更短的关键词。</div>';
      sidebar.innerHTML = html;
      sidebar.querySelectorAll("[data-doc-id]").forEach(el => {
        el.addEventListener("click", () => selectDoc(el.getAttribute("data-doc-id")));
      });
    }

    function selectDoc(id) {
      const doc = docsById.get(id) || DATA.docs[0];
      activeId = doc.id;
      window.history.replaceState(null, "", "#" + doc.id);
      const { html, toc } = renderMarkdown(doc.body, doc.relPath);
      const relatedHtml = doc.relatedIds
        .map(rid => docsById.get(rid))
        .filter(Boolean)
        .map(r => '<span class="chip" data-doc-id="' + r.id + '">' + escHtml(r.title) + "</span>")
        .join("");
      const metaBar = '<div class="meta-bar">' +
        '<span class="badge badge-' + doc.difficulty + '">' + (diffLabel[doc.difficulty] || doc.difficulty) + "</span>" +
        "<span>分类：" + escHtml(doc.category) + "</span>" +
        (doc.updatedAt ? "<span>更新：" + escHtml(doc.updatedAt) + "</span>" : "") +
        "<span>路径：<code>" + escHtml(doc.relPath) + "</code></span>" +
      "</div>";
      const root = document.getElementById("articleRoot");
      root.innerHTML = metaBar + html + (relatedHtml ? '<div class="related-section"><strong>关联词条推荐</strong><div class="related-chips">' + relatedHtml + "</div></div>" : "");
      root.querySelectorAll("[data-doc-id]").forEach(el => {
        el.addEventListener("click", ev => {
          ev.preventDefault();
          selectDoc(el.getAttribute("data-doc-id"));
        });
      });

      const tocRoot = document.getElementById("tocRoot");
      tocRoot.innerHTML = '<div class="toc-title">本页目录</div>' + toc.map(t =>
        '<a class="toc-h' + t.level + '" href="#' + t.slug + '">' + escHtml(t.text) + "</a>"
      ).join("");
      document.getElementById("contentPane").scrollTop = 0;
      renderSidebar();
    }

    document.getElementById("searchInput").addEventListener("input", renderSidebar);
    document.getElementById("diffFilter").addEventListener("change", renderSidebar);
    document.getElementById("brandHome").addEventListener("click", () => selectDoc("encyclopedia_index"));
    document.getElementById("themeToggle").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      const next = cur === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
    });

    const initialHash = window.location.hash.replace(/^#/, "");
    selectDoc(docsById.has(initialHash) ? initialHash : "encyclopedia_index");
  </script>
</body>
</html>
`;
}

const docs = buildDataset();
const html = generateHtml(docs);
fs.writeFileSync(OUTPUT_FILE, html, "utf8");
console.log(JSON.stringify({ status: "OK", output: OUTPUT_FILE, totalDocs: docs.length, entryCount: docs.length - 1, bytes: Buffer.byteLength(html, "utf8") }));
