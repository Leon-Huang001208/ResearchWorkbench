"""Static AST safety, dependency, manifest, and workflow validation for capabilities."""

import re
import sys
import time

from packaging.requirements import InvalidRequirement, Requirement
from pydantic import ValidationError

from ..methods import ReasoningMethodSpec
from ..models import CapabilityError, Metadata, Step, issue
from ..pack_resources import verify_pack_manifest
from ..packages import decode_file, frontmatter
from ._facade import _facade

HOST_PROCESS_MODULES = {"asyncio", "os", "pty"}


def _is_host_process_entry(module, name):
    if module == "os":
        return name in {"popen", "system"} or name.startswith(
            ("exec", "fork", "spawn", "posix_spawn")
        )
    if module == "pty":
        return name in {"fork", "spawn"}
    return module == "asyncio" and name in {
        "create_subprocess_exec",
        "create_subprocess_shell",
    }


class ValidationMixin:
    """Package, metadata, dependency, workflow binding, and static AST script validation."""

    def validate(self, kind, draft):
        cat = _facade()
        ast = cat.ast
        issues = [*draft.get("import_issues", []), *draft.get("file_issues", [])]
        try:
            pack_manifest = verify_pack_manifest(draft["files"])
        except CapabilityError:
            pack_manifest = None
            issues.append(issue("pack_closure_invalid", "组合包完整资源清单校验失败"))
        metadata = draft["metadata"]
        try:
            valid = Metadata.model_validate(metadata)
            for field in (valid.name, valid.description, valid.category, *valid.scenarios):
                if not field.strip():
                    issues.append(issue("metadata_invalid", "中文展示字段不能空白"))
        except ValidationError as exc:
            for error in exc.errors(include_input=False):
                issues.append(
                    issue(
                        "metadata_invalid",
                        "元数据字段缺失或格式不正确",
                        ".".join(map(str, error["loc"])),
                    )
                )
        if kind == "method":
            try:
                spec = ReasoningMethodSpec.model_validate(draft.get("method_spec"))
                if spec.method_id != metadata.get("slug") or spec.title != metadata.get("name"):
                    issues.append(issue("method_invalid", "方法稳定 ID、标题与元数据不一致"))
            except ValidationError as exc:
                for error in exc.errors(include_input=False):
                    issues.append(
                        issue(
                            "method_invalid",
                            "方法规范字段缺失或格式不正确",
                            ".".join(map(str, error["loc"])),
                        )
                    )
            if draft.get("files") or metadata.get("required_tools") or metadata.get("dependencies"):
                issues.append(
                    issue("method_authority_forbidden", "方法不得包含文件、依赖或工具权限")
                )
            if draft.get("steps") or draft.get("instructions"):
                issues.append(
                    issue("method_invalid", "方法只由结构化 procedure 编译，不接受脚本或自由指令")
                )
        if kind == "skill":
            try:
                header, _ = frontmatter(draft["instructions"])
                if header["name"] != metadata.get("slug"):
                    issues.append(
                        issue("frontmatter_mismatch", "SKILL.md name 必须等于 metadata.slug")
                    )
                # Non-product permission/dependency manifests cannot silently expand authority.
                unsupported = set(header) - {
                    "name",
                    "description",
                    "whenToUse",
                    "metadata",
                    "disable-model-invocation",
                    "user-invocable",
                }
                if unsupported:
                    issues.append(
                        issue(
                            "unsupported_manifest",
                            "未支持的 frontmatter 字段：" + ", ".join(sorted(unsupported)),
                        )
                    )
            except CapabilityError as exc:
                issues.append(issue(exc.code, str(exc), "SKILL.md"))
        allowed = {tool["id"] for tool in cat.tool_catalog(self.data_root)["items"]}
        required_tools = metadata.get("required_tools", [])
        requirements = metadata.get("dependencies", [])
        required_tools = list(required_tools) if isinstance(required_tools, list) else []
        requirements = requirements if isinstance(requirements, list) else []
        for dependency in requirements:
            try:
                req = Requirement(dependency)
                if req.url or req.extras or req.marker:
                    raise InvalidRequirement("URLs, extras and markers require a separate review")
                installed = cat.importlib.metadata.version(req.name)
                if req.specifier and installed not in req.specifier:
                    issues.append(
                        issue(
                            "dependency_version", f"依赖版本不满足：{dependency}；当前 {installed}"
                        )
                    )
            except cat.importlib.metadata.PackageNotFoundError:
                issues.append(
                    issue("dependency_missing", f"未安装依赖：{dependency}；不会自动安装")
                )
            except (InvalidRequirement, TypeError):
                issues.append(
                    issue(
                        "dependency_invalid",
                        "不支持的依赖声明；禁止 URL、extras、marker 和安装指令",
                    )
                )
        bindings = []
        if kind == "workflow":
            checked_skills = set()
            if not draft.get("steps"):
                issues.append(issue("workflow_invalid", "Workflow 至少需要一个步骤"))
            for index, step in enumerate(draft.get("steps", [])):
                try:
                    checked = Step.model_validate(step)
                    required_tools.extend(checked.tools)
                    if checked.skill_id:
                        target = self.row(checked.skill_id)
                        if target["kind"] != "skill" or target["status"] != "enabled":
                            raise CapabilityError("关联 Skill 未启用", "linked_skill_unavailable")
                        linked = self._linked_skill_release(target)
                        if target["id"] not in checked_skills:
                            self._require_comparison_receipt(target["id"], target["version"])
                            child = self.validate("skill", linked)
                            if not child["valid"]:
                                cat.log.warning(
                                    "workflow_skill_invalid", capability_id=target["id"]
                                )
                                issues.extend(
                                    issue(item["code"], item["message"], f"steps.{index}.skill_id")
                                    for item in child["issues"]
                                )
                            checked_skills.add(target["id"])
                        bindings.append(
                            {
                                "id": target["id"],
                                "version": target["version"],
                                "native_name": linked["native_name"],
                            }
                        )
                except (CapabilityError, ValidationError) as exc:
                    issues.append(
                        issue(
                            "workflow_invalid",
                            str(exc) if isinstance(exc, CapabilityError) else "步骤字段无效",
                            f"steps.{index}",
                        )
                    )
        for tool in required_tools:
            if not isinstance(tool, str) or tool not in allowed:
                issues.append(issue("tool_unavailable", f"工具不在实际研究白名单：{tool}"))
        python_modules = {
            ".".join(f["path"][8:-3].split("/")).removesuffix(".__init__")
            for f in draft["files"]
            if f["path"].startswith("scripts/") and f["path"].endswith(".py")
        }
        local_roots = {module.split(".")[0] for module in python_modules}
        for file in draft["files"]:
            if file["path"].endswith(".py"):
                if file["sha256"] not in draft.get("reviewed_scripts", []):
                    issues.append(
                        issue(
                            "script_review_required",
                            "研究脚本须审查后按 sha256 确认，仅作为沙箱只读资源",
                            file["path"],
                        )
                    )
                try:
                    tree = ast.parse(decode_file(file).decode())
                    nodes = tuple(ast.walk(tree))
                    if pack_manifest and any(
                        isinstance(node, ast.Call)
                        and (
                            isinstance(node.func, ast.Name)
                            and node.func.id in {"__import__", "eval", "exec"}
                            or isinstance(node.func, ast.Attribute)
                            and node.func.attr in {"import_module", "load_module", "exec_module"}
                        )
                        for node in nodes
                    ):
                        issues.append(
                            issue(
                                "pack_dynamic_import_forbidden",
                                "组合包资源不能动态导入或执行任意代码",
                                file["path"],
                            )
                        )
                    current = file["path"][8:-3].split("/")
                    package = current[:-1]
                    for node in nodes:
                        targets = []
                        if isinstance(node, ast.ImportFrom) and node.level:
                            if node.level > len(package):
                                targets = ["<escape>"]
                            else:
                                parent = package[: len(package) - node.level + 1]
                                targets = (
                                    [".".join([*parent, *node.module.split(".")])]
                                    if node.module
                                    else [".".join([*parent, alias.name]) for alias in node.names]
                                )
                        elif isinstance(node, ast.ImportFrom) and node.module:
                            if node.module.split(".")[0] in local_roots:
                                targets = [node.module]
                        elif isinstance(node, ast.Import):
                            targets = [
                                alias.name
                                for alias in node.names
                                if alias.name.split(".")[0] in local_roots
                            ]
                        if any(target not in python_modules for target in targets):
                            issues.append(
                                issue(
                                    "script_import_unresolved",
                                    "包内导入无法在冻结资源中解析",
                                    file["path"],
                                )
                            )
                    modules = {
                        n.module.split(".")[0]
                        for n in nodes
                        if isinstance(n, ast.ImportFrom) and n.module and not n.level
                    }
                    modules.update(
                        alias.name.split(".")[0]
                        for n in nodes
                        if isinstance(n, ast.Import)
                        for alias in n.names
                    )
                    if pack_manifest and modules - sys.stdlib_module_names - local_roots - {
                        "jsonschema"
                    }:
                        issues.append(
                            issue(
                                "pack_import_forbidden",
                                "组合包只能导入冻结闭包、标准库和绑定的schema验证依赖",
                                file["path"],
                            )
                        )
                    strings = {
                        n.value
                        for n in nodes
                        if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    }
                    module_aliases = {}
                    imported_entries = set()
                    subprocess_imported = False
                    multiprocessing_imported = False
                    process_pool_aliases = set()
                    concurrent_futures_imported = False
                    star_imported = False
                    # This publication check is deliberately conservative: an import
                    # binding remains trusted evidence after local reassignment because
                    # complete Python scope and control-flow resolution is out of scope.
                    for node in nodes:
                        if isinstance(node, ast.Import):
                            for alias in node.names:
                                if alias.name == "subprocess":
                                    subprocess_imported = True
                                elif alias.name == "multiprocessing" or alias.name.startswith(
                                    "multiprocessing."
                                ):
                                    multiprocessing_imported = True
                                elif alias.name == "concurrent.futures":
                                    if alias.asname:
                                        process_pool_aliases.add(alias.asname)
                                    else:
                                        concurrent_futures_imported = True
                                elif alias.name in cat.HOST_PROCESS_MODULES:
                                    module_aliases[alias.asname or alias.name] = alias.name
                        elif isinstance(node, ast.ImportFrom):
                            if node.module == "subprocess":
                                subprocess_imported = True
                            elif node.module and (
                                node.module == "multiprocessing"
                                or node.module.startswith("multiprocessing.")
                            ):
                                multiprocessing_imported = True
                            elif node.module == "concurrent.futures":
                                imported_entries.update(
                                    alias.asname or alias.name
                                    for alias in node.names
                                    if alias.name == "ProcessPoolExecutor"
                                )
                            elif node.module == "concurrent":
                                process_pool_aliases.update(
                                    alias.asname or alias.name
                                    for alias in node.names
                                    if alias.name == "futures"
                                )
                            elif node.module in cat.HOST_PROCESS_MODULES:
                                star_imported = star_imported or any(
                                    alias.name == "*" for alias in node.names
                                )
                                imported_entries.update(
                                    alias.asname or alias.name
                                    for alias in node.names
                                    if cat._is_host_process_entry(node.module, alias.name)
                                )
                    uses_host_process_entry = (
                        star_imported
                        or any(
                            isinstance(node, ast.Attribute)
                            and isinstance(node.value, ast.Name)
                            and node.value.id in module_aliases
                            and cat._is_host_process_entry(module_aliases[node.value.id], node.attr)
                            for node in nodes
                        )
                        or any(
                            isinstance(node, ast.Name)
                            and isinstance(node.ctx, ast.Load)
                            and node.id in imported_entries
                            for node in nodes
                        )
                    )
                    uses_process_pool = any(
                        isinstance(node, ast.Attribute)
                        and node.attr == "ProcessPoolExecutor"
                        and (
                            (
                                isinstance(node.value, ast.Name)
                                and node.value.id in process_pool_aliases
                            )
                            or (
                                concurrent_futures_imported
                                and isinstance(node.value, ast.Attribute)
                                and node.value.attr == "futures"
                                and isinstance(node.value.value, ast.Name)
                                and node.value.value.id == "concurrent"
                            )
                        )
                        for node in nodes
                    )
                    if (
                        subprocess_imported
                        or multiprocessing_imported
                        or uses_host_process_entry
                        or uses_process_pool
                    ):
                        issues.append(
                            issue(
                                "runtime_incompatible_script",
                                "研究沙箱禁止派生进程或执行宿主命令；检查仅静态分析脚本，不执行脚本",
                                file["path"],
                            )
                        )
                    if (
                        modules & {"pip", "ensurepip", "setuptools", "distutils"}
                        or ("install" in strings and strings & {"pip", "pip3", "uv", "conda"})
                        or any(
                            re.search(r"\b(?:pip3?|uv pip|conda)\s+install\b", text)
                            for text in strings
                        )
                    ):
                        issues.append(
                            issue(
                                "installer_forbidden",
                                "包内不得包含依赖安装脚本；审查确认不授予安装权限",
                                file["path"],
                            )
                        )
                    external_modules = (
                        modules - sys.stdlib_module_names - {"research_helpers"} - local_roots
                    )
                    installed_modules = (
                        self._installed_module_distributions(external_modules)
                        if external_modules
                        else {}
                    )
                    for module in external_modules:
                        if module not in installed_modules and f"scripts/{module}.py" not in {
                            f["path"] for f in draft["files"]
                        }:
                            issues.append(
                                issue(
                                    "dependency_missing",
                                    f"脚本导入模块未安装：{module}",
                                    file["path"],
                                )
                            )
                except (SyntaxError, UnicodeDecodeError, RecursionError):
                    issues.append(
                        issue("script_invalid", "研究 Python 脚本语法不正确", file["path"])
                    )
        state = (
            "blocked_dependencies"
            if issues and all(i["code"].startswith("dependency_") for i in issues)
            else "invalid" if issues else "draft"
        )
        return {
            "valid": not issues,
            "status": state,
            "issues": issues,
            "bindings": bindings,
            "checked_at": time.time(),
            "executes_code": False,
        }

    def check(self, cid):
        cat = _facade()
        row = self.row(cid)
        result = self.validate(row["kind"], row["draft"])
        row["checks"] = result
        if not row["version"]:
            row["status"] = result["status"]
        self.save()
        cat.log.info(
            "capability_checked",
            capability_id=cid,
            valid=result["valid"],
            issue_count=len(result["issues"]),
        )
        return result
