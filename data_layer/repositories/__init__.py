"""Active legacy repository facade (retained only for ZhiQiu & FinGPT cutover shims)."""

from .base import BaseRepository
from .pdf_artifact_repository import (
    add_conversion,
    add_pdf_artifact,
    get_conversion_stats,
    get_pdf_by_doc_id,
    get_pdf_by_hash,
    get_pdf_by_id,
    get_pdfs_by_source,
    get_pending_conversions,
    update_conversion_status,
)

__all__ = [
    "BaseRepository",
    "add_conversion",
    "add_pdf_artifact",
    "get_conversion_stats",
    "get_pdf_by_doc_id",
    "get_pdf_by_hash",
    "get_pdf_by_id",
    "get_pdfs_by_source",
    "get_pending_conversions",
    "update_conversion_status",
]
