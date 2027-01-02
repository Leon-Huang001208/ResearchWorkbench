"""HTML rewriting, subpath network/router shim, and live RWB theme sync bridge for Paperclip.

Injected at the very top of Paperclip's `<head>` (before any inline or module `<script>`) so that:
1. Subpath loading at `/paperclip-app/<company>/...` seamlessly strips `/paperclip-app` from
   `window.location.pathname` before React Router reads it, while transparently prefixing all
   `/api/*`, `/assets/*`, `/fonts/*`, `/uploads/*` requests (fetch, XHR, WebSocket, EventSource,
   and dynamic DOM `<link>`/`<script>`/`<img>`) with `/paperclip-app`.
2. `navigator.serviceWorker.register` is neutralized into a safe no-op so Paperclip's SW never
   hijacks the host RWB origin.
3. RWB's light/dark theme and all 6 theme presets (`zinc`, `iris`, `ocean`, `grove`, `rose`,
   `ember`) stay synchronized in real time via `MutationObserver` + `postMessage`.
"""

from __future__ import annotations

import json
import re

MOUNT_PREFIX = "/paperclip-app"

_ROOT_ASSET_PREFIXES = (
    "assets/",
    "fonts/",
    "brands/",
    "uploads/",
    "icons/",
    "images/",
    "static/",
    "favicon",
    "apple-touch-icon",
    "site.webmanifest",
    "og-card",
)

_ATTR_RE = re.compile(
    r"""(?P<attr>\b(?:src|href|content|poster|action)\s*=\s*)(?P<quote>["'])/(?P<rest>(?:"""
    + "|".join(re.escape(p) for p in _ROOT_ASSET_PREFIXES)
    + r""")[^"']*)(?P=quote)""",
    re.IGNORECASE,
)

_INLINE_ASSET_LITERAL_RE = re.compile(
    r"""(?P<quote>["'])/(?P<rest>(?:assets|fonts|brands|uploads)/[^"'\\\r\n]+)(?P=quote)"""
)

_CSS_URL_RE = re.compile(
    r"""url\(\s*(?P<quote>["']?)/(?P<rest>(?:"""
    + "|".join(re.escape(p) for p in _ROOT_ASSET_PREFIXES)
    + r""")[^)"'\s]+)(?P=quote)\s*\)""",
    re.IGNORECASE,
)

_HEAD_OPEN_RE = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)


def _normalize_mount_prefix(mount_prefix: str) -> str:
    clean = (mount_prefix or MOUNT_PREFIX).strip().rstrip("/")
    if not clean.startswith("/"):
        clean = f"/{clean}"
    return clean


def build_bootstrap_snippet(mount_prefix: str = MOUNT_PREFIX) -> str:
    """Build the `<style>` + `<script>` bootstrap injected before all Paperclip scripts."""
    prefix = _normalize_mount_prefix(mount_prefix)
    prefix_json = json.dumps(prefix)

    # Note: Keep the inline script self-contained, ES2020-safe, and free of `</script>` tokens.
    return f"""<style id="rwb-paperclip-base-polish">
html, body {{
  font-family: "InterVariable", "Inter", -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}}
::-webkit-scrollbar {{
  width: 6px;
  height: 6px;
}}
::-webkit-scrollbar-track {{
  background: transparent;
}}
::-webkit-scrollbar-thumb {{
  background: color-mix(in srgb, var(--muted-foreground, #8f8f9b) 34%, transparent);
  border-radius: 999px;
}}
::-webkit-scrollbar-thumb:hover {{
  background: color-mix(in srgb, var(--muted-foreground, #8f8f9b) 56%, transparent);
}}
[data-testid="theme-toggle"],
button[aria-label="Switch to light mode"],
button[aria-label="Switch to dark mode"] {{
  display: none !important;
}}
</style>
<style id="rwb-paperclip-theme-bridge"></style>
<script id="rwb-paperclip-bridge">
(() => {{
  if (window.__RWB_PAPERCLIP_BRIDGE_INSTALLED__) return;
  window.__RWB_PAPERCLIP_BRIDGE_INSTALLED__ = true;

  const PREFIX = {prefix_json};
  const PREFIX_SLASH = PREFIX + "/";
  const ROOT_PATH_RE = /^\\/(api|assets|fonts|brands|uploads|favicon|apple-touch-icon|site\\.webmanifest|og-card|icons|images|static)(\\/|\\.|\\?|#|$)/i;

  const stripPrefixFromPathname = (pathname) => {{
    if (!pathname) return "/";
    if (pathname === PREFIX || pathname === PREFIX_SLASH) return "/";
    if (pathname.startsWith(PREFIX_SLASH)) return pathname.slice(PREFIX.length) || "/";
    return pathname;
  }};

  const rewriteUrl = (raw) => {{
    if (typeof raw !== "string" || !raw) return raw;
    if (raw === PREFIX || raw.startsWith(PREFIX_SLASH)) return raw;
    if (raw.startsWith("/") && !raw.startsWith("//")) {{
      if (ROOT_PATH_RE.test(raw)) return PREFIX + raw;
      return raw;
    }}
    if (/^(?:https?|wss?):\\/\\//i.test(raw)) {{
      try {{
        const parsed = new URL(raw);
        if (parsed.host === window.location.host) {{
          if (
            parsed.pathname !== PREFIX &&
            !parsed.pathname.startsWith(PREFIX_SLASH) &&
            ROOT_PATH_RE.test(parsed.pathname)
          ) {{
            parsed.pathname = PREFIX + parsed.pathname;
            return parsed.toString();
          }}
        }}
      }} catch {{}}
    }}
    return raw;
  }};

  // 1. Neutralize Service Worker registration so Paperclip never hijacks RWB root scope.
  try {{
    const noopRegistration = () =>
      Promise.resolve({{
        scope: "/",
        active: null,
        installing: null,
        waiting: null,
        update: () => Promise.resolve(),
        unregister: () => Promise.resolve(true),
        addEventListener: () => {{}},
        removeEventListener: () => {{}},
      }});
    if (typeof navigator !== "undefined" && navigator.serviceWorker) {{
      try {{
        if (typeof ServiceWorkerContainer !== "undefined" && ServiceWorkerContainer.prototype) {{
          Object.defineProperty(ServiceWorkerContainer.prototype, "register", {{
            configurable: true,
            writable: true,
            value: noopRegistration,
          }});
        }}
      }} catch {{}}
      try {{
        Object.defineProperty(navigator.serviceWorker, "register", {{
          configurable: true,
          writable: true,
          value: noopRegistration,
        }});
      }} catch {{}}
    }}
  }} catch {{}}

  // 2. Normalize location.pathname before Paperclip inline scripts & React Router read it.
  const origPushState = window.history.pushState.bind(window.history);
  const origReplaceState = window.history.replaceState.bind(window.history);

  const normalizeHistoryUrl = (url) => {{
    if (url === null || typeof url === "undefined") return url;
    const str = String(url);
    if (!str) return str;
    if (str === PREFIX || str.startsWith(PREFIX_SLASH)) {{
      return stripPrefixFromPathname(str);
    }}
    if (/^https?:\\/\\//i.test(str)) {{
      try {{
        const parsed = new URL(str);
        if (parsed.origin === window.location.origin) {{
          const stripped = stripPrefixFromPathname(parsed.pathname);
          if (stripped !== parsed.pathname) {{
            parsed.pathname = stripped;
            return parsed.pathname + parsed.search + parsed.hash;
          }}
        }}
      }} catch {{}}
    }}
    return url;
  }};

  const postRouteToParent = () => {{
    try {{
      if (window.parent && window.parent !== window) {{
        window.parent.postMessage(
          {{
            type: "rwb:paperclip-route",
            pathname: window.location.pathname || "/",
            search: window.location.search || "",
            hash: window.location.hash || "",
            path:
              (window.location.pathname || "/") +
              (window.location.search || "") +
              (window.location.hash || ""),
          }},
          window.location.origin
        );
      }}
    }} catch {{}}
  }};

  try {{
    const initialPath = window.location.pathname || "/";
    if (initialPath === PREFIX || initialPath.startsWith(PREFIX_SLASH)) {{
      const clean =
        stripPrefixFromPathname(initialPath) +
        (window.location.search || "") +
        (window.location.hash || "");
      origReplaceState(window.history.state, "", clean);
    }}
  }} catch {{}}

  try {{
    window.history.pushState = function (state, unused, url) {{
      const result = origPushState(state, unused, normalizeHistoryUrl(url));
      postRouteToParent();
      return result;
    }};
    window.history.replaceState = function (state, unused, url) {{
      const result = origReplaceState(state, unused, normalizeHistoryUrl(url));
      postRouteToParent();
      return result;
    }};
    window.addEventListener("popstate", postRouteToParent);
    window.addEventListener("hashchange", postRouteToParent);
  }} catch {{}}

  // 3. Network & dynamic asset interceptors (fetch, XHR, WebSocket, EventSource, DOM attrs).
  try {{
    const origFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {{
      try {{
        if (typeof input === "string") {{
          input = rewriteUrl(input);
        }} else if (typeof URL !== "undefined" && input instanceof URL) {{
          input = rewriteUrl(input.toString());
        }} else if (typeof Request !== "undefined" && input instanceof Request) {{
          const nextUrl = rewriteUrl(input.url);
          if (nextUrl !== input.url) {{
            input = new Request(nextUrl, input);
          }}
        }}
      }} catch {{}}
      return origFetch(input, init);
    }};
  }} catch {{}}

  try {{
    const origXhrOpen = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {{
      const nextUrl = typeof url === "string" ? rewriteUrl(url) : url instanceof URL ? rewriteUrl(url.toString()) : url;
      return origXhrOpen.call(this, method, nextUrl, ...rest);
    }};
  }} catch {{}}

  try {{
    const OrigWebSocket = window.WebSocket;
    if (typeof OrigWebSocket === "function") {{
      const PatchedWebSocket = function (url, protocols) {{
        const nextUrl = rewriteUrl(typeof url === "string" ? url : String(url));
        return typeof protocols === "undefined"
          ? new OrigWebSocket(nextUrl)
          : new OrigWebSocket(nextUrl, protocols);
      }};
      PatchedWebSocket.prototype = OrigWebSocket.prototype;
      PatchedWebSocket.CONNECTING = OrigWebSocket.CONNECTING;
      PatchedWebSocket.OPEN = OrigWebSocket.OPEN;
      PatchedWebSocket.CLOSING = OrigWebSocket.CLOSING;
      PatchedWebSocket.CLOSED = OrigWebSocket.CLOSED;
      window.WebSocket = PatchedWebSocket;
    }}
  }} catch {{}}

  try {{
    const OrigEventSource = window.EventSource;
    if (typeof OrigEventSource === "function") {{
      const PatchedEventSource = function (url, eventSourceInitDict) {{
        const nextUrl = rewriteUrl(typeof url === "string" ? url : String(url));
        return typeof eventSourceInitDict === "undefined"
          ? new OrigEventSource(nextUrl)
          : new OrigEventSource(nextUrl, eventSourceInitDict);
      }};
      PatchedEventSource.prototype = OrigEventSource.prototype;
      PatchedEventSource.CONNECTING = OrigEventSource.CONNECTING;
      PatchedEventSource.OPEN = OrigEventSource.OPEN;
      PatchedEventSource.CLOSED = OrigEventSource.CLOSED;
      window.EventSource = PatchedEventSource;
    }}
  }} catch {{}}

  try {{
    const rewriteSrcset = (raw) => {{
      if (typeof raw !== "string" || !raw) return raw;
      return raw
        .split(",")
        .map((part) => {{
          const trimmed = part.trim();
          if (!trimmed) return part;
          const wsIdx = trimmed.search(/\\s/);
          if (wsIdx < 0) return rewriteUrl(trimmed);
          return rewriteUrl(trimmed.slice(0, wsIdx)) + trimmed.slice(wsIdx);
        }})
        .join(", ");
    }};
    const patchPropSetter = (proto, prop, transform) => {{
      const desc = proto && Object.getOwnPropertyDescriptor(proto, prop);
      if (!desc || typeof desc.set !== "function") return;
      Object.defineProperty(proto, prop, {{
        configurable: true,
        enumerable: desc.enumerable,
        get: desc.get,
        set(value) {{
          return desc.set.call(this, typeof value === "string" ? transform(value) : value);
        }},
      }});
    }};
    if (typeof HTMLLinkElement !== "undefined") patchPropSetter(HTMLLinkElement.prototype, "href", rewriteUrl);
    if (typeof HTMLScriptElement !== "undefined") patchPropSetter(HTMLScriptElement.prototype, "src", rewriteUrl);
    if (typeof HTMLImageElement !== "undefined") {{
      patchPropSetter(HTMLImageElement.prototype, "src", rewriteUrl);
      patchPropSetter(HTMLImageElement.prototype, "srcset", rewriteSrcset);
    }}
    if (typeof HTMLSourceElement !== "undefined") {{
      patchPropSetter(HTMLSourceElement.prototype, "src", rewriteUrl);
      patchPropSetter(HTMLSourceElement.prototype, "srcset", rewriteSrcset);
    }}
    const origSetAttr = Element.prototype.setAttribute;
    Element.prototype.setAttribute = function (name, value) {{
      if (typeof name === "string" && typeof value === "string") {{
        const lower = name.toLowerCase();
        const tag = this.tagName;
        if (
          (lower === "src" || lower === "href") &&
          (tag === "LINK" || tag === "SCRIPT" || tag === "IMG" || tag === "SOURCE")
        ) {{
          value = rewriteUrl(value);
        }} else if (lower === "srcset" && (tag === "IMG" || tag === "SOURCE")) {{
          value = rewriteSrcset(value);
        }}
      }}
      return origSetAttr.call(this, name, value);
    }};
  }} catch {{}}

  // 4. RWB Dark/Light + 6 Theme Presets real-time zero-latency sync bridge.
  let applyingTheme = false;
  let lastDesiredDark = null;

  const readParentThemeState = (overridePayload) => {{
    let parentWin = null;
    let parentRoot = null;
    try {{
      if (window.parent && window.parent !== window && window.parent.document) {{
        parentWin = window.parent;
        parentRoot = window.parent.document.documentElement;
      }}
    }} catch {{}}

    const payloadTheme =
      overridePayload && typeof overridePayload.theme === "string"
        ? overridePayload.theme.trim()
        : "";
    const payloadPreset =
      overridePayload && typeof overridePayload.preset === "string"
        ? overridePayload.preset.trim()
        : "";

    const rawTheme =
      payloadTheme ||
      (parentRoot ? (parentRoot.getAttribute("data-theme") || "").trim() : "") ||
      (document.documentElement.classList.contains("dark") ? "dark" : "light");
    const isDark = rawTheme === "dark";
    const preset =
      payloadPreset ||
      (parentRoot ? (parentRoot.getAttribute("data-theme-preset") || "").trim() : "") ||
      "zinc";

    let cs = null;
    try {{
      if (parentWin && parentRoot) {{
        cs = parentWin.getComputedStyle(parentRoot);
      }}
    }} catch {{}}

    const readVar = (name, fallback) => {{
      if (cs) {{
        const val = (cs.getPropertyValue(name) || "").trim();
        if (val) return val;
      }}
      return fallback;
    }};

    const canvas = readVar("--canvas", isDark ? "#0a0a0c" : "#fafafa");
    const surface = readVar("--surface", isDark ? "#141418" : "#ffffff");
    const sidebar = readVar("--sidebar", isDark ? "#0e0e11" : "#f3f3f5");
    const text = readVar("--text", isDark ? "#f4f4f5" : "#111114");
    const muted = readVar("--muted", isDark ? "#8f8f9b" : "#6c6c78");
    const line = readVar("--line", isDark ? "#232329" : "#e6e6eb");
    const hover = readVar("--hover", isDark ? "#1b1b21" : "#ededf1");
    const selected = readVar("--selected", isDark ? "#23232b" : "#ffffff");
    const accent = readVar("--accent", isDark ? "#f4f4f5" : "#111114");
    const onAccent = readVar("--on-accent", isDark ? "#09090b" : "#ffffff");
    const focus = readVar("--focus", accent);
    const well = readVar("--color-well", hover);
    const danger = readVar("--color-danger", readVar("--danger", isDark ? "#f87171" : "#dc2626"));
    const success = readVar("--color-success", readVar("--green", isDark ? "#34d399" : "#0f9d68"));
    const warning = readVar("--color-warning", readVar("--warning", isDark ? "#f5b942" : "#b7791f"));

    return {{
      isDark,
      preset,
      vars: {{
        "--background": canvas,
        "--background-alt": well,
        "--card": surface,
        "--popover": surface,
        "--sidebar": sidebar,
        "--primary-sidebar-background": sidebar,
        "--foreground": text,
        "--card-foreground": text,
        "--popover-foreground": text,
        "--sidebar-foreground": text,
        "--muted-foreground": muted,
        "--muted": well,
        "--muted-highlight": hover,
        "--secondary": well,
        "--secondary-foreground": text,
        "--bubble-agent": well,
        "--border": line,
        "--input": line,
        "--sidebar-border": line,
        "--primary": accent,
        "--sidebar-primary": accent,
        "--collection-filter-active": accent,
        "--collection-filter-badge": accent,
        "--ring": focus,
        "--sidebar-ring": focus,
        "--primary-foreground": onAccent,
        "--sidebar-primary-foreground": onAccent,
        "--collection-filter-badge-foreground": onAccent,
        "--accent": hover,
        "--sidebar-accent": hover,
        "--accent-foreground": text,
        "--sidebar-accent-foreground": text,
        "--destructive": danger,
        "--destructive-foreground": "#ffffff",
        "--rwb-selected": selected,
        "--rwb-success": success,
        "--rwb-warning": warning,
      }},
    }};
  }};

  const syncTheme = (overridePayload) => {{
    if (applyingTheme) return;
    applyingTheme = true;
    try {{
      const state = readParentThemeState(overridePayload);
      const html = document.documentElement;
      lastDesiredDark = state.isDark;

      html.classList.toggle("dark", state.isDark);
      html.classList.toggle("light", !state.isDark);
      html.setAttribute("data-rwb-theme", state.isDark ? "dark" : "light");
      html.setAttribute("data-rwb-preset", state.preset);
      html.style.colorScheme = state.isDark ? "dark" : "light";

      try {{
        window.localStorage.setItem("paperclip.theme", state.isDark ? "dark" : "light");
      }} catch {{}}

      const decls = [];
      for (const [key, val] of Object.entries(state.vars)) {{
        html.style.setProperty(key, val);
        decls.push(key + ": " + val + ";");
      }}

      const presetExtra =
        state.preset !== "zinc"
          ? `
html[data-rwb-preset]:not([data-rwb-preset="zinc"]) [data-active="true"],
html[data-rwb-preset]:not([data-rwb-preset="zinc"]) [aria-current="page"] {{
  background-color: color-mix(in srgb, var(--primary) 14%, var(--sidebar)) !important;
  color: var(--foreground) !important;
}}
html[data-rwb-preset]:not([data-rwb-preset="zinc"]) :focus-visible {{
  outline-color: var(--ring) !important;
}}`
          : "";

      const styleEl = document.getElementById("rwb-paperclip-theme-bridge");
      if (styleEl) {{
        styleEl.textContent =
          "html, :root, html.dark, html.dark:has(.design-proposal-theme), html .coordinator-workspace, html.dark .coordinator-workspace {{" +
          decls.join(" ") +
          "}}" +
          "body {{ background-color: var(--background); color: var(--foreground); }}" +
          presetExtra;
      }}

      const themeMeta = document.querySelector('meta[name="theme-color"]');
      if (themeMeta) {{
        themeMeta.setAttribute("content", state.vars["--background"]);
      }}
    }} catch {{}} finally {{
      applyingTheme = false;
    }}
  }};

  syncTheme();
  document.addEventListener("DOMContentLoaded", () => {{
    syncTheme();
    postRouteToParent();
  }});

  // Observe parent RWB root attributes for 0ms real-time theme & preset switching.
  try {{
    if (window.parent && window.parent !== window && window.parent.document) {{
      const parentObserver = new MutationObserver(() => syncTheme());
      parentObserver.observe(window.parent.document.documentElement, {{
        attributes: true,
        attributeFilter: [
          "data-theme",
          "data-theme-preset",
          "data-contrast",
          "data-contrast-level",
          "data-contrast-custom",
          "style",
        ],
      }});
    }}
  }} catch {{}}

  // Keep Paperclip's own ThemeProvider from drifting away from RWB's dark/light mode.
  try {{
    const selfObserver = new MutationObserver(() => {{
      if (applyingTheme || lastDesiredDark === null) return;
      if (document.documentElement.classList.contains("dark") !== lastDesiredDark) {{
        syncTheme();
      }}
    }});
    selfObserver.observe(document.documentElement, {{
      attributes: true,
      attributeFilter: ["class"],
    }});
  }} catch {{}}

  // Listen for explicit parent postMessage commands (theme sync + instant SPA route jump).
  window.addEventListener("message", (event) => {{
    if (event.origin !== window.location.origin) return;
    const data = event.data;
    if (!data || typeof data !== "object") return;
    if (
      data.type === "rwb:theme-sync" ||
      data.type === "rwb:appearance" ||
      data.rwbThemeSync === true
    ) {{
      syncTheme(data);
      return;
    }}
    if (data.type === "rwb:paperclip-navigate" && typeof data.path === "string" && data.path.startsWith("/")) {{
      try {{
        const target = normalizeHistoryUrl(data.path);
        origPushState(null, "", target);
        window.dispatchEvent(new PopStateEvent("popstate"));
        postRouteToParent();
      }} catch {{}}
    }}
  }});
}})();
</script>"""


def rewrite_paperclip_html(html: str, mount_prefix: str = MOUNT_PREFIX) -> str:
    """Rewrite root-relative asset URLs in Paperclip HTML and inject the bootstrap bridge."""
    prefix = _normalize_mount_prefix(mount_prefix)
    prefix_no_slash = prefix.lstrip("/")

    def _replace_attr(match: re.Match[str]) -> str:
        rest = match.group("rest")
        if rest.startswith(f"{prefix_no_slash}/"):
            return match.group(0)
        return f'{match.group("attr")}{match.group("quote")}{prefix}/{rest}{match.group("quote")}'

    def _replace_inline_literal(match: re.Match[str]) -> str:
        rest = match.group("rest")
        if rest.startswith(f"{prefix_no_slash}/"):
            return match.group(0)
        return f'{match.group("quote")}{prefix}/{rest}{match.group("quote")}'

    rewritten = _ATTR_RE.sub(_replace_attr, html)
    rewritten = _INLINE_ASSET_LITERAL_RE.sub(_replace_inline_literal, rewritten)

    snippet = build_bootstrap_snippet(mount_prefix=prefix)
    head_match = _HEAD_OPEN_RE.search(rewritten)
    if head_match is not None:
        insert_at = head_match.end()
        return f"{rewritten[:insert_at]}\n{snippet}\n{rewritten[insert_at:]}"
    return f"{snippet}\n{rewritten}"


def rewrite_paperclip_css(css: str, mount_prefix: str = MOUNT_PREFIX) -> str:
    """Rewrite root-relative `url(/fonts/...)` and `url(/brands/...)` in Paperclip CSS."""
    prefix = _normalize_mount_prefix(mount_prefix)
    prefix_no_slash = prefix.lstrip("/")

    def _replace_css_url(match: re.Match[str]) -> str:
        rest = match.group("rest")
        if rest.startswith(f"{prefix_no_slash}/"):
            return match.group(0)
        quote = match.group("quote")
        return f"url({quote}{prefix}/{rest}{quote})"

    return _CSS_URL_RE.sub(_replace_css_url, css)
