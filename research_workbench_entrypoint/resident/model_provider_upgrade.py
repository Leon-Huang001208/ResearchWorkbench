"""Explicit, exact-scope Native product upgrades; automatic policy is unchanged."""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import http.client
import io
import json
import logging
import os
import plistlib
import re
import signal
import socket
import sqlite3
import stat
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from contextlib import ExitStack, closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from . import controller as c
from . import gateway_upgrade as g
from .admission import MaintenanceBusy, file_lock
from .evidence import GitHubEvidence, UpdateBlocked, read_json
from .gateway_fence import BirthFence
from .maintenance_evidence import ReviewedGitHubEvidence

log = logging.getLogger(__name__)
PREVIOUS = "5df8e17e04f1b588f7e742423d81fb8e0ba34cb2"
# PR165 model backend plus already merged PR166 login presentation only.
PAYLOAD = "0d73c0348094f11c3440d8f6893c7a6896a8dbc8"
# PR168's reviewed navigation; all other product files retain PAYLOAD's identity.
NAVIGATION_PAYLOAD = "4e8be6ac7405733755e4a00be10898504e71710a"
NAVIGATION_FILES = frozenset(
    f"app/research_web/ui/{name}.mjs" for name in ("app", "core", "intel", "shell", "workbench")
)
MODULE = "research_workbench_entrypoint/resident/model_provider_upgrade.py"
WORKFLOW = ".github/workflows/research-web-checks.yml"
CONSTRAINTS = ".agents/project-constraints.json"
TEST = "tests/research_web/test_model_provider_upgrade.py"
ENTRY = "from resident.model_provider_upgrade import main\nraise SystemExit(main())\n"
MODE = "reviewed-model-providers-v1"
ASSET_MODE = "reviewed-asset-observation-v1"
ASSET_PREVIOUS = "c68814db170900688d6a799a241efc098eb83f32"
ASSET_PAYLOAD = "54d4c8f9421c568de853a2f93263a2bfcd53422c"
ASSET_V2_MODE = "reviewed-asset-observation-v2"
ASSET_V2_PREVIOUS = "9bc12355c3b80e4e4459f4c250e13fc2634ed23d"
ASSET_V2_PAYLOAD = "93d62be64084a5c92541a4a008216c0b3f56c2f1"
# PR177's reviewed Wind workspace; resident identity is the completed v2 deployment.
ASSET_V3_MODE = "reviewed-asset-observation-v3"
ASSET_V3_PREVIOUS = "5495e64c0be08c9db58e336705db90584f8ba8b5"
ASSET_V3_PAYLOAD = "a0ff3ae2e2ab92bad10ba8547e45027687ec7cc1"
# PR180's reviewed startup-preservation fix; the resident retains its v2 identity.
ASSET_V4_MODE = "reviewed-asset-observation-v4"
ASSET_V4_PREVIOUS = "5495e64c0be08c9db58e336705db90584f8ba8b5"
ASSET_V4_PAYLOAD = "9b436613aad9136f4959c992c89dd72fc7354ed5"
# PR188 includes PR185 assets plus the explicitly authorized DataHub combination.
ASSET_V5_MODE = "reviewed-asset-observation-v5"
ASSET_V5_PREVIOUS = "51f09fa783694aae5234905933948394ca167dcc"
ASSET_V5_PAYLOAD = "88ef3817680ac822e2d7c819db845de4b7275173"
ASSET_V5_WEB_LOCK_SHA256 = "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
# PR197 is the merged compact workspace, verified turnover chips and magnitude display.
ASSET_V6_MODE = "reviewed-asset-observation-v6"
ASSET_V6_PREVIOUS = "c1a260fa1d8dcf013426aca938d7e46a98aaee28"
ASSET_V6_PAYLOAD = "eac6806822294d75da990c751d88ec156a417f62"
ASSET_V6_WEB_LOCK_SHA256 = "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
ASSET_V6_EVIDENCE_SHA256 = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
# Fixed merged asset-panel product; retain all earlier recovery identities.
ASSET_V7_MODE = "reviewed-asset-observation-v7"
ASSET_V7_PREVIOUS = "c4e953c4386c615cde89ad2d014d60c6e2959303"
ASSET_V7_PAYLOAD = "3a62ca1a3bff0927db681322a1ff028f08cf03cd"
ASSET_V7_WEB_LOCK_SHA256 = "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
ASSET_V7_EVIDENCE_SHA256 = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
# PR216/217/219 combined product; retain previous recovery identities.
ASSET_V8_MODE = "reviewed-asset-observation-v8"
ASSET_V8_PREVIOUS = "b438447071d08eec38902b2a50610644283885f9"
ASSET_V8_PAYLOAD = "dee0cce4dbc65782dba2c720f33ada683457d72a"
ASSET_V8_WEB_LOCK_SHA256 = ASSET_V7_WEB_LOCK_SHA256
ASSET_V8_EVIDENCE_SHA256 = ASSET_V7_EVIDENCE_SHA256

# V9 admits the reviewed bounded CI reader; V1-V8 evidence identities stay frozen.
ASSET_V9_MODE = "reviewed-asset-observation-v9"
ASSET_V9_PREVIOUS = ASSET_V8_PREVIOUS
ASSET_V9_PAYLOAD = "b500fcbe9b95632667a6194e519f7e8a743c4221"
ASSET_V9_WEB_LOCK_SHA256 = ASSET_V8_WEB_LOCK_SHA256
ASSET_V9_EVIDENCE_SHA256 = "193f4fcc7e27ab1fd9fd87c4d30a0ca200476fe74c6cc4c6c7dad6bb8ce63988"
# PR179's merged market product, starting at the completed v4 resident deployment.
MARKET_MODE = "reviewed-market-overview-v1"
MARKET_PREVIOUS = "4d2e3c408663b64be9e58b03213f4ca8f1152733"
MARKET_PAYLOAD = "5de7e5f2db95b8b501905af9cfdc30e8fe84db0b"
MARKET_GATEWAY = "research_workbench_entrypoint/resident/gateway_upgrade.py"
MARKET_GATEWAY_SHA256 = "a5ebfaee0211403fd12083c61b6eafd6a4e08915af1c3c9c95b34fb4bed7c166"
# Freeze a reviewed product checkpoint; final target still needs merged exact-tree CI.
MARKET_GAPS_MODE = "reviewed-market-gaps-v1"
MARKET_GAPS_PREVIOUS = "99d3ee34977c47189a5638207c109a555f52a687"
MARKET_GAPS_PAYLOAD = "9faeeca3003a912ca75799fb27b635ba1bb87a1a"
MARKET_HISTORY_MODE = "reviewed-market-history-v1"
MARKET_HISTORY_PREVIOUS = "51f09fa783694aae5234905933948394ca167dcc"
MARKET_HISTORY_PAYLOAD = "4f0a248fc87249d41e1c3f75f700c17c8351ad95"
MARKET_HISTORY_WEB_LOCK_SHA256 = "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
# Full terminal and current asset/DataHub checkpoint; no automatic-policy expansion.
MARKET_TERMINAL_MODE = "reviewed-market-terminal-v1"
MARKET_TERMINAL_PREVIOUS = "0e0022ac792eba88fba0f233524f5c8d66024569"
MARKET_TERMINAL_PAYLOAD = "ca20293b8244bb0644bf2039ddd96ee452a27b0b"
MARKET_TERMINAL_WEB_LOCK_SHA256 = "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
MARKET_TERMINAL_EVIDENCE_SHA256 = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
# User-authorized PR223/224 combination: terminal edit and DataHub source fixes.
MARKET_PREVIEW_MODE = "reviewed-market-preview-v1"
MARKET_PREVIEW_PREVIOUS = "36fd990ceed88d2fc595443926105c4b2601fbf6"
MARKET_PREVIEW_PAYLOAD = "e56d9718e12c2252128a6690ca202c7ae21f341e"
MARKET_PREVIEW_WEB_LOCK_SHA256 = ASSET_V9_WEB_LOCK_SHA256
MARKET_PREVIEW_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
# User-approved PR233/235/237/236 product, from the verified b800 resident.
MARKET_BREADTH_MODE = "reviewed-market-breadth-v1"
MARKET_BREADTH_PREVIOUS = "b800e50366d1a0868372bbf173822976066c143f"
MARKET_BREADTH_PAYLOAD = "4c72ed4349c087cf0b7d037d7133b84201a76d5f"
MARKET_BREADTH_WEB_LOCK_SHA256 = ASSET_V9_WEB_LOCK_SHA256
MARKET_BREADTH_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
# Fixed event timeline/calendar/score product; never an abort/retirement profile.
UNIFIED_NAVIGATION_MODE = "reviewed-unified-navigation-v1"
UNIFIED_NAVIGATION_PREVIOUS = "5ffecb5219d46a5d3e4148a4ddb630f23a09ab3b"
UNIFIED_NAVIGATION_PAYLOAD = "b192dd1a7d71080a1a4d83ade02102a15cd9f365"
UNIFIED_NAVIGATION_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
EVENT_MODE = "reviewed-event-research-v1"
EVENT_PREVIOUS = "db2ae9a48ceca365852072e622aa6627aa7d0b83"
EVENT_FEATURE = "a398a29429a1c0bdddd34ce50bc336fd6e20f2ee"
EVENT_BASE = "60416994f88eeead8a3891dbe9a7dfd617c566fc"
EVENT_MCP_BASE = "58ad352eeb925805ff00f46139a073fda15163d3"
EVENT_MAIN_BASE = "54610625d4f736cd807fdd50eaf2e1f22a557ae5"
EVENT_PAYLOAD = "32b21c4e892da4bf4b05518296ce72fe7d6b52bc"
EVENT_WEB_LOCK_SHA256 = ASSET_V9_WEB_LOCK_SHA256
EVENT_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
# Authorized market dashboard from the observed resident; old event identity stays sealed.
MARKET_LIVE_MODE = "reviewed-market-overview-live-v1"
MARKET_LIVE_PREVIOUS = "5ffecb5219d46a5d3e4148a4ddb630f23a09ab3b"
MARKET_LIVE_PAYLOAD = "a2ee934f026d9f174d948a2f748213d0d5021f5b"
MARKET_LIVE_WEB_LOCK_SHA256 = EVENT_WEB_LOCK_SHA256
MARKET_LIVE_EVIDENCE_SHA256 = EVENT_EVIDENCE_SHA256
# The manual event intent fix is a separate sealed successor from the accepted a76 resident.
MARKET_LIVE_V2_MODE = "reviewed-market-overview-live-v2"
MARKET_LIVE_V2_PREVIOUS = "a76ecfdfb1b1b7a35c508d15ccf16222ed20423c"
MARKET_LIVE_V2_PAYLOAD = "cd09e2af70544abc4270c676b58e7f8cc2651773"
MARKET_LIVE_V2_WEB_LOCK_SHA256 = MARKET_LIVE_WEB_LOCK_SHA256
MARKET_LIVE_V2_EVIDENCE_SHA256 = MARKET_LIVE_EVIDENCE_SHA256
MARKET_LIVE_V2_GIT_SWITCH_TIMEOUT = 120
# This successor preserves the last accepted market runtime and all historical profiles.
MARKET_DAILY_MODE = "reviewed-market-daily-v1"
MARKET_DAILY_PREVIOUS = "37051f8fb9a5680082923f845444d4bc59cff33a"
MARKET_DAILY_PAYLOAD = "00690f0e4f8678f64aba20eb4991a3f232897664"
RESEARCH_BOT_MODE = "reviewed-research-bot-v1"
RESEARCH_BOT_PREVIOUS = "1315d11a5b82be563b6031593a3bfa5e6e092acd"
RESEARCH_BOT_PAYLOAD = "88bec0ec04cbe2eb6979e6ebde695b992ed27336"
RESEARCH_BOT_V2_MODE = "reviewed-research-bot-v2"
RESEARCH_BOT_V2_PREVIOUS = "0ca0f4c01fa6a027f2759814eea9624ba8c79807"
RESEARCH_BOT_V2_PAYLOAD = "fcc3e8990738d42bcc7a84d1c1ade36c4a05f784"
STORAGE_IDENTITY_MODE = "reviewed-resident-storage-identity-v1"
STORAGE_IDENTITY_PREVIOUS = "0ca0f4c01fa6a027f2759814eea9624ba8c79807"
STORAGE_IDENTITY_PAYLOAD = "00d8f68d0f8a61b1ed39bd01ebe40b2d09ef60b7"
STORAGE_IDENTITY_PUBLISHED_PRODUCT = "1e2d0b2a971daba2e5f1f2897e937dbc4ae7f66f"
STRATEGY_VALIDATION_MODE = "reviewed-strategy-validation-v1"
STRATEGY_VALIDATION_PREVIOUS = "3be8a17b48ca5c57a71837bdc806efaf386a68b8"
STRATEGY_VALIDATION_PAYLOAD = "4983949df4aac654dd95415be1d5d6a654170ff5"
LOCAL_KNOWLEDGE_MODE = "reviewed-local-knowledge-v1"
LOCAL_KNOWLEDGE_PREVIOUS = "33b3044dd68197106c5018e31482762cb1e02ea1"
LOCAL_KNOWLEDGE_PAYLOAD = "1df9843f51c9dd90946e6d31969b4cca89eff26b"
LOCAL_KNOWLEDGE_ORIGIN = "https://mac-mini.tail947973.ts.net:9443"
# The reviewed installer only adds the isolated QA asset build. Executor
# selection remains bound to each entrypoint's preserved alphadesk_qa setting.
LOCAL_KNOWLEDGE_SETUP_BLOBS = (
    "b581d5577b2fedd67c75a1b32b7fe927344e4a35",
    "5a1ed5fa1188ac5f1e5d0168a34695d9cf4f9ddb",
)
ATTACHED_MCP_PRESERVATION_MODES = frozenset(
    {
        RESEARCH_BOT_MODE,
        RESEARCH_BOT_V2_MODE,
        STORAGE_IDENTITY_MODE,
        STRATEGY_VALIDATION_MODE,
        LOCAL_KNOWLEDGE_MODE,
    }
)
LOCAL_KNOWLEDGE_OPERATOR_DOCS = frozenset(
    {
        ".ai/reports/2026-11-20-rwb-local-knowledge-native.md",
        ".ai/reports/2026-11-21-rwb-local-knowledge-routefix.md",
        "docs/research-web-gateway-upgrade.md",
        "docs/research-web-installation.md",
        "docs/research-web-docker.md",
        "docs/research-web-platform-support.md",
        "docs/research-web-source-migration.md",
        "docs/research-web-ai-news.md",
        "docs/research-web-etf-weekly-production.md",
        "docs/actions-budget.md",
        "docs/ARCHITECTURE.md",
        "docs/architecture/research-web/01-system.md",
        "docs/architecture/research-web/02-research-runtime.md",
        "docs/architecture/research-web/03-data-files.md",
        "docs/architecture/research-web/04-api.md",
        "docs/architecture/research-web/05-security-validation.md",
        "docs/architecture/research-web/architecture-map.json",
        "docs/architecture/research-web/readme-review.json",
        "docs/generated/py_file_index.md",
        "outputs/research-web-architecture/api-atlas.html",
        "outputs/research-web-architecture/index.html",
    }
)
STORAGE_IDENTITY_OPERATOR_DOCS = frozenset(
    {
        ".ai/reports/2026-11-15-resident-boot-durability.md",
        "docs/AGENT_WORKFLOW.md",
        "docs/actions-budget.md",
        "docs/architecture/research-web/readme-review.json",
        "docs/generated/py_file_index.md",
        "docs/research-web-gateway-upgrade.md",
        "docs/research-web-installation.md",
    }
)
STRATEGY_VALIDATION_OPERATOR_DOCS = frozenset(
    {
        ".ai/reports/2026-11-16-strategy-validation-native.md",
        "docs/AGENT_WORKFLOW.md",
        "docs/actions-budget.md",
        "docs/architecture/research-web/01-system.md",
        "docs/architecture/research-web/02-research-runtime.md",
        "docs/architecture/research-web/03-data-files.md",
        "docs/architecture/research-web/04-api.md",
        "docs/architecture/research-web/05-security-validation.md",
        "docs/architecture/research-web/readme-review.json",
        "docs/generated/py_file_index.md",
        "docs/research-web-ai-news.md",
        "docs/research-web-docker.md",
        "docs/research-web-etf-weekly-production.md",
        "docs/research-web-gateway-upgrade.md",
        "docs/research-web-installation.md",
        "docs/research-web-platform-support.md",
        "docs/research-web-source-migration.md",
    }
)
EVENT_SAFETY_MODES = frozenset(
    {EVENT_MODE, UNIFIED_NAVIGATION_MODE, MARKET_LIVE_MODE, MARKET_LIVE_V2_MODE, MARKET_DAILY_MODE}
)
EVENT_PRESERVATION_MODES = EVENT_SAFETY_MODES
MCP_DISABLED_ROLLBACK_MODES = frozenset(
    {UNIFIED_NAVIGATION_MODE, MARKET_LIVE_MODE, MARKET_LIVE_V2_MODE, MARKET_DAILY_MODE}
)
# PR198's merged Excel-first weekly product; previous is the registered resident.
# This source profile does not authorize a resident switch or arbitrary runtime SHAs.
ETF_WEEKLY_MODE = "reviewed-etf-weekly-v1"
ETF_WEEKLY_PREVIOUS = "5343e18d9f203a87f2d958218e4288afa527711f"
ETF_WEEKLY_PAYLOAD = "988046d23f9951f889a3b9d02e355ed59fd6aa65"
DISCOVERY_MODE = "reviewed-discovery-v1"
DISCOVERY_PREVIOUS = "5343e18d9f203a87f2d958218e4288afa527711f"
# Explicitly authorized combination: discovery, ETF configuration and dossiers.
DISCOVERY_PAYLOAD = "1780064b712afb61ff18f2f1811650fc31fd3038"
# PR209 combined product includes dossier preservation; deployment needs new authorization.
ETF_WEEKLY_V2_MODE = "reviewed-etf-weekly-v2"
ETF_WEEKLY_V2_PREVIOUS = "5343e18d9f203a87f2d958218e4288afa527711f"
ETF_WEEKLY_V2_PAYLOAD = "56709a8dbb6e01d2ab17b64533319e199ebef86f"
# This PR freezes the full historical product before appending its operator.
ETF_HISTORICAL_MODE = "reviewed-etf-historical-v1"
ETF_HISTORICAL_PREVIOUS = "b438447071d08eec38902b2a50610644283885f9"
ETF_HISTORICAL_PAYLOAD = "bb4d2e657872ecb24df5bb0e89f571b4600b84d1"
# Full reviewed product ancestor; no runtime-selected identity is accepted.
ETF_WEEKLY_ADMISSION_MODE = "reviewed-etf-weekly-admission-v1"
ETF_WEEKLY_ADMISSION_PREVIOUS = "36fd990ceed88d2fc595443926105c4b2601fbf6"
ETF_WEEKLY_ADMISSION_PAYLOAD = "bacb423cea203ba0469b5c7f21bfd581408b03ef"
ETF_WEEKLY_ADMISSION_WEB_LOCK_SHA256 = ASSET_V9_WEB_LOCK_SHA256
ETF_WEEKLY_ADMISSION_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
ETF_WEEKLY_ADMISSION_V2_MODE = "reviewed-etf-weekly-admission-v2"
ETF_WEEKLY_ADMISSION_V2_PREVIOUS = "36fd990ceed88d2fc595443926105c4b2601fbf6"
ETF_WEEKLY_ADMISSION_V2_PAYLOAD = "d0e83e438e42e74f606bbd6645ad326db6c5b8a2"
ETF_WEEKLY_ADMISSION_V2_WEB_LOCK_SHA256 = ASSET_V9_WEB_LOCK_SHA256
ETF_WEEKLY_ADMISSION_V2_EVIDENCE_SHA256 = ASSET_V9_EVIDENCE_SHA256
WEEKLY_ACTION_SHA256 = "7cbd0ba4d25c496fe6367c59e2487659e878de0b8b86de5d4b4ac014157ec5af"
WEEKLY_OPERATION_ID = "etf-legacy-monitoring-20261024"
# Historical family name: all these profiles require full business-index preservation.
# Fixed merged dossiers product; retain the registered resident recovery identity.
DOSSIERS_MODE = "reviewed-research-dossiers-v1"
DOSSIERS_PREVIOUS = "5343e18d9f203a87f2d958218e4288afa527711f"
DOSSIERS_PAYLOAD = "1780064b712afb61ff18f2f1811650fc31fd3038"
FINGPT_MODE = "reviewed-fingpt-alphadesk-v1"
FINGPT_PREVIOUS = "33b3044dd68197106c5018e31482762cb1e02ea1"
FINGPT_PAYLOAD = "1be11cf89adecce37f415ef031fc4cb38c7eb4d7"
REVIEWED_MODE = "reviewed-full-upgrade-v1"
ASSET_MODES = frozenset(
    (
        ASSET_MODE,
        ASSET_V2_MODE,
        ASSET_V3_MODE,
        ASSET_V4_MODE,
        ASSET_V5_MODE,
        ASSET_V6_MODE,
        ASSET_V7_MODE,
        ASSET_V8_MODE,
        ASSET_V9_MODE,
        MARKET_MODE,
        MARKET_GAPS_MODE,
        MARKET_HISTORY_MODE,
        MARKET_TERMINAL_MODE,
        MARKET_PREVIEW_MODE,
        MARKET_BREADTH_MODE,
        EVENT_MODE,
        MARKET_LIVE_MODE,
        MARKET_LIVE_V2_MODE,
        MARKET_DAILY_MODE,
        *ATTACHED_MCP_PRESERVATION_MODES,
        UNIFIED_NAVIGATION_MODE,
        ETF_WEEKLY_MODE,
        DOSSIERS_MODE,
        DISCOVERY_MODE,
        FINGPT_MODE,
        ETF_WEEKLY_V2_MODE,
        ETF_HISTORICAL_MODE,
        ETF_WEEKLY_ADMISSION_MODE,
        ETF_WEEKLY_ADMISSION_V2_MODE,
    )
)
ASSET_EVIDENCE = "research_workbench_entrypoint/resident/evidence.py"
BUSINESS_INDEX_MODES = ASSET_MODES | {REVIEWED_MODE}
ASSET_EVIDENCE_SHA256 = "ec022e39a89a3dbd021fca26049342ce149077f5beb62a8df2aba7826d016d25"
MAX_ASSET_INDEX_BYTES = 64 * 1024 * 1024
CONTROLLER_SHA256 = "4924299104d5f82a9cc732bb2ca1f811694d14056d58a2762e7c86e40f6665a2"
CONTROLLER_MODULE_SHA256 = "b432f519e14a2e851a7eb39a3de179f99494b9347c857694c4192477a7996846"
TRIAL_MODE = "operator-authorized-trial-retirement-v1"
TRIAL_SUCCESSOR_MODE = "operator-authorized-trial-retirement-v2"
TRIAL_MODES = frozenset((TRIAL_MODE, TRIAL_SUCCESSOR_MODE))
TRIAL_PREVIOUS = "b800e50366d1a0868372bbf173822976066c143f"
TRIAL_PAYLOAD = "db2ae9a48ceca365852072e622aa6627aa7d0b83"
TAILSCALE = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
FORWARD = (
    "stop_gateway",
    "stop_primary",
    "activate_sources_and_wheel",
    "start_primary",
    "start_gateway",
    "verify_target",
)
BACKWARD = (
    "rollback_gateway",
    "rollback_primary",
    "restore_sources_and_wheel",
    "start_previous_primary",
    "start_previous_gateway",
    "verify_previous",
)

from ._upgrade_cli import (
    main,
    operate,
)
from ._upgrade_operations import (
    Operations,
    execute,
)
from ._upgrade_recovery import (
    activate_recovery_source,
    build_release_wheel,
    gateway_configuration,
    gateway_configuration_matches,
    install_recovery,
    model_metadata,
    ports_are_free,
    post_deploy_rollback,
    primary_fence_record,
    private_artifact,
    read_event_gateway_health,
    repository_identity,
    request_json,
    reserved_owners,
    target_manifest,
    validate_configuration,
    validate_executor,
    validate_state,
    verify_baseline_drift,
    verify_fingpt_rollback_retention,
    verify_private_fence,
    verify_release_repository,
    verify_research_bot_execution,
    verify_retention,
    verify_rollback_mcp_disabled,
    verify_serve,
    verify_supervisor,
)
from ._upgrade_review import (
    _review_fixed_product,
    asset_index_snapshot,
    asset_queries_idle,
    discovery_background_idle,
    dynamic_release,
    event_schedules_disabled,
    initial_import_writer_drained,
    previous_for,
    read_business_index,
    review,
    review_assets,
    review_research_bot,
    review_research_bot_v2,
    review_storage_identity,
    validate_asset_snapshot,
    verify_asset_index,
    verify_event_schedules,
    verify_primary,
    weekly_primary_identity_precheck,
)
from ._upgrade_rollback import (
    close_fingpt_rollback,
    fingpt_rollback_capsule,
    load_fingpt_rollback,
    load_local_knowledge_rollback,
    local_knowledge_rollback_capsule,
    resume_fingpt_rollback_completion,
)
from ._upgrade_trial import (
    handoff_trial,
    trial_primary_identity,
    trial_rebind,
    trial_successor_retry_preflight,
    trial_successor_retry_receipt,
    validate_trial_rebind,
    verify_trial_successor_fresh,
)
from ._upgrade_weekly import (
    _weekly_action,
    _weekly_digest,
    _weekly_native_catalog_idle,
    _weekly_native_idle,
    _weekly_private_json,
    _weekly_publish,
    _weekly_record_presence,
    weekly_monitoring_bridge,
)

__all__ = [
    "ASSET_EVIDENCE",
    "ASSET_EVIDENCE_SHA256",
    "ASSET_MODE",
    "ASSET_MODES",
    "ASSET_PAYLOAD",
    "ASSET_PREVIOUS",
    "ASSET_V2_MODE",
    "ASSET_V2_PAYLOAD",
    "ASSET_V2_PREVIOUS",
    "ASSET_V3_MODE",
    "ASSET_V3_PAYLOAD",
    "ASSET_V3_PREVIOUS",
    "ASSET_V4_MODE",
    "ASSET_V4_PAYLOAD",
    "ASSET_V4_PREVIOUS",
    "ASSET_V5_MODE",
    "ASSET_V5_PAYLOAD",
    "ASSET_V5_PREVIOUS",
    "ASSET_V5_WEB_LOCK_SHA256",
    "ASSET_V6_EVIDENCE_SHA256",
    "ASSET_V6_MODE",
    "ASSET_V6_PAYLOAD",
    "ASSET_V6_PREVIOUS",
    "ASSET_V6_WEB_LOCK_SHA256",
    "ASSET_V7_EVIDENCE_SHA256",
    "ASSET_V7_MODE",
    "ASSET_V7_PAYLOAD",
    "ASSET_V7_PREVIOUS",
    "ASSET_V7_WEB_LOCK_SHA256",
    "ASSET_V8_EVIDENCE_SHA256",
    "ASSET_V8_MODE",
    "ASSET_V8_PAYLOAD",
    "ASSET_V8_PREVIOUS",
    "ASSET_V8_WEB_LOCK_SHA256",
    "ASSET_V9_EVIDENCE_SHA256",
    "ASSET_V9_MODE",
    "ASSET_V9_PAYLOAD",
    "ASSET_V9_PREVIOUS",
    "ASSET_V9_WEB_LOCK_SHA256",
    "ATTACHED_MCP_PRESERVATION_MODES",
    "BACKWARD",
    "BUSINESS_INDEX_MODES",
    "CONSTRAINTS",
    "CONTROLLER_MODULE_SHA256",
    "CONTROLLER_SHA256",
    "DISCOVERY_MODE",
    "DISCOVERY_PAYLOAD",
    "DISCOVERY_PREVIOUS",
    "DOSSIERS_MODE",
    "DOSSIERS_PAYLOAD",
    "DOSSIERS_PREVIOUS",
    "ENTRY",
    "ETF_HISTORICAL_MODE",
    "ETF_HISTORICAL_PAYLOAD",
    "ETF_HISTORICAL_PREVIOUS",
    "ETF_WEEKLY_ADMISSION_EVIDENCE_SHA256",
    "ETF_WEEKLY_ADMISSION_MODE",
    "ETF_WEEKLY_ADMISSION_PAYLOAD",
    "ETF_WEEKLY_ADMISSION_PREVIOUS",
    "ETF_WEEKLY_ADMISSION_V2_EVIDENCE_SHA256",
    "ETF_WEEKLY_ADMISSION_V2_MODE",
    "ETF_WEEKLY_ADMISSION_V2_PAYLOAD",
    "ETF_WEEKLY_ADMISSION_V2_PREVIOUS",
    "ETF_WEEKLY_ADMISSION_V2_WEB_LOCK_SHA256",
    "ETF_WEEKLY_ADMISSION_WEB_LOCK_SHA256",
    "ETF_WEEKLY_MODE",
    "ETF_WEEKLY_PAYLOAD",
    "ETF_WEEKLY_PREVIOUS",
    "ETF_WEEKLY_V2_MODE",
    "ETF_WEEKLY_V2_PAYLOAD",
    "ETF_WEEKLY_V2_PREVIOUS",
    "EVENT_BASE",
    "EVENT_EVIDENCE_SHA256",
    "EVENT_FEATURE",
    "EVENT_MAIN_BASE",
    "EVENT_MCP_BASE",
    "EVENT_MODE",
    "EVENT_PAYLOAD",
    "EVENT_PRESERVATION_MODES",
    "EVENT_PREVIOUS",
    "EVENT_SAFETY_MODES",
    "EVENT_WEB_LOCK_SHA256",
    "FINGPT_MODE",
    "FINGPT_PAYLOAD",
    "FINGPT_PREVIOUS",
    "FORWARD",
    "LOCAL_KNOWLEDGE_MODE",
    "LOCAL_KNOWLEDGE_OPERATOR_DOCS",
    "LOCAL_KNOWLEDGE_ORIGIN",
    "LOCAL_KNOWLEDGE_PAYLOAD",
    "LOCAL_KNOWLEDGE_PREVIOUS",
    "LOCAL_KNOWLEDGE_SETUP_BLOBS",
    "MARKET_BREADTH_EVIDENCE_SHA256",
    "MARKET_BREADTH_MODE",
    "MARKET_BREADTH_PAYLOAD",
    "MARKET_BREADTH_PREVIOUS",
    "MARKET_BREADTH_WEB_LOCK_SHA256",
    "MARKET_DAILY_MODE",
    "MARKET_DAILY_PAYLOAD",
    "MARKET_DAILY_PREVIOUS",
    "MARKET_GAPS_MODE",
    "MARKET_GAPS_PAYLOAD",
    "MARKET_GAPS_PREVIOUS",
    "MARKET_GATEWAY",
    "MARKET_GATEWAY_SHA256",
    "MARKET_HISTORY_MODE",
    "MARKET_HISTORY_PAYLOAD",
    "MARKET_HISTORY_PREVIOUS",
    "MARKET_HISTORY_WEB_LOCK_SHA256",
    "MARKET_LIVE_EVIDENCE_SHA256",
    "MARKET_LIVE_MODE",
    "MARKET_LIVE_PAYLOAD",
    "MARKET_LIVE_PREVIOUS",
    "MARKET_LIVE_V2_EVIDENCE_SHA256",
    "MARKET_LIVE_V2_GIT_SWITCH_TIMEOUT",
    "MARKET_LIVE_V2_MODE",
    "MARKET_LIVE_V2_PAYLOAD",
    "MARKET_LIVE_V2_PREVIOUS",
    "MARKET_LIVE_V2_WEB_LOCK_SHA256",
    "MARKET_LIVE_WEB_LOCK_SHA256",
    "MARKET_MODE",
    "MARKET_PAYLOAD",
    "MARKET_PREVIEW_EVIDENCE_SHA256",
    "MARKET_PREVIEW_MODE",
    "MARKET_PREVIEW_PAYLOAD",
    "MARKET_PREVIEW_PREVIOUS",
    "MARKET_PREVIEW_WEB_LOCK_SHA256",
    "MARKET_PREVIOUS",
    "MARKET_TERMINAL_EVIDENCE_SHA256",
    "MARKET_TERMINAL_MODE",
    "MARKET_TERMINAL_PAYLOAD",
    "MARKET_TERMINAL_PREVIOUS",
    "MARKET_TERMINAL_WEB_LOCK_SHA256",
    "MAX_ASSET_INDEX_BYTES",
    "MCP_DISABLED_ROLLBACK_MODES",
    "MODE",
    "MODULE",
    "NAVIGATION_FILES",
    "NAVIGATION_PAYLOAD",
    "PAYLOAD",
    "PREVIOUS",
    "RESEARCH_BOT_MODE",
    "RESEARCH_BOT_PAYLOAD",
    "RESEARCH_BOT_PREVIOUS",
    "RESEARCH_BOT_V2_MODE",
    "RESEARCH_BOT_V2_PAYLOAD",
    "RESEARCH_BOT_V2_PREVIOUS",
    "REVIEWED_MODE",
    "STORAGE_IDENTITY_MODE",
    "STORAGE_IDENTITY_OPERATOR_DOCS",
    "STORAGE_IDENTITY_PAYLOAD",
    "STORAGE_IDENTITY_PREVIOUS",
    "STORAGE_IDENTITY_PUBLISHED_PRODUCT",
    "STRATEGY_VALIDATION_MODE",
    "STRATEGY_VALIDATION_OPERATOR_DOCS",
    "STRATEGY_VALIDATION_PAYLOAD",
    "STRATEGY_VALIDATION_PREVIOUS",
    "TAILSCALE",
    "TEST",
    "TRIAL_MODE",
    "TRIAL_MODES",
    "TRIAL_PAYLOAD",
    "TRIAL_PREVIOUS",
    "TRIAL_SUCCESSOR_MODE",
    "UNIFIED_NAVIGATION_EVIDENCE_SHA256",
    "UNIFIED_NAVIGATION_MODE",
    "UNIFIED_NAVIGATION_PAYLOAD",
    "UNIFIED_NAVIGATION_PREVIOUS",
    "UUID",
    "WEEKLY_ACTION_SHA256",
    "WEEKLY_OPERATION_ID",
    "WORKFLOW",
    "BirthFence",
    "ExitStack",
    "GitHubEvidence",
    "MaintenanceBusy",
    "Operations",
    "Path",
    "ReviewedGitHubEvidence",
    "SimpleNamespace",
    "UpdateBlocked",
    "_review_fixed_product",
    "_weekly_action",
    "_weekly_digest",
    "_weekly_native_catalog_idle",
    "_weekly_native_idle",
    "_weekly_private_json",
    "_weekly_publish",
    "_weekly_record_presence",
    "activate_recovery_source",
    "annotations",
    "argparse",
    "asset_index_snapshot",
    "asset_queries_idle",
    "asyncio",
    "build_release_wheel",
    "c",
    "close_fingpt_rollback",
    "closing",
    "copy",
    "date",
    "discovery_background_idle",
    "dynamic_release",
    "event_schedules_disabled",
    "execute",
    "file_lock",
    "fingpt_rollback_capsule",
    "g",
    "gateway_configuration",
    "gateway_configuration_matches",
    "handoff_trial",
    "hashlib",
    "http",
    "initial_import_writer_drained",
    "install_recovery",
    "io",
    "json",
    "load_fingpt_rollback",
    "load_local_knowledge_rollback",
    "local_knowledge_rollback_capsule",
    "log",
    "logging",
    "main",
    "model_metadata",
    "operate",
    "os",
    "plistlib",
    "ports_are_free",
    "post_deploy_rollback",
    "previous_for",
    "primary_fence_record",
    "private_artifact",
    "re",
    "read_business_index",
    "read_event_gateway_health",
    "read_json",
    "repository_identity",
    "request_json",
    "reserved_owners",
    "resume_fingpt_rollback_completion",
    "review",
    "review_assets",
    "review_research_bot",
    "review_research_bot_v2",
    "review_storage_identity",
    "signal",
    "socket",
    "sqlite3",
    "stat",
    "sys",
    "tarfile",
    "target_manifest",
    "tempfile",
    "time",
    "trial_primary_identity",
    "trial_rebind",
    "trial_successor_retry_preflight",
    "trial_successor_retry_receipt",
    "urllib",
    "urlsplit",
    "uuid4",
    "validate_asset_snapshot",
    "validate_configuration",
    "validate_executor",
    "validate_state",
    "validate_trial_rebind",
    "verify_asset_index",
    "verify_baseline_drift",
    "verify_event_schedules",
    "verify_fingpt_rollback_retention",
    "verify_primary",
    "verify_private_fence",
    "verify_release_repository",
    "verify_research_bot_execution",
    "verify_retention",
    "verify_rollback_mcp_disabled",
    "verify_serve",
    "verify_supervisor",
    "verify_trial_successor_fresh",
    "weekly_monitoring_bridge",
    "weekly_primary_identity_precheck",
    "zipfile",
]


if __name__ == "__main__":
    # The module CLI and relative helper imports must share the guarded
    # Operations class, rather than loading a second copy of this operator.
    if (
        __spec__ is not None
        and __spec__.name == "research_workbench_entrypoint.resident.model_provider_upgrade"
    ):
        sys.modules[__spec__.name] = sys.modules[__name__]
    raise SystemExit(main())
