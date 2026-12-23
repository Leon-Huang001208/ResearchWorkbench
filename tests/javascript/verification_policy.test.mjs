import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import {fileURLToPath} from "node:url";
import {planVerification} from "../../scripts/plan_verification.mjs";

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const plannerPath = path.join(repositoryRoot, "scripts/plan_verification.mjs");

function catalog(level, value, lane = "local", gate = "merge", platforms = ["generic"]) {
  return {level, lane, gate, platforms, value};
}

function rule({
  id,
  risk,
  minimumLevel,
  reason,
  impact,
  coupling,
  match,
  platforms = ["generic"],
  tests = [],
  documentation = [],
  ci = [],
  realMachine = [],
}) {
  return {
    id,
    risk,
    minimumLevel,
    reason,
    impact,
    coupling,
    match,
    platforms,
    tests,
    documentation,
    ci,
    realMachine,
  };
}

function policy() {
  return {
    schemaVersion: 3,
    riskOrder: ["docs-only", "local-only", "full-delivery"],
    levelOrder: ["L0", "L1", "L2", "L3", "L4"],
    platformOrder: [
      "generic",
      "linux",
      "macos",
      "windows",
      "cross-platform",
      "real-machine-required",
    ],
    statusOrder: [
      "PASS",
      "FAIL",
      "SKIPPED",
      "NOT_REQUIRED",
      "NOT_RUN",
      "BLOCKED",
      "MANUAL_REQUIRED",
    ],
    escalation: {highCouplingImpactThreshold: 2, targetLevel: "L3"},
    catalogs: {
      tests: {
        "verification-policy-contracts": catalog("L1", "node --test tests/javascript/verification_policy.test.mjs"),
        "verification-receipt-contracts": catalog("L1", "node --test tests/javascript/verification_receipt.test.mjs"),
        "incremental-validation-skill-contracts": catalog(
          "L1",
          "node --test tests/javascript/incremental_validation_skill.test.mjs",
        ),
        "research-web-framework-collectors": catalog("L1", "python -m pytest tests/research_web/test_framework_collectors.py --confcutdir=tests/research_web"),
        "research-web-frameworks-ui": catalog("L1", "node --test tests/javascript/research_web_frameworks_ui.test.mjs"),
        "project-constraints-local": catalog(
          "L2",
          "node .agents/project-constraints.mjs --project . --changed-file <repeat-for-complete-changed-set>",
        ),
        "research-web-architecture": catalog("L1", "node --test tests/javascript/research_web_architecture.test.mjs"),
        "research-web-api": catalog(
          "L1",
          "python -m pytest tests/research_web/test_api.py --confcutdir=tests/research_web",
        ),
        "research-web-ui": catalog(
          "L1",
          "node --test tests/javascript/research_web_ui.test.mjs tests/javascript/research_web_capabilities_ui.test.mjs",
        ),
        "research-web-datahub-public-provider": catalog(
          "L1",
          "python -m pytest tests/research_web/test_datahub_catalog.py --confcutdir=tests/research_web",
        ),
        "research-web-datahub-core": catalog(
          "L2",
          "python -m pytest tests/research_web/test_datahub.py --confcutdir=tests/research_web",
        ),
        "research-web-asset-workbench-ui": catalog(
          "L1",
          "node --test tests/javascript/research_web_workbench.test.mjs",
        ),
        "research-web-asset-workspace-python": catalog(
          "L2",
          "python -m pytest tests/research_web/test_asset_workspace.py --confcutdir=tests/research_web",
        ),
        "research-web-asset-history-python": catalog(
          "L2",
          "python -m pytest tests/research_web/test_asset_history.py --confcutdir=tests/research_web",
        ),
        "research-web-asset-workspace-smoke": catalog(
          "L3",
          "python -m pytest tests/research_web/test_asset_workspace.py::test_asset_observation_tracks_each_block_and_freezes_handoff_context --confcutdir=tests/research_web",
        ),
        "research-web-service-manager": catalog(
          "L1",
          "python -m pytest tests/research_web/test_service_manager.py --confcutdir=tests/research_web",
        ),
        "research-web-installation": catalog(
          "L1",
          "python -m pytest tests/research_web/test_setup_web.py --confcutdir=tests/research_web",
        ),
        "research-web-local-integrations": catalog(
          "L1",
          "python -m pytest tests/research_web/test_local_integrations.py --confcutdir=tests/research_web",
        ),
        "research-web-frameworks-python": catalog("L2", "python -m pytest tests/research_web/test_frameworks.py --confcutdir=tests/research_web"),
        "research-web-framework-smoke": catalog(
          "L3",
          "python -m pytest tests/research_web/test_frameworks.py::test_catalog_and_framework_data_use_versioned_specific_contracts --confcutdir=tests/research_web",
        ),
        "research-web-critical-smoke": catalog("L3", "python -m pytest tests/research_web/test_protocol.py --confcutdir=tests/research_web"),
        "research-web-verification-full": catalog(
          "L4",
          "node --test tests/javascript/research_web_architecture.test.mjs tests/javascript/documentation_governance.test.mjs tests/javascript/actions_quota_governance.test.mjs",
        ),
      },
      documentation: {
        "documentation-governance": catalog("L0", "node scripts/check_documentation_governance.mjs --project ."),
        "python-file-index": catalog("L0", "python scripts/generate_py_file_index.py --check"),
      },
      ci: {
        "project-constraints": catalog(
          "L4",
          ".github/workflows/project-constraints.yml",
          "ci",
          "merge",
          ["linux"],
        ),
        "research-web-checks": catalog(
          "L4",
          ".github/workflows/research-web-checks.yml",
          "ci",
          "merge",
          ["linux"],
        ),
        "research-web-bootstrap": catalog(
          "L4",
          ".github/workflows/research-web-bootstrap.yml#macos-14",
          "ci",
          "merge",
          ["macos"],
        ),
        "research-web-windows-verify": catalog(
          "L4",
          ".github/workflows/research-web-windows-verify.yml#windows-2022",
          "ci",
          "merge",
          ["windows"],
        ),
      },
      realMachine: {
        "macos-native-research-web": catalog(
          "L4",
          "docs/research-web-platform-support.md#macos-native-task-smoke",
          "real-machine",
          "release",
          ["macos", "real-machine-required"],
        ),
        "macos-docker-desktop": catalog(
          "L4",
          "docs/research-web-platform-support.md#macos-docker-desktop-task-smoke",
          "real-machine",
          "release",
          ["macos", "real-machine-required"],
        ),
      },
    },
    rules: [
      rule({
        id: "platform-settings-and-wind",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "platform_settings_and_wind_change",
        impact: ["platform-settings", "wind-adapter"],
        coupling: "high",
        platforms: ["macos", "windows", "cross-platform"],
        match: {
          files: [],
          prefixes: ["data_layer/adapters/wind/", "core/settings/"],
          segments: [],
          suffixes: [],
        },
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks", "research-web-windows-verify"],
        realMachine: [],
      }),
      rule({
        id: "contract",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "public_contract_change",
        impact: ["public-contract"],
        coupling: "high",
        match: {files: [], prefixes: ["contracts/"], segments: ["contracts"], suffixes: []},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "schema",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "schema_change",
        impact: ["schema-boundary"],
        coupling: "high",
        match: {files: [], prefixes: ["schemas/"], segments: ["schemas", "migrations"], suffixes: [".schema.json"]},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "dependency",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "dependency_change",
        impact: ["dependency-graph"],
        coupling: "high",
        platforms: ["macos", "windows", "cross-platform"],
        match: {files: ["package.json", "pyproject.toml"], prefixes: ["requirements/"], segments: [], suffixes: [".lock"]},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance"],
        ci: [
          "project-constraints",
          "research-web-checks",
          "research-web-bootstrap",
          "research-web-windows-verify",
        ],
      }),
      rule({
        id: "research-web-ci",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_ci_change",
        impact: ["research-web-verification"],
        coupling: "high",
        platforms: ["linux", "macos", "windows", "cross-platform"],
        match: {
          files: [
            ".github/workflows/research-web-bootstrap.yml",
            ".github/workflows/research-web-windows-verify.yml",
            "tests/javascript/actions_quota_governance.test.mjs",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "verification-policy-contracts",
          "verification-receipt-contracts",
          "incremental-validation-skill-contracts",
          "research-web-verification-full",
          "research-web-local-integrations",
          "project-constraints-local",
        ],
        documentation: ["documentation-governance"],
        ci: [
          "project-constraints",
          "research-web-checks",
          "research-web-bootstrap",
          "research-web-windows-verify",
        ],
      }),
      rule({
        id: "ci",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "ci_change",
        impact: ["verification-system"],
        coupling: "high",
        match: {
          files: [
            ".agents/verification-policy.json",
            "scripts/plan_verification.mjs",
            "scripts/validate_verification_receipt.mjs",
            "tests/javascript/verification_policy.test.mjs",
            "tests/javascript/verification_receipt.test.mjs",
            "tests/javascript/incremental_validation_skill.test.mjs",
          ],
          prefixes: [".agents/skills/incremental-validation/", ".github/workflows/"],
          segments: [],
          suffixes: [],
        },
        tests: [
          "verification-policy-contracts",
          "verification-receipt-contracts",
          "incremental-validation-skill-contracts",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "core",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "core_abstraction_change",
        impact: ["core-abstraction"],
        coupling: "high",
        match: {files: [], prefixes: ["core/"], segments: ["_shared"], suffixes: []},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "data-model",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "data_model_change",
        impact: ["data-model"],
        coupling: "high",
        match: {files: [], prefixes: ["data_layer/models/", "models/", "migrations/"], segments: ["migrations"], suffixes: []},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "security",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "security_change",
        impact: ["security-boundary"],
        coupling: "high",
        match: {files: ["SECURITY.md"], prefixes: ["security/"], segments: ["security"], suffixes: []},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "release",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "release_change",
        impact: ["release-boundary"],
        coupling: "high",
        match: {files: [], prefixes: ["release/", "scripts/release/"], segments: ["release"], suffixes: []},
        tests: ["research-web-verification-full"],
        documentation: ["documentation-governance"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "critical-chain",
        risk: "local-only",
        minimumLevel: "L3",
        reason: "critical_chain_change",
        impact: ["critical-chain"],
        coupling: "high",
        match: {files: [], prefixes: [], segments: ["parser", "parsers", "workflow", "workflows", "agents", "orchestration"], suffixes: []},
        tests: ["research-web-architecture", "research-web-critical-smoke"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "framework-artifacts",
        risk: "docs-only",
        minimumLevel: "L0",
        reason: "framework_artifact_change",
        impact: ["framework-artifacts"],
        coupling: "low",
        match: {files: [], prefixes: ["outputs/frameworks-v1/"], segments: [], suffixes: []},
        tests: [],
        documentation: [],
        ci: [],
      }),
      rule({
        id: "documentation",
        risk: "docs-only",
        minimumLevel: "L0",
        reason: "documentation_only",
        impact: ["documentation"],
        coupling: "low",
        match: {files: ["README.md"], prefixes: ["docs/", ".ai/reports/", ".claude/commands/"], segments: [], suffixes: [".md"]},
        tests: [],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints"],
      }),
      rule({
        id: "research-web-local-integrations",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_local_integrations_change",
        impact: ["research-web-local-integrations"],
        coupling: "high",
        platforms: ["windows"],
        match: {
          files: ["tests/research_web/test_local_integrations.py"],
          prefixes: ["app/research_web/local_integrations/"],
          segments: [],
          suffixes: [],
        },
        tests: ["research-web-local-integrations", "research-web-architecture"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks", "research-web-windows-verify"],
      }),
      rule({
        id: "research-web",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_change",
        impact: ["research-web"],
        coupling: "low",
        match: {
          files: [],
          prefixes: ["app/research_web/"],
          excludePrefixes: ["app/research_web/datahub/"],
          segments: [],
          suffixes: [],
        },
        tests: ["research-web-architecture", "project-constraints-local", "research-web-verification-full"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-api",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_api_change",
        impact: ["research-web-api"],
        coupling: "low",
        match: {
          files: ["app/research_web/service.py", "tests/research_web/test_api.py"],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: ["research-web-api", "research-web-architecture", "project-constraints-local"],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-ui-core",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_ui_change",
        impact: ["research-web-ui"],
        coupling: "low",
        match: {
          files: [
            "app/research_web/ui/app.mjs",
            "app/research_web/ui/composer.mjs",
            "tests/javascript/research_web_ui.test.mjs",
            "tests/javascript/research_web_capabilities_ui.test.mjs",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: ["research-web-ui", "research-web-architecture", "project-constraints-local"],
        documentation: ["documentation-governance"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-datahub-public-provider",
        risk: "local-only",
        minimumLevel: "L2",
        reason: "research_web_datahub_public_provider_change",
        impact: ["datahub-public-provider"],
        coupling: "high",
        match: {
          files: [
            "app/research_web/datahub/providers_akshare.py",
            "tests/research_web/test_datahub_catalog.py",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-architecture",
          "research-web-datahub-public-provider",
          "project-constraints-local",
          "research-web-datahub-core",
          "research-web-asset-workspace-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-asset-workbench-ui",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_asset_workbench_ui_change",
        impact: ["asset-workbench-ui"],
        coupling: "high",
        match: {
          files: [
            "app/research_web/ui/asset-workspace.mjs",
            "tests/javascript/research_web_workbench.test.mjs",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-architecture",
          "research-web-asset-workbench-ui",
          "project-constraints-local",
          "research-web-asset-workspace-python",
          "research-web-asset-workspace-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-asset-workbench-backend",
        risk: "local-only",
        minimumLevel: "L2",
        reason: "research_web_asset_workbench_backend_change",
        impact: ["asset-workbench-backend"],
        coupling: "high",
        match: {
          files: [
            "app/research_web/asset_workspace.py",
            "app/research_web/asset_routes.py",
            "tests/research_web/test_asset_workspace.py",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-architecture",
          "research-web-asset-workbench-ui",
          "project-constraints-local",
          "research-web-asset-workspace-python",
          "research-web-asset-workspace-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-service-manager",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_service_manager_change",
        impact: ["research-web-service-lifecycle"],
        coupling: "low",
        match: {
          files: ["tests/research_web/test_service_manager.py"],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-service-manager",
          "research-web-architecture",
          "project-constraints-local",
          "research-web-critical-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-service-lifecycle-delivery",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_service_lifecycle_delivery",
        impact: ["research-web-service-lifecycle"],
        coupling: "high",
        platforms: ["macos", "windows", "cross-platform"],
        match: {
          files: ["app/research_web/service_manager.py"],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-service-manager",
          "research-web-architecture",
          "project-constraints-local",
          "research-web-critical-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: [
          "project-constraints",
          "research-web-checks",
          "research-web-bootstrap",
          "research-web-windows-verify",
        ],
      }),
      rule({
        id: "research-web-installation-shared",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_installation_change",
        impact: ["web-installation"],
        coupling: "high",
        platforms: ["macos", "windows", "cross-platform"],
        match: {
          files: [
            "scripts/setup_web.py",
            "tests/research_web/test_setup_web.py",
          ],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-installation",
          "research-web-architecture",
          "project-constraints-local",
          "research-web-critical-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: [
          "project-constraints",
          "research-web-checks",
          "research-web-bootstrap",
          "research-web-windows-verify",
        ],
      }),
      rule({
        id: "research-web-installation-macos",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_macos_launcher_change",
        impact: ["web-installation"],
        coupling: "high",
        platforms: ["macos"],
        match: {
          files: ["rwb", "setup-web.sh"],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-installation",
          "research-web-architecture",
          "project-constraints-local",
          "research-web-critical-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks", "research-web-bootstrap"],
      }),
      rule({
        id: "research-web-installation-windows",
        risk: "full-delivery",
        minimumLevel: "L4",
        reason: "research_web_windows_launcher_change",
        impact: ["web-installation"],
        coupling: "high",
        platforms: ["windows"],
        match: {
          files: ["rwb.cmd", "setup-web.cmd"],
          prefixes: [],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-installation",
          "research-web-architecture",
          "project-constraints-local",
          "research-web-critical-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks", "research-web-windows-verify"],
      }),
      rule({
        id: "research-web-framework-backend",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_framework_backend_change",
        impact: ["framework-backend"],
        coupling: "high",
        match: {
          files: [
            "tests/research_web/test_frameworks.py",
            "tests/research_web/test_framework_collectors.py",
            "tests/research_web/test_workbench_operations.py",
          ],
          prefixes: ["app/research_web/frameworks/"],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-framework-collectors",
          "research-web-architecture",
          "research-web-frameworks-python",
          "project-constraints-local",
          "research-web-framework-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
      rule({
        id: "research-web-framework-ui",
        risk: "local-only",
        minimumLevel: "L1",
        reason: "research_web_framework_ui_change",
        impact: ["framework-ui"],
        coupling: "high",
        match: {
          files: [
            "app/research_web/ui/frameworks.mjs",
            "tests/e2e/research_web_goldar_v0.mjs",
            "tests/javascript/research_web_frameworks_ui.test.mjs",
          ],
          prefixes: ["app/research_web/ui/frameworks/"],
          segments: [],
          suffixes: [],
        },
        tests: [
          "research-web-frameworks-ui",
          "research-web-architecture",
          "research-web-frameworks-python",
          "project-constraints-local",
          "research-web-framework-smoke",
          "research-web-verification-full",
        ],
        documentation: ["documentation-governance", "python-file-index"],
        ci: ["project-constraints", "research-web-checks"],
      }),
    ],
    fallback: {
      risk: "full-delivery",
      minimumLevel: "L4",
      reason: "unknown_path",
      impact: ["unknown-boundary"],
      coupling: "high",
      platforms: ["cross-platform"],
      tests: ["research-web-verification-full"],
      documentation: ["documentation-governance"],
      ci: ["project-constraints"],
      realMachine: [],
    },
  };
}

test("every focused Research Web Python catalog isolates the repository root conftest", () => {
  const actual = JSON.parse(fs.readFileSync(
    path.join(repositoryRoot, ".agents/verification-policy.json"),
    "utf8",
  ));
  const catalogs = Object.entries(actual.catalogs.tests).filter(([, item]) => (
    item.lane === "local"
    && item.value.startsWith("python -m pytest tests/research_web/")
  ));

  assert.equal(catalogs.length, 25);
  assert.ok(catalogs.some(([id]) => id === "research-web-inbound-mcp"));
  assert.ok(catalogs.some(([id]) => id === "research-web-asset-history-python"));
  assert.ok(catalogs.some(([id]) => id === "research-web-native-upgrade"));
  assert.ok(catalogs.some(([id]) => id === "research-web-resident-evidence"));
  for (const [id, item] of catalogs) {
    assert.match(
      item.value,
      / --confcutdir=tests\/research_web(?: |$)/,
      `${id} must not load the repository root conftest`,
    );
  }
});

function fixture(t, value = policy()) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rwb-verification-policy-"));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  fs.mkdirSync(path.join(root, ".agents"), {recursive: true});
  fs.writeFileSync(path.join(root, ".agents/verification-policy.json"), `${JSON.stringify(value, null, 2)}\n`);
  return root;
}

function run(project, changedFiles, signals = []) {
  const args = [plannerPath, "--project", project];
  for (const changedFile of changedFiles) args.push("--changed-file", changedFile);
  for (const signal of signals) args.push("--signal", signal);
  return spawnSync(process.execPath, args, {encoding: "utf8"});
}

function success(result) {
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stderr, "");
  return JSON.parse(result.stdout);
}

function failure(result, code) {
  assert.notEqual(result.status, 0, result.stdout);
  const payload = JSON.parse(result.stderr);
  assert.equal(payload.error.code, code);
  assert.equal(result.stdout, "");
  return payload;
}

function gateIds(plan) {
  return [...plan.tests, ...plan.documentation, ...plan.ci, ...(plan.realMachine ?? [])].map(item => item.id);
}

function assertDimensions(plan, {components, platforms, local = [], ci = [], realMachine = []}) {
  assert.deepEqual(plan.components, components);
  assert.deepEqual(plan.platforms, platforms);
  assert.deepEqual(plan.local.map(item => item.id), local);
  assert.deepEqual(plan.ci.map(item => item.id), ci);
  assert.deepEqual(plan.realMachine.map(item => item.id), realMachine);
}

function assertFullDockerRoute(plan) {
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.receiptTemplate.externalGateIds.includes("research-web-docker"), true);
  const ids = gateIds(plan);
  for (const forbidden of ["native-windows-desktop", "desktop-packaging"]) {
    assert.equal(ids.includes(forbidden), false, `${forbidden} leaked into Docker/runtime plan`);
  }
}

test("dual-runtime catalogs and Docker external gate keep their exact contracts", () => {
  const actual = JSON.parse(fs.readFileSync(
    path.join(repositoryRoot, ".agents/verification-policy.json"),
    "utf8",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-runtime-mode"], catalog(
    "L1",
    "python -m pytest tests/research_web/test_runtime_mode.py tests/research_web/test_docker_runtime.py --confcutdir=tests/research_web",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-container-runtime"], catalog(
    "L2",
    "python -m pytest tests/research_web/test_container_supervisor.py tests/research_web/test_runtime_launch.py --confcutdir=tests/research_web",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-runtime-contract"], catalog(
    "L1",
    "python -m pytest tests/research_web/test_runtime_contract.py --confcutdir=tests/research_web",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-docker-contract"], catalog(
    "L2",
    "node --test tests/javascript/docker_runtime_contract.test.mjs",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-credential-backend"], catalog(
    "L2",
    "python -m pytest tests/research_web/test_credential_backend.py --confcutdir=tests/research_web",
  ));
  assert.deepEqual(actual.catalogs.ci["research-web-docker"], catalog(
    "L4",
    ".github/workflows/research-web-docker.yml#docker-runtime",
    "ci", "merge", ["linux"],
  ));
});

test("Docker packaging routes to L4 Docker acceptance without desktop gates", () => {
  const plan = success(run(repositoryRoot, [
    "Dockerfile",
    "compose.yaml",
    ".dockerignore",
    "docker/entrypoint.sh",
    "docker/supervisor.py",
    "docker/healthcheck.py",
    "rwb-docker",
    "research_workbench_entrypoint/docker_build_queue.py",
    "tests/research_web/test_docker_build_queue.py",
    "tests/javascript/docker_runtime_contract.test.mjs",
  ]));
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assertFullDockerRoute(plan);
  assert.equal(plan.tests.some(item => item.id === "research-web-docker-contract"), true);
  assert.equal(plan.tests.some(item => item.id === "research-web-container-runtime"), true);
});

test("each administrative queue path independently retains full Docker gates without unknown impact", () => {
  for (const file of ["rwb-docker", "research_workbench_entrypoint/docker_build_queue.py", "tests/research_web/test_docker_build_queue.py"]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.deepEqual(plan.uncoveredRisks, [], file);
    assertFullDockerRoute(plan);
    assert.equal(plan.tests.some(item => item.id === "research-web-docker-contract"), true, file);
    assert.equal(plan.tests.some(item => item.id === "research-web-container-runtime"), true, file);
    assert.equal(plan.ci.some(item => item.id === "research-web-checks"), true, file);
    assert.equal(plan.ci.some(item => item.id === "research-web-docker"), true, file);
  }
});

test("host runtime router is known full delivery and selects focused mode tests", () => {
  const plan = success(run(repositoryRoot, [
    "research_workbench_entrypoint/runtime_mode.py",
    "research_workbench_entrypoint/docker_runtime.py",
    "research_workbench_entrypoint/bootstrap.py",
    "tests/research_web/test_runtime_mode.py",
    "tests/research_web/test_docker_runtime.py",
  ]));
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assertFullDockerRoute(plan);
  assert.equal(plan.tests.some(item => item.id === "research-web-runtime-mode"), true);
});

test("runtime contract and credential backend paths use their narrow L4 routes", () => {
  const runtimeContract = success(run(repositoryRoot, [
    "runtimes/research_web.json",
    "app/research_web/runtime_contract.py",
    "tests/research_web/test_runtime_contract.py",
  ]));
  assert.equal(runtimeContract.reasons.some(item => item.code === "unknown_path"), false);
  assertFullDockerRoute(runtimeContract);
  assert.equal(runtimeContract.tests.some(item => item.id === "research-web-runtime-contract"), true);
  assert.equal(
    runtimeContract.tests.find(item => item.id === "research-web-runtime-contract")?.value,
    "python -m pytest tests/research_web/test_runtime_contract.py --confcutdir=tests/research_web",
  );

  const credentials = success(run(repositoryRoot, [
    "app/research_web/credential_backend.py",
    "tests/research_web/test_credential_backend.py",
  ]));
  assert.equal(credentials.reasons.some(item => item.code === "unknown_path"), false);
  assertFullDockerRoute(credentials);
  assert.equal(credentials.tests.some(item => item.id === "research-web-credential-backend"), true);
});

const nativeUpgradePaths = [
  "research_workbench_entrypoint/resident/model_provider_upgrade.py",
  "tests/research_web/test_model_provider_upgrade.py",
];

test("native upgrade exact files select their complete module and original platform gates", () => {
  for (const file of nativeUpgradePaths) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.risk, "full-delivery", file);
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-native-upgrade"], file);
    assert.deepEqual(plan.uncoveredRisks, [], file);
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false, file);
    assert.equal(
      plan.tests.find(item => item.id === "research-web-native-upgrade")?.value,
      "python -m pytest tests/research_web/test_model_provider_upgrade.py --confcutdir=tests/research_web",
      file,
    );
    for (const id of ["research-web-architecture", "project-constraints-local", "research-web-critical-smoke", "research-web-verification-full", "documentation-governance", "python-file-index"]) {
      assert.ok(plan.receiptTemplate.requiredValidationIds.includes(id), `${file}: ${id}`);
    }
    assert.deepEqual(plan.ci.map(item => item.id), [
      "project-constraints", "research-web-checks", "research-web-bootstrap", "research-web-windows-verify",
    ], file);
    assert.deepEqual(plan.ci.find(item => item.id === "research-web-bootstrap").platforms, ["macos"]);
    assert.deepEqual(plan.ci.find(item => item.id === "research-web-windows-verify").platforms, ["windows"]);
    assert.deepEqual(plan.realMachine, [], `${file}: a route is not resident acceptance`);
    for (const id of ["research-web-docker", "native-macos-desktop", "native-windows-desktop", "desktop-packaging"]) {
      assert.equal(gateIds(plan).includes(id), false, `${file}: unrelated ${id}`);
    }
  }
});

test("native upgrade catalog and selectors remain exact and preserve generic full verification", () => {
  const actual = JSON.parse(fs.readFileSync(path.join(repositoryRoot, ".agents/verification-policy.json"), "utf8"));
  assert.deepEqual(actual.catalogs.tests["research-web-native-upgrade"], catalog(
    "L2",
    "python -m pytest tests/research_web/test_model_provider_upgrade.py --confcutdir=tests/research_web",
  ));
  const native = actual.rules.find(item => item.id === "research-web-native-upgrade");
  assert.ok(native);
  assert.deepEqual(native.match.files, nativeUpgradePaths);
  for (const key of ["prefixes", "segments", "suffixes"]) assert.deepEqual(native.match[key], []);
  assert.ok(native.tests.includes("research-web-verification-full"));
  assert.ok(native.documentation.includes("documentation-governance"));
  assert.equal(
    actual.catalogs.tests["research-web-verification-full"].value,
    "node --test tests/javascript/documentation_governance.test.mjs tests/javascript/actions_quota_governance.test.mjs tests/javascript/repository_cross_platform_contract.test.mjs",
  );
});

test("native upgrade neighbors remain unknown L4 fallback boundaries", () => {
  for (const file of [
    "research_workbench_entrypoint/resident/model_provider_upgrade_future.py",
    "research_workbench_entrypoint/resident/future_upgrade.py",
    "tests/research_web/test_model_provider_upgrade_future.py",
    "tests/research_web/test_future_native_upgrade.py",
  ]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.risk, "full-delivery", file);
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], file);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], file);
    assert.equal(plan.tests.some(item => item.id === "research-web-native-upgrade"), false, file);
    assert.equal(plan.receiptTemplate.requiredValidationIds.includes("research-web-verification-full"), true, file);
  }
});

const representativeCases = {
  purePython: ["app/research_web/frameworks/goldar/context.py"],
  webUi: ["app/research_web/ui/app.mjs"],
  sharedSetup: ["scripts/setup_web.py"],
  windowsLauncher: ["setup-web.cmd"],
  platformSettings: ["core/settings/paths.py"],
  unknown: ["future/platform/new_adapter.py"],
};

test('platform task and capability paths select their actual fixed contracts', () => {
  for (const file of ['scripts/summarize_verification_delivery.mjs','scripts/plan_verification.mjs','tests/javascript/verification_delivery_summary.test.mjs']) {
    const plan=success(run(repositoryRoot,[file]));
    const gate=plan.tests.find(item=>item.id==='verification-platform-task-contracts');
    assert.ok(gate,`missing platform task contracts: ${file}`);
    assert.match(gate.value,/verification_platform_task_entry\.test\.mjs/);
    assert.match(gate.value,/verification_delivery_summary\.test\.mjs/);
  }
  const plan=success(run(repositoryRoot,['research_workbench_entrypoint/platform_capabilities.py']));
  const gate=plan.tests.find(item=>item.id==='research-web-platform-capabilities');
  assert.ok(gate);assert.match(gate.value,/test_platform_capabilities\.py/);
  assert.match(gate.value,/--confcutdir=tests\/research_web/);
});

test("representative A-F routes expose component risk and platform dimensions", () => {
  const purePython = success(run(repositoryRoot, representativeCases.purePython));
  assert.equal(purePython.requiredLevel, "L1");
  assertDimensions(purePython, {
    components: ["research-web", "framework-backend"],
    platforms: ["generic"],
    local: [
      "research-web-architecture",
      "research-web-framework-collectors",
      "documentation-governance",
      "python-file-index",
    ],
  });

  const webUi = success(run(repositoryRoot, representativeCases.webUi));
  assert.equal(webUi.requiredLevel, "L1");
  assertDimensions(webUi, {
    components: ["research-web", "research-web-ui"],
    platforms: ["generic"],
    local: [
      "research-web-architecture",
      "research-web-ui",
      "documentation-governance",
      "python-file-index",
    ],
  });

  const sharedSetup = success(run(repositoryRoot, representativeCases.sharedSetup));
  assert.equal(sharedSetup.requiredLevel, "L4");
  assert.deepEqual(sharedSetup.components, ["web-installation"]);
  assert.deepEqual(sharedSetup.platforms, ["generic", "linux", "macos", "windows", "cross-platform"]);
  assert.deepEqual(sharedSetup.ci.map(item => item.id), [
    "project-constraints",
    "research-web-checks",
    "research-web-bootstrap",
    "research-web-windows-verify",
  ]);

  const windowsLauncher = success(run(repositoryRoot, representativeCases.windowsLauncher));
  assert.equal(windowsLauncher.requiredLevel, "L4");
  assert.deepEqual(windowsLauncher.components, ["web-installation"]);
  assert.deepEqual(windowsLauncher.platforms, ["generic", "linux", "windows"]);
  assert.deepEqual(windowsLauncher.ci.map(item => item.id), [
    "project-constraints",
    "research-web-checks",
    "research-web-windows-verify",
  ]);
  assert.equal(windowsLauncher.ci.some(item => item.id === "research-web-bootstrap"), false);

  const platformSettings = success(run(repositoryRoot, representativeCases.platformSettings));
  assert.equal(platformSettings.requiredLevel, "L4");
  assertDimensions(platformSettings, {
    components: ["platform-settings", "wind-adapter", "core-abstraction"],
    platforms: ["generic", "linux", "macos", "windows", "cross-platform"],
    local: ["research-web-verification-full", "documentation-governance", "python-file-index"],
    ci: ["project-constraints", "research-web-checks", "research-web-windows-verify"],
  });

  const unknown = success(run(repositoryRoot, representativeCases.unknown));
  assert.equal(unknown.requiredLevel, "L4");
  assertDimensions(unknown, {
    components: ["unknown-boundary"],
    platforms: ["generic", "linux", "cross-platform"],
    local: ["research-web-verification-full", "documentation-governance"],
    ci: ["project-constraints"],
  });
  assert.deepEqual(unknown.uncoveredRisks, ["unknown_impact_boundary"]);
});

test("pure Research Web UI and Python changes never add desktop gates", () => {
  const plan = success(run(repositoryRoot, ["app/research_web/ui/app.mjs", "app/research_web/service.py"]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L1");
  const ids = gateIds(plan).join(" ").toLowerCase();
  for (const forbidden of ["desktop", "windows", "tauri", "sidecar", "installer"]) {
    assert.equal(ids.includes(forbidden), false, `${forbidden} leaked into Web-only plan`);
  }
  assert.deepEqual(plan.tests.map(item => item.id), [
    "research-web-architecture",
    "research-web-ui",
    "research-web-api",
  ]);
});

test("framework source selects architecture and all framework-specific tests", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/frameworks/service.py",
    "app/research_web/ui/frameworks/goldar.mjs",
  ]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L3");
  assert.deepEqual(plan.tests.map(item => item.id), [
    "research-web-architecture",
    "project-constraints-local",
    "research-web-framework-collectors",
    "research-web-frameworks-python",
    "research-web-framework-smoke",
    "research-web-frameworks-ui",
  ]);
  const ids = gateIds(plan).join(" ").toLowerCase();
  for (const forbidden of ["desktop", "windows", "tauri", "sidecar", "installer"]) {
    assert.equal(ids.includes(forbidden), false, `${forbidden} leaked into framework plan`);
  }
});

test("known framework test files use the framework-specific local closure", () => {
  const plan = success(run(repositoryRoot, [
    "tests/research_web/test_frameworks.py",
    "tests/research_web/test_framework_collectors.py",
    "tests/javascript/research_web_frameworks_ui.test.mjs",
  ]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L3");
  assert.deepEqual(new Set(plan.tests.map(item => item.id)), new Set([
    "research-web-framework-collectors",
    "research-web-architecture",
    "research-web-frameworks-python",
    "project-constraints-local",
    "research-web-framework-smoke",
    "research-web-frameworks-ui",
  ]));
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
});

test("service lifecycle changes require the focused test and native macOS plus Windows CI", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/service_manager.py",
    "tests/research_web/test_service_manager.py",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.equal(plan.tests.some(item => item.id === "research-web-service-manager"), true);
  assert.deepEqual(new Set(plan.receiptTemplate.externalGateIds), new Set([
    "project-constraints",
    "research-web-checks",
    "research-web-bootstrap",
    "research-web-windows-verify",
  ]));
  assert.equal(
    plan.ci.find(item => item.id === "research-web-bootstrap").value,
    ".github/workflows/research-web-bootstrap.yml#macos-15",
  );
});

test("session catalog source and test use the focused API closure", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/service.py",
    "tests/research_web/test_api.py",
  ]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L1");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.deepEqual(new Set(plan.tests.map(item => item.id)), new Set([
    "research-web-architecture",
    "research-web-api",
  ]));
  assert.deepEqual(plan.receiptTemplate.externalGateIds, []);
});

test("core UI source and tests use the focused UI closure", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/ui/app.mjs",
    "app/research_web/ui/composer.mjs",
    "tests/javascript/research_web_ui.test.mjs",
    "tests/javascript/research_web_capabilities_ui.test.mjs",
  ]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L1");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.deepEqual(new Set(plan.tests.map(item => item.id)), new Set([
    "research-web-architecture",
    "research-web-ui",
  ]));
  assert.deepEqual(plan.receiptTemplate.externalGateIds, []);
});

test("Web installation code and tests require the focused test plus native bootstrap CI", () => {
  const plan = success(run(repositoryRoot, [
    "scripts/setup_web.py",
    "tests/research_web/test_setup_web.py",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.equal(
    plan.receiptTemplate.requiredValidationIds.includes("research-web-installation"),
    true,
  );
  assert.deepEqual(new Set(plan.receiptTemplate.externalGateIds), new Set([
    "project-constraints",
    "research-web-checks",
    "research-web-bootstrap",
    "research-web-windows-verify",
  ]));
});

for (const file of [
  ".github/workflows/research-web-bootstrap.yml",
  ".github/workflows/research-web-windows-verify.yml",
]) {
  test(`focused Research Web CI path requires current macOS Web gates: ${file}`, () => {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.risk, "full-delivery");
    assert.equal(plan.requiredLevel, "L4");
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
    assert.equal(plan.tests.some(item => item.id === "research-web-local-integrations"), true);
    assert.deepEqual(new Set(plan.receiptTemplate.externalGateIds), new Set([
      "project-constraints",
      "research-web-checks",
      "research-web-bootstrap",
    "research-web-windows-verify",
      ]));
    const bootstrap = plan.ci.find((item) => item.id === "research-web-bootstrap");
    assert.equal(bootstrap.value, ".github/workflows/research-web-bootstrap.yml#macos-15");
    assert.equal(bootstrap.lane, "ci");
  });
}

for (const file of [
  "tests/research_web/test_local_integrations.py",
  "app/research_web/local_integrations/manager.py",
]) {
  test(`local integrations path requires focused contracts with Windows handoff: ${file}`, () => {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.risk, "full-delivery");
    assert.equal(plan.requiredLevel, "L4");
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
    for (const id of ["research-web-local-integrations", "research-web-architecture"]) {
      assert.equal(plan.tests.some(item => item.id === id), true, `${id} missing for ${file}`);
    }
    assert.equal(plan.receiptTemplate.externalGateIds.includes("research-web-windows-verify"), true);
    assert.equal(plan.platforms.includes("windows"), true);
  });
}

test("unmapped test files still fail closed", () => {
  const plan = success(run(repositoryRoot, ["tests/research_web/test_unmapped_component.py"]));
  assert.equal(plan.risk, "full-delivery");
  assert.deepEqual(plan.reasons, [{
    path: "tests/research_web/test_unmapped_component.py",
    rule: "fallback",
    code: "unknown_path",
  }]);
});

test("high-risk paths keep full delivery while retaining framework tests", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/frameworks/service.py",
    "requirements/web.lock",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.tests.some(item => item.id === "research-web-verification-full"), true);
  assert.equal(plan.tests.some(item => item.id === "research-web-framework-collectors"), true);
  assert.equal(plan.reasons.some(item => item.code === "dependency_change"), true);
});

test("framework gates remain ordered and deduplicated across repeated paths", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/frameworks/service.py",
    "tests/research_web/test_frameworks.py",
    "app/research_web/frameworks/service.py",
  ]));
  assert.deepEqual(plan.changedFiles, [
    "app/research_web/frameworks/service.py",
    "tests/research_web/test_frameworks.py",
  ]);
  assert.equal(plan.requiredLevel, "L1");
  assert.deepEqual(plan.tests.map(item => item.id), [
    "research-web-architecture",
    "research-web-framework-collectors",
  ]);
  for (const collection of [plan.tests, plan.documentation, plan.ci, plan.realMachine ?? []]) {
    const ids = collection.map(item => item.id);
    assert.equal(new Set(ids).size, ids.length);
  }
});

test("documentation changes only select documentation-related checks", () => {
  const plan = success(run(repositoryRoot, ["docs/AGENT_WORKFLOW.md"]));
  assert.equal(plan.risk, "docs-only");
  assert.equal(plan.requiredLevel, "L0");
  assert.deepEqual(plan.tests, []);
  assert.deepEqual(plan.documentation.map(item => item.id), ["documentation-governance", "python-file-index"]);
  assert.deepEqual(plan.ci, []);
});

test("contract schema dependency CI security and release changes require full delivery", () => {
  const cases = new Map([
    ["contracts/public-api.json", "public_contract_change"],
    ["schemas/result.schema.json", "schema_change"],
    ["requirements/web.lock", "dependency_change"],
    [".github/workflows/research-web-docker.yml", "ci_change"],
    ["security/policy.md", "security_change"],
    ["release/manifest.json", "release_change"],
  ]);
  for (const [changedFile, reason] of cases) {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "full-delivery", changedFile);
    assert.equal(plan.requiredLevel, "L4", changedFile);
    assert.equal(plan.reasons.some(item => item.code === reason), true, changedFile);
  }
});

test("core shared utility and data model changes require L4", () => {
  const cases = new Map([
    ["core/contracts/runtime.py", "core_abstraction_change"],
    ["app/research_web/skills/_shared/evidence-protocol.md", "core_abstraction_change"],
    ["data_layer/models/research.py", "data_model_change"],
    ["migrations/019_result.sql", "data_model_change"],
  ]);
  for (const [changedFile, reason] of cases) {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.requiredLevel, "L4", changedFile);
    assert.equal(plan.reasons.some(item => item.code === reason), true, changedFile);
  }
});

test("known parser workflow and agent orchestration changes require L3", () => {
  for (const changedFile of [
    "app/research_web/parsers/request.py",
    "app/research_web/workflows/report.py",
    "app/research_web/agents/coordinator.py",
    "app/research_web/orchestration/runner.py",
  ]) {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.requiredLevel, "L3", changedFile);
    assert.equal(plan.reasons.some(item => item.code === "critical_chain_change"), true, changedFile);
  }
});

test("small framework renderer change selects L1 without L4", () => {
  const plan = success(run(repositoryRoot, ["app/research_web/ui/frameworks/goldar.mjs"]));
  assert.equal(plan.requiredLevel, "L1");
  assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
    "research-web-architecture",
    "research-web-frameworks-ui",
  ]);
  assert.deepEqual(plan.validationsByLevel.L4, []);
  assert.equal(
    [...plan.tests, ...plan.documentation].every(item => item.lane === "local"),
    true,
  );
  assert.equal(plan.ci.some(item => item.id === "native-windows-desktop"), false);
});

test("cross-module framework change escalates high coupling impacts to L3", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/frameworks/goldar/store.py",
    "app/research_web/ui/frameworks/goldar.mjs",
  ]));
  assert.equal(plan.requiredLevel, "L3");
  assert.equal(
    plan.escalations.some(item => item.code === "multiple_high_coupling_modules"),
    true,
  );
  assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
    "project-constraints-local",
    "research-web-frameworks-python",
  ]);
  assert.deepEqual(plan.validationsByLevel.L3.map(item => item.id), [
    "research-web-framework-smoke",
  ]);
  assert.deepEqual(plan.receiptTemplate.externalGateIds, []);
});

test("tracked framework artifacts and supporting tests stay in the known L3 closure", () => {
  const plan = success(run(repositoryRoot, [
    "outputs/frameworks-v1/verification.json",
    "tests/e2e/research_web_goldar_v0.mjs",
    "tests/javascript/research_web_workbench.test.mjs",
    "tests/research_web/test_workbench_operations.py",
  ]));
  assert.equal(plan.requiredLevel, "L3");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.equal(plan.changeSummary.impactIds.includes("framework-artifacts"), true);
  assert.equal(plan.changeSummary.impactIds.includes("framework-backend"), true);
  assert.equal(plan.changeSummary.impactIds.includes("framework-ui"), true);
});

for (const changedFile of [
  "app/research_web/datahub/providers_akshare.py",
  "tests/research_web/test_datahub_catalog.py",
]) {
  test(`AKShare provider path uses the bounded L2 DataHub closure: ${changedFile}`, () => {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "local-only");
    assert.equal(plan.requiredLevel, "L2");
    assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-datahub-public-provider"]);
    assert.deepEqual(plan.changeSummary.impactIds, ["datahub-public-provider"]);
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
    assert.deepEqual(plan.validationsByLevel.L0.map(item => item.id), [
      "documentation-governance",
      "python-file-index",
    ]);
    assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
      "research-web-architecture",
      "research-web-datahub-public-provider",
    ]);
    assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
      "project-constraints-local",
      "research-web-datahub-core",
    ]);
    assert.deepEqual(plan.validationsByLevel.L3, []);
    assert.deepEqual(plan.validationsByLevel.L4, []);
    assert.equal(
      plan.tests.find(item => item.id === "research-web-datahub-public-provider")?.value,
      "python -m pytest tests/research_web/test_datahub_catalog.py --confcutdir=tests/research_web",
    );
    assert.equal(
      plan.tests.find(item => item.id === "research-web-datahub-core")?.value,
      "python -m pytest tests/research_web/test_datahub.py --confcutdir=tests/research_web",
    );
  });
}

test("AKShare provider source and test merge into one bounded L2 closure", () => {
  const changedFiles = [
    "app/research_web/datahub/providers_akshare.py",
    "tests/research_web/test_datahub_catalog.py",
  ];
  const plan = success(run(repositoryRoot, changedFiles));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L2");
  assert.deepEqual(plan.changedFiles, changedFiles);
  assert.equal(plan.changeSummary.fileCount, 2);
  assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-datahub-public-provider"]);
  assert.deepEqual(plan.changeSummary.impactIds, ["datahub-public-provider"]);
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.deepEqual(plan.escalations, []);
  assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
    "research-web-architecture",
    "research-web-datahub-public-provider",
  ]);
  assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
    "project-constraints-local",
    "research-web-datahub-core",
  ]);
  assert.deepEqual(plan.validationsByLevel.L3, []);
  assert.deepEqual(plan.validationsByLevel.L4, []);
});

for (const {changedFile, ruleIds, impactIds, level0Ids} of [
  {
    changedFile: "app/research_web/ui/asset-workspace.mjs",
    ruleIds: ["research-web", "research-web-asset-workbench-ui"],
    impactIds: ["research-web", "asset-workbench-ui"],
    level0Ids: ["documentation-governance", "python-file-index"],
  },
  {
    changedFile: "tests/javascript/research_web_workbench.test.mjs",
    ruleIds: ["research-web-asset-workbench-ui"],
    impactIds: ["asset-workbench-ui"],
    level0Ids: ["documentation-governance"],
  },
]) {
  test(`asset Workbench UI path selects only its direct L1 closure: ${changedFile}`, () => {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "local-only");
    assert.equal(plan.requiredLevel, "L1");
    assert.deepEqual(plan.changeSummary.ruleIds, ruleIds);
    assert.deepEqual(plan.changeSummary.impactIds, impactIds);
    assert.deepEqual(plan.validationsByLevel.L0.map(item => item.id), level0Ids);
    assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
      "research-web-architecture",
      "research-web-asset-workbench-ui",
    ]);
    assert.deepEqual(plan.validationsByLevel.L2, []);
    assert.deepEqual(plan.validationsByLevel.L3, []);
    assert.deepEqual(plan.validationsByLevel.L4, []);
    assert.equal(plan.changeSummary.impactIds.includes("framework-ui"), false);
    assert.equal(plan.tests.some(item => item.id.startsWith("research-web-framework")), false);
    assert.equal(
      plan.tests.find(item => item.id === "research-web-asset-workbench-ui")?.value,
      "node --test tests/javascript/research_web_workbench.test.mjs",
    );
  });
}

test("asset Workbench UI source and test merge without framework validation", () => {
  const changedFiles = [
    "app/research_web/ui/asset-workspace.mjs",
    "tests/javascript/research_web_workbench.test.mjs",
  ];
  const plan = success(run(repositoryRoot, changedFiles));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L1");
  assert.deepEqual(plan.changedFiles, changedFiles);
  assert.equal(plan.changeSummary.fileCount, 2);
  assert.deepEqual(plan.changeSummary.ruleIds, [
    "research-web",
    "research-web-asset-workbench-ui",
  ]);
  assert.deepEqual(plan.changeSummary.impactIds, [
    "research-web",
    "asset-workbench-ui",
  ]);
  assert.deepEqual(plan.escalations, []);
  assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
    "research-web-architecture",
    "research-web-asset-workbench-ui",
  ]);
  assert.deepEqual(plan.validationsByLevel.L2, []);
  assert.deepEqual(plan.validationsByLevel.L3, []);
  assert.deepEqual(plan.validationsByLevel.L4, []);
  assert.equal(plan.changeSummary.impactIds.includes("framework-ui"), false);
  assert.equal(plan.tests.some(item => item.id.startsWith("research-web-framework")), false);
});

test("AKShare plus asset UI escalates to the bounded L3 user path", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/datahub/providers_akshare.py",
    "app/research_web/ui/asset-workspace.mjs",
  ]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L3");
  assert.deepEqual(plan.changeSummary.ruleIds, [
    "research-web-datahub-public-provider",
    "research-web",
    "research-web-asset-workbench-ui",
  ]);
  assert.deepEqual(plan.changeSummary.impactIds, [
    "datahub-public-provider",
    "research-web",
    "asset-workbench-ui",
  ]);
  assert.deepEqual(plan.escalations, [{
    code: "multiple_high_coupling_modules",
    fromLevel: "L2",
    toLevel: "L3",
    impacts: ["datahub-public-provider", "asset-workbench-ui"],
  }]);
  assert.deepEqual(plan.validationsByLevel.L0.map(item => item.id), [
    "documentation-governance",
    "python-file-index",
  ]);
  assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
    "research-web-architecture",
    "research-web-datahub-public-provider",
    "research-web-asset-workbench-ui",
  ]);
  assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
    "project-constraints-local",
    "research-web-datahub-core",
    "research-web-asset-workspace-python",
  ]);
  assert.deepEqual(plan.validationsByLevel.L3.map(item => item.id), [
    "research-web-asset-workspace-smoke",
  ]);
  assert.deepEqual(plan.validationsByLevel.L4, []);
  assert.deepEqual(plan.receiptTemplate.requiredValidationIds, [
    "research-web-architecture",
    "research-web-datahub-public-provider",
    "project-constraints-local",
    "research-web-datahub-core",
    "research-web-asset-workspace-smoke",
    "research-web-asset-workbench-ui",
    "research-web-asset-workspace-python",
    "documentation-governance",
    "python-file-index",
  ]);
  assert.deepEqual(plan.receiptTemplate.externalGateIds, []);
  assert.equal(
    plan.tests.find(item => item.id === "research-web-asset-workspace-smoke")?.value,
    "python -m pytest tests/research_web/test_asset_workspace.py::test_asset_observation_tracks_each_block_and_freezes_handoff_context --confcutdir=tests/research_web",
  );
});

test("DataHub routes use inbound MCP policy and unregistered boundaries remain L4 fallback", () => {
  const inboundPaths = new Set([
    "app/research_web/datahub/routes.py",
    "app/research_web/datahub/connections.py",
    "app/research_web/datahub/external_sources.json",
    "app/research_web/datahub/external_sources.py",
    "app/research_web/datahub/providers.py",
    "app/research_web/datahub/providers_finance_mcp.py",
    "app/research_web/datahub/providers_openbb.py",
    "app/research_web/datahub/public_worker.py",
    "app/research_web/datahub/worker_activity.py",
    "tests/research_web/test_datahub_finance_mcp.py",
    "tests/research_web/test_external_sources.py",
    "tests/research_web/test_mcp_facade_datahub.py",
  ]);
  const registered = new Map();
  for (const [rule, names] of Object.entries({
    "datahub-broker-contracts": ["__init__", "broker", "task_contracts"],
    "datahub-external-sources": ["providers_alphadesk", "providers_external"],
    "datahub-phase2-sources": ["providers_public_phase2"],
    "datahub-desk-sources": ["alphadesk_fallback", "desk_sources", "desk_wiki", "harness_reader", "local_finance"],
  })) {
    for (const name of names) registered.set(`app/research_web/datahub/${name}.py`, rule);
  }
  const currentDataHubPythonFiles = fs.readdirSync(
    path.join(repositoryRoot, "app/research_web/datahub"),
    {withFileTypes: true},
  ).filter(entry => (
    entry.isFile()
    && entry.name.endsWith(".py")
    && entry.name !== "providers_akshare.py"
  )).map(entry => `app/research_web/datahub/${entry.name}`).sort();
  const fallbackPaths = [...new Set([
    ...currentDataHubPythonFiles,
    ...registered.keys(),
    ...inboundPaths,
    "app/research_web/datahub/future_provider.py",
    "tests/research_web/test_datahub_wind.py",
  ])];

  assert.equal(currentDataHubPythonFiles.length > 0, true);
  assert.equal(fallbackPaths.includes("app/research_web/datahub/providers_akshare.py"), false);
  assert.equal(fallbackPaths.includes("app/research_web/datahub/future_provider.py"), true);
  assert.equal(fallbackPaths.includes("tests/research_web/test_datahub_wind.py"), true);
  for (const changedFile of fallbackPaths) {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "full-delivery", changedFile);
    assert.equal(plan.requiredLevel, "L4", changedFile);
    if (registered.has(changedFile)) {
      const rule = registered.get(changedFile);
      assert.deepEqual(plan.changeSummary.ruleIds, [rule], changedFile);
      assert.deepEqual(plan.uncoveredRisks, [], changedFile);
      const expected = ["documentation-governance", "research-web-verification-full"];
      if (["datahub-broker-contracts", "datahub-external-sources"].includes(rule)) expected.push("research-web-datahub-core");
      assert.deepEqual(plan.receiptTemplate.requiredValidationIds.sort(), expected.sort(), changedFile);
      assert.deepEqual(plan.receiptTemplate.externalGateIds.sort(), ["project-constraints", "research-web-checks"]);
      continue;
    }
    if (inboundPaths.has(changedFile)) {
      assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-inbound-mcp"]);
      assert.deepEqual(plan.reasons, [{
        path: changedFile,
        rule: "research-web-inbound-mcp",
        code: "private_inbound_oauth_readonly_boundary",
      }]);
      assert.deepEqual(plan.uncoveredRisks, []);
      for (const id of ["research-web-inbound-mcp", "research-web-architecture", "project-constraints-local", "research-web-verification-full", "documentation-governance", "python-file-index"]) {
        assert.ok(plan.receiptTemplate.requiredValidationIds.includes(id), id);
      }
      for (const id of ["project-constraints", "research-web-checks", "research-web-docker", "research-web-windows-verify"]) {
        assert.ok(plan.receiptTemplate.externalGateIds.includes(id), id);
      }
      assert.equal(plan.receiptTemplate.externalGateIds.includes("research-web-bootstrap"), false, changedFile);
      continue;
    }
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], changedFile);
    assert.deepEqual(plan.reasons, [{
      path: changedFile,
      rule: "fallback",
      code: "unknown_path",
    }], changedFile);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], changedFile);
  }
});

test("nested unregistered DataHub paths remain L4 fallback boundaries", () => {
  for (const changedFile of [
    "app/research_web/datahub/workflows/new_provider.py",
    "app/research_web/datahub/parsers/new_provider.py",
    "app/research_web/datahub/README.md",
  ]) {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "full-delivery", changedFile);
    assert.equal(plan.requiredLevel, "L4", changedFile);
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], changedFile);
    assert.deepEqual(plan.reasons, [{
      path: changedFile,
      rule: "fallback",
      code: "unknown_path",
    }], changedFile);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], changedFile);
  }
});

for (const {changedFile, ruleIds, impactIds} of [
  {
    changedFile: "app/research_web/asset_workspace.py",
    ruleIds: ["research-web", "research-web-asset-workbench-backend"],
    impactIds: ["research-web", "asset-workbench-backend"],
  },
  {
    changedFile: "app/research_web/asset_routes.py",
    ruleIds: ["research-web", "research-web-asset-workbench-backend"],
    impactIds: ["research-web", "asset-workbench-backend"],
  },
  {
    changedFile: "tests/research_web/test_asset_workspace.py",
    ruleIds: ["research-web-asset-workbench-backend"],
    impactIds: ["asset-workbench-backend"],
  },
]) {
  test(`asset Workbench backend path uses L2 direct contracts: ${changedFile}`, () => {
    const plan = success(run(repositoryRoot, [changedFile]));
    assert.equal(plan.risk, "local-only");
    assert.equal(plan.requiredLevel, "L2");
    assert.deepEqual(plan.changeSummary.ruleIds, ruleIds);
    assert.deepEqual(plan.changeSummary.impactIds, impactIds);
    assert.deepEqual(plan.validationsByLevel.L0.map(item => item.id), [
      "documentation-governance",
      "python-file-index",
    ]);
    assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
      "research-web-architecture",
      "research-web-asset-workbench-ui",
    ]);
    assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
      "project-constraints-local",
      "research-web-asset-workspace-python",
    ]);
    assert.deepEqual(plan.validationsByLevel.L3, []);
    assert.deepEqual(plan.validationsByLevel.L4, []);
    assert.equal(
      plan.tests.find(item => item.id === "research-web-asset-workspace-python")?.value,
      "python -m pytest tests/research_web/test_asset_workspace.py --confcutdir=tests/research_web",
    );
  });
}

test("asset Workbench backend source and test merge into one L2 direct closure", () => {
  const changedFiles = [
    "app/research_web/asset_workspace.py",
    "tests/research_web/test_asset_workspace.py",
  ];
  const plan = success(run(repositoryRoot, changedFiles));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L2");
  assert.deepEqual(plan.changedFiles, changedFiles);
  assert.equal(plan.changeSummary.fileCount, 2);
  assert.deepEqual(plan.changeSummary.ruleIds, [
    "research-web",
    "research-web-asset-workbench-backend",
  ]);
  assert.deepEqual(plan.changeSummary.impactIds, [
    "research-web",
    "asset-workbench-backend",
  ]);
  assert.deepEqual(plan.escalations, []);
  assert.deepEqual(plan.validationsByLevel.L1.map(item => item.id), [
    "research-web-architecture",
    "research-web-asset-workbench-ui",
  ]);
  assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), [
    "project-constraints-local",
    "research-web-asset-workspace-python",
  ]);
  assert.deepEqual(plan.validationsByLevel.L3, []);
  assert.deepEqual(plan.validationsByLevel.L4, []);
});

for (const {name, changedFile, signals, ruleIds, level2Ids, escalations} of [
  {
    name: "AKShare provider validation failure",
    changedFile: "app/research_web/datahub/providers_akshare.py",
    signals: ["validation_failure"],
    ruleIds: ["research-web-datahub-public-provider"],
    level2Ids: ["project-constraints-local", "research-web-datahub-core"],
    escalations: [{
      code: "validation_failure",
      fromLevel: "L2",
      toLevel: "L3",
      impacts: [],
    }],
  },
  {
    name: "asset Workbench backend validation failure",
    changedFile: "app/research_web/asset_workspace.py",
    signals: ["validation_failure"],
    ruleIds: ["research-web", "research-web-asset-workbench-backend"],
    level2Ids: ["project-constraints-local", "research-web-asset-workspace-python"],
    escalations: [{
      code: "validation_failure",
      fromLevel: "L2",
      toLevel: "L3",
      impacts: [],
    }],
  },
  {
    name: "asset Workbench UI failure and unexpected behavior",
    changedFile: "app/research_web/ui/asset-workspace.mjs",
    signals: ["validation_failure", "unexpected_behavior"],
    ruleIds: ["research-web", "research-web-asset-workbench-ui"],
    level2Ids: ["project-constraints-local", "research-web-asset-workspace-python"],
    escalations: [
      {
        code: "validation_failure",
        fromLevel: "L1",
        toLevel: "L2",
        impacts: [],
      },
      {
        code: "unexpected_behavior",
        fromLevel: "L2",
        toLevel: "L3",
        impacts: [],
      },
    ],
  },
]) {
  test(`component signal escalation selects its own L3 closure: ${name}`, () => {
    const plan = success(run(repositoryRoot, [changedFile], signals));
    assert.equal(plan.risk, "local-only");
    assert.equal(plan.requiredLevel, "L3");
    assert.deepEqual(plan.changeSummary.ruleIds, ruleIds);
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
    assert.deepEqual(plan.escalations, escalations);
    assert.deepEqual(plan.validationsByLevel.L2.map(item => item.id), level2Ids);
    assert.deepEqual(plan.validationsByLevel.L3.map(item => item.id), [
      "research-web-asset-workspace-smoke",
    ]);
    assert.deepEqual(plan.validationsByLevel.L4, []);
    assert.equal(
      plan.tests.find(item => item.id === "research-web-asset-workspace-smoke")?.value,
      "python -m pytest tests/research_web/test_asset_workspace.py::test_asset_observation_tracks_each_block_and_freezes_handoff_context --confcutdir=tests/research_web",
    );
  });
}

for (const {name, changedFiles} of [
  {
    name: "AKShare provider",
    changedFiles: ["app/research_web/datahub/providers_akshare.py"],
  },
  {
    name: "Asset Workbench backend",
    changedFiles: ["tests/research_web/test_asset_workspace.py"],
  },
]) {
  test(`${name} retains full validation after two runtime signals`, () => {
    const plan = success(run(repositoryRoot, changedFiles, ["validation_failure", "unexpected_behavior"]));
    assert.equal(plan.requiredLevel, "L4");
    assert.equal(plan.validationsByLevel.L4.some(item => item.id === "research-web-verification-full"), true);
  });
}

test("Provider plus Workbench UI retains full validation after a validation failure", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/datahub/providers_akshare.py",
    "app/research_web/ui/asset-workspace.mjs",
  ], ["validation_failure"]));
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.validationsByLevel.L4.some(item => item.id === "research-web-verification-full"), true);
});

test("three specialized rules declare the full validation catalog", () => {
  const actual = JSON.parse(fs.readFileSync(
    path.join(repositoryRoot, ".agents/verification-policy.json"),
    "utf8",
  ));
  const rules = new Map(actual.rules.map(item => [item.id, item]));
  for (const id of [
    "research-web-datahub-public-provider",
    "research-web-asset-workbench-ui",
    "research-web-asset-workbench-backend",
  ]) {
    assert.equal(rules.get(id)?.tests.includes("research-web-verification-full"), true, id);
  }
});

for (const {name, changedFile, ruleId, impactId, catalogId, catalogValue} of [
  {
    name: "asset Workbench UI test",
    changedFile: "tests/javascript/research_web_workbench.test.mjs",
    ruleId: "research-web-asset-workbench-ui",
    impactId: "asset-workbench-ui",
    catalogId: "research-web-asset-workbench-ui",
    catalogValue: "node --test tests/javascript/research_web_workbench.test.mjs",
  },
  {
    name: "asset Workbench backend test",
    changedFile: "tests/research_web/test_asset_workspace.py",
    ruleId: "research-web-asset-workbench-backend",
    impactId: "asset-workbench-backend",
    catalogId: "research-web-asset-workspace-python",
    catalogValue: "python -m pytest tests/research_web/test_asset_workspace.py --confcutdir=tests/research_web",
  },
]) {
  test(`Workbench test path retains its direct catalog at L4: ${name}`, () => {
    const plan = success(run(repositoryRoot, [changedFile, "requirements/web.lock"]));
    assert.equal(plan.risk, "full-delivery");
    assert.equal(plan.requiredLevel, "L4");
    assert.deepEqual(plan.changeSummary.ruleIds, [ruleId, "dependency"]);
    assert.deepEqual(plan.changeSummary.impactIds, [impactId, "dependency-graph"]);
    assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
    assert.deepEqual(plan.uncoveredRisks, []);
    assert.deepEqual(plan.receiptTemplate.externalGateIds, [
      "project-constraints",
      "research-web-checks",
      "research-web-bootstrap",
      "research-web-windows-verify",
    ]);
    assert.equal(plan.tests.find(item => item.id === catalogId)?.value, catalogValue);
    const ids = gateIds(plan).join(" ").toLowerCase();
    for (const forbidden of ["native-macos-desktop", "native-windows-desktop", "desktop-packaging"]) {
      assert.equal(ids.includes(forbidden), false, `${forbidden} leaked into Workbench L4 plan`);
    }
  });
}

test("AKShare provider keeps its catalog when a dependency change requires L4", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/datahub/providers_akshare.py",
    "requirements/web.lock",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.deepEqual(plan.changeSummary.ruleIds, [
    "research-web-datahub-public-provider",
    "dependency",
  ]);
  assert.deepEqual(plan.changeSummary.impactIds, [
    "datahub-public-provider",
    "dependency-graph",
  ]);
  assert.equal(plan.reasons.some(item => item.code === "dependency_change"), true);
  assert.equal(
    plan.tests.find(item => item.id === "research-web-datahub-public-provider")?.value,
    "python -m pytest tests/research_web/test_datahub_catalog.py --confcutdir=tests/research_web",
  );
  assert.deepEqual(plan.receiptTemplate.externalGateIds, [
    "project-constraints",
    "research-web-checks",
    "research-web-bootstrap",
    "research-web-windows-verify",
  ]);
  assert.equal(
    gateIds(plan).some(id => id === "native-windows-desktop" || id === "desktop-packaging"),
    false,
  );
});

test("verification policy change cannot fall below L4", () => {
  const plan = success(run(repositoryRoot, [".agents/verification-policy.json"]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.deepEqual(plan.uncoveredRisks, []);
  assert.ok(plan.receiptTemplate.requiredValidationIds.includes("research-web-ci-preflight"));
  assert.ok(plan.receiptTemplate.externalGateIds.includes("project-constraints"));
});

test("managed shared verification runtime is a known L4 verification-system boundary", () => {
  const plan = success(run(repositoryRoot, [
    ".agents/runtime/leon-engineering/lib/verification/planner.mjs",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.deepEqual(plan.changeSummary.ruleIds, ["ci"]);
  assert.deepEqual(plan.changeSummary.impactIds, ["verification-system"]);
  assert.deepEqual(plan.uncoveredRisks, []);
});

test("incremental validation workflow contract is a known L4 policy path", () => {
  const plan = success(run(repositoryRoot, ["tests/javascript/incremental_validation_skill.test.mjs"]));
  assert.equal(plan.requiredLevel, "L4");
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false);
  assert.equal(plan.receiptTemplate.requiredValidationIds.includes("incremental-validation-skill-contracts"), true);
});

test("runtime failure signals escalate one level each and deduplicate", () => {
  const changed = ["app/research_web/ui/frameworks/goldar.mjs"];
  const failed = success(run(repositoryRoot, changed, ["validation_failure", "validation_failure"]));
  assert.equal(failed.requiredLevel, "L2");
  assert.deepEqual(failed.escalations.map(item => item.code), ["validation_failure"]);
  assert.equal(failed.validationsByLevel.L2.some(item => item.id === "research-web-frameworks-python"), true);

  const unexpected = success(run(repositoryRoot, changed, ["validation_failure", "unexpected_behavior"]));
  assert.equal(unexpected.requiredLevel, "L3");
  assert.deepEqual(unexpected.escalations.map(item => item.code), [
    "validation_failure",
    "unexpected_behavior",
  ]);
  assert.equal(unexpected.validationsByLevel.L3.some(item => item.id === "research-web-framework-smoke"), true);
});

test("unknown runtime escalation signals fail explicitly", t => {
  const root = fixture(t);
  failure(run(root, ["docs/example.md"], ["not_a_signal"]), "ARGUMENT_ERROR");
});

test("platform settings and Wind adapter changes require generic and Windows CI gates without desktop gates", () => {
  for (const [file, expectedRules] of [
    ["core/settings/paths.py", ["platform-settings-and-wind", "core"]],
    ["data_layer/adapters/wind/client.py", ["platform-settings-and-wind"]],
  ]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.risk, "full-delivery", file);
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.changeSummary.ruleIds, expectedRules, file);
    assert.deepEqual(plan.uncoveredRisks, [], file);
    assert.equal(plan.ci.some(item => item.id === "project-constraints"), true, file);
    assert.equal(plan.ci.some(item => item.id === "research-web-checks"), true, file);
    assert.equal(plan.ci.some(item => item.id === "research-web-windows-verify"), true, file);
    assert.deepEqual(plan.realMachine, [], file);
    assert.deepEqual(plan.receiptTemplate.releaseGateIds, [], file);
  }
  const actualRaw = fs.readFileSync(
    path.join(repositoryRoot, ".agents/verification-policy.json"),
    "utf8",
  );
  for (const retiredToken of [
    "desktop-" + "verify.yml",
    "desktop-" + "release.yml",
    "pnpm-" + "lock.yaml",
    "src-" + "tauri/",
    "app/" + "web/",
    "native-macos-" + "desktop",
    "native-windows-" + "desktop",
    "windows-desktop-" + "installation",
    "desktop-" + "packaging",
  ]) {
    assert.equal(actualRaw.includes(retiredToken), false, `verification-policy.json retains retired token: ${retiredToken}`);
  }
});

test("unknown paths fail closed without pretending to be desktop changes", () => {
  const plan = success(run(repositoryRoot, ["unmapped/new-area.txt"]));
  assert.equal(plan.risk, "full-delivery");
  assert.equal(plan.requiredLevel, "L4");
  assert.deepEqual(plan.reasons, [{path: "unmapped/new-area.txt", rule: "fallback", code: "unknown_path"}]);
  assert.equal(
    gateIds(plan).some(id => [
      "native-macos-desktop",
      "native-windows-desktop",
      "desktop-packaging",
      "windows-desktop-installation",
    ].includes(id)),
    false,
  );
  assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"]);
});

test("multiple changed files deduplicate inputs and gates while keeping highest risk", () => {
  const plan = success(run(repositoryRoot, [
    "app/research_web/ui/app.mjs",
    "app/research_web/ui/app.mjs",
    "requirements/web.lock",
    "docs/AGENT_WORKFLOW.md",
  ]));
  assert.equal(plan.risk, "full-delivery");
  assert.deepEqual(plan.changedFiles, [
    "app/research_web/ui/app.mjs",
    "requirements/web.lock",
    "docs/AGENT_WORKFLOW.md",
  ]);
  for (const collection of [plan.tests, plan.documentation, plan.ci, plan.realMachine ?? []]) {
    const ids = collection.map(item => item.id);
    assert.equal(new Set(ids).size, ids.length);
  }
});

test("excludePrefixes delegates excluded paths to fallback without overriding other rules", t => {
  const value = policy();
  const generic = value.rules.find(item => item.id === "research-web");
  assert.ok(generic);
  generic.match.excludePrefixes = ["app/research_web/datahub/"];
  value.rules.push(rule({
    id: "known-datahub",
    risk: "local-only",
    minimumLevel: "L2",
    reason: "known_datahub_change",
    impact: ["known-datahub"],
    coupling: "high",
    match: {
      files: ["app/research_web/datahub/known_provider.py"],
      prefixes: [],
      segments: [],
      suffixes: [],
    },
    tests: ["research-web-architecture"],
  }));
  const root = fixture(t, value);

  const known = success(run(root, ["app/research_web/datahub/known_provider.py"]));
  assert.equal(known.requiredLevel, "L2");
  assert.deepEqual(known.changeSummary.ruleIds, ["known-datahub"]);

  const unknown = success(run(root, ["app/research_web/datahub/new_provider.py"]));
  assert.equal(unknown.requiredLevel, "L4");
  assert.deepEqual(unknown.reasons, [{
    path: "app/research_web/datahub/new_provider.py",
    rule: "fallback",
    code: "unknown_path",
  }]);
  assert.deepEqual(unknown.uncoveredRisks, ["unknown_impact_boundary"]);
});

test("delegated namespace isolates nested paths from global matchers", t => {
  const value = policy();
  value.rules.push(rule({
    id: "global-app-parent",
    risk: "local-only",
    minimumLevel: "L1",
    reason: "global_app_parent_change",
    impact: ["global-app-parent"],
    coupling: "low",
    match: {
      files: [],
      prefixes: ["app/"],
      segments: [],
      suffixes: [],
    },
    tests: ["research-web-architecture"],
  }));
  const root = fixture(t, value);

  for (const changedFile of [
    "app/research_web/datahub/workflows/new_provider.py",
    "app/research_web/datahub/parsers/new_provider.py",
    "app/research_web/datahub/README.md",
  ]) {
    const plan = success(run(root, [changedFile]));
    assert.equal(plan.risk, "full-delivery", changedFile);
    assert.equal(plan.requiredLevel, "L4", changedFile);
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], changedFile);
    assert.deepEqual(plan.reasons, [{
      path: changedFile,
      rule: "fallback",
      code: "unknown_path",
    }], changedFile);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], changedFile);
  }
});

test("delegated namespace keeps its prefix owner and isolates global segments", t => {
  const value = policy();
  value.rules.push(rule({
    id: "datahub-public-owner",
    risk: "local-only",
    minimumLevel: "L2",
    reason: "datahub_public_owner_change",
    impact: ["datahub-public-owner"],
    coupling: "high",
    match: {
      files: [],
      prefixes: ["app/research_web/datahub/public/"],
      segments: [],
      suffixes: [],
    },
    tests: ["research-web-architecture"],
  }));
  const root = fixture(t, value);

  const plan = success(run(root, ["app/research_web/datahub/public/workflows/provider.py"]));
  assert.equal(plan.risk, "local-only");
  assert.equal(plan.requiredLevel, "L2");
  assert.deepEqual(plan.changeSummary.ruleIds, ["datahub-public-owner"]);
  assert.deepEqual(plan.changeSummary.impactIds, ["datahub-public-owner"]);
  assert.deepEqual(plan.uncoveredRisks, []);
});

test("delegated namespace selects the longest matching prefix", t => {
  const value = policy();
  const generic = value.rules.find(item => item.id === "research-web");
  assert.ok(generic);
  generic.match.excludePrefixes = [
    "app/research_web/datahub/",
    "app/research_web/datahub/public/",
  ];
  value.rules.push(
    rule({
      id: "datahub-broad-owner",
      risk: "local-only",
      minimumLevel: "L2",
      reason: "datahub_broad_owner_change",
      impact: ["datahub-broad-owner"],
      coupling: "high",
      match: {
        files: [],
        prefixes: ["app/research_web/datahub/"],
        segments: [],
        suffixes: [],
      },
      tests: ["research-web-architecture"],
    }),
    rule({
      id: "datahub-public-owner",
      risk: "local-only",
      minimumLevel: "L2",
      reason: "datahub_public_owner_change",
      impact: ["datahub-public-owner"],
      coupling: "high",
      match: {
        files: [],
        prefixes: ["app/research_web/datahub/public/"],
        segments: [],
        suffixes: [],
      },
      tests: ["research-web-architecture"],
    }),
  );
  const root = fixture(t, value);

  const plan = success(run(root, ["app/research_web/datahub/public/provider.py"]));
  assert.equal(plan.requiredLevel, "L2");
  assert.deepEqual(plan.changeSummary.ruleIds, ["datahub-public-owner"]);
  assert.deepEqual(plan.changeSummary.impactIds, ["datahub-public-owner"]);
});

test("excludePrefixes remains optional but rejects unsafe or unknown match fields", t => {
  success(run(fixture(t), ["core/settings/paths.py"]));

  for (const excludePrefixes of [
    null,
    ["../datahub/"],
    ["/absolute/datahub/"],
    ["app\\research_web\\datahub\\"],
    ["app/research_web/datahub"],
    ["app/research_web/datahub/", "app/research_web/datahub/"],
  ]) {
    const value = policy();
    value.rules[0].match.excludePrefixes = excludePrefixes;
    failure(run(fixture(t, value), ["core/settings/paths.py"]), "POLICY_ERROR");
  }

  const unknownMatchField = policy();
  unknownMatchField.rules[0].match.unexpectedExclusion = [];
  failure(run(fixture(t, unknownMatchField), ["core/settings/paths.py"]), "POLICY_ERROR");
});

test("invalid JSON and weakened schemas fail with stable policy errors", t => {
  const invalidJson = fixture(t);
  fs.writeFileSync(path.join(invalidJson, ".agents/verification-policy.json"), "{broken\n");
  failure(run(invalidJson, ["docs/example.md"]), "POLICY_ERROR");

  const unknownKey = policy();
  unknownKey.extra = true;
  failure(run(fixture(t, unknownKey), ["docs/example.md"]), "POLICY_ERROR");

  const weakFallback = policy();
  weakFallback.fallback.risk = "local-only";
  failure(run(fixture(t, weakFallback), ["docs/example.md"]), "POLICY_ERROR");
});

test("schema v3 rejects missing or unknown platform lane gate and real-machine fields", t => {
  const mutations = [
    value => { delete value.platformOrder; },
    value => { value.platformOrder[3] = "plan9"; },
    value => { delete value.statusOrder; },
    value => { delete value.catalogs.tests["research-web-architecture"].lane; },
    value => { delete value.catalogs.tests["research-web-architecture"].gate; },
    value => { delete value.catalogs.tests["research-web-architecture"].platforms; },
    value => { delete value.rules[0].platforms; },
    value => { delete value.rules[0].realMachine; },
    value => { delete value.fallback.realMachine; },
  ];

  for (const mutate of mutations) {
    const value = policy();
    mutate(value);
    failure(run(fixture(t, value), ["docs/example.md"]), "POLICY_ERROR");
  }
});

test("a symlinked policy file fails explicitly", t => {
  const root = fixture(t);
  const policyPath = path.join(root, ".agents/verification-policy.json");
  const realPolicy = path.join(root, "outside-policy.json");
  fs.renameSync(policyPath, realPolicy);
  fs.symlinkSync(realPolicy, policyPath);
  failure(run(root, ["docs/example.md"]), "POLICY_ERROR");
});

test("a symlinked changed path fails explicitly", t => {
  const root = fixture(t);
  const target = path.join(root, "outside.txt");
  const changed = path.join(root, "docs/example.md");
  fs.mkdirSync(path.dirname(changed), {recursive: true});
  fs.writeFileSync(target, "outside\n");
  fs.symlinkSync(target, changed);
  failure(run(root, ["docs/example.md"]), "PATH_ERROR");
});

test("absolute traversal and backslash paths fail explicitly", t => {
  const root = fixture(t);
  for (const changedFile of ["../outside.txt", path.join(root, "outside.txt"), "docs\\example.md"]) {
    failure(run(root, [changedFile]), "PATH_ERROR");
  }
});

test("the planner never executes commands stored in the policy", t => {
  const root = fixture(t);
  const marker = path.join(root, "executed.txt");
  const injected = policy();
  injected.catalogs.documentation["documentation-governance"].value =
    `node -e "require('node:fs').writeFileSync(${JSON.stringify(marker)}, 'executed')"`;
  fs.writeFileSync(path.join(root, ".agents/verification-policy.json"), `${JSON.stringify(injected, null, 2)}\n`);
  const plan = success(run(root, ["docs/example.md"]));
  assert.equal(plan.documentation[0].value.includes("writeFileSync"), true);
  assert.equal(fs.existsSync(marker), false);
});

test("missing required CLI arguments use stable argument errors", t => {
  const root = fixture(t);
  const result = spawnSync(process.execPath, [plannerPath, "--project", root], {encoding: "utf8"});
  failure(result, "ARGUMENT_ERROR");
});

test("reopened platform scope retains Windows handoff without dropping generic CI", (t) => {
  const files = ["app/research_web/service_manager.py", "scripts/setup_web.py"];
  const current = success(run(repositoryRoot, files));
  assert.equal(current.receiptTemplate.externalGateIds.includes("research-web-windows-verify"), true);
  for (const id of ["project-constraints", "research-web-checks", "research-web-bootstrap"]) {
    assert.equal(current.receiptTemplate.externalGateIds.includes(id), true);
  }
  assert.equal(current.requiredLevel, "L4");
  const restored = JSON.parse(fs.readFileSync(path.join(repositoryRoot, ".agents/verification-policy.json"), "utf8"));
  assert.ok(restored.catalogs.ci["research-web-windows-verify"]);
  for (const rule of restored.rules) {
    if (rule.id.startsWith("research-web-") && rule.platforms.includes("windows")) {
      rule.ci = [...new Set([...rule.ci, "research-web-windows-verify"])];
    }
  }
  const reopened = success(run(fixture(t, restored), files));
  assert.equal(reopened.receiptTemplate.externalGateIds.includes("research-web-windows-verify"), true);
});

test("inbound MCP and frozen DataHub boundary retain L4 and applicable platform gates", () => {
  for (const file of ["app/research_web/mcp_facade/server.py", "app/research_web/datahub/routes.py", "tests/research_web/test_mcp_facade_lifecycle.py"]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L4");
    assert.ok(plan.receiptTemplate.requiredValidationIds.includes("research-web-inbound-mcp"));
    for (const id of ["project-constraints", "research-web-checks", "research-web-docker", "research-web-windows-verify"]) {
      assert.ok(plan.receiptTemplate.externalGateIds.includes(id), `${file}: ${id}`);
    }
    assert.equal(plan.receiptTemplate.externalGateIds.includes("research-web-bootstrap"), false, `${file}: bootstrap`);
  }
});

test("durable acceptance budgets require ledger, guard and runtime platform handoffs", () => {
  const plan = success(run(repositoryRoot, ["app/research_web/live_acceptance_budget.py"]));
  assert.equal(plan.requiredLevel, "L4");
  for (const id of ["research-web-live-acceptance-budget", "research-web-live-acceptance-guard"]) {
    assert.ok(plan.receiptTemplate.requiredValidationIds.includes(id));
  }
  for (const id of ["research-web-docker", "research-web-windows-verify"]) {
    assert.ok(plan.receiptTemplate.externalGateIds.includes(id));
  }
  assert.equal(plan.receiptTemplate.externalGateIds.includes("research-web-bootstrap"), false);
});

test("asset history deadline regressions select their focused suite without unknown impact", () => {
  const plan = success(run(repositoryRoot, ["tests/research_web/test_asset_history.py"]));
  assert.deepEqual(plan.uncoveredRisks, []);
  assert.equal(plan.tests.some(item => item.id === "research-web-asset-history-python"), true);
  assert.equal(plan.requiredLevel, "L2");
  assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-asset-history-tests"]);
});

const knowledgeScopeRoutes = [
  ["deploy/weknora/patches/0004-retrieval-only-native-upload.patch", "research-web-weknora-optional-upload-asset", "research-web-weknora-upload-asset"],
  ["deploy/weknora/patches/native-upload-manifest.json", "research-web-weknora-optional-upload-asset", "research-web-weknora-upload-asset"],
  ["tests/javascript/research_web_public_data.test.mjs", "research-web-knowledge-runtime", "research-web-knowledge-runtime"],
  ["tests/research_web/test_capabilities_native.py", "research-web-weknora-formal-scope", "research-web-weknora-formal-scope"],
  ["tests/research_web/test_store.py", "research-web-weknora-formal-scope", "research-web-weknora-formal-scope"],
  ["tests/research_web/test_weknora_api.py", "research-web-weknora-formal-scope", "research-web-weknora-formal-scope"],
  ["tests/research_web/test_weknora_client.py", "research-web-weknora-formal-scope", "research-web-weknora-formal-scope"],
  ["tests/research_web/test_weknora_formal_scope.py", "research-web-weknora-formal-scope", "research-web-weknora-formal-scope"],
  ["tests/research_web/test_weknora_kb_settings_patch.py", "research-web-weknora-optional-upload-asset", "research-web-weknora-upload-asset"],
];

function assertKnowledgeScopeRoute(plan, file, ruleId, focusedGateId) {
  assert.equal(plan.risk, "full-delivery", file);
  assert.equal(plan.requiredLevel, "L4", file);
  assert.deepEqual(plan.uncoveredRisks, [], file);
  assert.equal(plan.reasons.some(item => item.code === "unknown_path"), false, file);
  assert.ok(plan.changeSummary.ruleIds.includes(ruleId), file);
  for (const id of [focusedGateId, "research-web-architecture", "project-constraints-local", "research-web-verification-full", "documentation-governance", "python-file-index"]) {
    assert.ok(plan.receiptTemplate.requiredValidationIds.includes(id), `${file}: ${id}`);
  }
  const expectedCi = ruleId === "research-web-knowledge-runtime"
    ? ["project-constraints", "research-web-checks", "research-web-bootstrap", "research-web-windows-verify"]
    : ["project-constraints", "research-web-checks", "research-web-windows-verify"];
  assert.deepEqual(plan.ci.map(item => item.id), expectedCi, file);
  assert.deepEqual(plan.realMachine, [], `${file}: offline routing must not assert real-service acceptance`);
  for (const id of ["native-macos-desktop", "native-windows-desktop", "desktop-packaging", "research-web-docker"]) {
    assert.equal(gateIds(plan).includes(id), false, `${file}: ${id}`);
  }
}

for (const [file, ruleId, focusedGateId] of knowledgeScopeRoutes) {
  test(`knowledge scope test or optional source asset has an explicit full route: ${file}`, () => {
    assertKnowledgeScopeRoute(success(run(repositoryRoot, [file])), file, ruleId, focusedGateId);
  });
}

test("formal knowledge sources select the same focused closure without rerouting generic backend code", () => {
  for (const file of [
    "app/research_web/knowledge_backend/current.py",
    "app/research_web/knowledge_backend/routes.py",
    "app/research_web/knowledge_backend/service.py",
    "app/research_web/capabilities/tools.py",
    "app/research_web/tenant_policy.py",
  ]) {
    assertKnowledgeScopeRoute(success(run(repositoryRoot, [file])), file, "research-web-weknora-formal-scope", "research-web-weknora-formal-scope");
  }
  for (const file of ["app/research_web/runtime/public-data.mjs", "app/research_web/runtime/research-tools.mjs"]) {
    assertKnowledgeScopeRoute(success(run(repositoryRoot, [file])), file, "research-web-knowledge-runtime", "research-web-knowledge-runtime");
  }
  for (const file of ["app/research_web/main.py", "app/research_web/service.py", "app/research_web/store.py"]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L1", file);
    assert.equal(plan.changeSummary.ruleIds.includes("research-web-weknora-formal-scope"), false, file);
  }
});

test("knowledge scope catalogs declare offline focused commands with original full checks intact", () => {
  const actual = JSON.parse(fs.readFileSync(path.join(repositoryRoot, ".agents/verification-policy.json"), "utf8"));
  assert.deepEqual(actual.catalogs.tests["research-web-weknora-formal-scope"], catalog(
    "L2",
    "python -m pytest tests/research_web/test_weknora_formal_scope.py tests/research_web/test_weknora_current.py tests/research_web/test_weknora_current_api.py tests/research_web/test_weknora_api.py tests/research_web/test_weknora_client.py tests/research_web/test_capabilities_native.py tests/research_web/test_store.py --confcutdir=tests/research_web",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-knowledge-runtime"], catalog(
    "L2",
    "node --test tests/javascript/research_web_public_data.test.mjs tests/javascript/research_web_guard.test.mjs tests/javascript/research_web_knowledge.test.mjs",
  ));
  assert.deepEqual(actual.catalogs.tests["research-web-weknora-upload-asset"], catalog(
    "L2", "python -m pytest tests/research_web/test_weknora_kb_settings_patch.py --confcutdir=tests/research_web",
  ));
  assert.equal(actual.catalogs.tests["research-web-verification-full"].value,
    "node --test tests/javascript/documentation_governance.test.mjs tests/javascript/actions_quota_governance.test.mjs tests/javascript/repository_cross_platform_contract.test.mjs");
  for (const [file, ruleId] of knowledgeScopeRoutes) {
    const match = actual.rules.find(item => item.id === ruleId).match;
    assert.ok(match.files.includes(file));
    for (const key of ["prefixes", "segments", "suffixes"]) assert.deepEqual(match[key], []);
  }
});

test("combined knowledge paths deduplicate focused gates and retain host task plus platform handoff catalogs", () => {
  const hostPlatform = {darwin: "macos", linux: "linux", win32: "windows"}[process.platform];
  const task = {
    hostPlatform, taskKind: hostPlatform === "macos" ? "feature-development" : "platform-adaptation",
    objective: "Offline routing regression", acceptanceScope: "Host source checks; real KB and model acceptance separate",
    candidateCommit: "1".repeat(40), candidateBaseCommit: "2".repeat(40), supplementalGateIds: [],
  };
  const plan = planVerification({projectRoot: repositoryRoot, changedFiles: knowledgeScopeRoutes.map(([file]) => file), task});
  assert.equal(plan.schemaVersion, 4);
  assert.deepEqual(plan.task, task);
  assert.deepEqual(plan.uncoveredRisks, []);
  for (const id of ["research-web-weknora-formal-scope", "research-web-knowledge-runtime", "research-web-weknora-upload-asset"]) {
    assert.equal(plan.tests.filter(item => item.id === id).length, 1, id);
  }
  assert.deepEqual(plan.ci.find(item => item.id === "research-web-bootstrap").platforms, ["macos"]);
  assert.deepEqual(plan.ci.find(item => item.id === "research-web-windows-verify").platforms, ["windows"]);
  assert.deepEqual(plan.ci.filter(item => ["project-constraints", "research-web-checks"].includes(item.id)).map(item => item.platforms), [["linux"], ["linux"]]);
  assert.deepEqual(plan.realMachine, []);
});

test("unregistered knowledge tests and upload patch neighbors still fail closed", () => {
  for (const file of [
    "tests/research_web/test_weknora_future.py",
    "tests/research_web/test_store_future.py",
    "tests/javascript/research_web_public_data_future.test.mjs",
    "deploy/weknora/patches/0005-unreviewed.patch",
    "deploy/weknora/patches/native-upload-future.json",
  ]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], file);
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], file);
  }
});

const architectureGeneratedPaths = [
  "outputs/research-web-architecture/04-data-file-flow.delivery.json",
  "outputs/research-web-architecture/04-data-file-flow.html",
  "outputs/research-web-architecture/04-data-file-flow.receipt.json",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.1440x900.dark.png",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.1440x900.light.png",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.2048x1320.dark.png",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.2048x1320.light.png",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.html",
  "outputs/research-web-architecture/04-data-file-flow.visual-check.json",
  "outputs/research-web-architecture/api-atlas.html",
  "outputs/research-web-architecture/index.html",
];

for (const file of architectureGeneratedPaths) {
  test(`generated architecture artifact retains the full authored-source closure: ${file}`, () => {
    assertKnowledgeScopeRoute(success(run(repositoryRoot, [file])), file, "research-web-architecture-generated", "research-web-architecture");
  });
}

test("generated architecture mapping is an exact artifact list and does not accept neighbor receipts", () => {
  const actual = JSON.parse(fs.readFileSync(path.join(repositoryRoot, ".agents/verification-policy.json"), "utf8"));
  const match = actual.rules.find(item => item.id === "research-web-architecture-generated").match;
  assert.deepEqual(match, {files: architectureGeneratedPaths, prefixes: [], segments: [], suffixes: []});
  for (const file of [
    "outputs/research-web-architecture/05-future.html",
    "outputs/research-web-architecture/04-data-file-flow.extra.receipt.json",
    "outputs/research-web-architecture/04-data-file-flow.visual-check.800x600.dark.png",
    "outputs/research-web-architecture/api-atlas.receipt.json",
  ]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], file);
    assert.deepEqual(plan.changeSummary.ruleIds, ["fallback"], file);
  }
});

test("known internal CI paths select targeted preflight and general CI", () => {
  const actual = JSON.parse(fs.readFileSync(path.join(repositoryRoot, ".agents/verification-policy.json"), "utf8"));
  const rule = actual.rules.find(item => item.id === "research-web-ci-topology");
  assert.deepEqual(rule.match.prefixes, []);
  assert.deepEqual(rule.match.segments, []);
  assert.deepEqual(rule.match.suffixes, []);
  for (const file of rule.match.files) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L4", file);
    assert.ok(plan.changeSummary.ruleIds.includes(rule.id), file);
    assert.ok(plan.local.some(item => item.id === "research-web-ci-preflight"), file);
    assert.ok(plan.local.some(item => item.id === "research-web-ci-python-contracts"), file);
    assert.ok(plan.local.some(item => item.id === "project-constraints-local"), file);
    assert.ok(!plan.local.some(item => item.id === "research-web-architecture" || item.id === "research-web-verification-full"), file);
    assert.deepEqual(plan.ci.map(item => item.id).sort(), ["project-constraints", "research-web-checks"], file);
  }
});

test("resident eligibility evidence selects the full Web checks and macOS installation", () => {
  for (const file of [
    "research_workbench_entrypoint/resident/maintenance_evidence.py",
    "tests/research_web/test_resident.py",
  ]) {
    const plan = success(run(repositoryRoot, [file]));
    assert.equal(plan.requiredLevel, "L4", file);
    assert.deepEqual(plan.changeSummary.ruleIds, ["research-web-resident-evidence"], file);
    assert.deepEqual(plan.uncoveredRisks, [], file);
    assert.ok(plan.local.some(item => item.id === "research-web-resident-evidence"), file);
    assert.deepEqual(plan.ci.map(item => item.id).sort(), [
      "project-constraints", "research-web-bootstrap", "research-web-checks",
    ], file);
  }
});

test("CI scope preserves unknown fallback and selected installation or platform gates", () => {
  const workflow = ".github/workflows/research-web-checks.yml";
  for (const file of ["scripts/check_future_architecture.mjs", "tests/javascript/future_architecture.test.mjs",
    "outputs/research-web-architecture/08-iteration-docs.extra.receipt.json", `${workflow}.unknown`]) {
    const plan = success(run(repositoryRoot, [workflow, file]));
    assert.ok(plan.changeSummary.ruleIds.includes("fallback"), file);
    assert.deepEqual(plan.uncoveredRisks, ["unknown_impact_boundary"], file);
    assert.ok(plan.local.some(item => item.id === "research-web-verification-full"), file);
  }
  const mixed = success(run(repositoryRoot, [workflow, ".github/workflows/research-web-bootstrap.yml", "scripts/setup_web.py"]));
  assert.ok(mixed.ci.some(item => item.id === "research-web-bootstrap"));
  assert.ok(mixed.ci.some(item => item.id === "research-web-windows-verify"));
  assert.ok(mixed.platforms.includes("macos"));
  assert.ok(mixed.local.some(item => item.id === "research-web-installation"));
});
