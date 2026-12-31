"""Reviewed built-in Skills and explicitly non-executed workflow templates."""

from pathlib import Path

from .methods import METHOD_SPECS
from .pack_resources import pack_packages
from .packages import encode_file, frontmatter
from .scenario_method_packages import scenario_method_packages
from .seed_parts import (
    ATOMIC_GJ_AND_THEMATIC_SPECS,
    ATOMIC_INSTITUTE_SPECS,
    ATOMIC_SW31_SPECS,
    CORE_SKILL_SPECS,
    EMPIRICAL_INSTITUTE_SPECS,
    MARKET_ANALYSIS_SPECS,
    QUANT_SKILL_SPECS,
    QUESTION_INPUT,
)

# Metadata is declared here rather than inferred from directories. This keeps the
# product catalog stable while allowing each Skill to describe a narrow trigger.
LEGACY_DATA_SCOPE_DRAFTS = {
    "industry-research": "ce8771d20a9095fad7c82f47a055c23a8e1e8903d1ee22f2ab1c94bc72e6c139",
    "fund-evaluation": "72db44e495cbaa475f91a44422f27e617e4d6cbdd403b2ddaca61ae866f39cae",
    "chanlun": "8ac5b037768d5c52e9e60219a7b58af68ff5017c40ae5ac520af966abc0d86e1",
}

SKILL_SPECS = (*CORE_SKILL_SPECS, *QUANT_SKILL_SPECS)

# Retired overlapping calculator stubs remain receipt-gated and hidden from the public catalog.
# The 9 standalone quant/fixed-income/fund skills have been promoted to live DataHub dual-mode skills.
RECEIPT_GATED_SKILLS = frozenset(
    {
        "daily-market-brief",
        "policy-sentinel",
        "event-review",
        "earnings-report-monitor",
        "earnings-preview-monitor",
        "industry-prosperity",
        "industry-quadrant-monitor",
        "industry-crowding-monitor",
        "style-rotation-research",
    }
)

PROMOTED_DATAHUB_SKILLS = frozenset(
    {
        "etf-flow-monitor",
        "fund-matcher",
        "fund-penetration",
        "portfolio-overlap",
        "portfolio-benchmark-deviation",
        "rate-ma-timing-research",
        "equity-risk-premium-timing",
        "platform-breakout",
        "chanlun",
    }
)

# Exact scripts shipped by the first Stage 2 seed commit. Only these known
# immutable built-ins are eligible for the one-way safety migration.
LEGACY_STAGE2_SCRIPT_SHA256 = {
    "daily-market-brief": "d63e3750cfb28c2be5e3c492e2ba5bed73fe6914e8fa41033e19613fe330b05e",
    "policy-sentinel": "a78ae122087231c72b95d98749c1e6a0e764b89336d8c413538025b6faac75d9",
    "event-review": "6519b155074b9cc57af7bd6410e7379793d338b51bef67cc23682416415b9a8d",
    "etf-flow-monitor": "3b9d77321f185a570c8d481ec86021c65ac813ad393f6ee293645b2cdeb776c9",
    "earnings-report-monitor": "fa5c5f36119380028cb4bcb170cb80b84c7c0aaf8f9296939e25410a287d2c59",
    "earnings-preview-monitor": "189e96f9fcde39a388cf765196eea6e38d9fb25a224fe8a8fcb98668b5a304f1",
}

# Exact scripts shipped by the first Stage 3 seed commit and known published
# predecessors. Matching by immutable file digest prevents user or unknown
# later built-in versions from being rewritten by this one-way safety migration.
LEGACY_STAGE3_SCRIPT_SHA256 = {
    "fund-matcher": "e0d0b61aeae71ffd409f0cdddd42d459c874b06dfcb489524b1e49e2692b978f",
    "fund-penetration": (
        "ae4349dfbc3755b599eec265d70bce4e5470791c312c211f6f747900df11dc54",
        "d9721c43c5e89ebe43bed8a0e4da47ad86c663d319794b09f1839a33b0d913c7",
    ),
    "portfolio-overlap": "454419b2b58a720c364d3bf3883be3840adb35fdd38152f1204b0fe3e2c1df5f",
    "portfolio-benchmark-deviation": (
        "c216c3ea377ae6fa5ace72260ce60b909fdefa7fe813200f7988112801f2b80a",
        "13dbeb59c8240c6eabcd79acf857291b9781d30382eff56a75df0c1801133d16",
    ),
    "industry-prosperity": "31df916c150ea791f7581a817e1efc19f33f6581b4ca8967feff0a5ed1225da2",
    "industry-quadrant-monitor": "c3efd22876b06bacc39ba56cba411de1075fe5b0b884c15855be59a5d9175513",
    "industry-crowding-monitor": "418a7eb9003c3242202d772d5493ce6a7b36813db5c882f7c522953bdfaf33db",
}


def builtin_initial_status(capability_id: str) -> str:
    """Keep uncalibrated calculators discoverable but non-executable."""
    return "disabled" if capability_id in RECEIPT_GATED_SKILLS else "enabled"


WORKFLOW_SPECS = (
    {
        "slug": "market-commentary-workflow",
        "name": "市场资料筛选与解读交付",
        "linked": "market-commentary",
        "preparation": "由父 Agent 经原生审批取得市场资讯快照，核对日期、覆盖和来源后再进行筛选。",
    },
    {
        "slug": "fund-research-workflow",
        "name": "基金资料准备与受限评价",
        "linked": "fund-evaluation",
        "preparation": "由父 Agent 经原生审批准备可用净值、基本资料、分红和持仓，核对 manifest。",
    },
    {
        "slug": "company-research-workflow",
        "name": "公司资料研究与报告交付",
        "linked": "company-research",
        "preparation": "确认公司身份、期间与用户上传资料；仅通过现有工具补充有来源的材料。",
    },
    {
        "slug": "report-production-workflow",
        "name": "报告项目资料准备与文件交付",
        "linked": "company-research",
        "preparation": "核对报告项目锁定版本、模板、底稿、数据配方和必需输出；先准备一份共享资料包。",
    },
)


def _skill_package(root, spec, protocol):
    folder = root / spec["slug"]
    files = [
        encode_file(path.relative_to(folder).as_posix(), path.read_bytes())
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.name != "SKILL.md" and "__pycache__" not in path.parts
    ]
    if spec["evidence_protocol"]:
        files.append(encode_file("references/evidence-protocol.md", protocol.read_bytes()))
    if spec.get("cpu_profile"):
        shared = root / "_shared"
        for source_name, package_name in (
            ("cpu-bounded-policy.md", "references/cpu-bounded-policy.md"),
            ("cpu-bounded-result-v1.md", "references/cpu-bounded-result-v1.md"),
            ("provenance-v1.md", "references/provenance-v1.md"),
            ("cpu_budget.py", "scripts/cpu_budget.py"),
            ("input_contract.py", "scripts/input_contract.py"),
        ):
            files.append(encode_file(package_name, (shared / source_name).read_bytes()))
    metadata = {
        "slug": spec["slug"],
        "name": spec["name"],
        "description": spec["description"],
        "category": spec["category"],
        "inputs": [dict(item) for item in spec.get("inputs", [QUESTION_INPUT])],
        "scenarios": list(spec["scenarios"]),
        "default_formats": list(spec["default_formats"]),
        "required_tools": list(spec["required_tools"]),
        "dependencies": [],
        "data_requirements": list(spec.get("data_requirements", [])),
        # Default routing stays empty until Research Evals show an observable
        # quality gain without a material latency or cost regression.
        "method_policy": {"required": [], "recommended": [], "excluded": []},
    }
    return (
        spec["slug"],
        {
            "kind": "skill",
            "metadata": metadata,
            "instructions": (folder / "SKILL.md").read_text(encoding="utf-8"),
            "files": files,
            "steps": [],
            "reviewed_scripts": [item["sha256"] for item in files if item["path"].endswith(".py")],
        },
    )


DOMESTIC_INVESTOR_IDS = frozenset(
    {
        "dan-bin-perspective",
        "deng-xiaofeng-perspective",
        "duan-yongping-perspective",
        "feng-liu-perspective",
        "jiang-jinzhi-perspective",
        "li-lu-perspective",
        "qiu-guolu-perspective",
        "zhang-lei-perspective",
        "zhou-jintao-perspective",
    }
)


def _investor_packages(root, protocol):
    """Publish the RWB editions of the investor perspectives bundled with the product."""
    library = root / "investor-perspectives"
    for entry in sorted(library.glob("*/SKILL.md")):
        slug = entry.parent.name
        header, body = frontmatter(entry.read_text(encoding="utf-8"))
        heading = next((line for line in body.splitlines() if line.startswith("# ")), "")
        name = heading.removeprefix("# ").partition(" · ")[0]
        yield _skill_package(
            library,
            {
                "slug": slug,
                "name": name,
                "description": header.get("description", ""),
                "category": (
                    "投资大师 · 国内" if slug in DOMESTIC_INVESTOR_IDS else "投资大师 · 国外"
                ),
                "scenarios": [f"用{name}的公开投资方法分析指定问题"],
                "default_formats": [],
                "required_tools": ["research_run_script"],
                "evidence_protocol": False,
            },
            protocol,
        )


def _workflow_package(spec):
    linked = spec["linked"]
    return (
        spec["slug"],
        {
            "kind": "workflow",
            "metadata": {
                "slug": spec["slug"],
                "name": spec["name"],
                "description": "有序研究步骤模板；并不表示任何步骤已经执行。",
                "category": "研究流程",
                "inputs": [
                    {
                        "name": "question",
                        "label": "对象、期间与资料",
                        "type": "text",
                        "required": True,
                    }
                ],
                "scenarios": [spec["name"]],
                "default_formats": ["docx", "html", "xlsx"],
                "required_tools": ["research_run_script"],
                "dependencies": [],
                "method_policy": {"required": [], "recommended": [], "excluded": []},
            },
            "instructions": "",
            "files": [],
            "reviewed_scripts": [],
            "steps": [
                {
                    "title": "资料准备",
                    "instruction": spec["preparation"],
                    "tools": (
                        ["get_fund_detail"]
                        if linked == "fund-evaluation"
                        else (
                            ["get_financial_news"]
                            if linked == "market-commentary"
                            else ["web_search"]
                        )
                    ),
                },
                {
                    "title": "来源核对",
                    "instruction": "区分来源、日期与缺失；资料不足不补造。",
                    "skill_id": "document-reading",
                    "tools": ["research_run_script"],
                },
                {
                    "title": "分析与交付",
                    "instruction": "调用关联 Skill，实际生成所需文件并核验；显式输出格式优先。",
                    "skill_id": linked,
                    "tools": ["research_run_script"],
                },
            ],
        },
    )


def _empirical_institute_packages(root, protocol):
    """Publish the 17 empirical-institute PIT skills bundled with the product."""
    library = root / "empirical-institute"
    for spec in EMPIRICAL_INSTITUTE_SPECS:
        entry = library / spec["slug"] / "SKILL.md"
        header, _body = frontmatter(entry.read_text(encoding="utf-8"))
        yield _skill_package(
            library,
            {
                "description": header.get("description", ""),
                "default_formats": [],
                "evidence_protocol": False,
                **spec,
            },
            protocol,
        )


def _atomic_institute_packages(root, protocol):
    """Publish the 57 Track D atomic skills (31 SW1 + 4 GJ reports + 12 F5 + 10 thematic)."""
    library = root / "atomic-institute"
    for spec in ATOMIC_INSTITUTE_SPECS:
        entry = library / spec["slug"] / "SKILL.md"
        header, _body = frontmatter(entry.read_text(encoding="utf-8"))
        yield _skill_package(
            library,
            {
                "description": header.get("description", ""),
                "default_formats": [],
                "evidence_protocol": False,
                **spec,
            },
            protocol,
        )


def seed_packages():
    root = Path(__file__).parents[1] / "skills"
    protocol = root / "_shared" / "evidence-protocol.md"
    return [
        *(_skill_package(root, spec, protocol) for spec in SKILL_SPECS),
        *(
            _skill_package(
                root,
                {
                    "scenarios": [spec["name"]],
                    "default_formats": [],
                    "required_tools": [],
                    "data_requirements": [],
                    "evidence_protocol": True,
                    **spec,
                },
                protocol,
            )
            for spec in MARKET_ANALYSIS_SPECS
        ),
        *_empirical_institute_packages(root, protocol),
        *_atomic_institute_packages(root, protocol),
        *_investor_packages(root, protocol),
        *(_workflow_package(spec) for spec in WORKFLOW_SPECS),
        *(_method_package(spec) for spec in METHOD_SPECS),
        *pack_packages(),
        *scenario_method_packages(),
    ]


def _method_package(spec):
    return (
        spec.method_id,
        {
            "kind": "method",
            "metadata": {
                "name": spec.title,
                "slug": spec.method_id,
                "description": spec.description,
                "category": "推理方法",
                "inputs": [QUESTION_INPUT],
                "scenarios": spec.triggers,
                "default_formats": [],
                "required_tools": [],
                "dependencies": [],
                "method_policy": {},
            },
            "method_spec": spec.model_dump(),
            "instructions": "",
            "files": [],
            "reviewed_scripts": [],
            "steps": [],
        },
    )


__all__ = [
    "ATOMIC_GJ_AND_THEMATIC_SPECS",
    "ATOMIC_INSTITUTE_SPECS",
    "ATOMIC_SW31_SPECS",
    "CORE_SKILL_SPECS",
    "DOMESTIC_INVESTOR_IDS",
    "EMPIRICAL_INSTITUTE_SPECS",
    "LEGACY_DATA_SCOPE_DRAFTS",
    "LEGACY_STAGE2_SCRIPT_SHA256",
    "LEGACY_STAGE3_SCRIPT_SHA256",
    "MARKET_ANALYSIS_SPECS",
    "PROMOTED_DATAHUB_SKILLS",
    "QUANT_SKILL_SPECS",
    "QUESTION_INPUT",
    "RECEIPT_GATED_SKILLS",
    "SKILL_SPECS",
    "WORKFLOW_SPECS",
    "_atomic_institute_packages",
    "_empirical_institute_packages",
    "_investor_packages",
    "_method_package",
    "_skill_package",
    "_workflow_package",
    "builtin_initial_status",
    "seed_packages",
]
