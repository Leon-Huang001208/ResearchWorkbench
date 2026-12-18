"""Client manifest, one-line installers (install.sh / install.ps1), and update scripts.

Serves authenticated installer scripts and SHA-256 verified update manifests for the
unified ``rwb`` local data bridge CLI across macOS, Linux, and Windows without
ever placing bearer tokens in URLs or persisting user secrets on the server.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

BRIDGE_LATEST_VERSION = "2.6.2"
BRIDGE_MIN_SUPPORTED_VERSION = "2.0.0"
BRIDGE_CJPY_VERSION = "0.5.2"
BRIDGE_CJPY_WHEEL_FILENAME = "cjpy-0.5.2-py3-none-any.whl"
BRIDGE_REQUIRED_PACKAGES: tuple[str, ...] = ("requests",)
BRIDGE_OPTIONAL_PACKAGES: tuple[str, ...] = ("akshare", "baostock", "truststore")
BRIDGE_PIP_MIRRORS: tuple[str, ...] = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)
BRIDGE_DEPS_FINGERPRINT = hashlib.sha256(
    json.dumps(
        {
            "cjpy": BRIDGE_CJPY_VERSION,
            "cjpy_auto_install": True,
            "required": list(BRIDGE_REQUIRED_PACKAGES),
            "optional": list(BRIDGE_OPTIONAL_PACKAGES),
        },
        sort_keys=True,
    ).encode("utf-8")
).hexdigest()[:16]

_BASE_URL_RE = re.compile(
    r"https?://[A-Za-z0-9._:-]+(?:/[a-z0-9][a-z0-9_-]{0,31}){0,4}\Z",
    re.ASCII,
)
_SCRIPT_REL = Path("scripts/rwb_data_bridge.py")
_CJPY_WHEEL_REL = Path(f"vendor/cjpy/{BRIDGE_CJPY_VERSION}/{BRIDGE_CJPY_WHEEL_FILENAME}")


def validate_bridge_base_url(base_url: str) -> str:
    """Validate and normalize a bridge server base URL (safe for script interpolation)."""
    clean_url = base_url.strip().rstrip("/") if isinstance(base_url, str) else ""
    if not _BASE_URL_RE.fullmatch(clean_url):
        raise ValueError("invalid_bridge_base_url")
    return clean_url


def _read_safe_repo_file(
    project_root: Path, rel_path: Path, *, max_bytes: int = 2 * 1024 * 1024
) -> bytes | None:
    """Safely read a regular repo file without following symlinks or escaping project_root."""
    path = project_root / rel_path
    if not path.exists() or path.is_symlink() or not path.is_file():
        return None
    resolved = path.resolve()
    try:
        resolved.relative_to(project_root.resolve())
    except ValueError:
        return None
    if resolved.stat().st_size > max_bytes:
        return None
    return resolved.read_bytes()


def read_bridge_script_bytes(
    project_root: Path, *, max_bytes: int = 2 * 1024 * 1024
) -> bytes | None:
    """Safely read scripts/rwb_data_bridge.py without following symlinks or escaping root."""
    return _read_safe_repo_file(project_root, _SCRIPT_REL, max_bytes=max_bytes)


def read_bridge_cjpy_wheel_bytes(
    project_root: Path, *, max_bytes: int = 10 * 1024 * 1024
) -> bytes | None:
    """Safely read vendored cjpy wheel without following symlinks or escaping root."""
    return _read_safe_repo_file(project_root, _CJPY_WHEEL_REL, max_bytes=max_bytes)


def build_client_manifest(base_url: str, project_root: Path) -> dict[str, Any]:
    """Build the authenticated client version & integrity manifest."""
    clean_url = validate_bridge_base_url(base_url)
    script_bytes = read_bridge_script_bytes(project_root)
    if script_bytes is None:
        raise FileNotFoundError("bridge_bundle_unavailable")
    script_sha256 = hashlib.sha256(script_bytes).hexdigest()
    cjpy_bytes = read_bridge_cjpy_wheel_bytes(project_root)
    cjpy_sha256 = hashlib.sha256(cjpy_bytes).hexdigest() if cjpy_bytes is not None else None
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "latest_version": BRIDGE_LATEST_VERSION,
        "min_supported_version": BRIDGE_MIN_SUPPORTED_VERSION,
        "script_sha256": script_sha256,
        "script_bytes": len(script_bytes),
        "script_url": f"{clean_url}/api/server/data-bridge/script",
        "bundle_url": f"{clean_url}/api/server/data-bridge/client-bundle?auto_token=0",
        "deps_fingerprint": BRIDGE_DEPS_FINGERPRINT,
        "required_packages": list(BRIDGE_REQUIRED_PACKAGES),
        "optional_packages": list(BRIDGE_OPTIONAL_PACKAGES),
        "cjpy_version": BRIDGE_CJPY_VERSION,
    }
    if cjpy_sha256:
        manifest["cjpy_wheel_filename"] = BRIDGE_CJPY_WHEEL_FILENAME
        manifest["cjpy_wheel_sha256"] = cjpy_sha256
        manifest["cjpy_wheel_url"] = f"{clean_url}/api/server/data-bridge/cjpy.whl"
    return manifest


def build_macos_install_script(base_url: str) -> str:
    """Build the macOS/Linux one-line installer served at GET /api/server/data-bridge/install.sh."""
    clean_url = validate_bridge_base_url(base_url)
    req_pkgs = " ".join(BRIDGE_REQUIRED_PACKAGES)
    opt_pkgs = " ".join(BRIDGE_OPTIONAL_PACKAGES)
    m1, m2, m3 = BRIDGE_PIP_MIRRORS
    return f"""#!/bin/bash
set -euo pipefail

RWB_SERVER_URL="{clean_url}"
if [ -n "${{RWB_URL:-}}" ]; then
  CANDIDATE_URL="${{RWB_URL%/}}"
  if [[ "$CANDIDATE_URL" =~ ^https?://[A-Za-z0-9._:-]+(/[a-z0-9][a-z0-9_-]{{0,31}}){{0,4}}$ ]]; then
    RWB_SERVER_URL="$CANDIDATE_URL"
  else
    echo "[错误] RWB_URL 格式不合法: $CANDIDATE_URL"
    exit 5
  fi
fi
RWB_LATEST_VERSION="{BRIDGE_LATEST_VERSION}"
RWB_DEPS_FP="{BRIDGE_DEPS_FINGERPRINT}"
RWB_YES="${{RWB_YES:-0}}"
RWB_AUTOSTART="${{RWB_AUTOSTART:-}}"
RWB_CLI_DIR=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dir)
      shift
      [ "$#" -gt 0 ] || {{ echo "[错误] --dir 需要提供目录路径"; exit 2; }}
      RWB_CLI_DIR="$1"
      ;;
    --yes|-y)
      RWB_YES="1"
      ;;
    --no-autostart)
      RWB_AUTOSTART="0"
      ;;
    *)
      ;;
  esac
  shift
done

echo "======================================================"
echo "  Research Workbench 统一本地客户端安装器 (rwb v${{RWB_LATEST_VERSION}})"
echo "======================================================"

find_rwb_python() {{
  local cand
  for cand in \\
    /opt/homebrew/bin/python3.12 \\
    /opt/homebrew/bin/python3.11 \\
    /opt/homebrew/bin/python3.10 \\
    /opt/homebrew/bin/python3 \\
    /usr/local/bin/python3.12 \\
    /usr/local/bin/python3.11 \\
    /usr/local/bin/python3.10 \\
    /usr/local/bin/python3 \\
    "$(command -v python3.12 2>/dev/null || true)" \\
    "$(command -v python3.11 2>/dev/null || true)" \\
    "$(command -v python3.10 2>/dev/null || true)" \\
    "$(command -v python3 2>/dev/null || true)"; do
    [ -n "$cand" ] && [ -f "$cand" ] && [ -x "$cand" ] || continue
    if [ "$cand" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then
      continue
    fi
    if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
      printf "%s\\n" "$cand"
      return 0
    fi
  done
  return 1
}}

PY_BIN="$(find_rwb_python || true)"
if [ -z "$PY_BIN" ]; then
  echo "[错误] 未找到可用的 Python 3.10+（macOS 自带 /usr/bin/python3 通常为 3.9 或未安装命令行工具）。"
  echo "       请先执行 brew install python@3.12 或从 python.org 安装 Python 3.10+ 后重试。"
  exit 2
fi
echo "[环境] 使用 Python: $PY_BIN"

TOKEN="${{RWB_TOKEN:-${{RWB_BRIDGE_TOKEN:-}}}}"
if [ -z "$TOKEN" ]; then
  if [ -r /dev/tty ]; then
    read -r -p "请输入你在网页「设置 → 数据源」生成的个人令牌 (rwb_pat_...): " TOKEN < /dev/tty
  fi
fi
if [ -z "$TOKEN" ]; then
  echo "[错误] 缺少个人令牌（请设置 RWB_TOKEN 环境变量或在交互提示中输入）。"
  exit 2
fi

POINTER_FILE="$HOME/.rwb-home"
if [ -L "$POINTER_FILE" ]; then
  echo "[错误] 检测到不安全的符号链接指针 $POINTER_FILE，已拒绝继续。"
  exit 5
fi

DEFAULT_DIR="$HOME/.rwb"
if [ -n "$RWB_CLI_DIR" ]; then
  TARGET_DIR="$RWB_CLI_DIR"
elif [ -n "${{RWB_HOME:-}}" ]; then
  TARGET_DIR="$RWB_HOME"
elif [ "${{RWB_HOME_PICK:-}}" = "1" ] && command -v osascript >/dev/null 2>&1; then
  echo "[选择] 请在弹出的访达窗口中选择安装位置（将在所选目录下创建 rwb 文件夹）..."
  PICKED_BASE="$(osascript -e 'POSIX path of (choose folder with prompt "请选择 Research Workbench 安装位置（将在此目录下创建 rwb 文件夹）")' 2>/dev/null || true)"
  PICKED_BASE="${{PICKED_BASE%/}}"
  if [ -n "$PICKED_BASE" ]; then
    PICKED_LEAF="$(basename "$PICKED_BASE")"
    if [ "$PICKED_LEAF" = "rwb" ] || [ "$PICKED_LEAF" = ".rwb" ]; then
      TARGET_DIR="$PICKED_BASE"
    else
      TARGET_DIR="$PICKED_BASE/rwb"
    fi
    echo "[选择] 已选定安装目录: $TARGET_DIR"
  else
    echo "[提示] 未选择目录或当前环境不支持弹窗，已回退至默认目录: $DEFAULT_DIR"
    TARGET_DIR="$DEFAULT_DIR"
  fi
elif [ -n "${{RWB_BRIDGE_HOME:-}}" ]; then
  TARGET_DIR="$RWB_BRIDGE_HOME"
elif [ -f "$POINTER_FILE" ]; then
  TARGET_DIR="$(head -n 1 "$POINTER_FILE" | tr -d '\\r\\n')"
elif [ -d "$HOME/.rwb" ]; then
  TARGET_DIR="$HOME/.rwb"
elif [ -d "$HOME/.rwb-bridge" ]; then
  TARGET_DIR="$HOME/.rwb-bridge"
else
  TARGET_DIR="$DEFAULT_DIR"
fi

if [ -z "$RWB_CLI_DIR" ] && [ -z "${{RWB_HOME:-}}" ] && [ "${{RWB_HOME_PICK:-}}" != "1" ] && [ "$RWB_YES" != "1" ] && [ -r /dev/tty ]; then
  FREE_KB="$(df -Pk "$(dirname "$TARGET_DIR")" 2>/dev/null | awk 'NR==2{{print $4}}' || echo 0)"
  if [ "${{FREE_KB:-0}}" -gt 0 ] && [ "${{FREE_KB:-0}}" -lt 5242880 ]; then
    echo "[提示] 默认磁盘剩余空间不足 5 GB，建议输入大容量外置盘或数据盘路径。"
  fi
  read -r -p "安装目录 [默认: $TARGET_DIR] (回车确认，或输入新路径): " INPUT_DIR < /dev/tty || true
  if [ -n "${{INPUT_DIR:-}}" ]; then
    TARGET_DIR="$INPUT_DIR"
  fi
fi

TARGET_DIR="$("$PY_BIN" - "$TARGET_DIR" <<'PYEOF'
import os, sys
from pathlib import Path
raw = sys.argv[1].strip()
if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
    raise SystemExit(5)
if raw == "~" or raw.startswith("~/"):
    raw = os.path.expanduser(raw)
p = Path(os.path.abspath(raw))
if p.is_symlink():
    raise SystemExit(5)
home = Path.home().resolve()
resolved = p.resolve()
if resolved == home or resolved == resolved.parent:
    raise SystemExit(5)
print(str(resolved))
PYEOF
)"

mkdir -p "$TARGET_DIR/bin" "$TARGET_DIR/releases" "$TARGET_DIR/cache" "$TARGET_DIR/connections" "$TARGET_DIR/logs" "$TARGET_DIR/wheelhouse"
chmod 700 "$TARGET_DIR" "$TARGET_DIR/connections" 2>/dev/null || true

if [ "$TARGET_DIR" != "$HOME/.rwb" ]; then
  umask 077
  printf "%s\\n" "$TARGET_DIR" > "$POINTER_FILE"
  chmod 600 "$POINTER_FILE"
else
  rm -f "$POINTER_FILE"
fi

TMP_DIR="$(mktemp -d "${{TMPDIR:-/tmp}}/rwb-install.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "[下载] 正在校验版本清单并下载客户端引擎..."
curl -fsSL -H "Authorization: Bearer $TOKEN" "$RWB_SERVER_URL/api/server/data-bridge/manifest" -o "$TMP_DIR/manifest.json"
curl -fsSL -H "Authorization: Bearer $TOKEN" "$RWB_SERVER_URL/api/server/data-bridge/script" -o "$TMP_DIR/rwb_data_bridge.py"

VER_AND_CHECK="$("$PY_BIN" - "$TMP_DIR/manifest.json" "$TMP_DIR/rwb_data_bridge.py" <<'PYEOF'
import hashlib, json, re, sys
manifest = json.loads(open(sys.argv[1], encoding="utf-8").read())
expected = str(manifest.get("script_sha256") or "").strip().lower()
actual = hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest().lower()
if not expected or expected != actual:
    print("SHA_MISMATCH", file=sys.stderr)
    raise SystemExit(5)
ver = str(manifest.get("latest_version") or "").strip()
if not re.fullmatch(r"[0-9]+(?:\\.[0-9]+){{1,2}}", ver):
    print("INVALID_VERSION", file=sys.stderr)
    raise SystemExit(5)
print(ver)
print(str(manifest.get("deps_fingerprint") or ""))
print(str(manifest.get("cjpy_wheel_sha256") or "").strip().lower())
PYEOF
)"
REMOTE_VER="$(printf "%s\\n" "$VER_AND_CHECK" | sed -n '1p')"
REMOTE_FP="$(printf "%s\\n" "$VER_AND_CHECK" | sed -n '2p')"
CJPY_SHA="$(printf "%s\\n" "$VER_AND_CHECK" | sed -n '3p')"
[ -n "$REMOTE_VER" ] || REMOTE_VER="$RWB_LATEST_VERSION"
[ -n "$REMOTE_FP" ] || REMOTE_FP="$RWB_DEPS_FP"

SLOT_DIR="$TARGET_DIR/releases/v$REMOTE_VER"
mkdir -p "$SLOT_DIR"
cp "$TMP_DIR/rwb_data_bridge.py" "$SLOT_DIR/rwb_data_bridge.py"
chmod 755 "$SLOT_DIR/rwb_data_bridge.py"
ln -sfn "releases/v$REMOTE_VER" "$TARGET_DIR/current"
printf "v%s\\n" "$REMOTE_VER" > "$TARGET_DIR/current.txt"

ENV_FILE="$TARGET_DIR/config.env"
PRESET_TMP="$TMP_DIR/preset.env"
umask 077
{{
  printf "RWB_BRIDGE_URL=%s\\n" "$RWB_SERVER_URL"
  printf "RWB_BRIDGE_TOKEN=%s\\n" "$TOKEN"
  if [ -n "${{RWB_BRIDGE_DEVICE_NAME:-}}" ]; then
    printf "RWB_BRIDGE_DEVICE_NAME=%s\\n" "$RWB_BRIDGE_DEVICE_NAME"
  fi
  if [ -n "${{RWB_BRIDGE_DEVICE_ROLE:-}}" ]; then
    printf "RWB_BRIDGE_DEVICE_ROLE=%s\\n" "$RWB_BRIDGE_DEVICE_ROLE"
  fi
}} > "$PRESET_TMP"
"$PY_BIN" "$TARGET_DIR/current/rwb_data_bridge.py" --merge-preset-env "$PRESET_TMP" "$ENV_FILE" >/dev/null

VENV_DIR="$TARGET_DIR/venv"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "[初始化] 创建独立虚拟环境（保留本机 WindPy）..."
  "$PY_BIN" -m venv --system-site-packages "$VENV_DIR"
fi

FP_FILE="$VENV_DIR/.deps-fingerprint"
CUR_FP="$(cat "$FP_FILE" 2>/dev/null || true)"
if [ "$CUR_FP" != "$REMOTE_FP" ]; then
  echo "[依赖] 安装/增量更新依赖包（镜像自动回退）..."
  install_pkgs() {{
    "$VENV_DIR/bin/python" -m pip install -q --timeout 15 --cache-dir "$TARGET_DIR/wheelhouse" -i "{m1}" "$@" \\
      || "$VENV_DIR/bin/python" -m pip install -q --timeout 15 --cache-dir "$TARGET_DIR/wheelhouse" -i "{m2}" "$@" \\
      || "$VENV_DIR/bin/python" -m pip install -q --timeout 15 --cache-dir "$TARGET_DIR/wheelhouse" -i "{m3}" "$@"
  }}
  install_pkgs {req_pkgs}
  if [ -n "${{CJPY_SHA:-}}" ]; then
    CJPY_WHL="$TMP_DIR/{BRIDGE_CJPY_WHEEL_FILENAME}"
    if curl -fsSL -H "Authorization: Bearer $TOKEN" "$RWB_SERVER_URL/api/server/data-bridge/cjpy.whl" -o "$CJPY_WHL" 2>/dev/null; then
      if "$PY_BIN" - "$CJPY_WHL" "$CJPY_SHA" <<'PYEOF'
import hashlib, sys
actual = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest().lower()
raise SystemExit(0 if actual == sys.argv[2].strip().lower() else 1)
PYEOF
      then
        "$VENV_DIR/bin/python" -m pip install -q --no-index --no-deps "$CJPY_WHL" || echo "[提示] 天软组件安装未成功，不影响核心连接。"
      else
        echo "[提示] 天软组件完整性校验未通过，已跳过安装。"
      fi
    fi
  fi
  install_pkgs {opt_pkgs} || echo "[提示] 部分可选公开源扩展包安装未完全成功，不影响核心连接。"
  printf "%s\\n" "$REMOTE_FP" > "$FP_FILE"
fi

"$PY_BIN" - "$TARGET_DIR" "$VENV_DIR/bin/python" <<'PYEOF'
import os, shlex, sys
from pathlib import Path
target_dir = Path(sys.argv[1])
venv_py = sys.argv[2]
script_path = str(target_dir / "current" / "rwb_data_bridge.py")
shim = (
    "#!/bin/bash\\n"
    "# RWB-BRIDGE-SHIM\\n"
    f"export RWB_HOME={{shlex.quote(str(target_dir))}}\\n"
    f"exec {{shlex.quote(venv_py)}} {{shlex.quote(script_path)}} \\"$@\\"\\n"
)
for name in ("rwb", "rwb-bridge"):
    dest = target_dir / "bin" / name
    dest.write_text(shim, encoding="utf-8")
    os.chmod(dest, 0o755)
PYEOF

LOCAL_BIN="$HOME/.local/bin"
mkdir -p "$LOCAL_BIN"
ln -sfn "$TARGET_DIR/bin/rwb-bridge" "$LOCAL_BIN/rwb-bridge"
EXISTING_RWB="$(command -v rwb 2>/dev/null || true)"
if [ -n "$EXISTING_RWB" ] && [ "$EXISTING_RWB" != "$LOCAL_BIN/rwb" ] && ! grep -q "RWB-BRIDGE-SHIM" "$EXISTING_RWB" 2>/dev/null; then
  echo "[提示] 检测到本机已存在完整仓库版 rwb ($EXISTING_RWB)，已自动避让并注册 rwb-bridge 别名（也可使用 rwb bridge <子命令>）。"
  CLI_CMD="rwb-bridge"
else
  ln -sfn "$TARGET_DIR/bin/rwb" "$LOCAL_BIN/rwb"
  CLI_CMD="rwb"
fi

case ":$PATH:" in
  *":$LOCAL_BIN:"*) ;;
  *)
    RC_WRITTEN="0"
    for rc in "$HOME/.zshrc" "$HOME/.bashrc"; do
      if [ -f "$rc" ]; then
        if ! grep -qF "$LOCAL_BIN" "$rc" 2>/dev/null; then
          printf '\\nexport PATH="%s:$PATH"\\n' "$LOCAL_BIN" >> "$rc"
        fi
        RC_WRITTEN="1"
      fi
    done
    if [ "$RC_WRITTEN" = "0" ]; then
      printf '\\nexport PATH="%s:$PATH"\\n' "$LOCAL_BIN" >> "$HOME/.zshrc"
    fi
    export PATH="$LOCAL_BIN:$PATH"
    ;;
esac

ENABLE_AUTOSTART="1"
if [ "$RWB_AUTOSTART" = "0" ]; then
  ENABLE_AUTOSTART="0"
elif [ "$RWB_YES" != "1" ] && [ -r /dev/tty ]; then
  read -r -p "是否开启开机静默自启？[Y/n]: " AUTO_ANS < /dev/tty || true
  case "${{AUTO_ANS:-Y}}" in
    n|N|no|NO) ENABLE_AUTOSTART="0" ;;
    *) ENABLE_AUTOSTART="1" ;;
  esac
fi

if [ "$ENABLE_AUTOSTART" = "1" ]; then
  RWB_HOME="$TARGET_DIR" "$VENV_DIR/bin/python" "$TARGET_DIR/current/rwb_data_bridge.py" --install-autostart >/dev/null || true
  echo "[自启] 已开启开机静默自启 (LaunchAgent)。"
fi

echo "[启动] 正在启动本机数据桥并校验首连..."
RWB_HOME="$TARGET_DIR" "$VENV_DIR/bin/python" "$TARGET_DIR/current/rwb_data_bridge.py" start
RWB_HOME="$TARGET_DIR" "$VENV_DIR/bin/python" "$TARGET_DIR/current/rwb_data_bridge.py" doctor || true

echo ""
echo "[完成] Research Workbench 本地客户端已就绪！"
echo "       常用命令: $CLI_CMD status | $CLI_CMD update | $CLI_CMD doctor | $CLI_CMD config | $CLI_CMD uninstall"
"""


def build_windows_install_script(base_url: str) -> str:
    """Build the Windows PowerShell installer served at GET /api/server/data-bridge/install.ps1."""
    clean_url = validate_bridge_base_url(base_url)
    req_pkgs = ", ".join(f'"{pkg}"' for pkg in BRIDGE_REQUIRED_PACKAGES)
    opt_pkgs = ", ".join(f'"{pkg}"' for pkg in BRIDGE_OPTIONAL_PACKAGES)
    m1, m2, m3 = BRIDGE_PIP_MIRRORS
    return f"""$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ServerUrl = '{clean_url}'
if ($env:RWB_URL) {{
  $CandidateUrl = $env:RWB_URL.Trim().TrimEnd('/')
  if ($CandidateUrl -cmatch '^https?://[A-Za-z0-9._:-]+(?:/[a-z0-9][a-z0-9_-]{{0,31}}){{0,4}}\\z') {{
    $ServerUrl = $CandidateUrl
  }} else {{
    throw "[错误] RWB_URL 格式不合法: $CandidateUrl"
  }}
}}
$LatestVersion = '{BRIDGE_LATEST_VERSION}'
$DefaultDepsFp = '{BRIDGE_DEPS_FINGERPRINT}'
$NonInteractive = ($env:RWB_YES -eq '1')

Write-Host '======================================================'
Write-Host "  Research Workbench 统一本地客户端安装器 (rwb v$LatestVersion)"
Write-Host '======================================================'

function Find-RwbPython {{
  $candidates = @(@('python'), @('py', '-3'))
  foreach ($cand in $candidates) {{
    try {{
      $exe = $cand[0]
      $extra = if ($cand.Length -gt 1) {{ $cand[1..($cand.Length - 1)] }} else {{ @() }}
      & $exe @extra -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" *> $null
      if ($LASTEXITCODE -eq 0) {{
        return ,$cand
      }}
    }} catch {{
      continue
    }}
  }}
  return $null
}}

$PyCmd = Find-RwbPython
if (-not $PyCmd) {{
  throw '[错误] 未找到可用的 Python 3.10+，请先从 python.org 安装 Python 3.10+ 并勾选 Add to PATH。'
}}

$Token = if ($env:RWB_TOKEN) {{ $env:RWB_TOKEN }} elseif ($env:RWB_BRIDGE_TOKEN) {{ $env:RWB_BRIDGE_TOKEN }} else {{ '' }}
if (-not $Token) {{
  $Token = Read-Host '请输入你在网页「设置 -> 数据源」生成的个人令牌 (rwb_pat_...)'
}}
$Token = $Token.Trim()
if (-not $Token) {{
  throw '[错误] 缺少个人令牌（请设置 $env:RWB_TOKEN 或在交互提示中输入）。'
}}

$PointerFile = Join-Path $env:USERPROFILE '.rwb-home'
if (Test-Path -LiteralPath $PointerFile) {{
  $ptrItem = Get-Item -LiteralPath $PointerFile -Force
  if ($ptrItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {{
    throw "[错误] 检测到不安全的符号链接指针 $PointerFile，已拒绝继续。"
  }}
}}

function Get-RecommendedDir {{
  $defaultDir = Join-Path $env:USERPROFILE '.rwb'
  try {{
    $sysDrive = (Split-Path -Qualifier $defaultDir).TrimEnd(':')
    $sysInfo = Get-PSDrive -Name $sysDrive -ErrorAction SilentlyContinue
    if ($sysInfo -and $sysInfo.Free -lt 5GB) {{
      foreach ($letter in @('D','E','F','G')) {{
        if ($letter -eq $sysDrive) {{ continue }}
        $alt = Get-PSDrive -Name $letter -ErrorAction SilentlyContinue
        if ($alt -and $alt.Free -ge 5GB) {{
          Write-Host "[提示] 系统盘 $sysDrive`: 可用空间不足 5 GB，已自动推荐安装至 $letter`:\\rwb"
          return "$letter`:\\rwb"
        }}
      }}
    }}
  }} catch {{}}
  return $defaultDir
}}

if ($env:RWB_HOME) {{
  $TargetDir = $env:RWB_HOME.Trim()
}} elseif ($env:RWB_HOME_PICK -eq '1') {{
  $PickedDir = ''
  try {{
    Write-Host '[选择] 请在弹出的文件夹窗口中选择安装位置（将在所选目录下创建 rwb 文件夹）...'
    Add-Type -AssemblyName System.Windows.Forms
    $owner = New-Object System.Windows.Forms.Form
    $owner.TopMost = $true
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = '请选择 Research Workbench 安装位置（将在此目录下创建 rwb 文件夹）'
    $dialog.ShowNewFolderButton = $true
    try {{
      if ($dialog.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK -and $dialog.SelectedPath) {{
        $PickedDir = $dialog.SelectedPath.Trim().TrimEnd('\\', '/')
      }}
    }} finally {{
      $dialog.Dispose()
      $owner.Dispose()
    }}
  }} catch {{
    $PickedDir = ''
  }}
  if ($PickedDir) {{
    $leaf = Split-Path -Leaf $PickedDir
    if ($leaf -ieq 'rwb' -or $leaf -ieq '.rwb') {{
      $TargetDir = $PickedDir
    }} elseif ($PickedDir -match '^[A-Za-z]:$') {{
      $TargetDir = "$PickedDir\\rwb"
    }} else {{
      $TargetDir = Join-Path $PickedDir 'rwb'
    }}
    Write-Host "[选择] 已选定安装目录: $TargetDir"
  }} else {{
    $TargetDir = Get-RecommendedDir
    Write-Host "[提示] 未选择目录或当前环境不支持弹窗，已回退至推荐目录: $TargetDir"
  }}
}} elseif ($env:RWB_BRIDGE_HOME) {{
  $TargetDir = $env:RWB_BRIDGE_HOME.Trim()
}} elseif (Test-Path -LiteralPath $PointerFile) {{
  $TargetDir = (Get-Content -LiteralPath $PointerFile -TotalCount 1).Trim()
}} elseif (Test-Path -LiteralPath (Join-Path $env:USERPROFILE '.rwb')) {{
  $TargetDir = Join-Path $env:USERPROFILE '.rwb'
}} elseif (Test-Path -LiteralPath (Join-Path $env:USERPROFILE '.rwb-bridge')) {{
  $TargetDir = Join-Path $env:USERPROFILE '.rwb-bridge'
}} else {{
  $TargetDir = Get-RecommendedDir
}}

if (-not $env:RWB_HOME -and $env:RWB_HOME_PICK -ne '1' -and -not $NonInteractive) {{
  $inputDir = Read-Host "安装目录 [默认: $TargetDir] (回车确认，或输入新路径如 D:\\rwb)"
  if ($inputDir -and $inputDir.Trim()) {{
    $TargetDir = $inputDir.Trim()
  }}
}}

if ($TargetDir -eq '~' -or $TargetDir.StartsWith('~/') -or $TargetDir.StartsWith('~\\')) {{
  $TargetDir = Join-Path $env:USERPROFILE $TargetDir.Substring(1).TrimStart('/', '\\')
}}
if (-not $TargetDir -or $TargetDir -match '[\\r\\n\\x00"&|<>%!^]') {{
  throw "[错误] 安装目录不安全（含非法控制或脚本元字符）: $TargetDir"
}}
$TargetDir = [System.IO.Path]::GetFullPath($TargetDir).TrimEnd('\\', '/')
$UserHomeFull = [System.IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\\', '/')
if ($TargetDir -ieq $UserHomeFull -or $TargetDir -match '^[A-Za-z]:$') {{
  throw "[错误] 安装目录不安全（不能为盘符根目录或用户主目录本身）: $TargetDir"
}}
if (Test-Path -LiteralPath $TargetDir) {{
  $dirItem = Get-Item -LiteralPath $TargetDir -Force
  if ($dirItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {{
    throw "[错误] 安装目录不能是符号链接/重解析点: $TargetDir"
  }}
}}

$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
foreach ($sub in @('', 'bin', 'releases', 'cache', 'connections', 'logs', 'wheelhouse')) {{
  $p = if ($sub) {{ Join-Path $TargetDir $sub }} else {{ $TargetDir }}
  New-Item -ItemType Directory -Force -Path $p | Out-Null
}}

$DefaultHome = [System.IO.Path]::GetFullPath((Join-Path $env:USERPROFILE '.rwb')).TrimEnd('\\', '/')
if ($TargetDir -ine $DefaultHome) {{
  [System.IO.File]::WriteAllText($PointerFile, "$TargetDir`n", $Utf8NoBom)
}} elseif (Test-Path -LiteralPath $PointerFile) {{
  Remove-Item -Force -LiteralPath $PointerFile -ErrorAction SilentlyContinue
}}

$TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("rwb-install-" + [Guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null
try {{
  Write-Host '[下载] 正在校验版本清单并下载客户端引擎...'
  $Headers = @{{ Authorization = "Bearer $Token" }}
  $Manifest = Invoke-RestMethod -Uri "$ServerUrl/api/server/data-bridge/manifest" -Headers $Headers -Method Get
  $TmpScript = Join-Path $TmpDir 'rwb_data_bridge.py'
  Invoke-WebRequest -UseBasicParsing -Uri "$ServerUrl/api/server/data-bridge/script" -Headers $Headers -OutFile $TmpScript
  $ActualHash = (Get-FileHash -LiteralPath $TmpScript -Algorithm SHA256).Hash.ToLowerInvariant()
  $ExpectedHash = [string]$Manifest.script_sha256
  if (-not $ExpectedHash -or $ActualHash -ne $ExpectedHash.ToLowerInvariant()) {{
    throw '[错误] 客户端脚本 SHA-256 完整性校验失败，已中止安装。'
  }}
  $RemoteVer = if ($Manifest.latest_version) {{ [string]$Manifest.latest_version }} else {{ $LatestVersion }}
  if ($RemoteVer -notmatch '^[0-9]+(\\.[0-9]+){{1,2}}$') {{
    throw "[错误] 版本清单中的版本号格式异常: $RemoteVer"
  }}
  $RemoteFp = if ($Manifest.deps_fingerprint) {{ [string]$Manifest.deps_fingerprint }} else {{ $DefaultDepsFp }}

  $SlotDir = Join-Path (Join-Path $TargetDir 'releases') "v$RemoteVer"
  New-Item -ItemType Directory -Force -Path $SlotDir | Out-Null
  $SlotScript = Join-Path $SlotDir 'rwb_data_bridge.py'
  Copy-Item -Force -LiteralPath $TmpScript -Destination $SlotScript
  $CurrentDir = Join-Path $TargetDir 'current'
  New-Item -ItemType Directory -Force -Path $CurrentDir | Out-Null
  Copy-Item -Force -LiteralPath $SlotScript -Destination (Join-Path $CurrentDir 'rwb_data_bridge.py')
  [System.IO.File]::WriteAllText((Join-Path $TargetDir 'current.txt'), "v$RemoteVer`n", $Utf8NoBom)

  $PresetEnv = Join-Path $TmpDir 'preset.env'
  $EnvFile = Join-Path $TargetDir 'config.env'
  $PresetLines = @("RWB_BRIDGE_URL=$ServerUrl", "RWB_BRIDGE_TOKEN=$Token")
  if ($env:RWB_BRIDGE_DEVICE_NAME) {{ $PresetLines += "RWB_BRIDGE_DEVICE_NAME=$($env:RWB_BRIDGE_DEVICE_NAME.Trim())" }}
  if ($env:RWB_BRIDGE_DEVICE_ROLE) {{ $PresetLines += "RWB_BRIDGE_DEVICE_ROLE=$($env:RWB_BRIDGE_DEVICE_ROLE.Trim())" }}
  [System.IO.File]::WriteAllText($PresetEnv, ($PresetLines -join "`r`n") + "`r`n", $Utf8NoBom)
  $PyExe = $PyCmd[0]
  $PyPrefix = if ($PyCmd.Length -gt 1) {{ $PyCmd[1..($PyCmd.Length - 1)] }} else {{ @() }}
  & $PyExe @PyPrefix (Join-Path $CurrentDir 'rwb_data_bridge.py') --merge-preset-env $PresetEnv $EnvFile | Out-Null
  if ($LASTEXITCODE -ne 0) {{ throw '[错误] 写入本机配置文件失败。' }}

  $VenvDir = Join-Path $TargetDir 'venv'
  $VenvPy = Join-Path $VenvDir 'Scripts\\python.exe'
  if (-not (Test-Path -LiteralPath $VenvPy)) {{
    Write-Host '[初始化] 创建独立虚拟环境（保留本机 WindPy）...'
    & $PyExe @PyPrefix -m venv --system-site-packages $VenvDir
    if ($LASTEXITCODE -ne 0) {{ throw '[错误] 创建虚拟环境失败。' }}
  }}

  $FpFile = Join-Path $VenvDir '.deps-fingerprint'
  $CurFp = if (Test-Path -LiteralPath $FpFile) {{ (Get-Content -LiteralPath $FpFile -TotalCount 1).Trim() }} else {{ '' }}
  if ($CurFp -ne $RemoteFp) {{
    Write-Host '[依赖] 安装/增量更新依赖包（镜像自动回退）...'
    $Wheelhouse = Join-Path $TargetDir 'wheelhouse'
    $Mirrors = @('{m1}', '{m2}', '{m3}')
    $ReqPkgs = @({req_pkgs})
    $OptPkgs = @({opt_pkgs})
    $reqOk = $false
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {{
      foreach ($m in $Mirrors) {{
        & $VenvPy -m pip install -q --timeout 15 --cache-dir $Wheelhouse -i $m @ReqPkgs
        if ($LASTEXITCODE -eq 0) {{ $reqOk = $true; break }}
      }}
    }} finally {{
      $ErrorActionPreference = $prevEap
    }}
    if (-not $reqOk) {{ throw '[错误] 核心依赖安装失败，请检查网络连接。' }}
    $CjpySha = if ($Manifest.cjpy_wheel_sha256) {{ ([string]$Manifest.cjpy_wheel_sha256).Trim().ToLowerInvariant() }} else {{ '' }}
    if ($CjpySha) {{
      $CjpyWhl = Join-Path $TmpDir '{BRIDGE_CJPY_WHEEL_FILENAME}'
      try {{
        Invoke-WebRequest -UseBasicParsing -Uri "$ServerUrl/api/server/data-bridge/cjpy.whl" -Headers $Headers -OutFile $CjpyWhl
        $ActualCjpy = (Get-FileHash -LiteralPath $CjpyWhl -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($ActualCjpy -eq $CjpySha) {{
          $prevEap = $ErrorActionPreference
          $ErrorActionPreference = 'Continue'
          try {{
            & $VenvPy -m pip install -q --no-index --no-deps $CjpyWhl
          }} finally {{
            $ErrorActionPreference = $prevEap
          }}
        }} else {{
          Write-Host '[提示] 天软组件完整性校验未通过，已跳过安装。'
        }}
      }} catch {{
        Write-Host '[提示] 天软组件自动安装未完成，不影响核心连接。'
      }}
    }}
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {{
      foreach ($m in $Mirrors) {{
        & $VenvPy -m pip install -q --timeout 15 --cache-dir $Wheelhouse -i $m @OptPkgs
        if ($LASTEXITCODE -eq 0) {{ break }}
      }}
    }} finally {{
      $ErrorActionPreference = $prevEap
    }}
    [System.IO.File]::WriteAllText($FpFile, "$RemoteFp`n", $Utf8NoBom)
  }}

  $BinDir = Join-Path $TargetDir 'bin'
  $CmdBody = "@echo off`r`nchcp 65001 >nul`r`nREM RWB-BRIDGE-SHIM`r`nset `"RWB_HOME=$TargetDir`"`r`n`"$VenvPy`" `"$TargetDir\\current\\rwb_data_bridge.py`" %*`r`n"
  [System.IO.File]::WriteAllText((Join-Path $BinDir 'rwb-bridge.cmd'), $CmdBody, $Utf8NoBom)
  $existingRwb = Get-Command rwb -ErrorAction SilentlyContinue
  $CliCmd = 'rwb'
  if ($existingRwb -and $existingRwb.Source -and ($existingRwb.Source -ne (Join-Path $BinDir 'rwb.cmd'))) {{
    $existingContent = try {{ Get-Content -LiteralPath $existingRwb.Source -TotalCount 4 -ErrorAction SilentlyContinue | Out-String }} catch {{ '' }}
    if ($existingContent -notmatch 'RWB-BRIDGE-SHIM') {{
      Write-Host "[提示] 检测到本机已存在其他 rwb 命令 ($($existingRwb.Source))，已自动避让并注册 rwb-bridge。"
      $CliCmd = 'rwb-bridge'
    }} else {{
      [System.IO.File]::WriteAllText((Join-Path $BinDir 'rwb.cmd'), $CmdBody, $Utf8NoBom)
    }}
  }} else {{
    [System.IO.File]::WriteAllText((Join-Path $BinDir 'rwb.cmd'), $CmdBody, $Utf8NoBom)
  }}

  $UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
  $PathParts = if ($UserPath) {{ $UserPath -split ';' | Where-Object {{ $_ }} }} else {{ @() }}
  if ($PathParts -notcontains $BinDir) {{
    [Environment]::SetEnvironmentVariable('Path', (($PathParts + $BinDir) -join ';'), 'User')
  }}
  if (($env:Path -split ';') -notcontains $BinDir) {{
    $env:Path = "$BinDir;$env:Path"
  }}

  $EnableAutostart = $true
  if ($env:RWB_AUTOSTART -eq '0') {{
    $EnableAutostart = $false
  }} elseif (-not $NonInteractive) {{
    $ans = Read-Host '是否开启开机静默自启？[Y/n]'
    if ($ans -match '^(n|no)$') {{ $EnableAutostart = $false }}
  }}
  $env:RWB_HOME = $TargetDir
  if ($EnableAutostart) {{
    & $VenvPy (Join-Path $CurrentDir 'rwb_data_bridge.py') --install-autostart | Out-Null
    Write-Host '[自启] 已开启开机静默自启。'
  }}

  Write-Host '[启动] 正在启动本机数据桥并校验首连...'
  & $VenvPy (Join-Path $CurrentDir 'rwb_data_bridge.py') start
  & $VenvPy (Join-Path $CurrentDir 'rwb_data_bridge.py') doctor
  Write-Host ''
  Write-Host '[完成] Research Workbench 本地客户端已就绪！'
  Write-Host "       常用命令: $CliCmd status | $CliCmd update | $CliCmd doctor | $CliCmd config | $CliCmd uninstall"
}} finally {{
  Remove-Item -Recurse -Force -LiteralPath $TmpDir -ErrorAction SilentlyContinue
}}
"""


def build_update_scripts(mac_py_probe: str) -> tuple[bytes, bytes]:
    """Build fallback update-macos.command and update-windows.bat for the starter ZIP."""
    mac_update = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        f"{mac_py_probe}"
        'if command -v rwb >/dev/null 2>&1 && grep -q "RWB-BRIDGE-SHIM" "$(command -v rwb)" 2>/dev/null; then\n'
        "  exec rwb update\n"
        "fi\n"
        "if command -v rwb-bridge >/dev/null 2>&1; then\n"
        "  exec rwb-bridge update\n"
        "fi\n"
        'RWB_PTR=""\n'
        'if [ -f "$HOME/.rwb-home" ] && [ ! -L "$HOME/.rwb-home" ]; then\n'
        '  RWB_PTR="$(head -n 1 "$HOME/.rwb-home" | tr -d \'\\r\\n\')"\n'
        "fi\n"
        'PY_BIN=""\n'
        'if [ -n "$RWB_PTR" ] && [ -x "$RWB_PTR/venv/bin/python" ]; then\n'
        '  PY_BIN="$RWB_PTR/venv/bin/python"\n'
        'elif [ -x "$HOME/.rwb/venv/bin/python" ]; then\n'
        '  PY_BIN="$HOME/.rwb/venv/bin/python"\n'
        'elif [ -x "$HOME/.rwb-bridge/venv/bin/python" ]; then\n'
        '  PY_BIN="$HOME/.rwb-bridge/venv/bin/python"\n'
        "else\n"
        '  PY_BIN="$(find_rwb_python || true)"\n'
        "fi\n"
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到可用的 Python 3.10+，无法执行更新。"\n'
        "  exit 1\n"
        "fi\n"
        '"$PY_BIN" "$(pwd)/rwb_data_bridge.py" update\n'
    ).encode()

    win_update = (
        b"@echo off\r\n"
        b"chcp 65001 >nul\r\n"
        b"setlocal\r\n"
        b'cd /d "%~dp0"\r\n'
        b'set "PY_BIN="\r\n'
        b'if exist "%USERPROFILE%\\.rwb-home" (\r\n'
        b'  set /p RWB_PTR=<"%USERPROFILE%\\.rwb-home"\r\n'
        b")\r\n"
        b'if defined RWB_PTR if exist "%RWB_PTR%\\venv\\Scripts\\python.exe" (\r\n'
        b'  set "PY_BIN=%RWB_PTR%\\venv\\Scripts\\python.exe"\r\n'
        b"  goto run_update\r\n"
        b")\r\n"
        b'set "PY_BIN=%USERPROFILE%\\.rwb\\venv\\Scripts\\python.exe"\r\n'
        b'if exist "%PY_BIN%" goto run_update\r\n'
        b'set "PY_BIN=%USERPROFILE%\\.rwb-bridge\\venv\\Scripts\\python.exe"\r\n'
        b'if exist "%PY_BIN%" goto run_update\r\n'
        b'python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1\r\n'
        b"if not errorlevel 1 (\r\n"
        b'  set "PY_BIN=python"\r\n'
        b"  goto run_update\r\n"
        b")\r\n"
        b'set "PY_BIN=py -3"\r\n'
        b":run_update\r\n"
        b'if "%PY_BIN%"=="py -3" (\r\n'
        b'  py -3 "%~dp0rwb_data_bridge.py" update\r\n'
        b") else (\r\n"
        b'  "%PY_BIN%" "%~dp0rwb_data_bridge.py" update\r\n'
        b")\r\n"
        b"pause\r\n"
    )
    return mac_update, win_update
