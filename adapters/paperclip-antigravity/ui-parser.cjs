"use strict";

function redactSecrets(text) {
  if (typeof text !== "string" || text.length === 0) return "";
  return text
    .replace(/\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi, "$1[REDACTED]")
    .replace(/\b(Basic\s+)[A-Za-z0-9+/=]{8,}/gi, "$1[REDACTED]")
    .replace(/((?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|authorization)\s*[:=]\s*["']?)[^\s"',;}{]{8,}/gi, "$1[REDACTED]")
    .replace(/\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{16,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b/g, "[REDACTED]");
}

function safeJsonParse(line) {
  try {
    return JSON.parse(line);
  } catch {
    return null;
  }
}

function asRecord(value) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  return value;
}

function asString(value, fallback) {
  return typeof value === "string" ? value : (fallback || "");
}

function asNumber(value, fallback) {
  return typeof value === "number" && Number.isFinite(value) ? value : (fallback || 0);
}

function redactObject(value) {
  if (typeof value === "string") return redactSecrets(value);
  if (Array.isArray(value)) return value.map(redactObject);
  if (value && typeof value === "object") {
    const out = {};
    for (const key of Object.keys(value)) {
      if (/token|secret|password|authorization|api[_-]?key/i.test(key)) {
        out[key] = "[REDACTED]";
      } else {
        out[key] = redactObject(value[key]);
      }
    }
    return out;
  }
  return value;
}

function makeToolUseId(stepUpdate) {
  const explicit = asString(stepUpdate.tool_call_id) || asString(stepUpdate.tool_use_id);
  if (explicit) return explicit;
  const conv = asString(stepUpdate.conversation_id, "agy").slice(0, 8);
  const idx = typeof stepUpdate.step_index === "number" ? stepUpdate.step_index : 0;
  const name = asString(stepUpdate.tool_name, "tool");
  return `agy-${conv}-${idx}-${name}`;
}

function parseStdoutLine(line, ts) {
  if (typeof line !== "string") return [];
  const trimmed = line.trim();
  if (!trimmed) return [];

  const parsed = asRecord(safeJsonParse(trimmed));
  if (!parsed) {
    const safeText = redactSecrets(trimmed);
    if (safeText.startsWith("[antigravity]") || safeText.startsWith("[paperclip]")) {
      return [{ kind: "system", ts, text: safeText }];
    }
    if (/^(?:Error:|ERROR:|Traceback\b)/i.test(safeText)) {
      return [{ kind: "stderr", ts, text: safeText }];
    }
    return [{ kind: "stdout", ts, text: safeText }];
  }

  const eventType = asString(parsed.event) || asString(parsed.type);

  if (eventType === "init") {
    const init = asRecord(parsed.init) || {};
    const sessionId = asString(parsed.conversation_id) || asString(init.conversation_id);
    const model = asString(init.model) || asString(parsed.model);
    return [{ kind: "init", ts, model, sessionId }];
  }

  if (eventType === "step_update") {
    const step = asRecord(parsed.step_update) || parsed;
    const stepType = asString(step.step_type);
    const state = asString(step.state).toUpperCase();
    const entries = [];

    if (stepType === "user_input") {
      return [];
    }

    const thinkingDelta = asString(step.thinking_delta) || asString(step.thinking);
    if (thinkingDelta) {
      entries.push({
        kind: "thinking",
        ts,
        text: redactSecrets(thinkingDelta),
        delta: Boolean(step.thinking_delta),
      });
    }

    if (stepType === "agent_response" || stepType === "assistant" || step.text_delta) {
      const textDelta = asString(step.text_delta);
      if (textDelta) {
        entries.push({
          kind: "assistant",
          ts,
          text: redactSecrets(textDelta),
          delta: true,
        });
      }
      return entries;
    }

    if (stepType === "tool" || stepType === "tool_call" || step.tool_call || step.tool_info) {
      const toolInfo = asRecord(step.tool_info) || asRecord(step.tool_call) || {};
      const toolName = asString(step.tool_name) || asString(toolInfo.name, "tool");
      const toolUseId = makeToolUseId(step);
      const hasOutput =
        Object.prototype.hasOwnProperty.call(toolInfo, "output") ||
        Object.prototype.hasOwnProperty.call(toolInfo, "result") ||
        Object.prototype.hasOwnProperty.call(toolInfo, "error") ||
        state === "DONE" ||
        state === "FAILED" ||
        state === "ERROR";

      if (state === "ACTIVE" || !hasOutput) {
        const params = toolInfo.parameters !== undefined ? toolInfo.parameters : toolInfo.arguments;
        entries.push({
          kind: "tool_call",
          ts,
          name: toolName,
          input: redactObject(params !== undefined ? params : {}),
          toolUseId,
        });
      }

      if (hasOutput) {
        const rawOutput =
          toolInfo.error !== undefined
            ? toolInfo.error
            : toolInfo.output !== undefined
              ? toolInfo.output
              : toolInfo.result;
        const content =
          typeof rawOutput === "string"
            ? redactSecrets(rawOutput)
            : rawOutput !== undefined
              ? redactSecrets(JSON.stringify(rawOutput))
              : "";
        const isError =
          Boolean(toolInfo.error) ||
          toolInfo.is_error === true ||
          state === "FAILED" ||
          state === "ERROR";
        entries.push({
          kind: "tool_result",
          ts,
          toolUseId,
          toolName,
          content,
          isError,
        });
      }
      return entries;
    }

    return entries;
  }

  if (eventType === "result") {
    const res = asRecord(parsed.result) || parsed;
    const usage = asRecord(res.usage) || {};
    const status = asString(res.status, "SUCCESS");
    const isError =
      status.toUpperCase() !== "SUCCESS" && status.toUpperCase() !== "OK" ||
      Boolean(res.error);
    const errors = [];
    if (typeof res.error === "string" && res.error.trim()) {
      errors.push(redactSecrets(res.error.trim()));
    } else if (Array.isArray(res.errors)) {
      for (const err of res.errors) {
        if (typeof err === "string" && err.trim()) errors.push(redactSecrets(err.trim()));
      }
    }
    const responseText = redactSecrets(asString(res.response) || asString(res.text));
    return [
      {
        kind: "result",
        ts,
        text: responseText,
        inputTokens: asNumber(usage.input_tokens ?? usage.inputTokens, 0),
        outputTokens: asNumber(usage.output_tokens ?? usage.outputTokens, 0),
        cachedTokens: asNumber(usage.cache_read_tokens ?? usage.cachedInputTokens, 0),
        costUsd: asNumber(res.cost_usd ?? res.costUsd, 0),
        subtype: status.toLowerCase(),
        isError,
        errors,
      },
    ];
  }

  if (eventType === "error") {
    const msg = asString(parsed.message) || asString(parsed.error) || trimmed;
    return [{ kind: "stderr", ts, text: redactSecrets(msg) }];
  }

  return [{ kind: "stdout", ts, text: redactSecrets(trimmed) }];
}

module.exports = { parseStdoutLine };
