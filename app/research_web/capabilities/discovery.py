"""Published, account-local skill projections for external research clients."""

import importlib.metadata

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import InvalidName, canonicalize_name

from core.observability import get_logger

from .institute import (
    SW31_INDUSTRY_SKILL_ROUTES,
)
from .models import CapabilityError
from .packages import decode_file
from .tools import tool_catalog

log = get_logger(__name__)
_INDUSTRIES = {route["slug"]: route for route in SW31_INDUSTRY_SKILL_ROUTES}


def facets(item):
    """Index only declared labels. Unclassified dimensions remain empty."""
    meta = item["metadata"]
    cid = item["id"]
    industry = _INDUSTRIES.get(cid) if item["builtin"] else None
    chains = [kw for kw in industry["keywords"] if kw.endswith("链")] if industry else []
    if item["builtin"] and cid == "tech-capex-cycle":
        chains.append("算力链")
    return {
        "domain": [item["institute_division"], item["institute_group_label"]],
        "object": [item["category"]],
        "industry": [industry["name"], industry["index_code"]] if industry else [],
        "chain": chains,
        "method": ["行业周期研判"] if industry else [item["name"]],
        "task": list(dict.fromkeys(meta.get("scenarios", []))),
    }


def _visible(service, item):
    cid = item["id"]
    return (
        item["kind"] == "skill"
        and item["enabled"] is True
        and item["catalog_visibility"] == "public"
        and type(item["version"]) is int
        and item["version"] > 0
        and str(item["version"]) in service.capabilities.row(cid)["versions"]
        and service.plugins.discovery_authorized(cid, item["version"])
    )


def package_failures(meta):
    """Check the declared packages against the current interpreter without importing them."""
    missing = []
    for spec in meta.get("dependencies", []):
        try:
            req = Requirement(spec)
            if req.url or req.extras or req.marker:
                raise InvalidRequirement()
            installed = importlib.metadata.version(req.name)
            if req.specifier and installed not in req.specifier:
                missing.append({"code": "dependency_version", "dependency": spec})
        except importlib.metadata.PackageNotFoundError:
            missing.append({"code": "dependency_missing", "dependency": spec})
        except (InvalidRequirement, TypeError, ValueError):
            missing.append({"code": "dependency_invalid"})
    return missing


def _dependencies(service, item, tools, data):
    meta = item["metadata"]
    scope = service.capabilities.data_readiness(item["id"], data)
    missing = list(scope["missing"])
    for tool in meta.get("required_tools", []):
        if tool not in tools:
            missing.append({"code": "tool_missing", "tool": tool})
    binding = item.get("runtime_binding", {})
    if binding.get("status") == "blocked":
        missing.append({"code": binding["code"]})
    if len(missing) > len(scope["missing"]):
        scope = {**scope, "status": "unavailable", "admitted": False, "missing": missing}
    return scope


def published_skills(service, cid=None, *, include_references=False):
    catalog = service.capabilities
    catalog.assert_consistent()
    if cid is None:
        candidates = catalog.list("skill")["items"]
    else:
        candidates = [catalog.summary(catalog.row(cid))]
    items = [item for item in candidates if _visible(service, item)]
    if cid is not None and not items:
        raise CapabilityError("能力不存在", "capability_not_found", 404)
    tools = {tool["id"] for tool in tool_catalog()["items"]}
    data = service.datahub.catalog()
    for item in items:
        item["external_published"] = True
        item["facets"] = facets(item)
        item["readiness"] = _dependencies(service, item, tools, data)
        item.pop("origin", None)
        item.pop("runtime_binding", None)
    if cid is None:
        return {"items": items}
    item = items[0]
    record = catalog.row(cid)["versions"][str(item["version"])]
    files = []
    for entry in record["files"]:
        if not entry["path"].startswith("references/"):
            continue
        ref = {"path": entry["path"]}
        if include_references:
            try:
                ref["content"] = decode_file(entry).decode("utf-8")
            except UnicodeDecodeError:
                log.info("skill_binary_reference_indexed", skill_id=cid)
        files.append(ref)
    item["current_version"] = {"instructions": record["instructions"], "files": files}
    return item


def public_skill(item):
    if not isinstance(item, dict) or item.get("enabled") is not True or item.get("kind") != "skill":
        return False
    return (
        item.get("external_published") is True
        and item.get("catalog_visibility") == "public"
        and type(item.get("version")) is int
        and item["version"] > 0
        and isinstance(item.get("id"), str)
        and "draft" not in item
    )


def _requires_package(specs, value):
    try:
        name = canonicalize_name(value, validate=True)
    except InvalidName:
        return False
    if not isinstance(specs, list):
        return False
    for spec in specs:
        try:
            if canonicalize_name(Requirement(spec).name) == name:
                return True
        except (InvalidRequirement, TypeError):
            log.warning("skill_discovery_invalid_dependency")
    return False


def matches(item, query):
    meta = item.get("metadata") or {}
    data = meta.get("data_requirements", [])
    labels = item.get("facets", {})
    text = " ".join(
        [str(item.get(k) or "") for k in ("id", "name", "description", "institute_group")]
        + [value for values in labels.values() for value in values]
    ).casefold()
    for token in query.casefold().split():
        key, sep, value = token.partition(":")
        if sep and key in ("data", "dataset"):
            field = "capability" if key == "data" else "dataset"
            if not value or not isinstance(data, list):
                return False
            data = [
                row
                for row in data
                if isinstance(row, dict)
                and isinstance(row.get(field), str)
                and row[field].casefold() == value
            ]
            if not data:
                return False
        elif sep and key == "tool":
            tools = meta.get("required_tools")
            if (
                not value
                or not isinstance(tools, list)
                or not any(isinstance(tool, str) and tool.casefold() == value for tool in tools)
            ):
                return False
        elif sep and key == "package":
            if not _requires_package(meta.get("dependencies", []), value):
                return False
        elif sep and key == "readiness":
            readiness = item.get("readiness", {"status": "unverified"})
            if not value or not isinstance(readiness, dict) or readiness.get("status") != value:
                return False
        elif sep and key in labels:
            if not value or not any(value in label.casefold() for label in labels[key]):
                return False
        elif token not in text:
            return False
    return True


def discovery_fields(item):
    meta = item.get("metadata") or {}
    return {
        "source": item.get("source") or ("builtin" if item.get("builtin") else "unknown"),
        "version": item.get("version"),
        "catalog_visibility": "public",
        "facets": item.get("facets", {}),
        "dependencies": meta.get("dependencies", []),
        "data_requirements": meta.get("data_requirements", []),
        "readiness": item.get("readiness", {"status": "unverified", "admitted": False}),
    }
