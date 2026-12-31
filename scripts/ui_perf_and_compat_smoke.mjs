#!/usr/bin/env node
/**
 * Multi-engine Playwright performance & compatibility smoke script (Dim 1, 9, 18).
 *
 * Measures:
 *   - First Contentful Paint (FCP) & Largest Contentful Paint (LCP)
 *   - JS heap delta across SPA route transitions (Chromium performance.memory)
 *   - Mobile 390x844 horizontal overflow check
 *   - Print media (@media print) layout & rule audit
 *
 * Supports `--help` cleanly with exit code 0 without requiring Playwright installed.
 */

import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

const ALLOWED_ENGINES = new Set(["chromium", "webkit", "firefox"]);

const DEFAULTS = {
  url: "http://127.0.0.1:8088",
  engine: "chromium",
  routes: ["/", "#/market", "#/assets", "#/reports", "#/settings"],
  timeoutMs: 15000,
  maxFcpMs: 2500,
  maxLcpMs: 4000,
  maxHeapDeltaMb: 64,
  mobileWidth: 390,
  mobileHeight: 844,
  json: false,
  headed: false,
};

function printHelp() {
  const lines = [
    "Usage: node scripts/ui_perf_and_compat_smoke.mjs [options]",
    "",
    "Measure FCP/LCP, JS heap delta across route switches, mobile 390x844",
    "horizontal overflow, and @media print layout across Playwright engines.",
    "",
    "Options:",
    `  --url <url>                 Target Research Web URL (default: ${DEFAULTS.url})`,
    "  --engine <name>             Browser engine: chromium | webkit | firefox (default: chromium)",
    `  --routes <csv>              Comma-separated routes for heap sweep (default: ${DEFAULTS.routes.join(",")})`,
    `  --timeout-ms <ms>           Navigation timeout in ms (default: ${DEFAULTS.timeoutMs})`,
    `  --max-fcp-ms <ms>           FCP budget threshold in ms (default: ${DEFAULTS.maxFcpMs})`,
    `  --max-lcp-ms <ms>           LCP budget threshold in ms (default: ${DEFAULTS.maxLcpMs})`,
    `  --max-heap-delta-mb <mb>    JS heap growth threshold in MiB (default: ${DEFAULTS.maxHeapDeltaMb})`,
    `  --mobile-width <px>         Mobile viewport width (default: ${DEFAULTS.mobileWidth})`,
    `  --mobile-height <px>        Mobile viewport height (default: ${DEFAULTS.mobileHeight})`,
    "  --headed                    Launch browser in headed mode",
    "  --json                      Emit structured JSON report to stdout",
    "  -h, --help                  Show this help text and exit 0",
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
      case "--mobile-width":
        opts.mobileWidth = parsePositiveNumber(arg, next);
        i += 1;
        break;
      case "--mobile-height":
        opts.mobileHeight = parsePositiveNumber(arg, next);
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

async function loadPlaywright() {
  for (const pkg of ["playwright", "playwright-core"]) {
    try {
      const mod = await import(pkg);
      return mod.default ?? mod;
    } catch {
      // Try next candidate package.
    }
  }
  return null;
}

function buildRouteUrl(baseUrl, route) {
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

async function runSmoke(opts) {
  const pw = await loadPlaywright();
  if (!pw) {
    const payload = {
      schemaVersion: 1,
      passed: false,
      error: "playwright_not_installed",
      message:
        "Neither 'playwright' nor 'playwright-core' is available in Node resolution path.",
      engine: opts.engine,
      url: opts.url,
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

  const consoleErrors = [];
  const pageErrors = [];
  const browser = await browserType.launch({ headless: !opts.headed });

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

    // Inject FCP/LCP observer before navigation.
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

    // Traverse routes to measure JS heap growth.
    const routeSamples = [];
    for (const route of opts.routes) {
      const targetUrl = buildRouteUrl(opts.url, route);
      await page.goto(targetUrl, { waitUntil: "domcontentloaded", timeout: opts.timeoutMs });
      await page.waitForTimeout(200);
      const usedHeap = await page.evaluate(() =>
        performance && performance.memory ? performance.memory.usedJSHeapSize : null
      );
      routeSamples.push({ route, url: targetUrl, usedJsHeapBytes: usedHeap });
    }

    const finalUsedHeap =
      routeSamples.length > 0
        ? routeSamples[routeSamples.length - 1].usedJsHeapBytes
        : perfSnapshot.initialUsedJsHeapBytes;
    const heapDeltaBytes =
      perfSnapshot.initialUsedJsHeapBytes !== null && finalUsedHeap !== null
        ? finalUsedHeap - perfSnapshot.initialUsedJsHeapBytes
        : null;
    const heapDeltaMb =
      heapDeltaBytes !== null
        ? Math.round((heapDeltaBytes / (1024 * 1024)) * 1000) / 1000
        : null;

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
          if (offenders.length >= 10) {
            break;
          }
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

    // @media print layout audit.
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.emulateMedia({ media: "print" });
    await page.waitForTimeout(150);
    const printCheck = await page.evaluate(() => {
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
      return {
        printRuleCount,
        bodyVisible: bodyStyle.display !== "none" && bodyStyle.visibility !== "hidden",
        hasHorizontalOverflow: scrollWidth > viewportWidth + 1,
        scrollWidth,
        viewportWidth,
      };
    });
    await page.emulateMedia({ media: "screen" });

    const fcpOk = perfSnapshot.fcpMs === null || perfSnapshot.fcpMs <= opts.maxFcpMs;
    const lcpOk = perfSnapshot.lcpMs === null || perfSnapshot.lcpMs <= opts.maxLcpMs;
    const heapOk = heapDeltaMb === null || heapDeltaMb <= opts.maxHeapDeltaMb;
    const mobileOk = !mobileOverflow.hasHorizontalOverflow;
    const printOk = printCheck.bodyVisible && !printCheck.hasHorizontalOverflow;
    const passed = fcpOk && lcpOk && heapOk && mobileOk && printOk && pageErrors.length === 0;

    const report = {
      schemaVersion: 1,
      engine: opts.engine,
      url: opts.url,
      passed,
      budgets: {
        maxFcpMs: opts.maxFcpMs,
        maxLcpMs: opts.maxLcpMs,
        maxHeapDeltaMb: opts.maxHeapDeltaMb,
      },
      checks: { fcpOk, lcpOk, heapOk, mobileOk, printOk, zeroPageErrors: pageErrors.length === 0 },
      metrics: {
        ...perfSnapshot,
        finalUsedJsHeapBytes: finalUsedHeap,
        heapDeltaBytes,
        heapDeltaMb,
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
          `heapDelta=${heapDeltaMb ?? "n/a"}MiB mobileOverflow=${mobileOverflow.hasHorizontalOverflow} ` +
          `printRules=${printCheck.printRuleCount} pageErrors=${pageErrors.length}\n`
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
