"""Native execution, session/report monitoring, target resolution, and resume mixin."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Sequence
from zoneinfo import ZoneInfo

from research_workbench_entrypoint.resident.admission import research_admission

from ...maintenance import task_admission
from ..models import AutomationError
from ._common import _canonical_sha, _facade, _id_digest


class ExecutionMixin:
    """Execute and resume native Claw, report workflow, dossier scan, and bot runs."""

    @research_admission
    @task_admission(background=True)
    async def _execute(self, run_id: str) -> None:
        svc = _facade()
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            if not svc.handoff.allow_research(self, row):
                return
            row["research_status"] = "running"
            row["updated_at"] = time.time()
            self.store.save()
            self._notify_research()
            self._require_eligible(automation)
            try:
                self._recheck_run(automation, row)
            except AutomationError as exc:
                if exc.code == "readiness_access_denied":
                    row["denied_before_execution"] = True
                raise
            result = self.executor(self._public(automation), self._public(row))
            if inspect.isawaitable(result):
                result = await result
            if not isinstance(result, dict):
                raise TypeError("automation_executor_invalid")
            row.update(
                research_status=result.get("status", "completed"),
                session_id=result.get("session_id"),
                report_run_id=result.get("report_run_id"),
                summary=result.get("summary"),
                artifacts=result.get("artifacts", []),
                failure_code=result.get("failure_code"),
                updated_at=time.time(),
            )
            # Persist the recovery obligation alongside completion, before any send.
            if (
                row["research_status"] == "completed"
                and not result.get("suppress_delivery")
                and automation.get("delivery", {}).get("channel_ids")
            ):
                row["delivery_status"] = "pending"
                if self._needs_window(row):
                    row["correction_required"] = True
            else:
                self.store.save()
        except svc.handoff.Paused:
            return
        except asyncio.CancelledError:
            if row.get("research_status") == "completed":
                row.update(
                    delivery_status="failed",
                    delivery_failure_code="service_stopped",
                    updated_at=time.time(),
                )
            else:
                row.update(
                    research_status="interrupted",
                    failure_code="service_stopped",
                    updated_at=time.time(),
                )
            self.store.save()
            raise
        except svc.MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - persist every executor failure.
            row.update(
                research_status=(
                    "interrupted"
                    if getattr(exc, "code", None)
                    in {"native_submission_unconfirmed", "admission_unknown"}
                    else "failed"
                ),
                failure_code=getattr(exc, "code", "research_failed"),
                updated_at=time.time(),
            )
            self.store.save()
            svc.log.error(
                "automation_run_failed",
                automation_id_digest=_id_digest(automation["id"]),
                error_type=type(exc).__name__,
            )
        else:
            if row["research_status"] == "completed" and not result.get("suppress_delivery"):
                await self._deliver_completed(automation, row)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    def _resolve_target(self, kind: str, target_id: str, version: int) -> dict:
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        if kind == "dossier_scan":
            from ...dossiers.scans import DossierSignals

            return DossierSignals(self.research).definition(target_id, version)
        if kind in {"skill", "workflow"}:
            selection = self.research.capabilities.selection(target_id, version)
            if selection["kind"] != kind:
                raise AutomationError("能力类型不匹配", "target_kind_conflict", 409)
            return {
                "version": selection["version"],
                "sha256": selection["sha256"],
                "formats": selection.get("default_formats", []),
            }
        manifest = self.research.report_workflows.catalog.manifest(target_id, version)
        payload = manifest.model_dump(mode="json")
        return {
            "version": version,
            "sha256": _canonical_sha(payload),
            "formats": payload.get("delivery", {}).get("formats", []),
        }

    @research_admission
    async def _resume(self, run_id: str) -> None:
        svc = _facade()
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            self._require_eligible(automation)
            self._recheck_run(automation, row)
            if not svc.handoff.allow_research(self, row, "resume"):
                return
            if self.resume_executor is not None:
                resumed = self.resume_executor(run_id)
                if resumed is not None:
                    await resumed
                    return
            if row.get("report_run_id"):
                if automation["target"]["kind"] != "report_workflow":
                    raise AutomationError(
                        "原生运行关联类型不匹配", "automation_reference_conflict", 409
                    )
                result = await self._monitor_report_run(
                    row["report_run_id"],
                    automation.get("mcp_tools", []),
                    expected_target=automation["target"],
                    automation_run_id=run_id,
                )
            elif row.get("session_id"):
                if automation["target"]["kind"] == "report_workflow":
                    raise AutomationError("缺少报告运行关联", "automation_reference_conflict", 409)
                detail = await self.research.detail(row["session_id"])
                if detail.get("status") not in {
                    "running",
                    "queued",
                    "pending",
                    "waiting",
                    "waiting_input",
                    "waiting_approval",
                    "awaiting_approval",
                    "busy",
                    "cancelling",
                    "completed",
                    "incomplete",
                    "blocked",
                    "failed",
                    "cancelled",
                    "interrupted",
                    "disconnected",
                }:
                    raise AutomationError(
                        "原生任务提交尚未得到证据确认；未重新发送",
                        "native_submission_unconfirmed",
                        409,
                    )
                self._bind_mcp(row["session_id"], automation.get("mcp_tools", []))
                if automation.get("research_task", {}).get("bot") is not None:
                    result = await self._monitor_session(
                        row["session_id"], initial=detail, summary_limit=65536
                    )
                else:
                    result = await self._monitor_session(row["session_id"], initial=detail)
            else:
                raise RuntimeError("automation_resume_reference_missing")
            if automation.get("research_task", {}).get("bot") is not None:
                from ...research_bots import ResearchBots

                ResearchBots(self.research).finish(row, result)
            row.update(
                research_status=result["status"],
                summary=result.get("summary"),
                artifacts=result.get("artifacts", []),
                failure_code=result.get("failure_code"),
                updated_at=time.time(),
            )
            if (
                row["research_status"] == "completed"
                and automation.get("delivery", {}).get("channel_ids")
                and not result.get("suppress_delivery")
            ):
                row["delivery_status"] = "pending"
                if self._needs_window(row):
                    row["correction_required"] = True
            else:
                self.store.save()
        except asyncio.CancelledError:
            if row.get("research_status") == "completed":
                row.update(
                    delivery_status="failed",
                    delivery_failure_code="service_stopped",
                    updated_at=time.time(),
                )
                self.store.save()
            raise
        except svc.MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - unresolved recovery becomes interrupted.
            code = getattr(exc, "code", "service_restarted")
            row.update(
                research_status="failed" if code == "bot_result_invalid" else "interrupted",
                failure_code=code,
                updated_at=time.time(),
            )
            self.store.save()
            svc.log.warning("automation_resume_failed", error_type=type(exc).__name__)
        else:
            if row["research_status"] == "completed" and not result.get("suppress_delivery"):
                await self._deliver_completed(automation, row)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    @staticmethod
    def _session_summary(detail: dict, limit: int = 4000) -> str | None:
        messages = detail.get("messages") or []
        for item in reversed(messages):
            if item.get("role") == "assistant" and isinstance(item.get("text"), str):
                return item["text"][:limit]
        return None

    async def _monitor_session(
        self, session_id: str, *, initial: dict | None = None, summary_limit: int = 4000
    ) -> dict:
        svc = _facade()
        while True:
            detail = initial if initial is not None else await self.research.detail(session_id)
            initial = None
            status = detail.get("status")
            if detail.get("execution_restricted") is True:
                svc.log.warning("automation_native_child_state_unverified")
                return {
                    "status": "failed",
                    "failure_code": "native_child_state_unverified",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status == "completed":
                return {
                    "status": "completed",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status in {"incomplete", "blocked"} and detail.get("can_cancel") is not True:
                svc.log.warning("automation_session_terminal_incomplete", status=status)
                return {
                    "status": "failed",
                    "failure_code": f"session_{status}",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status in {"failed", "cancelled", "interrupted", "disconnected"}:
                return {
                    "status": "failed" if status == "failed" else "interrupted",
                    "failure_code": f"session_{status}",
                }
            await self.sleep(1)

    async def _monitor_report_run(
        self,
        report_run_id: str,
        tools: Sequence[dict],
        *,
        expected_target: dict | None = None,
        automation_run_id: str | None = None,
    ) -> dict:
        bound_session = None
        while True:
            report = self.research.report_workflows.runtime._run(report_run_id)
            if expected_target is not None and (
                report.get("id") != report_run_id
                or report.get("workflow_id") != expected_target["id"]
                or report.get("version") != expected_target["version"]
            ):
                raise AutomationError(
                    "报告运行不属于锁定任务", "automation_reference_conflict", 409
                )
            if report.get("session_id") and report["session_id"] != bound_session:
                if automation_run_id is not None:
                    await self._checkpoint_report_reference(automation_run_id, report)
                self._bind_mcp(report["session_id"], tools)
                bound_session = report["session_id"]
            status = report.get("status")
            if status == "completed":
                return {
                    "status": "completed",
                    "session_id": report.get("session_id"),
                    "artifacts": report.get("artifacts", []),
                }
            if status not in {
                "queued",
                "preparing_data",
                "running",
                "blocked_approval",
                "validating",
            }:
                return {
                    "status": "failed" if status not in {"cancelled"} else "interrupted",
                    "failure_code": report.get("failure_code") or f"report_{status}",
                    "session_id": report.get("session_id"),
                }
            await self.sleep(1)

    def _bind_mcp(self, session_id: str, tools: Sequence[dict]) -> None:
        for tool in tools:
            self.research.mcp_runtime.authorize_session(
                session_id,
                **{
                    key: tool[key]
                    for key in (
                        "installation_id",
                        "version",
                        "tool_name",
                        "schema_sha256",
                    )
                },
            )
        if tools:
            self.research.mcp_runtime.register_automation_session(session_id, tools)

    async def _execute_native(self, automation: dict, run: dict) -> dict:
        svc = _facade()
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        target = automation["target"]
        if target["kind"] == "dossier_scan":
            from ...dossiers.scans import DossierSignals

            return await DossierSignals(self.research).scheduled(target["id"], run["id"])
        if target["kind"] == "report_workflow":
            runtime = self.research.report_workflows.runtime
            existing_reports = set(runtime.catalog.data["runs"])
            returned = await runtime.start_run(
                target["id"], trigger="automation", version=target["version"]
            )
            report_id = returned.get("id")
            if not isinstance(report_id, str) or not report_id:
                raise AutomationError("缺少可信报告运行关联", "automation_reference_invalid", 409)
            if report_id in existing_reports or report_id not in runtime.catalog.data["runs"]:
                raise AutomationError(
                    "报告运行未证明为本次创建", "automation_reference_conflict", 409
                )
            report = runtime._run(report_id)
            if report.get("id") != report_id or report.get("trigger") != "automation":
                raise AutomationError("报告运行归属无法确认", "automation_reference_conflict", 409)
            await self._checkpoint_report_reference(run["id"], report, newly_created=True)
            result = await self._monitor_report_run(
                report["id"],
                automation["mcp_tools"],
                expected_target=target,
                automation_run_id=run["id"],
            )
            return {
                **result,
                "session_id": result.get("session_id") or report.get("session_id"),
                "report_run_id": report["id"],
            }
        bot = automation.get("research_task", {}).get("bot")
        bot_prompt = None
        bot_service = None
        if bot is not None:
            from ...research_bots import ResearchBots

            bot_service = ResearchBots(self.research)
            actual_run = self._run_row(run["id"])
            if actual_run.get("bot_fingerprint") and svc.handoff.affected(self, actual_run):
                # Frozen source material must not be fetched again under a new identity.
                actual_run["handoff_steps"]["prepare"] = {
                    "paused": "frozen_materials_review_required",
                    "version": actual_run["definition_version"],
                }
                actual_run["research_status"] = "queued"
                self.store.save()
                raise svc.handoff.Paused
            bot_prompt = await bot_service.prepare(automation, actual_run)
            if bot_prompt is None:
                return {
                    "status": "completed",
                    "summary": "没有新的匹配资讯，未调用模型",
                    "suppress_delivery": True,
                }
        actual_run = self._run_row(run["id"])
        if bot is not None and not svc.handoff.allow_research(self, actual_run, "create_session"):
            actual_run["research_status"] = "queued"
            self.store.save()
            raise svc.handoff.Paused
        if actual_run.get("handoff_unsent_session") and actual_run.get("session_id"):
            session = {"id": actual_run["session_id"]}
        elif target["kind"] == "research_task":
            session = await self.research.create_automation_research_session(
                automation["name"],
                automation["research_task"],
                **(
                    {"model_profile_id": automation["model_profile_id"]}
                    if "model_profile_id" in automation
                    else {}
                ),
            )
        else:
            session = await self.research.create("claw", f"{automation['name']} · Automation")
        session_id = session.get("id")
        self._persist_native_reference(run["id"], session_id=session_id)
        assert isinstance(session_id, str)
        if not svc.handoff.allow_research(self, actual_run, "submit"):
            actual_run.update(handoff_unsent_session=True, research_status="queued")
            self.store.save()
            raise svc.handoff.Paused
        if actual_run.pop("handoff_unsent_session", False):
            self.store.save()
        self._bind_mcp(session_id, automation["mcp_tools"])
        arguments = {"formats": automation["output_formats"]}
        prompt = automation["input_template"]
        if bot_service is not None:
            prompt = bot_prompt
            arguments["_research_bot_run_id"] = run["id"]
        if target["kind"] == "research_task":
            arguments["tool_ids"] = automation["research_task"]["approved_tools"]
            prompt += "\n\n输出要求：" + automation["research_task"]["output_requirements"]
            timezone = automation["schedule"]["timezone"]
            executed_at = self.now().astimezone(ZoneInfo(timezone))
            formats = ", ".join(automation["output_formats"]) or "仅对话回复（未请求文件格式）"
            prompt += (
                f"\n\n本次实际执行时间：{executed_at.isoformat()}；时区：{timezone}。"
                "“今日”以该实际执行日期为准，不得沿用历史样例日期。"
                "收盘前执行时不得声称当日已经收盘；交易状态与数据日期须依实际可核对来源标注，"
                "无法核实时明确写未取得或受限，不得编造收盘数据。"
                f"\n只生成明确请求的文件格式：{formats}；文件写入本会话 outputs/ 目录。"
                "不得额外生成未请求的格式；不得枚举 cwd 或宿主目录、扫描主机文件、"
                "读取会话范围外的文件。仅使用已批准资料范围及工具完成任务。"
            )
            if (
                automation["output_formats"]
                and "research_run_script" in automation["research_task"]["approved_tools"]
            ):
                prompt += (
                    "\n文件交付顺序：完成必要取证后，立即调用 research_run_script 生成实际文件，"
                    "再用同一工具读回核对内容，最后才发最终答复。"
                    "联网检索控制在四轮内；取不到的专业数据写明缺口，不要反复重试不可用工具。"
                    "Markdown 可直接用 Path('outputs/报告.md').write_text(完整正文, encoding='utf-8')。"
                    "所有请求章节应有真实内容或具体缺口；不要写空白占位文件。"
                    "没有收到生成工具的成功结果就不能宣称文件已交付，也不能以‘现在生成文件’的承诺结束。"
                )
        else:
            arguments.update(capability_id=target["id"], capability_version=target["version"])
        admission = await self.research.send(
            session_id,
            prompt,
            f"automation:{run['id']}",
            **arguments,
        )
        if not isinstance(admission, dict) or admission.get("accepted") is not True:
            raise AutomationError(
                "原生任务提交尚未确认；未继续监控或重新发送",
                "native_submission_unconfirmed",
                409,
            )
        result = (
            await self._monitor_session(session_id, summary_limit=65536)
            if bot_service
            else await self._monitor_session(session_id)
        )
        if bot_service is not None:
            bot_service.finish(self._run_row(run["id"]), result)
        return {**result, "session_id": session_id}
