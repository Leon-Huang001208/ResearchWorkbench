import assert from "node:assert/strict";
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  ADAPTER_LABEL,
  ADAPTER_TYPE,
  DEFAULT_CWD,
  DEFAULT_MODEL,
  STATIC_MODELS,
  buildAgyArgs,
  buildConfigSchema,
  buildPrompt,
  createServerAdapter,
  execute,
  listModels,
  parseAgyModelsOutput,
  redactSecrets,
  sessionCodec,
  testEnvironment,
} from "../../adapters/paperclip-antigravity/index.mjs";
import { parseStdoutLine } from "../../adapters/paperclip-antigravity/ui-parser.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ADAPTER_DIR = path.resolve(__dirname, "../../adapters/paperclip-antigravity");

async function createMockAgyScript(tmpDir, scriptBody) {
  const binPath = path.join(tmpDir, "mock-agy.mjs");
  const full = `#!/usr/bin/env node\n${scriptBody}\n`;
  await fsp.writeFile(binPath, full, { encoding: "utf-8", mode: 0o755 });
  return binPath;
}

test("package.json and createServerAdapter satisfy Paperclip external adapter contract", () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(ADAPTER_DIR, "package.json"), "utf-8"));
  assert.equal(pkg.name, "@rwb/paperclip-adapter-antigravity");
  assert.equal(pkg.type, "module");
  assert.equal(pkg.paperclip?.adapterUiParser, "1.0");
  assert.equal(pkg.exports["."], "./index.mjs");
  assert.ok(pkg.exports["./ui-parser"]);

  const adapter = createServerAdapter();
  assert.equal(adapter.type, ADAPTER_TYPE);
  assert.equal(adapter.type, "antigravity_local");
  assert.equal(adapter.label, ADAPTER_LABEL);
  assert.equal(adapter.label, "Antigravity (agy)");
  assert.ok(Array.isArray(adapter.models) && adapter.models.length >= 20);
  assert.equal(adapter.models[0].id, DEFAULT_MODEL);
  assert.equal(typeof adapter.listModels, "function");
  assert.equal(typeof adapter.getConfigSchema, "function");
  assert.equal(typeof adapter.testEnvironment, "function");
  assert.equal(typeof adapter.execute, "function");
  assert.equal(typeof adapter.listSkills, "function");
  assert.equal(typeof adapter.syncSkills, "function");
  assert.equal(adapter.supportsInstructionsBundle, true);
  assert.ok(typeof adapter.agentConfigurationDoc === "string" && adapter.agentConfigurationDoc.length > 50);

  const schema = buildConfigSchema(STATIC_MODELS);
  const fieldKeys = schema.fields.map((f) => f.key);
  for (const key of ["cwd", "model", "effort", "mode", "timeoutSec", "command"]) {
    assert.ok(fieldKeys.includes(key), `missing configSchema field: ${key}`);
  }
});

test("parseAgyModelsOutput strips ANSI spinners, parses tabs/spaces, and places default model first", () => {
  const raw = [
    "\r⠋ Fetching available models...\r⠙ Fetching available models...\rgemini-helium-high\tGemini Helium (High)",
    "\u001b[32mgemini-4-neon-high\u001b[0m\tGemini Neon (High)",
    "claude-opus-5-5-high          Claude Opus 5.5 (High)",
    "gemini-4-neon-high            Gemini Neon (High)",
  ].join("\n");

  const parsed = parseAgyModelsOutput(raw);
  assert.equal(parsed.length, 3);
  assert.equal(parsed[0].id, "gemini-4-neon-high");
  assert.equal(parsed[0].label, "Gemini Neon (High)");
  assert.equal(parsed[1].id, "gemini-helium-high");
  assert.equal(parsed[2].id, "claude-opus-5-5-high");
});

test("listModels gracefully falls back to static models when command fails", async () => {
  const models = await listModels({
    command: "/nonexistent/agy-binary-for-test",
    forceRefresh: true,
    timeoutMs: 2000,
  });
  assert.equal(models.length, STATIC_MODELS.length);
  assert.equal(models[0].id, DEFAULT_MODEL);
});

test("sessionCodec serializes, deserializes, and formats displayId for {conversationId, cwd, model}", () => {
  const serialized = sessionCodec.serialize({
    conversationId: "5e908246-2eaf-4e08-9180-a2cd38392ec4",
    cwd: DEFAULT_CWD,
    model: DEFAULT_MODEL,
  });
  assert.deepEqual(serialized, {
    conversationId: "5e908246-2eaf-4e08-9180-a2cd38392ec4",
    cwd: DEFAULT_CWD,
    model: DEFAULT_MODEL,
  });
  assert.deepEqual(sessionCodec.deserialize(serialized), serialized);
  assert.equal(sessionCodec.getDisplayId(serialized), "5e908246-2eaf-4e");
  assert.equal(sessionCodec.deserialize({}), null);
  assert.equal(sessionCodec.deserialize(null), null);
});

test("buildAgyArgs adds --conversation only when cwd matches and validates effort/mode", () => {
  const sameCwd = buildAgyArgs({
    prompt: "hello",
    config: { model: "gemini-4-neon-low", effort: "low", mode: "plan", timeoutSec: 90 },
    runtime: {
      sessionParams: {
        conversationId: "conv-12345678",
        cwd: "/tmp/ws-a",
        model: "gemini-4-neon-low",
      },
    },
    cwd: "/tmp/ws-a",
  });
  assert.ok(sameCwd.args.includes("--conversation"));
  assert.ok(sameCwd.args.includes("conv-12345678"));
  assert.ok(sameCwd.args.includes("--print-timeout"));
  assert.ok(sameCwd.args.includes("90s"));
  assert.equal(sameCwd.effort, "low");
  assert.equal(sameCwd.mode, "plan");

  const diffCwd = buildAgyArgs({
    prompt: "hello",
    config: { effort: "invalid", mode: "invalid" },
    runtime: {
      sessionParams: {
        conversationId: "conv-12345678",
        cwd: "/tmp/ws-a",
      },
    },
    cwd: "/tmp/ws-b",
  });
  assert.equal(diffCwd.args.includes("--conversation"), false);
  assert.equal(diffCwd.effort, "high");
  assert.equal(diffCwd.mode, "auto");
});

test("redactSecrets masks Bearer tokens, API keys, JWTs, and custom secrets", () => {
  const secret = "super-secret-rwb-token-9876543210";
  const input = `Authorization: Bearer ${secret} key=AIzaSyDummyKeyValue123456789012345`;
  const redacted = redactSecrets(input, [secret]);
  assert.equal(redacted.includes(secret), false);
  assert.equal(redacted.includes("AIzaSyDummy"), false);
  assert.ok(redacted.includes("[REDACTED]"));
});

test("buildPrompt includes identity, task content, template interpolation, and read-only constraint", async () => {
  const prompt = await buildPrompt(
    {
      runId: "run-42",
      agent: { id: "agent-1", companyId: "comp-1", name: "投委会总编" },
      context: { taskId: "RWB-1", taskTitle: "复核国家队ETF资金流", taskBody: "输出严格PIT结论" },
    },
    { promptTemplate: "Agent={{agentName}} Task={{taskId}}" },
    { hasWorkspaceMcpJson: true }
  );
  assert.ok(prompt.includes("投委会总编"));
  assert.ok(prompt.includes("live_execution_enabled=0"));
  assert.ok(prompt.includes("复核国家队ETF资金流"));
  assert.ok(prompt.includes("Agent=投委会总编 Task=RWB-1"));
});

test("testEnvironment passes with mock agy CLI and fails on missing cwd or missing CLI", async () => {
  const tmpDir = await fsp.mkdtemp(path.join(os.tmpdir(), "rwb-agy-env-"));
  try {
    const mockAgy = await createMockAgyScript(
      tmpDir,
      `
      if (process.argv[2] === "models") {
        console.log("gemini-4-neon-high            Gemini Neon (High)");
        console.log("gemini-helium-high            Gemini Helium (High)");
        process.exit(0);
      }
      process.exit(0);
      `
    );

    const passRes = await testEnvironment({
      config: { command: mockAgy, cwd: tmpDir, model: "gemini-4-neon-high" },
    });
    assert.equal(passRes.adapterType, ADAPTER_TYPE);
    assert.equal(passRes.status, "pass");
    assert.ok(passRes.checks.some((c) => c.code === "antigravity_hello_probe_passed"));

    const failCwd = await testEnvironment({
      config: { command: mockAgy, cwd: path.join(tmpDir, "missing-dir") },
    });
    assert.equal(failCwd.status, "fail");
    assert.ok(failCwd.checks.some((c) => c.code === "antigravity_cwd_invalid"));

    const failCli = await testEnvironment({
      config: { command: path.join(tmpDir, "no-such-agy"), cwd: tmpDir },
    });
    assert.equal(failCli.status, "fail");
    assert.ok(failCli.checks.some((c) => c.code === "antigravity_command_unresolvable"));
  } finally {
    await fsp.rm(tmpDir, { recursive: true, force: true });
  }
});

test("execute streams NDJSON, maps usage/sessionParams/summary, and redacts authToken", async () => {
  const tmpDir = await fsp.mkdtemp(path.join(os.tmpdir(), "rwb-agy-exec-"));
  try {
    const secretToken = "rwb-secret-bearer-token-abcdef123456";
    const mockAgy = await createMockAgyScript(
      tmpDir,
      `
      const args = process.argv.slice(2);
      const convIdx = args.indexOf("--conversation");
      const convId = convIdx >= 0 ? args[convIdx + 1] : "conv-fresh-99887766";
      console.log(JSON.stringify({
        event: "init",
        conversation_id: convId,
        init: { model: "gemini-4-neon-high", cwd: process.cwd() }
      }));
      console.log(JSON.stringify({
        event: "step_update",
        step_update: {
          conversation_id: convId,
          step_index: 1,
          state: "ACTIVE",
          step_type: "agent_response",
          text_delta: "OK from agy (Bearer " + process.env.PAPERCLIP_API_KEY + ")"
        }
      }));
      console.log(JSON.stringify({
        event: "result",
        result: {
          conversation_id: convId,
          status: "SUCCESS",
          response: "Verified reply with Bearer " + process.env.PAPERCLIP_API_KEY,
          usage: { input_tokens: 1200, output_tokens: 85, cache_read_tokens: 400 }
        }
      }));
      `
    );

    const logs = [];
    const res = await execute({
      runId: "run-e2e-1",
      authToken: secretToken,
      agent: { id: "agent-1", companyId: "comp-1", name: "投委会总编" },
      config: { command: mockAgy, cwd: tmpDir, model: "gemini-4-neon-high", timeoutSec: 30 },
      context: { prompt: "Reply OK" },
      runtime: { sessionParams: null },
      onLog: async (stream, chunk) => {
        logs.push({ stream, chunk });
      },
    });

    assert.equal(res.exitCode, 0);
    assert.equal(res.timedOut, false);
    assert.equal(res.sessionParams.conversationId, "conv-fresh-99887766");
    assert.equal(res.sessionParams.cwd, tmpDir);
    assert.equal(res.sessionParams.model, "gemini-4-neon-high");
    assert.deepEqual(res.usage, {
      inputTokens: 1200,
      outputTokens: 85,
      cachedInputTokens: 400,
    });
    assert.ok(res.summary.includes("Verified reply"));
    assert.equal(res.summary.includes(secretToken), false);
    assert.ok(logs.length >= 3);
    for (const item of logs) {
      assert.equal(item.chunk.includes(secretToken), false, "token must never appear in logs");
    }
  } finally {
    await fsp.rm(tmpDir, { recursive: true, force: true });
  }
});

test("ui-parser parses agy init, step_update, tool_call, result, and runs cleanly in sandboxed worker", () => {
  const ts = "2026-01-02T00:00:00.000Z";

  const initEntries = parseStdoutLine(
    JSON.stringify({
      event: "init",
      conversation_id: "conv-1",
      init: { model: "gemini-4-neon-high" },
    }),
    ts
  );
  assert.deepEqual(initEntries, [{ kind: "init", ts, model: "gemini-4-neon-high", sessionId: "conv-1" }]);

  const textEntries = parseStdoutLine(
    JSON.stringify({
      event: "step_update",
      step_update: {
        conversation_id: "conv-1",
        step_index: 1,
        state: "ACTIVE",
        step_type: "agent_response",
        text_delta: "Hello Bearer abcdefgh12345678",
      },
    }),
    ts
  );
  assert.equal(textEntries.length, 1);
  assert.equal(textEntries[0].kind, "assistant");
  assert.equal(textEntries[0].delta, true);
  assert.equal(textEntries[0].text.includes("abcdefgh12345678"), false);

  const toolActive = parseStdoutLine(
    JSON.stringify({
      event: "step_update",
      step_update: {
        conversation_id: "conv-1",
        step_index: 2,
        state: "ACTIVE",
        step_type: "tool",
        tool_name: "run_command",
        tool_info: { name: "run_command", parameters: { CommandLine: "ls -1" } },
      },
    }),
    ts
  );
  assert.equal(toolActive[0].kind, "tool_call");
  assert.equal(toolActive[0].name, "run_command");

  const toolDone = parseStdoutLine(
    JSON.stringify({
      event: "step_update",
      step_update: {
        conversation_id: "conv-1",
        step_index: 2,
        state: "DONE",
        step_type: "tool",
        tool_name: "run_command",
        tool_info: { name: "run_command", output: "AGENTS.md\n" },
      },
    }),
    ts
  );
  assert.equal(toolDone[0].kind, "tool_result");
  assert.equal(toolDone[0].isError, false);

  const resultEntries = parseStdoutLine(
    JSON.stringify({
      event: "result",
      result: {
        status: "SUCCESS",
        response: "Done",
        usage: { input_tokens: 100, output_tokens: 20, cache_read_tokens: 50 },
      },
    }),
    ts
  );
  assert.equal(resultEntries[0].kind, "result");
  assert.equal(resultEntries[0].inputTokens, 100);
  assert.equal(resultEntries[0].outputTokens, 20);
  assert.equal(resultEntries[0].cachedTokens, 50);

  // Verify Paperclip's exact sandboxed Web Worker evaluation model on ui-parser.cjs
  const source = fs.readFileSync(path.join(ADAPTER_DIR, "ui-parser.cjs"), "utf-8");
  const exportsObj = {};
  const moduleObj = { exports: exportsObj };
  const factory = new Function(
    "exports",
    "module",
    "self",
    "globalThis",
    `"use strict";\n{\n${source}\n}`
  );
  factory(exportsObj, moduleObj, undefined, undefined);
  assert.equal(typeof moduleObj.exports.parseStdoutLine, "function");
  const sandboxOut = moduleObj.exports.parseStdoutLine(
    JSON.stringify({ event: "init", conversation_id: "c-sbx", init: { model: "gemini-4-neon-high" } }),
    ts
  );
  assert.equal(sandboxOut[0].sessionId, "c-sbx");
});
