import { execFile, spawn } from "node:child_process";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export const ADAPTER_TYPE = "antigravity_local";
export const ADAPTER_LABEL = "Antigravity (agy)";
export const DEFAULT_COMMAND = path.join(os.homedir(), ".local", "bin", "agy");
export const DEFAULT_CWD = path.join(os.homedir(), ".research-workbench", "paperclip-workspace");
export const DEFAULT_MODEL = "gemini-4-neon-high";
export const DEFAULT_EFFORT = "high";
export const DEFAULT_MODE = "auto";
export const DEFAULT_TIMEOUT_SEC = 180;
export const DEFAULT_GRACE_SEC = 10;

const VALID_EFFORTS = ["low", "medium", "high", "xhigh"];
const VALID_MODES = ["auto", "accept-edits", "plan"];
const MODELS_CACHE_TTL_MS = 60_000;

export const STATIC_MODELS = Object.freeze([
  { id: "gemini-4-neon-high", label: "Gemini Neon (High)" },
  { id: "gemini-4-neon-xhigh", label: "Gemini Neon (XHigh)" },
  { id: "gemini-4-neon-medium", label: "Gemini Neon (Medium)" },
  { id: "gemini-4-neon-low", label: "Gemini Neon (Low)" },
  { id: "gemini-4-carbon-medium", label: "Gemini Carbon (Medium)" },
  { id: "gemini-4-carbon-high", label: "Gemini Carbon (High)" },
  { id: "gemini-4-carbon-low", label: "Gemini Carbon (Low)" },
  { id: "gemini-helium-high", label: "Gemini Helium (High)" },
  { id: "gemini-helium-xhigh", label: "Gemini Helium (XHigh)" },
  { id: "gemini-helium-medium", label: "Gemini Helium (Medium)" },
  { id: "gemini-helium-low", label: "Gemini Helium (Low)" },
  { id: "gemini-4-hydrogen-high", label: "Gemini Hydrogen (High)" },
  { id: "gemini-4-hydrogen-xhigh", label: "Gemini Hydrogen (XHigh)" },
  { id: "gemini-4-hydrogen-medium", label: "Gemini Hydrogen (Medium)" },
  { id: "gemini-4-hydrogen-low", label: "Gemini Hydrogen (Low)" },
  { id: "gemini-pro-orchestrator-neon", label: "Orchestrator (Neon)" },
  { id: "gemini-pro-orchestrator", label: "Orchestrator (Carbon)" },
  { id: "claude-opus-5-5-low", label: "Claude Opus 5.5 (Low)" },
  { id: "claude-opus-5-5-medium", label: "Claude Opus 5.5 (Medium)" },
  { id: "claude-opus-5-5-high", label: "Claude Opus 5.5 (High)" },
  { id: "claude-sonnet-5-5-low", label: "Claude Sonnet 5.5 (Low)" },
  { id: "claude-sonnet-5-5-medium", label: "Claude Sonnet 5.5 (Medium)" },
  { id: "claude-sonnet-5-5-high", label: "Claude Sonnet 5.5 (High)" },
].map((item) => Object.freeze(item)));

export const agentConfigurationDoc = `# Antigravity (agy) Local Adapter

Runs the local Google Antigravity CLI (\`agy\`) as a native Paperclip external adapter
with streaming NDJSON transcripts, multi-turn conversation resume (\`--conversation\`),
and isolated read-only research workspace execution.

## Core Configuration

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| cwd | text | \`${DEFAULT_CWD}\` | Working directory for \`agy\` runs |
| model | select | \`${DEFAULT_MODEL}\` | Antigravity model ID (refreshed from \`agy models\`) |
| effort | select | \`${DEFAULT_EFFORT}\` | Reasoning effort (\`low\`, \`medium\`, \`high\`, \`xhigh\`) |
| mode | select | \`${DEFAULT_MODE}\` | Execution mode (\`auto\`, \`accept-edits\`, \`plan\`) |
| timeoutSec | number | \`${DEFAULT_TIMEOUT_SEC}\` | Print mode timeout in seconds (\`--print-timeout\`) |
| command | text | \`${DEFAULT_COMMAND}\` | Path to the \`agy\` CLI binary |

## Session Continuity

Each successful run records \`{ conversationId, cwd, model }\` via \`sessionCodec\`.
Subsequent heartbeats or multi-turn chats in the same \`cwd\` automatically pass
\`--conversation <conversationId>\` to resume context.

## Research Workbench Read-Only Safety

When running in the isolated RWB workspace, \`AGENTS.md\` and \`CLAUDE.md\` provide
the read-only \`rwb_research_tool.py\` CLI and PIT governance rules (\`live_execution_enabled=0\`).
`;

let cachedModels = null;
let cachedModelsAt = 0;

function asNonEmptyString(value) {
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

function asPositiveNumber(value, fallback) {
  if (typeof value === "number" && Number.isFinite(value) && value > 0) return value;
  if (typeof value === "string" && value.trim().length > 0) {
    const parsed = Number(value);
    if (Number.isFinite(parsed) && parsed > 0) return parsed;
  }
  return fallback;
}

function asRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value : null;
}

function stripAnsi(text) {
  if (typeof text !== "string") return "";
  return text
    .replace(/\u001B\][^\u0007]*(?:\u0007|\u001B\\)/g, "")
    .replace(/\u001B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])/g, "");
}

export function redactSecrets(text, extraSecrets = []) {
  if (typeof text !== "string" || text.length === 0) return "";
  let out = text
    .replace(/\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi, "$1[REDACTED]")
    .replace(/\b(Basic\s+)[A-Za-z0-9+/=]{8,}/gi, "$1[REDACTED]")
    .replace(
      /((?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|authorization)\s*[:=]\s*["']?)[^\s"',;}{]{8,}/gi,
      "$1[REDACTED]"
    )
    .replace(
      /\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{16,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b/g,
      "[REDACTED]"
    );
  for (const secret of extraSecrets) {
    if (typeof secret === "string" && secret.length >= 8) {
      out = out.split(secret).join("[REDACTED]");
    }
  }
  return out;
}

export function parseAgyModelsOutput(rawOutput) {
  if (typeof rawOutput !== "string" || rawOutput.trim().length === 0) return [];
  const cleaned = stripAnsi(rawOutput);
  const seen = new Set();
  const parsed = [];

  for (const rawLine of cleaned.split("\n")) {
    // Spinner writes `\r...` segments before the real model entry on the same line.
    const segments = rawLine.split("\r");
    const candidate = segments[segments.length - 1].trim();
    if (!candidate) continue;
    if (/fetching available models/i.test(candidate)) continue;
    if (/^(?:error|warning|usage):/i.test(candidate)) continue;

    const match =
      candidate.match(/^([a-z0-9][a-z0-9._-]*-[a-z0-9._-]+)(?:\t+|\s+)(.+)$/) ||
      candidate.match(/^([a-z0-9][a-z0-9._-]{2,})(?:\t+|\s{2,})(.+)$/);
    if (!match) continue;
    const id = match[1].trim();
    const label = match[2].trim();
    if (!id || !label || seen.has(id)) continue;
    seen.add(id);
    parsed.push({ id, label });
  }

  // Ensure preferred default model stays first when present.
  const defaultIdx = parsed.findIndex((m) => m.id === DEFAULT_MODEL);
  if (defaultIdx > 0) {
    const [preferred] = parsed.splice(defaultIdx, 1);
    parsed.unshift(preferred);
  }
  return parsed;
}

export function resolveAgyCommand(config = {}) {
  return (
    asNonEmptyString(config?.command) ||
    asNonEmptyString(config?.agyCommand) ||
    asNonEmptyString(process.env.AGY_COMMAND) ||
    DEFAULT_COMMAND
  );
}

export function resolveAgyCwd(ctx = {}, config = {}) {
  const workspace = asRecord(ctx?.context?.paperclipWorkspace);
  return (
    asNonEmptyString(config?.cwd) ||
    asNonEmptyString(workspace?.cwd) ||
    asNonEmptyString(config?.workspaceDir) ||
    DEFAULT_CWD
  );
}

export async function listModels(options = {}) {
  const forceRefresh = options.forceRefresh === true;
  const now = Date.now();
  if (!forceRefresh && cachedModels && now - cachedModelsAt < MODELS_CACHE_TTL_MS) {
    return cachedModels.map((m) => ({ ...m }));
  }

  const command = options.command || resolveAgyCommand(options.config);
  const timeoutMs = asPositiveNumber(options.timeoutMs, 15_000);
  try {
    const { stdout } = await execFileAsync(command, ["models"], {
      timeout: timeoutMs,
      maxBuffer: 1024 * 1024,
      env: process.env,
    });
    const parsed = parseAgyModelsOutput(stdout);
    if (parsed.length > 0) {
      cachedModels = parsed;
      cachedModelsAt = now;
      return parsed.map((m) => ({ ...m }));
    }
  } catch {
    // Fall back gracefully to verified static catalog.
  }

  return STATIC_MODELS.map((m) => ({ ...m }));
}

export async function refreshModels(options = {}) {
  return listModels({ ...options, forceRefresh: true });
}

export function buildConfigSchema(modelsList = STATIC_MODELS) {
  const effectiveModels =
    Array.isArray(modelsList) && modelsList.length > 0 ? modelsList : STATIC_MODELS;
  return {
    fields: [
      {
        key: "cwd",
        label: "Working directory",
        type: "text",
        default: DEFAULT_CWD,
        required: true,
        hint: "Isolated workspace directory for Antigravity (agy) execution.",
      },
      {
        key: "model",
        label: "Model",
        type: "select",
        default: DEFAULT_MODEL,
        options: effectiveModels.map((m) => ({ value: m.id, label: m.label })),
        hint: "Antigravity model ID (default: gemini-4-neon-high).",
      },
      {
        key: "effort",
        label: "Reasoning effort",
        type: "select",
        default: DEFAULT_EFFORT,
        options: [
          { value: "low", label: "Low" },
          { value: "medium", label: "Medium" },
          { value: "high", label: "High" },
          { value: "xhigh", label: "Extra High (XHigh)" },
        ],
        hint: "Passed to agy via --effort.",
      },
      {
        key: "mode",
        label: "Execution mode",
        type: "select",
        default: DEFAULT_MODE,
        options: [
          { value: "auto", label: "Auto" },
          { value: "accept-edits", label: "Accept Edits" },
          { value: "plan", label: "Plan (Read-Only)" },
        ],
        hint: "Passed to agy via --mode.",
      },
      {
        key: "timeoutSec",
        label: "Timeout (seconds)",
        type: "number",
        default: DEFAULT_TIMEOUT_SEC,
        hint: "Maximum execution time per turn (--print-timeout <sec>s).",
      },
      {
        key: "command",
        label: "CLI command",
        type: "text",
        default: DEFAULT_COMMAND,
        hint: "Path to the local agy binary.",
      },
      {
        key: "promptTemplate",
        label: "Prompt template",
        type: "textarea",
        hint: "Optional custom prompt template supporting {{agentName}}, {{taskTitle}}, {{taskBody}}, {{runId}}.",
      },
    ],
  };
}

export async function getConfigSchema() {
  const modelsList = await listModels();
  return buildConfigSchema(modelsList);
}

export const sessionCodec = {
  deserialize(raw) {
    const rec = asRecord(raw);
    if (!rec) return null;
    const conversationId =
      asNonEmptyString(rec.conversationId) ||
      asNonEmptyString(rec.conversation_id) ||
      asNonEmptyString(rec.sessionId);
    if (!conversationId) return null;
    const out = { conversationId };
    const cwd = asNonEmptyString(rec.cwd);
    const model = asNonEmptyString(rec.model);
    if (cwd) out.cwd = cwd;
    if (model) out.model = model;
    return out;
  },

  serialize(params) {
    const rec = asRecord(params);
    if (!rec) return null;
    const conversationId =
      asNonEmptyString(rec.conversationId) ||
      asNonEmptyString(rec.conversation_id) ||
      asNonEmptyString(rec.sessionId);
    if (!conversationId) return null;
    const out = { conversationId };
    const cwd = asNonEmptyString(rec.cwd);
    const model = asNonEmptyString(rec.model);
    if (cwd) out.cwd = cwd;
    if (model) out.model = model;
    return out;
  },

  getDisplayId(params) {
    const rec = asRecord(params);
    if (!rec) return null;
    const id =
      asNonEmptyString(rec.conversationId) ||
      asNonEmptyString(rec.conversation_id) ||
      asNonEmptyString(rec.sessionId);
    return id ? id.slice(0, 16) : null;
  },
};

function normalizeDesiredSkills(config) {
  const sync = asRecord(config?.paperclipSkillSync);
  const rawList = Array.isArray(sync?.desiredSkills) ? sync.desiredSkills : [];
  const keys = [];
  for (const item of rawList) {
    const key =
      typeof item === "string"
        ? asNonEmptyString(item)
        : asNonEmptyString(asRecord(item)?.key);
    if (key && !keys.includes(key)) keys.push(key);
  }
  return keys;
}

function buildAntigravitySkillSnapshot(config, overrideDesiredSkills = null) {
  const runtimeEntries = Array.isArray(config?.paperclipRuntimeSkills)
    ? config.paperclipRuntimeSkills.filter((entry) => asRecord(entry) && asNonEmptyString(entry.key))
    : [];
  const desiredSkills = Array.isArray(overrideDesiredSkills)
    ? Array.from(new Set(overrideDesiredSkills.filter((k) => typeof k === "string" && k.trim().length > 0)))
    : normalizeDesiredSkills(config);
  const desiredSet = new Set(desiredSkills);
  const seenKeys = new Set();
  const entries = [];

  for (const entry of runtimeEntries) {
    const key = String(entry.key).trim();
    seenKeys.add(key);
    const desired = desiredSet.has(key);
    entries.push({
      key,
      runtimeName: asNonEmptyString(entry.runtimeName) || key.split("/").pop() || key,
      desired,
      managed: true,
      state: desired ? "configured" : "available",
      origin: "company_managed",
      originLabel: "Managed by Paperclip",
      locationLabel: "Antigravity runtime prompt bundle",
      readOnly: false,
      sourcePath: asNonEmptyString(entry.source) || null,
      targetPath: null,
      detail: desired
        ? "Attached to this Antigravity agent and injected into prompt context at run time."
        : null,
    });
  }

  for (const key of desiredSkills) {
    if (seenKeys.has(key)) continue;
    entries.push({
      key,
      runtimeName: key.split("/").pop() || key,
      desired: true,
      managed: true,
      state: "configured",
      origin: "company_managed",
      originLabel: "Managed by Paperclip",
      locationLabel: "Antigravity runtime prompt bundle",
      readOnly: false,
      sourcePath: null,
      targetPath: null,
      detail: "Configured in Paperclip skill bindings for Antigravity execution.",
    });
  }

  return {
    adapterType: ADAPTER_TYPE,
    supported: true,
    mode: "ephemeral",
    desiredSkills,
    entries,
    warnings: [],
  };
}

export async function listSkills(ctx) {
  return buildAntigravitySkillSnapshot(ctx?.config || {});
}

export async function syncSkills(ctx, desiredSkills) {
  return buildAntigravitySkillSnapshot(ctx?.config || {}, desiredSkills);
}

function renderSimpleTemplate(template, vars) {
  return template.replace(/\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}/g, (_match, rawKey) => {
    const parts = rawKey.split(".");
    let cur = vars;
    for (const part of parts) {
      if (cur && typeof cur === "object" && part in cur) {
        cur = cur[part];
      } else {
        return "";
      }
    }
    if (cur === null || cur === undefined) return "";
    return typeof cur === "string" ? cur : JSON.stringify(cur);
  });
}

function extractContextPrompt(context) {
  if (!context || typeof context !== "object") return "";
  const candidates = [
    context.paperclipWakePrompt,
    context.wakePrompt,
    context.prompt,
    context.userPrompt,
    context.message,
    context.chatMessage,
  ];
  for (const value of candidates) {
    const text = asNonEmptyString(value);
    if (text) return text;
  }
  const wake = asRecord(context.paperclipWake);
  if (wake) {
    const wakeCandidates = [wake.prompt, wake.message, wake.commentBody, wake.body, wake.reason];
    for (const value of wakeCandidates) {
      const text = asNonEmptyString(value);
      if (text) return text;
    }
  }
  return "";
}

export async function buildPrompt(ctx, config = {}, options = {}) {
  const context = asRecord(ctx?.context) || {};
  const agentName = asNonEmptyString(ctx?.agent?.name) || "Antigravity Agent";
  const agentId = asNonEmptyString(ctx?.agent?.id) || "";
  const companyId = asNonEmptyString(ctx?.agent?.companyId) || "";
  const runId = asNonEmptyString(ctx?.runId) || "";
  const taskId =
    asNonEmptyString(context.taskId) ||
    asNonEmptyString(context.issueId) ||
    asNonEmptyString(config.taskId) ||
    "";
  const taskTitle =
    asNonEmptyString(context.taskTitle) ||
    asNonEmptyString(context.issueTitle) ||
    asNonEmptyString(config.taskTitle) ||
    "";
  const taskBody =
    asNonEmptyString(context.taskBody) ||
    asNonEmptyString(context.issueDescription) ||
    asNonEmptyString(config.taskBody) ||
    "";
  const wakeReason =
    asNonEmptyString(context.wakeReason) ||
    asNonEmptyString(config.wakeReason) ||
    "";
  const paperclipApiUrl =
    asNonEmptyString(config.paperclipApiUrl) ||
    asNonEmptyString(process.env.PAPERCLIP_API_URL) ||
    "http://127.0.0.1:8090/api";

  const sections = [];

  sections.push(
    [
      `You are "${agentName}", an AI research agent in Paperclip.`,
      "Paperclip runtime identity:",
      `- Agent ID: ${agentId || "(unset)"}`,
      `- Company ID: ${companyId || "(unset)"}`,
      `- Run ID: ${runId || "(unset)"}`,
      `- API Base: ${paperclipApiUrl} (credentials available via $PAPERCLIP_API_KEY, $PAPERCLIP_RUN_ID, $PAPERCLIP_AGENT_ID, $PAPERCLIP_COMPANY_ID; never echo token values)`,
      "- Read-Only Research Constraint: live_execution_enabled=0. Do not modify source repositories or execute live orders. Use AGENTS.md / CLAUDE.md and the local read-only rwb_research_tool.py CLI for WorkDisk/F5/Pilot evidence.",
    ].join("\n")
  );

  // Include managed agent instructions bundle on fresh runs (or when requested).
  const instructionsPath = asNonEmptyString(config.instructionsFilePath);
  if (instructionsPath && !options.resumedSession) {
    try {
      const instructions = (await fsp.readFile(instructionsPath, "utf-8")).trim();
      if (instructions) {
        sections.push(`## Agent Instructions (${path.basename(instructionsPath)})\n\n${instructions}`);
      }
    } catch {
      // Non-fatal: workspace AGENTS.md / CLAUDE.md still apply.
    }
  }

  // Note workspace MCP presence without exposing bearer tokens.
  if (options.hasWorkspaceMcpJson) {
    sections.push(
      "Note: Workspace `.mcp.json` is present alongside `AGENTS.md` / `CLAUDE.md`. Prefer calling the read-only `rwb_research_tool.py` CLI documented in `AGENTS.md` when querying WorkDisk, F5 K-line, or Pilot A/B evidence."
    );
  }

  const directPrompt =
    asNonEmptyString(ctx?.prompt) ||
    asNonEmptyString(config.prompt) ||
    extractContextPrompt(context);
  const taskMarkdown = asNonEmptyString(context.paperclipTaskMarkdown);
  const sessionHandoff = asNonEmptyString(context.paperclipSessionHandoffMarkdown);

  const template = asNonEmptyString(ctx?.promptTemplate) || asNonEmptyString(config.promptTemplate);
  const vars = {
    agentId,
    agentName,
    companyId,
    runId,
    taskId,
    taskTitle,
    taskBody,
    wakeReason,
    paperclipApiUrl,
    agent: ctx?.agent || {},
    run: { id: runId },
    context,
  };

  if (directPrompt) {
    sections.push(`## Current Task / Request\n\n${directPrompt}`);
  } else if (taskTitle || taskBody) {
    const taskLines = ["## Current Task"];
    if (taskId) taskLines.push(`Task ID: ${taskId}`);
    if (taskTitle) taskLines.push(`Title: ${taskTitle}`);
    if (taskBody) taskLines.push("", taskBody);
    sections.push(taskLines.join("\n"));
  }

  if (sessionHandoff) {
    sections.push(sessionHandoff);
  }
  if (taskMarkdown && taskMarkdown !== directPrompt) {
    sections.push(taskMarkdown);
  }
  if (template) {
    const rendered = renderSimpleTemplate(template, vars).trim();
    if (rendered) sections.push(rendered);
  }

  if (!directPrompt && !taskTitle && !taskBody && !taskMarkdown && !template) {
    const reasonText = wakeReason ? `Wake reason: ${wakeReason}. ` : "";
    sections.push(
      `${reasonText}Check your assigned Paperclip context and report readiness concisely.`
    );
  }

  return sections.join("\n\n").trim();
}

export async function inspectWorkspaceMcpConfig(cwd) {
  const mcpPath = path.join(cwd, ".mcp.json");
  try {
    const raw = await fsp.readFile(mcpPath, "utf-8");
    const parsed = JSON.parse(raw);
    const servers = asRecord(parsed?.mcpServers);
    if (!servers || Object.keys(servers).length === 0) {
      return { exists: true, serverNames: [] };
    }
    return { exists: true, serverNames: Object.keys(servers) };
  } catch {
    return { exists: false, serverNames: [] };
  }
}

export function buildAgyArgs({ prompt, config = {}, runtime = null, cwd = DEFAULT_CWD }) {
  const model = asNonEmptyString(config.model) || DEFAULT_MODEL;
  const rawEffort = asNonEmptyString(config.effort) || DEFAULT_EFFORT;
  const effort = VALID_EFFORTS.includes(rawEffort) ? rawEffort : DEFAULT_EFFORT;
  const rawMode = asNonEmptyString(config.mode) || DEFAULT_MODE;
  const mode = VALID_MODES.includes(rawMode) ? rawMode : DEFAULT_MODE;
  const timeoutSec = Math.max(5, Math.round(asPositiveNumber(config.timeoutSec, DEFAULT_TIMEOUT_SEC)));

  const args = [
    "-p",
    prompt,
    "--output-format",
    "stream-json",
    "--model",
    model,
    "--effort",
    effort,
    "--mode",
    mode,
    "--print-timeout",
    `${timeoutSec}s`,
  ];

  // Resume previous conversation only when cwd matches so we never cross workspaces.
  const prev = sessionCodec.deserialize(runtime?.sessionParams);
  const prevCwd = prev?.cwd ? path.resolve(prev.cwd) : null;
  const currentCwd = path.resolve(cwd);
  const resumedConversationId =
    prev?.conversationId && (!prevCwd || prevCwd === currentCwd) ? prev.conversationId : null;

  if (resumedConversationId) {
    args.push("--conversation", resumedConversationId);
  }

  // Optional ephemeral per-session settings JSON (never persisted to global ~/.gemini).
  // Note: verified that `agy --settings` rejects unknown keys such as `mcpServers`, so only
  // pass explicitly configured `config.agySettings` objects when provided.
  const agySettings = asRecord(config.agySettings);
  if (agySettings && Object.keys(agySettings).length > 0) {
    args.push("--settings", JSON.stringify(agySettings));
  }

  return {
    args,
    model,
    effort,
    mode,
    timeoutSec,
    resumedConversationId,
  };
}

export function parseAgyStreamEvent(line) {
  if (typeof line !== "string") return null;
  const trimmed = line.trim();
  if (!trimmed.startsWith("{")) return null;
  try {
    const parsed = JSON.parse(trimmed);
    return asRecord(parsed);
  } catch {
    return null;
  }
}

function buildChildEnv(ctx, config) {
  const env = { ...process.env };
  const extraSecrets = [];

  const configEnv = asRecord(config?.env);
  if (configEnv) {
    for (const [k, v] of Object.entries(configEnv)) {
      if (k === "PAPERCLIP_API_KEY") continue;
      if (typeof v === "string") {
        env[k] = v;
        if (/token|secret|key|password/i.test(k)) extraSecrets.push(v);
      } else if (asRecord(v) && typeof v.value === "string") {
        env[k] = v.value;
        if (/token|secret|key|password/i.test(k)) extraSecrets.push(v.value);
      }
    }
  }

  delete env.PAPERCLIP_API_KEY;
  if (asNonEmptyString(ctx?.authToken)) {
    env.PAPERCLIP_API_KEY = ctx.authToken;
    extraSecrets.push(ctx.authToken);
  }
  if (asNonEmptyString(ctx?.agent?.id)) env.PAPERCLIP_AGENT_ID = ctx.agent.id;
  if (asNonEmptyString(ctx?.agent?.companyId)) env.PAPERCLIP_COMPANY_ID = ctx.agent.companyId;
  if (asNonEmptyString(ctx?.runId)) env.PAPERCLIP_RUN_ID = ctx.runId;

  const context = asRecord(ctx?.context) || {};
  const taskId = asNonEmptyString(context.taskId) || asNonEmptyString(context.issueId);
  if (taskId) env.PAPERCLIP_TASK_ID = taskId;
  const wakeReason = asNonEmptyString(context.wakeReason);
  if (wakeReason) env.PAPERCLIP_WAKE_REASON = wakeReason;

  const paperclipApiUrl =
    asNonEmptyString(config?.paperclipApiUrl) ||
    asNonEmptyString(env.PAPERCLIP_API_URL) ||
    "http://127.0.0.1:8090";
  env.PAPERCLIP_API_URL = paperclipApiUrl;

  if (ctx?.runtimeTools?.bearerToken) {
    extraSecrets.push(ctx.runtimeTools.bearerToken);
  }

  return { env, extraSecrets };
}

export async function testEnvironment(ctx = {}) {
  const config = asRecord(ctx?.config) || {};
  const command = resolveAgyCommand(config);
  const cwd = resolveAgyCwd(ctx, config);
  const requestedModel = asNonEmptyString(config.model) || DEFAULT_MODEL;
  const checks = [];

  // 1. Verify agy CLI binary exists and is executable
  let cliOk = false;
  try {
    await fsp.access(command, fs.constants.X_OK);
    cliOk = true;
    checks.push({
      code: "antigravity_cli_found",
      level: "info",
      message: `Antigravity CLI executable found at ${command}`,
    });
  } catch (err) {
    // Allow PATH lookup if command is bare name like "agy"
    if (!command.includes(path.sep)) {
      try {
        await execFileAsync(command, ["--help"], { timeout: 10_000 });
        cliOk = true;
        checks.push({
          code: "antigravity_cli_found",
          level: "info",
          message: `Antigravity CLI "${command}" resolved from PATH`,
        });
      } catch {
        cliOk = false;
      }
    }
    if (!cliOk) {
      checks.push({
        code: "antigravity_command_unresolvable",
        level: "error",
        message: `Antigravity CLI not found or not executable: ${command}`,
        detail: err instanceof Error ? err.message : String(err),
        hint: "Install agy CLI or set adapterConfig.command to the valid agy executable path.",
      });
    }
  }

  // 2. Verify cwd exists and is an accessible directory
  let cwdOk = false;
  try {
    const stat = await fsp.stat(cwd);
    if (!stat.isDirectory()) {
      checks.push({
        code: "antigravity_cwd_invalid",
        level: "error",
        message: `Working directory is not a directory: ${cwd}`,
      });
    } else {
      await fsp.access(cwd, fs.constants.R_OK | fs.constants.X_OK);
      cwdOk = true;
      checks.push({
        code: "antigravity_cwd_ready",
        level: "info",
        message: `Working directory accessible: ${cwd}`,
      });
    }
  } catch (err) {
    checks.push({
      code: "antigravity_cwd_invalid",
      level: "error",
      message: `Working directory does not exist or is not accessible: ${cwd}`,
      detail: err instanceof Error ? err.message : String(err),
      hint: "Create the isolated workspace directory or configure adapterConfig.cwd.",
    });
  }

  // 3. Run `agy models` to verify authentication and model catalog reachability
  let modelsOk = false;
  if (cliOk) {
    try {
      const { stdout } = await execFileAsync(command, ["models"], {
        timeout: 20_000,
        maxBuffer: 1024 * 1024,
        cwd: cwdOk ? cwd : undefined,
        env: process.env,
      });
      const discovered = parseAgyModelsOutput(stdout);
      if (discovered.length === 0) {
        checks.push({
          code: "antigravity_models_empty",
          level: "error",
          message: "agy models returned no available models (account may not be logged in).",
          hint: "Run `agy login` and re-test the Antigravity environment.",
        });
      } else {
        modelsOk = true;
        cachedModels = discovered;
        cachedModelsAt = Date.now();
        const hasRequested = discovered.some((m) => m.id === requestedModel);
        checks.push({
          code: "antigravity_models_verified",
          level: "info",
          message: `Antigravity account authenticated; ${discovered.length} models available.`,
        });
        if (hasRequested) {
          checks.push({
            code: "antigravity_hello_probe_passed",
            level: "info",
            message: `Configured model "${requestedModel}" is available via agy.`,
          });
        } else {
          checks.push({
            code: "antigravity_model_not_listed",
            level: "warn",
            message: `Configured model "${requestedModel}" not in current agy models output.`,
            hint: `Available default model: ${discovered[0].id}`,
          });
        }
      }
    } catch (err) {
      const rawErr = redactSecrets(
        err instanceof Error ? `${err.message} ${err.stderr || ""}`.trim() : String(err)
      );
      const isAuthErr = /login|unauth|credential|sign in|token/i.test(rawErr);
      checks.push({
        code: isAuthErr ? "antigravity_hello_probe_auth_required" : "antigravity_models_failed",
        level: "error",
        message: isAuthErr
          ? "Antigravity CLI requires authentication (`agy login`)."
          : "Failed running `agy models` to verify Antigravity environment.",
        detail: rawErr.slice(0, 500),
        hint: "Verify `agy login` status and local Antigravity server connectivity.",
      });
    }
  }

  const hasError = checks.some((c) => c.level === "error");
  const hasWarn = checks.some((c) => c.level === "warn");
  const status = hasError ? "fail" : hasWarn ? "warn" : cliOk && cwdOk && modelsOk ? "pass" : "fail";

  return {
    adapterType: ADAPTER_TYPE,
    status,
    checks,
    testedAt: new Date().toISOString(),
  };
}

export async function execute(ctx) {
  const config = asRecord(ctx?.config) || asRecord(ctx?.agent?.adapterConfig) || {};
  const command = resolveAgyCommand(config);
  const cwd = resolveAgyCwd(ctx, config);
  const onLog = typeof ctx?.onLog === "function" ? ctx.onLog : async () => {};

  const { env, extraSecrets } = buildChildEnv(ctx, config);
  const safeLog = async (stream, text) => {
    if (!text) return;
    await onLog(stream, redactSecrets(text, extraSecrets));
  };

  // Ensure cwd exists before spawning
  try {
    const st = await fsp.stat(cwd);
    if (!st.isDirectory()) {
      throw new Error(`Working directory is not a directory: ${cwd}`);
    }
  } catch (err) {
    const msg = `Antigravity cannot start: invalid cwd "${cwd}" (${err instanceof Error ? err.message : String(err)})`;
    await safeLog("stderr", `[antigravity] ${msg}\n`);
    return {
      exitCode: 1,
      signal: null,
      timedOut: false,
      provider: "antigravity",
      model: asNonEmptyString(config.model) || DEFAULT_MODEL,
      errorMessage: msg,
      errorCode: "antigravity_cwd_invalid",
      errorFamily: "configuration",
      executionRecovery: { kind: "bootstrap", providerWorkStarted: false },
    };
  }

  const mcpInfo = await inspectWorkspaceMcpConfig(cwd);
  const prevSession = sessionCodec.deserialize(ctx?.runtime?.sessionParams);
  const canResume =
    Boolean(prevSession?.conversationId) &&
    (!prevSession.cwd || path.resolve(prevSession.cwd) === path.resolve(cwd));

  const prompt = await buildPrompt(ctx, config, {
    resumedSession: canResume,
    hasWorkspaceMcpJson: mcpInfo.exists,
  });

  const { args, model, effort, mode, timeoutSec, resumedConversationId } = buildAgyArgs({
    prompt,
    config,
    runtime: ctx?.runtime || null,
    cwd,
  });

  if (typeof ctx?.onMeta === "function") {
    const safeArgs = args.map((a, idx) => (idx > 0 && args[idx - 1] === "-p" ? "<prompt>" : redactSecrets(a, extraSecrets)));
    await ctx.onMeta({
      adapterType: ADAPTER_TYPE,
      command,
      cwd,
      commandArgs: safeArgs,
      commandNotes: [
        `model=${model}`,
        `effort=${effort}`,
        `mode=${mode}`,
        `timeout=${timeoutSec}s`,
        resumedConversationId ? `resumed=${resumedConversationId.slice(0, 12)}` : "session=fresh",
        mcpInfo.exists ? `workspace_mcp=${mcpInfo.serverNames.join(",") || "present"}` : "workspace_mcp=none",
      ],
    });
  }

  await safeLog(
    "stdout",
    `[antigravity] Starting agy (model=${model}, effort=${effort}, mode=${mode}, timeout=${timeoutSec}s${
      resumedConversationId ? `, resume=${resumedConversationId.slice(0, 12)}` : ""
    })\n`
  );

  let conversationId = resumedConversationId || null;
  let finalResponse = "";
  let streamedText = "";
  let resultStatus = null;
  let resultError = null;
  let usage = null;
  let stderrBuffer = "";
  let timedOut = false;
  let aborted = false;

  const logChain = [];
  const enqueueLog = (stream, chunk) => {
    const p = safeLog(stream, chunk).catch(() => {});
    logChain.push(p);
  };

  const handleStdoutLine = (rawLine) => {
    const trimmed = rawLine.trim();
    if (!trimmed) return;
    enqueueLog("stdout", `${trimmed}\n`);

    const ev = parseAgyStreamEvent(trimmed);
    if (!ev) return;

    if (ev.event === "init") {
      const conv = asNonEmptyString(ev.conversation_id) || asNonEmptyString(ev.init?.conversation_id);
      if (conv) conversationId = conv;
      return;
    }

    if (ev.event === "step_update") {
      const step = asRecord(ev.step_update) || {};
      const conv = asNonEmptyString(step.conversation_id);
      if (conv && !conversationId) conversationId = conv;
      if (typeof step.text_delta === "string" && step.text_delta.length > 0) {
        streamedText += step.text_delta;
      }
      return;
    }

    if (ev.event === "result") {
      const res = asRecord(ev.result) || {};
      const conv = asNonEmptyString(res.conversation_id);
      if (conv) conversationId = conv;
      if (typeof res.response === "string") finalResponse = res.response;
      if (typeof res.status === "string") resultStatus = res.status;
      if (typeof res.error === "string" && res.error.trim()) resultError = res.error.trim();

      const u = asRecord(res.usage);
      if (u) {
        const inputTokens = Number(u.input_tokens ?? u.inputTokens ?? 0) || 0;
        const outputTokens = Number(u.output_tokens ?? u.outputTokens ?? 0) || 0;
        const cachedInputTokens = Number(u.cache_read_tokens ?? u.cachedInputTokens ?? 0) || 0;
        usage = {
          inputTokens,
          outputTokens,
          cachedInputTokens,
        };
      }
    }
  };

  const procResult = await new Promise((resolve) => {
    let child;
    try {
      child = spawn(command, args, {
        cwd,
        env,
        stdio: ["ignore", "pipe", "pipe"],
      });
    } catch (err) {
      resolve({
        exitCode: 1,
        signal: null,
        spawnError: err instanceof Error ? err.message : String(err),
      });
      return;
    }

    if (typeof ctx?.onSpawn === "function" && typeof child.pid === "number") {
      Promise.resolve(
        ctx.onSpawn({
          pid: child.pid,
          processGroupId: null,
          startedAt: new Date().toISOString(),
        })
      ).catch(() => {});
    } else if (typeof ctx?.onDispatch === "function") {
      ctx.onDispatch();
    }

    let killGraceTimer = null;
    const stopChild = () => {
      try {
        child.kill("SIGTERM");
      } catch {
        // ignore
      }
      killGraceTimer = setTimeout(() => {
        try {
          child.kill("SIGKILL");
        } catch {
          // ignore
        }
      }, DEFAULT_GRACE_SEC * 1000);
      killGraceTimer.unref?.();
    };

    const hardTimeoutMs = (timeoutSec + 15) * 1000;
    const timeoutTimer = setTimeout(() => {
      timedOut = true;
      stopChild();
    }, hardTimeoutMs);
    timeoutTimer.unref?.();

    const onAbort = () => {
      aborted = true;
      stopChild();
    };
    if (ctx?.signal) {
      if (ctx.signal.aborted) {
        onAbort();
      } else {
        ctx.signal.addEventListener("abort", onAbort, { once: true });
      }
    }

    let stdoutRemainder = "";
    child.stdout?.setEncoding("utf8");
    child.stdout?.on("data", (chunk) => {
      stdoutRemainder += chunk;
      const lines = stdoutRemainder.split(/\r?\n/);
      stdoutRemainder = lines.pop() ?? "";
      for (const line of lines) {
        handleStdoutLine(line);
      }
    });

    child.stderr?.setEncoding("utf8");
    child.stderr?.on("data", (chunk) => {
      stderrBuffer += chunk;
      const safeChunk = redactSecrets(chunk, extraSecrets);
      // Avoid painting benign zshrc/env messages as fatal errors while keeping real errors on stderr.
      const trimmed = safeChunk.trim();
      if (trimmed) {
        enqueueLog("stderr", safeChunk);
      }
    });

    child.on("error", (err) => {
      clearTimeout(timeoutTimer);
      if (killGraceTimer) clearTimeout(killGraceTimer);
      ctx?.signal?.removeEventListener?.("abort", onAbort);
      resolve({
        exitCode: 1,
        signal: null,
        spawnError: err instanceof Error ? err.message : String(err),
      });
    });

    child.on("close", (code, signal) => {
      clearTimeout(timeoutTimer);
      if (killGraceTimer) clearTimeout(killGraceTimer);
      ctx?.signal?.removeEventListener?.("abort", onAbort);
      if (stdoutRemainder.trim()) {
        handleStdoutLine(stdoutRemainder);
      }
      resolve({ exitCode: code, signal: signal || null, spawnError: null });
    });
  });

  await Promise.allSettled(logChain);

  const responseText = redactSecrets((finalResponse || streamedText || "").trim(), extraSecrets);
  const effectiveExitCode = procResult.exitCode;
  const succeeded =
    !timedOut &&
    !aborted &&
    !procResult.spawnError &&
    effectiveExitCode === 0 &&
    (!resultStatus || resultStatus.toUpperCase() === "SUCCESS");

  let errorMessage = null;
  if (procResult.spawnError) {
    errorMessage = redactSecrets(`Failed to launch agy: ${procResult.spawnError}`, extraSecrets);
  } else if (timedOut) {
    errorMessage = `Antigravity (agy) timed out after ${timeoutSec}s`;
  } else if (aborted) {
    errorMessage = "Antigravity (agy) execution was cancelled";
  } else if (!succeeded) {
    const cleanStderr = redactSecrets(stderrBuffer.trim(), extraSecrets);
    errorMessage =
      (resultError ? redactSecrets(resultError, extraSecrets) : null) ||
      (cleanStderr ? cleanStderr.split("\n").slice(-5).join("\n") : null) ||
      `Antigravity (agy) exited with code ${effectiveExitCode ?? "null"}`;
  }

  const sessionParams = conversationId
    ? sessionCodec.serialize({ conversationId, cwd, model })
    : null;

  const executionResult = {
    exitCode: effectiveExitCode,
    signal: procResult.signal,
    timedOut,
    provider: "antigravity",
    model,
    usageBasis: "per_run",
    summary: responseText ? responseText.slice(0, 4000) : null,
    resultJson: {
      result: responseText,
      conversation_id: conversationId,
      status: resultStatus || (succeeded ? "SUCCESS" : "FAILED"),
      usage,
    },
  };

  if (usage) {
    executionResult.usage = usage;
    executionResult.usageComplete = true;
  }
  if (sessionParams) {
    executionResult.sessionId = conversationId;
    executionResult.sessionParams = sessionParams;
    executionResult.sessionDisplayId = sessionCodec.getDisplayId(sessionParams);
  }
  if (errorMessage) {
    executionResult.errorMessage = errorMessage;
  }

  return executionResult;
}

export function createServerAdapter() {
  return {
    type: ADAPTER_TYPE,
    label: ADAPTER_LABEL,
    models: STATIC_MODELS.map((m) => ({ ...m })),
    listModels,
    refreshModels,
    configSchema: buildConfigSchema(STATIC_MODELS),
    getConfigSchema,
    sessionCodec,
    sessionManagement: {
      supportsSessionResume: true,
      nativeContextManagement: "confirmed",
    },
    listSkills,
    syncSkills,
    supportsInstructionsBundle: true,
    instructionsPathKey: "instructionsFilePath",
    supportsLocalAgentJwt: true,
    requiresMaterializedRuntimeSkills: false,
    testEnvironment,
    execute,
    agentConfigurationDoc,
  };
}
