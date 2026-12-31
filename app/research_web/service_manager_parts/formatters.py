"""Human-readable terminal formatters for Research Web service status and doctor output."""

from __future__ import annotations

from typing import Any


def format_status(status: dict[str, Any]) -> str:
    lines = []
    for role in ("web",):
        item = status["services"][role]
        if item.get("ready") or item.get("healthy"):
            summary = "healthy"
        elif (
            item.get("state", "missing") == "missing"
            and item.get("process", "missing") == "missing"
            and item.get("port_state", "closed") == "closed"
        ):
            summary = "stopped"
        else:
            summary = "not ready"
        lines.append(
            f"{role}: {summary} "
            f"(state={item.get('state', 'unknown')}, "
            f"process={item.get('process', 'unknown')}, "
            f"ownership={item.get('ownership', 'unknown')}, "
            f"port={item.get('port_state', 'unknown')}:{item.get('port', '-')}, "
            f"protocol={item.get('protocol', 'not_run')}, "
            f"ready={'yes' if item.get('ready', item.get('healthy')) else 'no'}, "
            f"pid={item.get('pid') or '-'})"
        )
        issues = item.get("issues", [])
        if issues:
            lines.append(f"  issues: {', '.join(issues)}")
    warnings = status.get("warnings", [])
    if warnings:
        lines.append(f"warnings: {', '.join(warnings)}")
    lines.append(f"url: {status['url']}")
    return "\n".join(lines)


def format_tabbit_status(status: dict[str, Any]) -> str:
    """Render diagnostics without paths, page metadata, cookies, or content."""
    return "\n".join(
        [
            f"status: {status.get('status') or 'error'}",
            f"browser automation: {'enabled' if status.get('browser_enabled') else 'disabled'}",
            f"web_fetch takeover: {'enabled' if status.get('web_fetch_enabled') else 'disabled'}",
            f"plugin: {status.get('plugin_version') or 'unknown'}",
            f"browser: {status.get('browser_version') or 'unknown'}",
            f"launcher: {'available' if status.get('launcher_present') else 'missing'}",
            f"online instances: {status.get('online_instances') or 0}",
            f"selected instance: {status.get('selected_instance') or '-'}",
            f"restart required: {'yes' if status.get('restart_required') else 'no'}",
        ]
    )


def format_doctor_status(status: dict[str, Any]) -> str:
    """Render the safe doctor projection for a terminal."""
    harnesses = status.get("external_harnesses", {})
    ready_harnesses = harnesses.get("ready_providers", []) if isinstance(harnesses, dict) else []
    lines = [
        "Installation: "
        + ("ready" if status.get("installation_ok", status.get("ok")) else "needs attention"),
        f"Product: {'ready' if status.get('product_ready') else 'not ready'}",
        f"Model: {'ready' if status.get('model_ready') else 'not ready'}",
        f"Web access: {status.get('web_access', {}).get('mode', 'unknown')}",
        f"Python: {status.get('python', {}).get('version') or 'missing'}",
        "Web lock: "
        + ("verified" if status.get("python", {}).get("lock_matches_manifest") else "invalid"),
        f"CJPY: {status.get('cjpy', {}).get('version') or 'missing'}",
        f"Node: {status.get('node', {}).get('version') or 'missing'}",
        "External harnesses: "
        + (f"ready ({', '.join(ready_harnesses)})" if ready_harnesses else "none detected"),
        f"Shell UI: {status.get('shell_frontend', {}).get('status', 'unknown')}",
    ]
    research_bot = status.get("research_bot", {})
    lines.append(f"Research Bot configuration: {research_bot.get('configuration', 'unknown')}")
    item = status.get("services", {}).get("web", {})
    lines.append(
        f"Web {item.get('port', 8088)}: "
        f"{'healthy' if item.get('ready', item.get('healthy')) else 'not ready'} "
        f"(state={item.get('state', 'unknown')}, "
        f"process={item.get('process', 'unknown')}, "
        f"ownership={item.get('ownership', 'unknown')}, "
        f"port={item.get('port_state', 'unknown')}, "
        f"protocol={item.get('protocol', 'not_run')})"
    )
    lines.extend(
        [
            "issues: " + (", ".join(status.get("issues", [])) or "none"),
            "warnings: " + (", ".join(status.get("warnings", [])) or "none"),
        ]
    )
    return "\n".join(lines)
