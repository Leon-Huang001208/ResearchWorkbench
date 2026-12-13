"""Dual-track SQLite index (metadata relation edges + FTS5 full-text search) for research-wiki."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Literal

from .graph_schema import (
    SW1_NAME_TO_ID,
    WIKI_DOMAINS,
    SearchHit,
    extract_wikilinks,
    get_wiki_logger,
    split_frontmatter,
)

log = get_wiki_logger(__name__)

DEFAULT_INDEX_FILENAME = "wiki_index.sqlite"

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_QUERY_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9_.\-]+")


def build_fts_text(text: str) -> str:
    """Augment CJK runs with overlapping bigrams/trigrams so SQLite FTS5 matches Chinese sub-terms."""
    if not text:
        return ""
    extras: list[str] = []
    for match in _CJK_RUN_RE.finditer(text):
        run = match.group(0)
        n = len(run)
        if n <= 2:
            continue
        # Cap extra expansion per run to keep index compact while supporting 2-3 char queries
        limit = min(n, 256)
        for i in range(limit - 1):
            extras.append(run[i : i + 2])
        for i in range(limit - 2):
            extras.append(run[i : i + 3])
    if not extras:
        return text
    return text + "\n" + " ".join(extras)


def build_fts_query(query: str) -> str:
    """Convert a natural Chinese/English search phrase into a safe SQLite FTS5 MATCH expression."""
    tokens = _QUERY_TOKEN_RE.findall(query.strip())
    clauses: list[str] = []
    for tok in tokens:
        if re.fullmatch(r"[\u4e00-\u9fff]+", tok):
            if len(tok) <= 3:
                clauses.append(f'"{tok}"')
            else:
                # Split longer Chinese phrase into overlapping trigrams/bigrams joined with AND
                grams: list[str] = []
                for i in range(0, len(tok) - 1, 2):
                    chunk = tok[i : i + 3] if i + 3 <= len(tok) else tok[i : i + 2]
                    if len(chunk) >= 2:
                        grams.append(f'"{chunk}"')
                if grams:
                    clauses.append("(" + " AND ".join(grams) + ")")
        else:
            safe = tok.replace('"', "")
            if safe:
                clauses.append(f'"{safe}"')
    return " AND ".join(clauses)


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        PRAGMA temp_store = MEMORY;

        CREATE TABLE IF NOT EXISTS nodes (
            node_id TEXT PRIMARY KEY,
            rel_path TEXT NOT NULL,
            title TEXT NOT NULL,
            domain TEXT NOT NULL,
            node_type TEXT NOT NULL,
            sw1 TEXT NOT NULL DEFAULT '',
            sw2 TEXT NOT NULL DEFAULT '',
            themes_json TEXT NOT NULL DEFAULT '[]',
            entities_json TEXT NOT NULL DEFAULT '[]',
            active_era TEXT NOT NULL DEFAULT 'Era-1',
            status TEXT NOT NULL DEFAULT 'active',
            updated_at TEXT NOT NULL DEFAULT '',
            last_reviewed_at TEXT NOT NULL DEFAULT '',
            content_sha256 TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_nodes_domain ON nodes(domain);
        CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(node_type);
        CREATE INDEX IF NOT EXISTS idx_nodes_sw1 ON nodes(sw1);
        CREATE INDEX IF NOT EXISTS idx_nodes_sw2 ON nodes(sw2);
        CREATE INDEX IF NOT EXISTS idx_nodes_status ON nodes(status);

        CREATE TABLE IF NOT EXISTS edges (
            src_node_id TEXT NOT NULL,
            dst_node_id TEXT NOT NULL,
            edge_type TEXT NOT NULL,
            display_label TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (src_node_id, dst_node_id, edge_type)
        );

        CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_node_id);
        CREATE INDEX IF NOT EXISTS idx_edges_type ON edges(edge_type);

        CREATE TABLE IF NOT EXISTS applied_atoms (
            atom_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            source_id TEXT NOT NULL DEFAULT '',
            source_tier TEXT NOT NULL DEFAULT '',
            route TEXT NOT NULL DEFAULT '',
            applied_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (atom_id, node_id)
        );

        CREATE INDEX IF NOT EXISTS idx_atoms_id ON applied_atoms(atom_id);

        CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
            node_id UNINDEXED,
            title,
            sw1,
            sw2,
            themes,
            entities,
            body,
            tokenize='unicode61'
        );
        """)


def _as_str_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _iter_wiki_markdown_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for domain in WIKI_DOMAINS:
        domain_dir = root / domain
        if not domain_dir.is_dir():
            continue
        if domain == "00-intake":
            # Only index structured source cards and snapshots, not raw derived dumps
            for sub in ("sources", "snapshots"):
                sub_dir = domain_dir / sub
                if sub_dir.is_dir():
                    files.extend(sorted(sub_dir.glob("*.md")))
        else:
            files.extend(sorted(domain_dir.rglob("*.md")))
    return files


def rebuild_wiki_index(
    root: Path,
    *,
    db_path: Path | None = None,
    include_intake_sources: bool = True,
) -> dict[str, Any]:
    """Rebuild dual-track wiki_index.sqlite transactionally from vault Markdown files."""
    t0 = time.perf_counter()
    target_db = db_path or (root / DEFAULT_INDEX_FILENAME)
    target_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = target_db.with_suffix(".sqlite.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    # Preserve existing applied_atoms table across rebuilds so idempotency survives
    preserved_atoms: list[tuple[str, str, str, str, str, str]] = []
    if target_db.is_file():
        try:
            old_conn = sqlite3.connect(str(target_db))
            cur = old_conn.execute(
                "SELECT atom_id, node_id, source_id, source_tier, route, applied_at "
                "FROM applied_atoms"
            )
            preserved_atoms = cur.fetchall()
            old_conn.close()
        except sqlite3.Error:
            preserved_atoms = []

    conn = sqlite3.connect(str(tmp_db))
    try:
        _init_schema(conn)
        node_rows: list[tuple[Any, ...]] = []
        fts_rows: list[tuple[Any, ...]] = []
        edge_set: set[tuple[str, str, str, str]] = set()
        atom_rows: dict[tuple[str, str], tuple[str, str, str, str, str, str]] = {
            (row[0], row[1]): row for row in preserved_atoms
        }

        for md_path in _iter_wiki_markdown_files(root):
            rel = md_path.relative_to(root)
            domain = rel.parts[0]
            if not include_intake_sources and domain == "00-intake":
                continue
            raw_text = md_path.read_text(encoding="utf-8", errors="replace")
            meta, body = split_frontmatter(raw_text)
            node_id = str(meta.get("id") or "").strip()
            if not node_id:
                continue
            title = str(meta.get("title") or md_path.stem).strip()
            node_type = str(meta.get("node_type") or meta.get("type") or "source").strip()
            sw1 = str(meta.get("sw1") or "").strip()
            sw2 = str(meta.get("sw2") or "").strip()
            themes = _as_str_list(meta.get("themes"))
            entities = _as_str_list(meta.get("entities"))
            active_era = str(meta.get("active_era") or "Era-1").strip()
            status = str(meta.get("status") or "active").strip()
            updated_at = str(meta.get("updated_at") or "").strip()
            last_reviewed_at = str(meta.get("last_reviewed_at") or updated_at).strip()
            sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()

            node_rows.append(
                (
                    node_id,
                    rel.as_posix(),
                    title,
                    domain,
                    node_type,
                    sw1,
                    sw2,
                    json.dumps(themes, ensure_ascii=False),
                    json.dumps(entities, ensure_ascii=False),
                    active_era,
                    status,
                    updated_at,
                    last_reviewed_at,
                    sha,
                )
            )

            # Build compact CJK-augmented FTS document
            body_preview = body[:12000]
            fts_rows.append(
                (
                    node_id,
                    build_fts_text(title),
                    build_fts_text(sw1),
                    build_fts_text(sw2),
                    build_fts_text(" ".join(themes)),
                    build_fts_text(" ".join(entities)),
                    build_fts_text(body_preview),
                )
            )

            # Wikilink edges
            for dst_id, label in extract_wikilinks(body):
                if dst_id != node_id:
                    edge_set.add((node_id, dst_id, "wikilink", label))

            # Taxonomy metadata edges
            if sw1:
                sw1_target = SW1_NAME_TO_ID.get(sw1, sw1)
                if sw1_target != node_id:
                    edge_set.add((node_id, sw1_target, "belongs_to_sw1", sw1))
            if sw2 and sw2 != node_id:
                edge_set.add((node_id, sw2, "belongs_to_sw2", sw2))
            for theme_ref in themes:
                if theme_ref != node_id:
                    edge_set.add((node_id, theme_ref, "belongs_to_theme", theme_ref))
            for ent_ref in entities:
                if ent_ref != node_id:
                    edge_set.add((node_id, ent_ref, "mentions_entity", ent_ref))

            # Sync applied_atoms from frontmatter if present
            for atom_id in _as_str_list(meta.get("applied_atoms")):
                key = (atom_id, node_id)
                if key not in atom_rows:
                    atom_rows[key] = (atom_id, node_id, "", "", "", updated_at)

        with conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO nodes (
                    node_id, rel_path, title, domain, node_type, sw1, sw2,
                    themes_json, entities_json, active_era, status,
                    updated_at, last_reviewed_at, content_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                node_rows,
            )
            conn.executemany(
                """
                INSERT INTO nodes_fts (node_id, title, sw1, sw2, themes, entities, body)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                fts_rows,
            )
            conn.executemany(
                """
                INSERT OR REPLACE INTO edges (src_node_id, dst_node_id, edge_type, display_label)
                VALUES (?, ?, ?, ?)
                """,
                list(edge_set),
            )
            if atom_rows:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO applied_atoms (
                        atom_id, node_id, source_id, source_tier, route, applied_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    list(atom_rows.values()),
                )
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()

    tmp_db.replace(target_db)
    # Remove any leftover WAL/SHM sidecar from tmp
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(tmp_db) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    log.info(
        "research_wiki_index_rebuilt",
        db_path=str(target_db),
        nodes=len(node_rows),
        edges=len(edge_set),
        elapsed_ms=elapsed_ms,
    )
    return {
        "db_path": str(target_db),
        "nodes": len(node_rows),
        "edges": len(edge_set),
        "atoms": len(atom_rows),
        "elapsed_ms": elapsed_ms,
    }


def search_wiki_index(
    db_path: Path,
    query: str = "",
    *,
    domain: str | None = None,
    node_type: str | None = None,
    sw1: str | None = None,
    sw2: str | None = None,
    theme: str | None = None,
    entity: str | None = None,
    limit: int = 10,
) -> list[SearchHit]:
    """Sub-5ms dual-track search combining FTS5 BM25 ranking with metadata filters."""
    if not db_path.is_file():
        raise FileNotFoundError(f"wiki_index_missing:{db_path}")

    where_clauses: list[str] = []
    params: list[Any] = []
    if domain:
        where_clauses.append("n.domain = ?")
        params.append(domain)
    if node_type:
        where_clauses.append("n.node_type = ?")
        params.append(node_type)
    if sw1:
        where_clauses.append("n.sw1 = ?")
        params.append(sw1)
    if sw2:
        where_clauses.append("n.sw2 = ?")
        params.append(sw2)
    if theme:
        where_clauses.append(
            "EXISTS (SELECT 1 FROM edges e WHERE e.src_node_id = n.node_id "
            "AND e.edge_type = 'belongs_to_theme' AND e.dst_node_id = ?)"
        )
        params.append(theme)
    if entity:
        where_clauses.append(
            "EXISTS (SELECT 1 FROM edges e WHERE e.src_node_id = n.node_id "
            "AND e.edge_type = 'mentions_entity' AND e.dst_node_id = ?)"
        )
        params.append(entity)

    fts_expr = build_fts_query(query) if query.strip() else ""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if fts_expr:
            where_clauses.insert(0, "nodes_fts MATCH ?")
            params.insert(0, fts_expr)
            where_sql = " AND ".join(where_clauses)
            sql = f"""
                SELECT
                    n.node_id, n.title, n.rel_path, n.domain, n.node_type,
                    n.sw1, n.sw2, n.themes_json, n.entities_json,
                    n.active_era, n.status,
                    bm25(nodes_fts, 10.0, 4.0, 4.0, 3.0, 3.0, 1.0) AS score,
                    snippet(nodes_fts, 6, '[', ']', '...', 18) AS snip
                FROM nodes_fts
                JOIN nodes n ON n.node_id = nodes_fts.node_id
                WHERE {where_sql}
                ORDER BY score ASC
                LIMIT ?
            """
            params.append(limit)
        else:
            where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
            sql = f"""
                SELECT
                    n.node_id, n.title, n.rel_path, n.domain, n.node_type,
                    n.sw1, n.sw2, n.themes_json, n.entities_json,
                    n.active_era, n.status,
                    0.0 AS score,
                    '' AS snip
                FROM nodes n
                {where_sql}
                ORDER BY n.updated_at DESC, n.node_id ASC
                LIMIT ?
            """
            params.append(limit)

        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    hits: list[SearchHit] = []
    for row in rows:
        hits.append(
            SearchHit(
                node_id=row[0],
                title=row[1],
                rel_path=row[2],
                domain=row[3],
                node_type=row[4],
                sw1=row[5],
                sw2=row[6],
                themes=tuple(json.loads(row[7] or "[]")),
                entities=tuple(json.loads(row[8] or "[]")),
                active_era=row[9],
                status=row[10],
                rank=float(row[11]),
                snippet=str(row[12] or ""),
            )
        )
    return hits


def query_node_edges(
    db_path: Path,
    node_id: str,
    *,
    direction: Literal["out", "in", "both"] = "both",
    edge_type: str | None = None,
) -> list[dict[str, str]]:
    """Query metadata & wikilink relation edges around a node_id."""
    if not db_path.is_file():
        raise FileNotFoundError(f"wiki_index_missing:{db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if direction == "out":
            clauses.append("src_node_id = ?")
            params.append(node_id)
        elif direction == "in":
            clauses.append("dst_node_id = ?")
            params.append(node_id)
        else:
            clauses.append("(src_node_id = ? OR dst_node_id = ?)")
            params.extend([node_id, node_id])
        if edge_type:
            clauses.append("edge_type = ?")
            params.append(edge_type)
        sql = (
            "SELECT src_node_id, dst_node_id, edge_type, display_label FROM edges "
            f"WHERE {' AND '.join(clauses)} ORDER BY edge_type, src_node_id, dst_node_id"
        )
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [
        {
            "src_node_id": r[0],
            "dst_node_id": r[1],
            "edge_type": r[2],
            "display_label": r[3],
        }
        for r in rows
    ]


def record_applied_atom(
    db_path: Path,
    *,
    atom_id: str,
    node_id: str,
    source_id: str,
    source_tier: str,
    route: str,
    applied_at: str,
) -> None:
    """Persist an idempotent atom application receipt into wiki_index.sqlite."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        _init_schema(conn)
        with conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO applied_atoms (
                    atom_id, node_id, source_id, source_tier, route, applied_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (atom_id, node_id, source_id, source_tier, route, applied_at),
            )
    finally:
        conn.close()


def is_atom_applied(db_path: Path, atom_id: str, node_id: str) -> bool:
    """Check whether atom_id has already been applied to node_id."""
    if not db_path.is_file():
        return False
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT 1 FROM applied_atoms WHERE atom_id = ? AND node_id = ? LIMIT 1",
            (atom_id, node_id),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        conn.close()
