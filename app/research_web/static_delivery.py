"""Zero-CPU pre-compressed (.br / .gz) static asset generation and HTTP delivery.

Design invariants:
- Zero new third-party pip dependencies: stdlib `gzip` is always available; `brotli` / `brotlicffi`
  is discovered dynamically and used automatically when installed.
- Supports both in-place sidecars (`<asset>.gz`, `<asset>.br`) and external mirror directories
  (`sidecar_root`) so strictly allowlisted bundles like `ui/shell-dist` stay 100% pristine and
  pass `shell_assets.shell_assets_root()` verification unchanged.
- Never follows symlinks (strict `lstat()` verification) and verifies sidecar freshness
  (`sidecar.st_mtime_ns >= source.st_mtime_ns`) so stale compressed bytes are never served.
"""

from __future__ import annotations

import gzip
import mimetypes
import os
import stat
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.responses import FileResponse
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from core.observability import get_logger

log = get_logger(__name__)

MIN_PRECOMPRESS_BYTES = 1024
DEFAULT_GZIP_LEVEL = 9
DEFAULT_BROTLI_QUALITY = 6
COMPRESSIBLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".css",
        ".html",
        ".js",
        ".json",
        ".map",
        ".md",
        ".mjs",
        ".svg",
        ".txt",
        ".xml",
    }
)
_MEDIA_TYPE_OVERRIDES: dict[str, str] = {
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".md": "text/markdown; charset=utf-8",
    ".svg": "image/svg+xml",
    ".html": "text/html; charset=utf-8",
}
_SIDECAR_SUFFIX_FOR_ENCODING: dict[str, str] = {
    "br": ".br",
    "gzip": ".gz",
}
_ENCODING_PRIORITY: tuple[str, ...] = ("br", "gzip")
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _load_brotli() -> Any | None:
    for mod_name in ("brotli", "brotlicffi"):
        try:
            return __import__(mod_name)
        except ImportError:
            continue
    return None


def has_brotli() -> bool:
    """Return True when an optional Brotli encoder package is available."""
    return _load_brotli() is not None


def _is_plain_regular_file(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or (getattr(info, "st_file_attributes", 0) & _REPARSE):
        return None
    return info


def _is_plain_directory(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & _REPARSE)


def guess_media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _MEDIA_TYPE_OVERRIDES:
        return _MEDIA_TYPE_OVERRIDES[suffix]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def parse_accept_encoding(header_value: str | None) -> dict[str, float]:
    """Parse an HTTP `Accept-Encoding` header into `{encoding: qvalue}` weights."""
    if not header_value:
        return {}
    weights: dict[str, float] = {}
    for raw_part in str(header_value).split(","):
        part = raw_part.strip()
        if not part:
            continue
        segments = [seg.strip() for seg in part.split(";")]
        encoding = segments[0].lower()
        if not encoding:
            continue
        if encoding == "x-gzip":
            encoding = "gzip"
        q_val = 1.0
        for param in segments[1:]:
            if param.lower().startswith("q="):
                try:
                    parsed = float(param[2:].strip())
                    q_val = max(0.0, min(1.0, parsed))
                except ValueError:
                    q_val = 0.0
                break
        existing = weights.get(encoding)
        if existing is None or q_val > existing:
            weights[encoding] = q_val
    return weights


def negotiate_encoding(
    accept_encoding: str | None,
    available: Sequence[str] = _ENCODING_PRIORITY,
) -> str | None:
    """Choose the best supported encoding (`br` preferred over `gzip` on equal q-value)."""
    weights = parse_accept_encoding(accept_encoding)
    if not weights:
        return None
    wildcard_q = weights.get("*", 0.0)
    best_encoding: str | None = None
    best_q = 0.0
    for enc in available:
        enc_lower = enc.lower()
        if enc_lower in weights:
            q = weights[enc_lower]
        else:
            q = wildcard_q
        if q <= 0.0:
            continue
        if q > best_q:
            best_q = q
            best_encoding = enc_lower
    return best_encoding


def _atomic_write_sidecar(target: Path, payload: bytes, *, source_mtime_ns: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.chmod(tmp_path, 0o644)
        # Ensure sidecar mtime >= source mtime so freshness check always passes.
        now_ns = max(source_mtime_ns, time_ns_now())
        os.utime(tmp_path, ns=(now_ns, now_ns))
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def time_ns_now() -> int:
    import time

    return time.time_ns()


@dataclass(frozen=True)
class PrecompressFileResult:
    """Outcome of pre-compressing one static asset file."""

    source: str
    skipped: bool
    reason: str | None
    original_bytes: int
    gz_path: str | None = None
    gz_bytes: int | None = None
    br_path: str | None = None
    br_bytes: int | None = None


@dataclass(frozen=True)
class PrecompressSummary:
    """Aggregated statistics for pre-compressing a directory of static assets."""

    source_dir: str
    output_dir: str
    brotli_available: bool
    files_scanned: int
    files_compressed: int
    gz_written: int
    br_written: int
    bytes_original: int
    bytes_gz: int
    bytes_br: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_dir": self.source_dir,
            "output_dir": self.output_dir,
            "brotli_available": self.brotli_available,
            "files_scanned": self.files_scanned,
            "files_compressed": self.files_compressed,
            "gz_written": self.gz_written,
            "br_written": self.br_written,
            "bytes_original": self.bytes_original,
            "bytes_gz": self.bytes_gz,
            "bytes_br": self.bytes_br,
        }


def _sidecar_path(
    asset_path: Path,
    encoding: str,
    *,
    source_root: Path | None = None,
    sidecar_root: Path | None = None,
) -> Path | None:
    suffix = _SIDECAR_SUFFIX_FOR_ENCODING.get(encoding)
    if suffix is None:
        return None
    if sidecar_root is None:
        return Path(f"{asset_path}{suffix}")
    if source_root is None:
        return None
    try:
        rel = asset_path.resolve().relative_to(source_root.resolve())
    except ValueError:
        return None
    return sidecar_root / f"{rel.as_posix()}{suffix}"


def precompress_file(
    source: Path,
    *,
    output_dir: Path | None = None,
    base_root: Path | None = None,
    min_bytes: int = MIN_PRECOMPRESS_BYTES,
    gzip_level: int = DEFAULT_GZIP_LEVEL,
    enable_brotli: bool = True,
) -> PrecompressFileResult:
    """Generate deterministic `.gz` (and optional `.br`) sidecars for one regular asset file."""
    info = _is_plain_regular_file(source)
    if info is None:
        return PrecompressFileResult(str(source), True, "not_regular_file", 0)
    if source.suffix.lower() not in COMPRESSIBLE_EXTENSIONS:
        return PrecompressFileResult(str(source), True, "extension_excluded", info.st_size)
    if info.st_size < min_bytes:
        return PrecompressFileResult(str(source), True, "below_min_bytes", info.st_size)

    raw = source.read_bytes()
    orig_len = len(raw)
    if orig_len < min_bytes:
        return PrecompressFileResult(str(source), True, "below_min_bytes", orig_len)

    if output_dir is not None:
        root = base_root or source.parent
        rel = source.resolve().relative_to(root.resolve())
        dest_base = output_dir / rel
    else:
        dest_base = source

    gz_target = Path(f"{dest_base}.gz")
    gz_bytes = gzip.compress(raw, compresslevel=gzip_level, mtime=0)
    gz_written_path: str | None = None
    gz_written_len: int | None = None
    if len(gz_bytes) < orig_len:
        _atomic_write_sidecar(gz_target, gz_bytes, source_mtime_ns=info.st_mtime_ns)
        gz_written_path = str(gz_target)
        gz_written_len = len(gz_bytes)

    br_written_path: str | None = None
    br_written_len: int | None = None
    brotli_mod = _load_brotli() if enable_brotli else None
    if brotli_mod is not None:
        br_bytes = brotli_mod.compress(raw, quality=DEFAULT_BROTLI_QUALITY)
        if len(br_bytes) < orig_len:
            br_target = Path(f"{dest_base}.br")
            _atomic_write_sidecar(br_target, br_bytes, source_mtime_ns=info.st_mtime_ns)
            br_written_path = str(br_target)
            br_written_len = len(br_bytes)

    compressed_any = (gz_written_path is not None) or (br_written_path is not None)
    return PrecompressFileResult(
        source=str(source),
        skipped=not compressed_any,
        reason=None if compressed_any else "not_smaller",
        original_bytes=orig_len,
        gz_path=gz_written_path,
        gz_bytes=gz_written_len,
        br_path=br_written_path,
        br_bytes=br_written_len,
    )


def precompress_directory(
    source_dir: Path | str,
    *,
    output_dir: Path | str | None = None,
    min_bytes: int = MIN_PRECOMPRESS_BYTES,
    gzip_level: int = DEFAULT_GZIP_LEVEL,
    enable_brotli: bool = True,
) -> PrecompressSummary:
    """Walk `source_dir` without following symlinks and pre-compress eligible static assets."""
    src = Path(source_dir)
    if not _is_plain_directory(src):
        raise ValueError(f"precompress_source_dir_invalid:{src}")
    out = Path(output_dir) if output_dir is not None else None
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)

    files_scanned = 0
    files_compressed = 0
    gz_written = 0
    br_written = 0
    bytes_original = 0
    bytes_gz = 0
    bytes_br = 0

    for root, dirs, files in os.walk(src, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted(d for d in dirs if _is_plain_directory(root_path / d))
        for filename in sorted(files):
            if filename.endswith((".gz", ".br", ".tmp")):
                continue
            candidate = root_path / filename
            files_scanned += 1
            res = precompress_file(
                candidate,
                output_dir=out,
                base_root=src,
                min_bytes=min_bytes,
                gzip_level=gzip_level,
                enable_brotli=enable_brotli,
            )
            if not res.skipped:
                files_compressed += 1
                bytes_original += res.original_bytes
                if res.gz_bytes is not None:
                    gz_written += 1
                    bytes_gz += res.gz_bytes
                if res.br_bytes is not None:
                    br_written += 1
                    bytes_br += res.br_bytes

    summary = PrecompressSummary(
        source_dir=str(src),
        output_dir=str(out or src),
        brotli_available=bool(enable_brotli and has_brotli()),
        files_scanned=files_scanned,
        files_compressed=files_compressed,
        gz_written=gz_written,
        br_written=br_written,
        bytes_original=bytes_original,
        bytes_gz=bytes_gz,
        bytes_br=bytes_br,
    )
    log.info(
        "static_assets_precompressed",
        source_dir=summary.source_dir,
        output_dir=summary.output_dir,
        files_compressed=summary.files_compressed,
        gz_written=summary.gz_written,
        br_written=summary.br_written,
    )
    return summary


@dataclass(frozen=True)
class PrecompressedResolution:
    """Resolved file path and negotiated encoding for zero-CPU static serving."""

    path: Path
    encoding: str | None
    media_type: str
    original_size: int
    served_size: int

    @property
    def is_precompressed(self) -> bool:
        return self.encoding is not None


def resolve_precompressed_asset(
    asset_path: Path,
    accept_encoding: str | None,
    *,
    source_root: Path | None = None,
    sidecar_root: Path | None = None,
    media_type: str | None = None,
) -> PrecompressedResolution:
    """Return a fresh `.br`/`.gz` sidecar matching `Accept-Encoding`, or the original file."""
    orig_stat = _is_plain_regular_file(asset_path)
    if orig_stat is None:
        raise FileNotFoundError(f"static_asset_not_found:{asset_path}")

    resolved_media = media_type or guess_media_type(asset_path)
    available: list[tuple[str, Path, os.stat_result]] = []
    for enc in _ENCODING_PRIORITY:
        candidate = _sidecar_path(
            asset_path,
            enc,
            source_root=source_root,
            sidecar_root=sidecar_root,
        )
        if candidate is None:
            continue
        side_stat = _is_plain_regular_file(candidate)
        if side_stat is None or side_stat.st_size <= 0:
            continue
        # Reject stale sidecars whose mtime predates the uncompressed asset.
        if side_stat.st_mtime_ns < orig_stat.st_mtime_ns:
            continue
        available.append((enc, candidate, side_stat))

    chosen_enc = negotiate_encoding(accept_encoding, [item[0] for item in available])
    if chosen_enc is not None:
        for enc, candidate, side_stat in available:
            if enc == chosen_enc:
                return PrecompressedResolution(
                    path=candidate,
                    encoding=enc,
                    media_type=resolved_media,
                    original_size=orig_stat.st_size,
                    served_size=side_stat.st_size,
                )

    return PrecompressedResolution(
        path=asset_path,
        encoding=None,
        media_type=resolved_media,
        original_size=orig_stat.st_size,
        served_size=orig_stat.st_size,
    )


def _merge_vary_header(headers: dict[str, str], token: str = "Accept-Encoding") -> None:
    existing_key = next((k for k in headers if k.lower() == "vary"), None)
    if existing_key is None:
        headers["Vary"] = token
        return
    parts = [p.strip() for p in headers[existing_key].split(",") if p.strip()]
    if not any(p.lower() == token.lower() for p in parts):
        parts.append(token)
        headers[existing_key] = ", ".join(parts)


def build_precompressed_file_response(
    asset_path: Path,
    accept_encoding: str | None,
    *,
    media_type: str | None = None,
    headers: Mapping[str, str] | None = None,
    source_root: Path | None = None,
    sidecar_root: Path | None = None,
) -> FileResponse:
    """Build a `FileResponse` that serves pre-compressed `.br`/`.gz` bytes with zero CPU."""
    resolved = resolve_precompressed_asset(
        asset_path,
        accept_encoding,
        source_root=source_root,
        sidecar_root=sidecar_root,
        media_type=media_type,
    )
    response_headers = dict(headers) if headers else {}
    _merge_vary_header(response_headers, "Accept-Encoding")
    if resolved.encoding is not None:
        response_headers["Content-Encoding"] = resolved.encoding
    return FileResponse(
        resolved.path,
        media_type=resolved.media_type,
        headers=response_headers,
    )


class PrecompressedStaticFiles(StaticFiles):
    """Starlette `StaticFiles` subclass serving pre-compressed `.br`/`.gz` sidecars zero-CPU."""

    def __init__(
        self,
        *,
        directory: str | os.PathLike[str] | None = None,
        sidecar_root: str | os.PathLike[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(directory=directory, **kwargs)
        self._source_root = Path(directory).resolve() if directory is not None else None
        self._sidecar_root = Path(sidecar_root).resolve() if sidecar_root is not None else None

    async def get_response(self, path: str, scope: Scope) -> Response:
        method = str(scope.get("method", "GET")).upper()
        if method in {"GET", "HEAD"} and self._source_root is not None:
            full_path, stat_result = self.lookup_path(path)
            if stat_result is not None and stat.S_ISREG(stat_result.st_mode):
                asset_path = Path(full_path)
                req_headers = Headers(scope=scope)
                accept_encoding = req_headers.get("accept-encoding")
                try:
                    resolved = resolve_precompressed_asset(
                        asset_path,
                        accept_encoding,
                        source_root=self._source_root,
                        sidecar_root=self._sidecar_root,
                    )
                except FileNotFoundError:
                    resolved = None
                if resolved is not None and resolved.is_precompressed:
                    side_stat = resolved.path.stat()
                    response = FileResponse(
                        resolved.path,
                        stat_result=side_stat,
                        media_type=resolved.media_type,
                    )
                    response.headers["Content-Encoding"] = resolved.encoding or ""
                    vary = response.headers.get("vary")
                    if not vary:
                        response.headers["Vary"] = "Accept-Encoding"
                    elif "accept-encoding" not in vary.lower():
                        response.headers["Vary"] = f"{vary}, Accept-Encoding"
                    if self.is_not_modified(response.headers, req_headers):
                        return Response(status_code=304, headers=response.headers)
                    return response
        return await super().get_response(path, scope)


__all__ = [
    "COMPRESSIBLE_EXTENSIONS",
    "DEFAULT_BROTLI_QUALITY",
    "DEFAULT_GZIP_LEVEL",
    "MIN_PRECOMPRESS_BYTES",
    "PrecompressFileResult",
    "PrecompressSummary",
    "PrecompressedResolution",
    "PrecompressedStaticFiles",
    "build_precompressed_file_response",
    "guess_media_type",
    "has_brotli",
    "negotiate_encoding",
    "parse_accept_encoding",
    "precompress_directory",
    "precompress_file",
    "resolve_precompressed_asset",
]
