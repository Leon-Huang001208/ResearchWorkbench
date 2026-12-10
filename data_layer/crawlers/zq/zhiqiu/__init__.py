"""知丘 (www.kanzhiqiu.com) 核心客户端、流量治理与多账号池模块。"""

from .anti_scrape import AntiScrapeConfig, AntiScrapeManager, BrowserProfile, HumanSchedulePolicy
from .client import ZhiQiuClient
from .ejection_detector import AccountEjectionDetector, DetectionConfig
from .exceptions import (
    ZhiQiuAuthError,
    ZhiQiuCaptchaError,
    ZhiQiuError,
    ZhiQiuNetworkError,
    ZhiQiuPdfError,
    ZhiQiuQuietHoursError,
    ZhiQiuRateLimitError,
    ZhiQiuSchemaError,
    ZhiQiuSessionExpiredError,
)
from .facade import ZhiQiuCrawler
from .pdf_utils import PDFMetadata, extract_pdf_text, verify_pdf_bytes
from .pool import ZhiQiuAccountPool
from .processor import ReportProcessor
from .utils import rsa_encrypt

__all__ = [
    "AccountEjectionDetector",
    "AntiScrapeConfig",
    "AntiScrapeManager",
    "BrowserProfile",
    "DetectionConfig",
    "HumanSchedulePolicy",
    "PDFMetadata",
    "ReportProcessor",
    "ZhiQiuAccountPool",
    "ZhiQiuAuthError",
    "ZhiQiuCaptchaError",
    "ZhiQiuClient",
    "ZhiQiuCrawler",
    "ZhiQiuError",
    "ZhiQiuNetworkError",
    "ZhiQiuPdfError",
    "ZhiQiuQuietHoursError",
    "ZhiQiuRateLimitError",
    "ZhiQiuSchemaError",
    "ZhiQiuSessionExpiredError",
    "extract_pdf_text",
    "rsa_encrypt",
    "verify_pdf_bytes",
]
