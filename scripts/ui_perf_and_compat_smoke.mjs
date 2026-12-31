#!/usr/bin/env node
/**
 * Multi-engine Playwright performance & cross-device compatibility smoke script (Dim 1, 9, 18).
 *
 * Features:
 *   - Auto-discovery of local Playwright (`playwright` / `playwright-core`) packages and
 *     local Chromium/Chrome binaries (Playwright cache, npx cache, DSH benchmarks, OS apps).
 *   - First Contentful Paint (FCP) & Largest Contentful Paint (LCP) budgets.
 *   - 10-switch SPA JS Heap growth check (`< 15%` growth budget + MiB ceiling).
 *   - Mobile `390x844` horizontal overflow check with offending element telemetry.
 *   - `@media print` clean-page check (body visibility, zero overflow, chrome suppression).
 *   - Clean `--help` and `--dry-run` modes (exit 0 without launching a browser).
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");

const ALLOWED_ENGINES = new Set(["chromium", "webkit", "firefox"]);

export const DEFAULTS = Object.freeze({
  url: "http://127.0.0.1:8088",
  engine: "chromium",
  routes: ["/", "#/market", "#/assets", "#/reports", "#/settings"],
  switches: 10,
  timeoutMs: 15000,
  maxFcpMs: 2500,
  maxLcpMs: 4000,
  maxHeapDeltaMb: 64,
  maxHeapGrowthPct: 15,
  mobileWidth: 390,
  mobileHeight: 844,
  json: false,
  headed: false,
  dryRun: false,
  executablePath: "",
});

function printHelp() {
  const lines = [
    "Usage: node scripts/ui_perf_and_compat_smoke.mjs [options]",
    "",
    "Measure FCP/LCP, 10-switch JS heap growth (<15%), mobile 390x844 horizontal",
    "overflow, and @media print clean-page layout with local Playwright/Chromium auto-discovery.",
    "",
    "Options:",
    `  --url <url>                   Target Research Web URL (default: ${DEFAULTS.url})`,
    "  --engine <name>               Browser engine: chromium | webkit | firefox (default: chromium)",
    `  --routes <csv>                Comma-separated routes for heap sweep (default: ${DEFAULTS.routes.join(",")})`,
    `  --switches <n>                Number of SPA route switches for heap growth test (default: ${DEFAULTS.switches})`,
    `  --timeout-ms <ms>             Navigation timeout in ms (default: ${DEFAULTS.timeoutMs})`,
    `  --max-fcp-ms <ms>             FCP budget threshold in ms (default: ${DEFAULTS.maxFcpMs})`,
    `  --max-lcp-ms <ms>             LCP budget threshold in ms (default: ${DEFAULTS.maxLcpMs})`,
    `  --max-heap-delta-mb <mb>      JS heap absolute growth ceiling in MiB (default: ${DEFAULTS.maxHeapDeltaMb})`,
    `  --max-heap-growth-pct <pct>   JS heap relative growth ceiling in % (default: ${DEFAULTS.maxHeapGrowthPct})`,
    `  --mobile-width <px>           Mobile viewport width (default: ${DEFAULTS.mobileWidth})`,
    `  --mobile-height <px>          Mobile viewport height (default: ${DEFAULTS.mobileHeight})`,
    "  --executable-path <path>      Explicit browser binary path (overrides auto-discovery)",
    "  --dry-run                     Resolve environment/plan and print report without launching browser",
    "  --headed                      Launch browser in headed mode",
    "  --json                        Emit structured JSON report to stdout",
    "  -h, --help                    Show this help text and exit 0",
  ];
  process.stdout.write(`${lines.join("\n")}\n`);
}

function parsePositiveNumber(flag, raw) {
  const num = Number(raw);
  if (!Number.isFinite(num) || num <= 0) {
    throw new Error(`${flag} expects a positive number, got ${JSON.stringify(raw)}`);
  }
  return num;
}

function parsePositiveInt(flag, raw) {
  const num = Number(raw);
  if (!Number.isInteger(num) || num <= 0) {
    throw new Error(`${flag} expects a positive integer, got ${JSON.stringify(raw)}`);
  }
  return num;
}

export function parseArgs(argv) {
  const opts = { ...DEFAULTS, routes: [...DEFAULTS.routes], help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "-h" || arg === "--help") {
      opts.help = true;
      continue;
    }
    if (arg === "--json") {
      opts.json = true;
      continue;
    }
    if (arg === "--headed") {
      opts.headed = true;
      continue;
    }
    if (arg === "--dry-run") {
      opts.dryRun = true;
      continue;
    }
    const next = argv[i + 1];
    if (next === undefined || next.startsWith("-")) {
      throw new Error(`Missing value for option ${arg}`);
    }
    switch (arg) {
      case "--url":
        opts.url = next;
        i += 1;
        break;
      case "--engine":
        if (!ALLOWED_ENGINES.has(next)) {
          throw new Error(
            `Unsupported --engine ${JSON.stringify(next)}; expected one of: ${[
              ...ALLOWED_ENGINES,
            ].join(", ")}`
          );
        }
        opts.engine = next;
        i += 1;
        break;
      case "--routes":
        opts.routes = next
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean);
        if (opts.routes.length === 0) {
          throw new Error("--routes must contain at least one route");
        }
        i += 1;
        break;
      case "--switches":
        opts.switches = parsePositiveInt(arg, next);
        i += 1;
        break;
      case "--timeout-ms":
        opts.timeoutMs = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--max-fcp-ms":
        opts.maxFcpMs = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--max-lcp-ms":
        opts.maxLcpMs = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--max-heap-delta-mb":
        opts.maxHeapDeltaMb = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--max-heap-growth-pct":
        opts.maxHeapGrowthPct = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--mobile-width":
        opts.mobileWidth = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--mobile-height":
        opts.mobileHeight = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--executable-path":
        opts.executablePath = next;
        i += 1;
        break;
      default:
        throw new Error(`Unknown option: ${arg}`);
    }
  }
  if (!opts.help) {
    let parsedUrl;
    try {
      parsedUrl = new URL(opts.url);
    } catch {
      throw new Error(`Invalid --url: ${opts.url}`);
    }
    if (parsedUrl.protocol !== "http:" && parsedUrl.protocol !== "https:") {
      throw new Error(`Unsupported URL protocol: ${parsedUrl.protocol}`);
    }
  }
  return opts;
}

function listPlaywrightCandidateDirs(env = process.env, homeDir = os.homedir()) {
  const dirs = [];
  if (env.PLAYWRIGHT_PACKAGE_PATH) {
    dirs.push(env.PLAYWRIGHT_PACKAGE_PATH);
  }
  if (env.NODE_PATH) {
    for (const seg of env.NODE_PATH.split(path.delimiter).filter(Boolean)) {
      dirs.push(path.join(seg, "playwright"));
      dirs.push(path.join(seg, "playwright-core"));
    }
  }
  const fixedNodeModules = [
    path.join(REPO_ROOT, "node_modules"),
    path.join(REPO_ROOT, "app/research_web/ui_frontend/node_modules"),
    path.join(homeDir, ".research-workbench/dsh-source/benchmarks/node_modules"),
    path.join(homeDir, ".npm-global/lib/node_modules"),
    "/opt/homebrew/lib/node_modules",
    "/usr/local/lib/node_modules",
  ];
  for (const nm of fixedNodeModules) {
    dirs.push(path.join(nm, "playwright"));
    dirs.push(path.join(nm, "playwright-core"));
  }
  // Probe local npx cache deterministically.
  const npxRoot = path.join(homeDir, ".npm/_npx");
  if (fs.existsSync(npxRoot)) {
    try {
      const entries = fs.readdirSync(npxRoot).sort();
      for (const entry of entries) {
        const nm = path.join(npxRoot, entry, "node_modules");
        dirs.push(path.join(nm, "playwright"));
        dirs.push(path.join(nm, "playwright-core"));
      }
    } catch {
      // Ignore unreadable cache dirs.
    }
  }
  return dirs;
}

export function discoverPlaywrightPackage(env = process.env, homeDir = os.homedir()) {
  const req = createRequire(import.meta.url);
  for (const pkg of ["playwright", "playwright-core"]) {
    try {
      const resolved = req.resolve(pkg);
      return { found: true, source: "node_resolve", packageName: pkg, entryPath: resolved };
    } catch {
      // Continue scanning local candidate directories.
    }
  }

  const seen = new Set();
  for (const candidateDir of listPlaywrightCandidateDirs(env, homeDir)) {
    const resolvedDir = path.resolve(candidateDir);
    if (seen.has(resolvedDir)) continue;
    seen.add(resolvedDir);
    const pkgJson = path.join(resolvedDir, "package.json");
    if (!fs.existsSync(pkgJson)) continue;
    try {
      const meta = JSON.parse(fs.readFileSync(pkgJson, "utf8"));
      const mainRel = meta.main || "index.js";
      const entryPath = path.resolve(resolvedDir, mainRel);
      if (fs.existsSync(entryPath)) {
        return {
          found: true,
          source: "auto_discovered",
          packageName: meta.name || path.basename(resolvedDir),
          entryPath,
        };
      }
    } catch {
      // Ignore malformed candidate package.json.
    }
  }

  return { found: false, source: null, packageName: null, entryPath: null };
}

function collectMsPlaywrightChromiumBinaries(cacheRoot) {
  const binaries = [];
  if (!cacheRoot || !fs.existsSync(cacheRoot)) return binaries;
  let entries;
  try {
    entries = fs.readdirSync(cacheRoot).sort().reverse();
  } catch {
    return binaries;
  }
  for (const entry of entries) {
    if (!entry.startsWith("chromium-") && !entry.startsWith("chromium_headless_shell-")) continue;
    const base = path.join(cacheRoot, entry);
    const candidates = [
      path.join(base, "chrome-mac/Chromium.app/Contents/MacOS/Chromium"),
      path.join(base, "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
      path.join(base, "chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
      path.join(base, "chrome-linux/chrome"),
      path.join(base, "chrome-linux64/chrome"),
      path.join(base, "chrome-win/chrome.exe"),
    ];
    for (const bin of candidates) {
      if (fs.existsSync(bin)) binaries.push(bin);
    }
  }
  return binaries;
}

export function discoverChromiumExecutable({
  explicitPath = "",
  env = process.env,
  homeDir = os.homedir(),
  playwrightExecutablePath = "",
} = {}) {
  const candidates = [];
  if (explicitPath) candidates.push({ source: "cli_flag", path: explicitPath });
  if (env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) {
    candidates.push({ source: "env_playwright", path: env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  }
  if (env.CHROME_PATH) {
    candidates.push({ source: "env_chrome", path: env.CHROME_PATH });
  }
  if (playwrightExecutablePath) {
    candidates.push({ source: "playwright_bundled", path: playwrightExecutablePath });
  }

  for (const cacheDir of [
    env.PLAYWRIGHT_BROWSERS_PATH,
    path.join(homeDir, "Library/Caches/ms-playwright"),
    path.join(homeDir, ".cache/ms-playwright"),
    path.join(homeDir, ".linkedin-mcp/patchright-browsers"),
  ]) {
    for (const bin of collectMsPlaywrightChromiumBinaries(cacheDir)) {
      candidates.push({ source: "browser_cache", path: bin });
    }
  }

  const osCandidates = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
  ];
  for (const bin of osCandidates) {
    candidates.push({ source: "system_browser", path: bin });
  }

  for (const item of candidates) {
    if (item.path && fs.existsSync(item.path)) {
      return { found: true, source: item.source, executablePath: item.path };
    }
  }
  return { found: false, source: null, executablePath: null };
}

async function loadPlaywright(discovery) {
  if (!discovery.found || !discovery.entryPath) return null;
  try {
    const req = createRequire(import.meta.url);
    const mod = req(discovery.entryPath);
    return mod.default ?? mod;
  } catch {
    try {
      const mod = await import(pathToFileURL(discovery.entryPath).href);
      return mod.default ?? mod;
    } catch {
      return null;
    }
  }
}

export function buildSwitchSequence(routes, switches = DEFAULTS.switches) {
  const safeRoutes = Array.isArray(routes) && routes.length > 0 ? routes : [...DEFAULTS.routes];
  const sequence = [];
  for (let i = 0; i < switches; i += 1) {
    sequence.push(safeRoutes[i % safeRoutes.length]);
  }
  return sequence;
}

export function buildRouteUrl(baseUrl, route) {
  if (route.startsWith("http://") || route.startsWith("https://")) {
    return route;
  }
  const base = new URL(baseUrl);
  if (route.startsWith("#")) {
    base.hash = route;
    return base.toString();
  }
  return new URL(route, base).toString();
}

export function evaluateHeapGrowth(
  baselineBytes,
  routeSamples,
  { maxHeapDeltaMb = DEFAULTS.maxHeapDeltaMb, maxHeapGrowthPct = DEFAULTS.maxHeapGrowthPct } = {}
) {
  const numericSamples = (routeSamples || []).filter(
    (s) => typeof s.usedJsHeapBytes === "number" && Number.isFinite(s.usedJsHeapBytes)
  );
  const startBytes =
    typeof baselineBytes === "number" && Number.isFinite(baselineBytes) && baselineBytes > 0
      ? baselineBytes
      : numericSamples.length > 0
      ? numericSamples[0].usedJsHeapBytes
      : null;
  const endBytes =
    numericSamples.length > 0
      ? numericSamples[numericSamples.length - 1].usedJsHeapBytes
      : startBytes;

  if (startBytes === null || endBytes === null || startBytes <= 0) {
    return {
      available: false,
      baselineBytes: startBytes,
      finalBytes: endBytes,
      heapDeltaBytes: null,
      heapDeltaMb: null,
      heapGrowthPct: null,
      deltaMbOk: true,
      growthPctOk: true,
      heapOk: true,
    };
  }

  const heapDeltaBytes = endBytes - startBytes;
  const heapDeltaMb = Math.round((heapDeltaBytes / (1024 * 1024)) * 1000) / 1000;
  const heapGrowthPct = Math.round(((heapDeltaBytes / startBytes) * 100) * 100) / 100;
  const deltaMbOk = heapDeltaMb <= maxHeapDeltaMb;
  const growthPctOk = heapGrowthPct < maxHeapGrowthPct;

  return {
    available: true,
    baselineBytes: startBytes,
    finalBytes: endBytes,
    heapDeltaBytes,
    heapDeltaMb,
    heapGrowthPct,
    deltaMbOk,
    growthPctOk,
    heapOk: deltaMbOk && growthPctOk,
  };
}

export function evaluatePrintAudit(printCheck) {
  const bodyVisible = Boolean(printCheck?.bodyVisible);
  const hasHorizontalOverflow = Boolean(printCheck?.hasHorizontalOverflow);
  const visibleChromeCount = Number(printCheck?.visibleChromeCount ?? 0);
  const printRuleCount = Number(printCheck?.printRuleCount ?? 0);
  const cleanPrintPage = bodyVisible && !hasHorizontalOverflow;
  return {
    ...printCheck,
    printRuleCount,
    visibleChromeCount,
    cleanPrintPage,
    chromeSuppressed: visibleChromeCount === 0,
  };
}

export function buildDryRunReport(opts, { pwDiscovery, chromiumDiscovery } = {}) {
  const pw = pwDiscovery ?? discoverPlaywrightPackage();
  const chrome =
    chromiumDiscovery ??
    discoverChromiumExecutable({ explicitPath: opts.executablePath });
  const switchSequence = buildSwitchSequence(opts.routes, opts.switches);

  return {
    schemaVersion: 2,
    mode: "dry-run",
    passed: true,
    engine: opts.engine,
    url: opts.url,
    discovery: {
      playwright: pw,
      chromium: chrome,
    },
    plan: {
      switches: opts.switches,
      switchSequence,
      mobileViewport: { width: opts.mobileWidth, height: opts.mobileHeight },
      printMediaAudit: true,
    },
    budgets: {
      maxFcpMs: opts.maxFcpMs,
      maxLcpMs: opts.maxLcpMs,
      maxHeapDeltaMb: opts.maxHeapDeltaMb,
      maxHeapGrowthPct: opts.maxHeapGrowthPct,
    },
  };
}

async function runSmoke(opts) {
  const pwDiscovery = discoverPlaywrightPackage();
  const pw = await loadPlaywright(pwDiscovery);
  if (!pw) {
    const payload = {
      schemaVersion: 2,
      passed: false,
      error: "playwright_not_installed",
      message:
        "Neither 'playwright' nor 'playwright-core' was found via Node resolution or local auto-discovery.",
      engine: opts.engine,
      url: opts.url,
      discovery: {
        playwright: pwDiscovery,
        chromium: discoverChromiumExecutable({ explicitPath: opts.executablePath }),
      },
    };
    if (opts.json) {
      process.stdout.write(`${JSON.stringify(payload, null, 2)}\n`);
    } else {
      process.stderr.write(`${payload.message}\n`);
    }
    return 2;
  }

  const browserType = pw[opts.engine];
  if (!browserType || typeof browserType.launch !== "function") {
    throw new Error(`Playwright engine '${opts.engine}' is unavailable in installed package`);
  }

  let bundledExec = "";
  if (opts.engine === "chromium" && typeof browserType.executablePath === "function") {
    try {
      bundledExec = browserType.executablePath() || "";
    } catch {
      bundledExec = "";
    }
  }

  const chromiumDiscovery =
    opts.engine === "chromium"
      ? discoverChromiumExecutable({
          explicitPath: opts.executablePath,
          playwrightExecutablePath: bundledExec,
        })
      : { found: false, source: null, executablePath: null };

  const launchOpts = { headless: !opts.headed };
  if (opts.engine === "chromium" && chromiumDiscovery.found && chromiumDiscovery.executablePath) {
    launchOpts.executablePath = chromiumDiscovery.executablePath;
  } else if (opts.executablePath) {
    launchOpts.executablePath = opts.executablePath;
  }

  const consoleErrors = [];
  const pageErrors = [];
  const browser = await browserType.launch(launchOpts);

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => {
      pageErrors.push(String(err));
    });

    await page.addInitScript(() => {
      window.__rwbPerf = { fcpMs: null, lcpMs: null };
      try {
        const paintObserver = new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) {
            if (entry.name === "first-contentful-paint") {
              window.__rwbPerf.fcpMs = entry.startTime;
            }
          }
        });
        paintObserver.observe({ type: "paint", buffered: true });
      } catch {
        // Unsupported on engine.
      }
      try {
        const lcpObserver = new PerformanceObserver((list) => {
          const entries = list.getEntries();
          if (entries.length > 0) {
            window.__rwbPerf.lcpMs = entries[entries.length - 1].startTime;
          }
        });
        lcpObserver.observe({ type: "largest-contentful-paint", buffered: true });
      } catch {
        // Unsupported on engine.
      }
    });

    await page.goto(opts.url, { waitUntil: "networkidle", timeout: opts.timeoutMs });
    await page.waitForTimeout(300);

    const perfSnapshot = await page.evaluate(() => {
      const nav = performance.getEntriesByType("navigation")[0];
      const paintEntries = performance.getEntriesByType("paint");
      const fcpEntry = paintEntries.find((e) => e.name === "first-contentful-paint");
      const rwbPerf = window.__rwbPerf || { fcpMs: null, lcpMs: null };
      const fcpMs = rwbPerf.fcpMs ?? (fcpEntry ? fcpEntry.startTime : null);
      const lcpMs = rwbPerf.lcpMs ?? null;
      const usedHeap =
        performance && performance.memory ? performance.memory.usedJSHeapSize : null;
      return {
        fcpMs: fcpMs !== null ? Math.round(fcpMs * 100) / 100 : null,
        lcpMs: lcpMs !== null ? Math.round(lcpMs * 100) / 100 : null,
        domContentLoadedMs: nav ? Math.round(nav.domContentLoadedEventEnd * 100) / 100 : null,
        loadEventMs: nav ? Math.round(nav.loadEventEnd * 100) / 100 : null,
        initialUsedJsHeapBytes: usedHeap,
      };
    });

    // 10-switch (default) SPA route sweep to check JS heap growth (<15%).
    const switchSequence = buildSwitchSequence(opts.routes, opts.switches);
    const routeSamples = [];
    for (let idx = 0; idx < switchSequence.length; idx += 1) {
      const route = switchSequence[idx];
      const targetUrl = buildRouteUrl(opts.url, route);
      await page.goto(targetUrl, { waitUntil: "domcontentloaded", timeout: opts.timeoutMs });
      await page.waitForTimeout(180);
      const usedHeap = await page.evaluate(() =>
        performance && performance.memory ? performance.memory.usedJSHeapSize : null
      );
      routeSamples.push({ step: idx + 1, route, url: targetUrl, usedJsHeapBytes: usedHeap });
    }

    const heapEval = evaluateHeapGrowth(perfSnapshot.initialUsedJsHeapBytes, routeSamples, {
      maxHeapDeltaMb: opts.maxHeapDeltaMb,
      maxHeapGrowthPct: opts.maxHeapGrowthPct,
    });

    // Mobile 390x844 horizontal overflow check.
    await page.setViewportSize({ width: opts.mobileWidth, height: opts.mobileHeight });
    await page.goto(opts.url, { waitUntil: "domcontentloaded", timeout: opts.timeoutMs });
    await page.waitForTimeout(250);
    const mobileOverflow = await page.evaluate(() => {
      const docEl = document.documentElement;
      const viewportWidth = window.innerWidth;
      const scrollWidth = docEl.scrollWidth;
      const offenders = [];
      for (const el of document.querySelectorAll("body *")) {
        const rect = el.getBoundingClientRect();
        if (rect.width > 0 && rect.right > viewportWidth + 1) {
          offenders.push({
            tag: el.tagName.toLowerCase(),
            className: typeof el.className === "string" ? el.className.slice(0, 80) : "",
            right: Math.round(rect.right),
            width: Math.round(rect.width),
          });
          if (offenders.length >= 10) break;
        }
      }
      return {
        viewportWidth,
        viewportHeight: window.innerHeight,
        scrollWidth,
        hasHorizontalOverflow: scrollWidth > viewportWidth + 1,
        offenderSamples: offenders,
      };
    });

    // @media print clean-page check.
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.emulateMedia({ media: "print" });
    await page.waitForTimeout(150);
    const rawPrintCheck = await page.evaluate(() => {
      let printRuleCount = 0;
      for (const sheet of Array.from(document.styleSheets)) {
        try {
          for (const rule of Array.from(sheet.cssRules || [])) {
            if (rule.type === CSSRule.MEDIA_RULE && rule.conditionText?.includes("print")) {
              printRuleCount += 1;
            }
          }
        } catch {
          // Cross-origin stylesheet cannot be inspected.
        }
      }
      const bodyStyle = window.getComputedStyle(document.body);
      const scrollWidth = document.documentElement.scrollWidth;
      const viewportWidth = window.innerWidth;
      const chromeSelectors = [
        ".primary-rail",
        ".topbar",
        ".toast-stack",
        "[data-print-hide]",
      ];
      let visibleChromeCount = 0;
      for (const sel of chromeSelectors) {
        for (const el of document.querySelectorAll(sel)) {
          const st = window.getComputedStyle(el);
          if (st.display !== "none" && st.visibility !== "hidden") {
            visibleChromeCount += 1;
          }
        }
      }
      return {
        printRuleCount,
        bodyVisible: bodyStyle.display !== "none" && bodyStyle.visibility !== "hidden",
        hasHorizontalOverflow: scrollWidth > viewportWidth + 1,
        scrollWidth,
        viewportWidth,
        visibleChromeCount,
      };
    });
    await page.emulateMedia({ media: "screen" });
    const printCheck = evaluatePrintAudit(rawPrintCheck);

    const fcpOk = perfSnapshot.fcpMs === null || perfSnapshot.fcpMs <= opts.maxFcpMs;
    const lcpOk = perfSnapshot.lcpMs === null || perfSnapshot.lcpMs <= opts.maxLcpMs;
    const heapOk = heapEval.heapOk;
    const mobileOk = !mobileOverflow.hasHorizontalOverflow;
    const printOk = printCheck.cleanPrintPage;
    const passed = fcpOk && lcpOk && heapOk && mobileOk && printOk && pageErrors.length === 0;

    const report = {
      schemaVersion: 2,
      mode: "live",
      engine: opts.engine,
      url: opts.url,
      passed,
      discovery: {
        playwright: pwDiscovery,
        chromium: chromiumDiscovery,
      },
      budgets: {
        switches: opts.switches,
        maxFcpMs: opts.maxFcpMs,
        maxLcpMs: opts.maxLcpMs,
        maxHeapDeltaMb: opts.maxHeapDeltaMb,
        maxHeapGrowthPct: opts.maxHeapGrowthPct,
      },
      checks: {
        fcpOk,
        lcpOk,
        heapOk,
        heapDeltaMbOk: heapEval.deltaMbOk,
        heapGrowthPctOk: heapEval.growthPctOk,
        mobileOk,
        printOk,
        zeroPageErrors: pageErrors.length === 0,
      },
      metrics: {
        ...perfSnapshot,
        finalUsedJsHeapBytes: heapEval.finalBytes,
        heapDeltaBytes: heapEval.heapDeltaBytes,
        heapDeltaMb: heapEval.heapDeltaMb,
        heapGrowthPct: heapEval.heapGrowthPct,
        switchesExecuted: routeSamples.length,
        routeSamples,
      },
      mobileOverflow,
      printCheck,
      consoleErrors,
      pageErrors,
    };

    if (opts.json) {
      process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
    } else {
      process.stdout.write(
        `UI perf & compat smoke (${opts.engine}): ${passed ? "PASS" : "FAIL"}\n` +
          `  FCP=${perfSnapshot.fcpMs ?? "n/a"}ms LCP=${perfSnapshot.lcpMs ?? "n/a"}ms ` +
          `switches=${routeSamples.length} heapDelta=${heapEval.heapDeltaMb ?? "n/a"}MiB ` +
          `(${heapEval.heapGrowthPct ?? "n/a"}% < ${opts.maxHeapGrowthPct}%) ` +
          `mobileOverflow=${mobileOverflow.hasHorizontalOverflow} ` +
          `printClean=${printCheck.cleanPrintPage} printRules=${printCheck.printRuleCount} ` +
          `pageErrors=${pageErrors.length}\n`
      );
    }
    return passed ? 0 : 1;
  } finally {
    await browser.close();
  }
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`Argument error: ${err.message}\n`);
    return 2;
  }
  if (opts.help) {
    printHelp();
    return 0;
  }
  if (opts.dryRun) {
    const dryReport = buildDryRunReport(opts);
    if (opts.json) {
      process.stdout.write(`${JSON.stringify(dryReport, null, 2)}\n`);
    } else {
      process.stdout.write(
        `UI perf & compat smoke (dry-run, ${opts.engine}): READY\n` +
          `  url=${opts.url} switches=${opts.switches} maxHeapGrowthPct=${opts.maxHeapGrowthPct}%\n` +
          `  playwright=${dryReport.discovery.playwright.entryPath ?? "not-found"}\n` +
          `  chromium=${dryReport.discovery.chromium.executablePath ?? "not-found"}\n` +
          `  mobile=${opts.mobileWidth}x${opts.mobileHeight} printAudit=enabled\n`
      );
    }
    return 0;
  }
  try {
    return await runSmoke(opts);
  } catch (err) {
    process.stderr.write(`ui_perf_and_compat_smoke failed: ${err?.message ?? err}\n`);
    return 1;
  }
}

const isDirectEntry =
  Boolean(process.argv[1]) &&
  import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href;

if (isDirectEntry) {
  main().then((code) => {
    process.exitCode = code;
  });
}
