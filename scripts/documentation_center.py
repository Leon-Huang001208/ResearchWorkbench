"""Render the curated documentation center without browser-side network access."""

from __future__ import annotations

import ast
import base64
import html
import json
import posixpath
import re
import subprocess
import sys
import zlib
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from documentation_markdown import render
from documentation_markdown import slug as heading_slug

CSS = """
:root{color-scheme:light dark;--bg:#fff;--panel:#f6f7f8;--fg:#20252b;--muted:#606b77;--line:#dfe4e9;--link:#0969a0;--active:#e8f2f8;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Segoe UI",sans-serif}
@media(prefers-color-scheme:dark){:root{--bg:#171a1e;--panel:#20252b;--fg:#e6ebef;--muted:#a7b1bd;--line:#343c46;--link:#78bce5;--active:#243b4c}}
:root[data-theme=light]{color-scheme:light;--bg:#fff;--panel:#f6f7f8;--fg:#20252b;--muted:#606b77;--line:#dfe4e9;--link:#0969a0;--active:#e8f2f8}
:root[data-theme=dark]{color-scheme:dark;--bg:#171a1e;--panel:#20252b;--fg:#e6ebef;--muted:#a7b1bd;--line:#343c46;--link:#78bce5;--active:#243b4c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font-size:16px;line-height:1.75}a{color:var(--link);text-underline-offset:3px}button,input,select{font:inherit}button,select{color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:5px;padding:5px 9px}a:focus-visible,input:focus-visible,button:focus-visible,select:focus-visible{outline:2px solid var(--link);outline-offset:3px}
.top{min-height:68px;position:sticky;top:0;z-index:10;background:var(--bg);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:22px;padding:12px 28px}.brand{font-size:17px;font-weight:650;display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--fg);white-space:nowrap}.brand img{width:23px;height:26px;object-fit:contain}@media(prefers-color-scheme:dark){.brand img{filter:brightness(0) invert(1)}}:root[data-theme=dark] .brand img{filter:brightness(0) invert(1)}:root[data-theme=light] .brand img{filter:none}
.version{font-size:12px;color:var(--muted)}.search-box{position:relative;max-width:520px;flex:1;margin-left:auto}.search-box input{width:100%;padding:8px 11px;background:var(--panel);border:1px solid var(--line);border-radius:5px;color:var(--fg);font-size:14px}.search-results{position:absolute;top:100%;right:0;left:0;max-height:65vh;overflow:auto;background:var(--bg);border:1px solid var(--line);padding:8px;box-shadow:0 12px 24px #0002}.search-results:empty{display:none}.search-results a{display:block;padding:9px;text-decoration:none;border-radius:3px;font-size:14px}.search-results a:hover{background:var(--panel)}.search-results small{display:block;color:var(--muted);font-size:12px}.search-results p{padding:8px;font-size:14px}
.layout{display:grid;grid-template-columns:248px minmax(0,820px) 200px;gap:38px;max-width:1440px;margin:auto;padding:0 28px}.sidebar{position:sticky;top:88px;height:calc(100vh - 100px);overflow:auto;padding:24px 10px 36px 0;font-size:14px}.sidebar details{margin:0 0 14px}.sidebar summary{cursor:pointer;font-weight:600;padding:5px 0}.sidebar a{display:block;text-decoration:none;color:var(--muted);padding:5px 10px;margin-top:2px;border-left:2px solid transparent}.sidebar a[aria-current=page]{background:var(--active);border-color:var(--link);color:var(--fg)}.sidebar .home{padding-left:0;margin-bottom:20px;color:var(--fg)}
main{min-width:0;padding:30px 0 80px}.crumbs{font-size:13px;color:var(--muted);margin:0 0 22px}.crumbs a{text-decoration:none}h1{font-size:34px;line-height:1.3;letter-spacing:-.02em;font-weight:650;margin:0 0 15px}h2{font-size:23px;line-height:1.4;margin:40px 0 14px;padding-top:18px;border-top:1px solid var(--line)}h3{font-size:18px;line-height:1.45;margin:25px 0 10px}h2,h3,[id]{scroll-margin-top:108px}p{margin:12px 0}ul,ol{padding-left:24px}li{margin:7px 0}code{font:13px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace;background:var(--panel);border-radius:3px;padding:2px 4px;overflow-wrap:anywhere}pre{padding:16px;background:var(--panel);border:1px solid var(--line);border-radius:5px;overflow:auto;max-width:100%}pre code{padding:0;white-space:pre;overflow-wrap:normal}blockquote{margin:20px 0;padding:8px 18px;border-left:3px solid var(--link);background:var(--panel);font-size:14px}.tw{max-width:100%;overflow:auto;border:1px solid var(--line);border-radius:5px;margin:18px 0}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:9px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line);overflow-wrap:anywhere}th{background:var(--panel);font-weight:600}td code{white-space:normal;word-break:break-word}sub{display:block;color:var(--muted);font-size:12px}.verb{font:600 11px ui-monospace,monospace;color:var(--link);display:inline-block;min-width:48px}.ep-path{font-size:14px}.ep{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.intro{font-size:18px;max-width:650px;color:var(--muted);margin-bottom:28px}.starts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px;margin:30px 0 42px}.starts a{text-decoration:none;border-top:3px solid var(--link);padding-top:13px;color:var(--fg);font-weight:600}.starts small{font-size:13px;font-weight:400;color:var(--muted);display:block;margin-top:7px}.home-groups{display:grid;grid-template-columns:1fr 1fr;gap:12px 32px}.home-groups h2{font-size:20px}.home-groups ul{list-style:none;padding:0}.home-groups li{margin:16px 0}.home-groups a{font-weight:500;text-decoration:none}.home-groups small{display:block;font-size:13px;line-height:1.6;color:var(--muted)}.topics{display:grid;grid-template-columns:1fr 1fr 1fr;gap:25px;margin:28px 0}.topics a{text-decoration:none;font-weight:600}.topics p{font-size:14px;color:var(--muted);margin-top:5px}
.page-toc{position:sticky;top:100px;align-self:start;max-height:calc(100vh - 120px);overflow:auto;margin-top:37px;font-size:12px;border-left:1px solid var(--line);padding-left:16px}.page-toc strong{display:block;margin-bottom:10px;font-weight:600}.page-toc a{display:block;color:var(--muted);text-decoration:none;margin:8px 0;overflow-wrap:anywhere}.pager{display:flex;justify-content:space-between;gap:24px;border-top:1px solid var(--line);margin-top:48px;padding-top:20px;font-size:14px}.pager small{display:block;color:var(--muted)}.footer{font-size:12px;color:var(--muted);margin-top:35px}.menu{display:none}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}.skip{position:absolute;left:-9999px}.skip:focus{left:15px;top:10px;background:var(--bg);z-index:30}
@media(max-width:1200px){.layout{grid-template-columns:220px minmax(0,1fr);gap:28px}.page-toc{display:none}.version{display:none}}@media(max-width:760px){.top{gap:10px;padding:10px 16px;flex-wrap:wrap}.brand{font-size:16px}.menu{display:block}.search-box{order:4;flex-basis:100%;max-width:none}.top select{margin-left:auto}.layout{display:block;padding:0 20px}.sidebar{display:none;position:fixed;top:112px;left:0;bottom:0;width:280px;height:auto;background:var(--bg);border-right:1px solid var(--line);padding:20px;z-index:9}.sidebar.open{display:block}main{padding-top:22px}h1{font-size:29px}h2{font-size:21px}.starts,.home-groups,.topics{grid-template-columns:1fr}.starts{gap:20px}.topics{gap:12px}.pager{font-size:13px}.search-results{max-height:55vh}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
.search-results a{overflow-wrap:anywhere}
.nw,.nw code{white-space:nowrap;overflow-wrap:normal}
.top{min-height:54px;padding:8px 28px;gap:20px}.top-links{display:flex;gap:24px;margin-left:auto;font-size:14px}.top-links a{text-decoration:none;color:var(--muted)}
.layout{max-width:1540px;padding:0;grid-template-columns:260px minmax(0,1fr) 220px;gap:0}
.sidebar{top:54px;height:calc(100vh - 54px);padding:24px 20px 32px;background:var(--panel);border-right:1px solid var(--line)}
.search-box{margin:0 0 24px;max-width:none}.search-box input{background:var(--bg);font-size:13px;padding:8px}.search-results{z-index:20;position:relative;margin-top:6px;max-height:45vh;box-shadow:none}
.sidebar .home{margin-bottom:14px}.sidebar details{margin-bottom:16px}.sidebar summary{font-size:13px;color:var(--fg)}.sidebar a{font-size:13px;padding:4px 10px;line-height:1.55}.theme-control{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;color:var(--muted);margin-bottom:14px}.theme-control select{font-size:12px;padding:4px}
main{padding:30px 44px 64px}.crumbs{margin-bottom:18px;font-size:12px}h1{font-size:30px;line-height:1.3;margin-bottom:24px}h2{font-size:22px;margin:32px 0 12px;padding:0;border:0}h3{margin-top:24px}body{font-size:15px;line-height:1.7}p{margin:12px 0}li{margin:5px 0}pre{border-radius:2px;padding:14px}table{font-size:13px}.tw{border-radius:0}th,td{padding:8px 10px}.page-toc{top:80px;max-height:calc(100vh - 100px);margin:28px 20px 0 0;font-size:12px;padding-left:18px}.page-toc a{line-height:1.5}.page-toc a.current{color:var(--link);font-weight:600}.page-toc a.toc-sub{padding-left:12px}.footer{line-height:1.6}.pager{margin-top:40px}.home-groups h2{font-size:20px}
@media(min-width:1101px) and (max-width:1200px){.layout{grid-template-columns:230px minmax(0,1fr) 180px}.page-toc{display:block}main{padding-left:30px;padding-right:30px}}
@media(max-width:1100px){.layout{grid-template-columns:240px minmax(0,1fr)}.page-toc{display:none}.top-links{gap:16px}main{padding:28px 32px 60px}}
@media(max-width:760px){.top{min-height:54px;flex-wrap:nowrap;padding:8px 16px}.top-links{display:none}.layout{display:block}.sidebar{top:54px;height:calc(100vh - 54px);width:290px;padding:22px 20px}.search-box{margin:0 0 20px}.search-results{max-height:40vh}.brand{font-size:15px}main{padding:24px 20px 48px}h1{font-size:26px}h2{font-size:21px}.menu{margin-left:auto;order:3}.version{display:inline;font-size:11px}.starts{margin-top:22px}.page-toc{display:none}}
"""

THEME_SCRIPT = """
const themeMedia=matchMedia('(prefers-color-scheme: dark)');
let themePreference=new URLSearchParams(location.search).get('theme');
if(!['light','dark','auto'].includes(themePreference))themePreference='auto';
function applyTheme(){document.documentElement.dataset.theme=themePreference==='auto'?(themeMedia.matches?'dark':'light'):themePreference;}
applyTheme();
themeMedia.addEventListener('change',()=>{if(themePreference==='auto')applyTheme();});
"""

# Reference layout: global navigation, a section tree, and a quiet article column.
CSS += """
:root{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Helvetica Neue",Arial,"PingFang SC",sans-serif}
body{font-size:16px;line-height:1.65}.top{min-height:80px;padding:16px 32px;gap:24px;box-shadow:0 2px 4px #0000000b}.brand{font-size:18px;font-weight:600}.version{display:block;border:1px solid var(--line);padding:4px 8px;border-radius:3px;color:var(--link);font-size:13px;text-decoration:none;white-space:nowrap}.top-links{margin:0;gap:20px;flex:1;align-items:center}.top-links a{font-size:14px;white-space:nowrap}.search-box{position:relative;flex:0 1 240px;margin:0}.search-box input{font-size:14px;padding:7px 10px}.search-results{position:absolute;top:100%;left:0;right:0;min-width:270px;max-height:65vh;box-shadow:0 6px 16px #0002}.theme-control{margin:0}.theme-control label{display:none}.theme-control select{font-size:12px;padding:6px;max-width:110px}
:root[data-theme=dark] .brand img{filter:brightness(0) invert(1)}
.layout{max-width:none;margin:0;grid-template-columns:260px minmax(0,1fr) 220px}.sidebar{background:var(--panel);border-right:1px solid var(--line);top:80px;height:calc(100vh - 80px);padding:20px 14px 32px 18px;overflow-y:auto;overflow-x:hidden;scrollbar-gutter:stable}.sidebar summary{font-size:13px;font-weight:600;color:var(--muted);letter-spacing:.02em;list-style:none}.sidebar summary::-webkit-details-marker{display:none}.sidebar a{font-size:14px;line-height:1.65;padding:5px 10px}.sidebar .nav-child{padding-left:16px;font-size:13px}.sidebar .nav-branch{margin:2px 0}.sidebar .nav-branch>summary{display:flex;align-items:center;gap:4px;padding:0;font-weight:400;color:var(--fg);cursor:pointer;border-radius:3px}.sidebar .nav-branch>summary a{flex:1;min-width:0;margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sidebar .nav-branch>summary .chev{flex:0 0 24px;width:24px;height:24px;display:inline-flex;align-items:center;justify-content:center;color:var(--muted);border-radius:3px;transition:transform .16s ease,color .16s ease;user-select:none}.sidebar .nav-branch>summary .chev:hover{color:var(--fg)}.sidebar .nav-branch[open]>summary .chev{transform:rotate(180deg)}.sidebar .nav-children{margin:2px 0 6px 6px;border-left:1px solid var(--line);padding-left:4px}.sidebar .nav-children .nav-branch>summary a{padding-left:10px;font-size:13px}.sidebar .nav-children .nav-children .nav-child{padding-left:14px;font-size:12.5px}main{padding:28px 44px 72px;max-width:1240px}.ds-page main{max-width:1360px}td code{white-space:normal;overflow-wrap:anywhere;word-break:break-word}h1{font-size:38px;font-weight:550;line-height:1.2;margin:0 0 26px}h2{font-size:26px;font-weight:600;margin:38px 0 16px;padding-top:16px;border-top:1px solid var(--line)}h3{font-size:20px;margin:28px 0 10px}.crumbs{font-size:13px;margin-bottom:24px}.page-toc{top:104px;margin:24px 24px 0 0;padding-left:16px;font-size:13px;max-height:calc(100vh - 125px)}.page-toc strong{font-weight:500}.page-toc a{line-height:1.55}.home-page .layout{max-width:1184px;margin:auto;grid-template-columns:minmax(0,1fr) 180px;gap:32px}.home-page .sidebar{display:none}.home-page main{padding:34px 0 72px;max-width:none}.home-page .crumbs{display:none}.home-page h1{font-size:40px;font-weight:500;margin-bottom:20px}.home-page .catalogue{padding:0;list-style:none;margin-top:24px}.catalogue>li{margin:22px 0}.catalogue>li>a{font-weight:600}.catalogue ul{list-style:none;padding-left:24px;margin:8px 0}.catalogue li li{margin:6px 0}.catalogue a{text-decoration:underline}.catalogue li p{margin:0;color:var(--muted);font-size:14px}.design-banner{border-left:3px solid var(--link);padding:10px 16px;background:var(--panel)}
@media(min-width:1600px){.home-page .layout{max-width:1280px}}
@media(max-width:1200px){.top{gap:14px;padding:14px 24px}.top-links{gap:12px}.top-links a{font-size:13px}.search-box{flex-basis:190px}.layout{grid-template-columns:220px minmax(0,1fr)}.page-toc{display:none}.home-page .layout{display:block;max-width:980px}.home-page main{padding:30px 32px}}
@media(max-width:960px){.top-links{display:none}.search-box{margin-left:auto;flex-basis:260px}}
@media(max-width:760px){.top{min-height:110px;flex-wrap:wrap;padding:12px 16px;gap:12px}.version{font-size:11px}.menu{margin:0 0 0 auto;order:2}.theme-control{order:3}.search-box{flex-basis:100%;order:4;max-width:none;margin:0}.search-results{min-width:0}.layout{display:block}.sidebar,.home-page .sidebar{top:110px;height:calc(100vh - 110px);padding:20px;display:none}.sidebar.open,.home-page .sidebar.open{display:block}.home-page main,main{padding:24px 20px 48px}.home-page .layout{margin:0}.home-page h1,h1{font-size:30px}h2{font-size:23px}.brand{font-size:15px}.theme-control select{max-width:96px}.brand img{width:21px}.home-page .catalogue{margin-top:22px}}
.catalogue h2{font-size:18px;margin:20px 0 10px}.catalogue li{line-height:1.7}h2 code,h3 code{font-size:inherit;background:none;padding:0}h2,h3,[id]{scroll-margin-top:104px}
@media(max-width:760px){.version{display:none}h2,h3,[id]{scroll-margin-top:128px}}
.mcp-domain-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px;margin:20px 0 28px}.mcp-domain-card{display:block;padding:14px 16px;border:1px solid var(--line);border-radius:6px;background:var(--panel);text-decoration:none;color:var(--fg)}.mcp-domain-card:hover{border-color:var(--link)}.mcp-domain-card strong{display:block;font-size:15px;margin-bottom:4px;color:var(--link)}.mcp-domain-card small{display:block;font-size:12.5px;color:var(--muted);line-height:1.5}.mcp-meta-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 18px;font-size:13px;color:var(--muted)}.mcp-meta-bar a{text-decoration:none;border:1px solid var(--line);border-radius:4px;padding:2px 8px;background:var(--panel)}.mcp-badge,.skill-badge{display:inline-block;font:600 11px/1.4 ui-monospace,monospace;padding:2px 8px;border-radius:3px;border:1px solid var(--line);background:var(--panel);color:var(--muted);white-space:nowrap}.mcp-badge--live{color:#1a7f37;border-color:#1a7f3755;background:#1a7f3712}.mcp-badge--adapter{color:var(--link);border-color:#0969a055;background:var(--active)}.mcp-badge--cred{color:#9a6700;border-color:#9a670055;background:#9a670012}.mcp-badge--planned{color:#6e7781;border-color:var(--line);background:var(--panel)}@media(prefers-color-scheme:dark){.mcp-badge--live{color:#56d364}.mcp-badge--cred{color:#e3b341}.mcp-badge--planned{color:#9aa4b0}}:root[data-theme=dark] .mcp-badge--live{color:#56d364}:root[data-theme=dark] .mcp-badge--cred{color:#e3b341}:root[data-theme=dark] .mcp-badge--planned{color:#9aa4b0}
"""

# Global section menus sit above the section-specific sidebar and article TOC.
CSS += """
.top{min-height:64px;padding:8px 28px;gap:18px;background:var(--panel)}
.top-links{flex:1;display:flex;gap:4px;min-width:0}
.top-links details{position:relative}
.top-links summary{list-style:none;display:flex;align-items:center;gap:7px;cursor:pointer;color:var(--muted);font-size:14px;white-space:nowrap;padding:8px 9px;border-radius:4px}
.top-links summary::-webkit-details-marker{display:none}
.top-links summary::after{content:"";width:6px;height:6px;border:solid currentColor;border-width:0 1px 1px 0;rotate:45deg;margin-top:-3px}
.top-links details[open]>summary::after{rotate:225deg;margin-top:3px}
.top-links details[open]>summary,.top-links summary:hover,.top-tools a:hover{background:var(--active);color:var(--fg)}
.top-links .current-section>summary{color:var(--link);box-shadow:inset 0 -2px var(--link)}
.top-links summary:focus-visible{outline:2px solid var(--link);outline-offset:2px}
.section-links{position:absolute;z-index:15;inset:calc(100% + 9px) auto auto 0;width:max-content;min-width:210px;max-width:340px;max-height:min(55vh,420px);overflow:auto;padding:6px;margin:0;list-style:none;background:var(--panel);border:1px solid var(--line);border-radius:6px;box-shadow:0 8px 24px #0003}
.section-links li{margin:0}
.section-links a{display:block;padding:7px 10px;white-space:normal;border-radius:3px}
.section-links a:hover,.section-links a[aria-current=page]{color:var(--link);background:var(--active)}
.top-tools{display:flex;align-items:center;gap:6px;white-space:nowrap}
.top-tools a{font-size:13px;color:var(--muted);text-decoration:none;border-radius:4px;padding:7px 8px}
.top-tools .return-web{border:1px solid var(--line);color:var(--fg)}
.top-tools a[aria-current=page]{color:var(--link)}
.sections-toggle{display:none}
.sidebar,.home-page .sidebar{top:var(--doc-header-height,64px);height:calc(100dvh - var(--doc-header-height,64px))}
.page-toc{top:calc(var(--doc-header-height,64px) + 24px)}
h2,h3,[id]{scroll-margin-top:calc(var(--doc-header-height,64px) + 22px)}
@media(max-width:1260px){.top{gap:10px;padding-inline:18px}.top-links summary{font-size:13px;padding-inline:7px}.search-box{flex-basis:180px}}
@media(max-width:1080px){
 .sections-toggle{display:block;white-space:nowrap}
 .top-links{display:none;position:absolute;inset:100% 12px auto auto;width:min(340px,calc(100vw - 24px));max-height:min(65vh,480px);overflow:auto;padding:6px;background:var(--panel);border:1px solid var(--line);border-radius:0 0 6px 6px;box-shadow:0 8px 24px #0003}
 .top-links.open{display:block}.top-links summary{justify-content:space-between}
 .section-links{position:static;width:auto;max-width:none;min-width:0;padding:3px 6px;max-height:none;border:0;box-shadow:none}
 .search-box{margin-left:auto;min-width:100px}
}
@media(max-width:760px){
 .top{min-height:0;padding:8px 12px;gap:8px}
 .top .brand{order:0;margin-right:auto}
 .top .menu{margin:0;order:1}
 .sections-toggle{order:2}
 .top .theme-control{order:3}
 .top-tools{order:4;gap:3px}
 .top-tools a{padding:5px 6px}
 .top .search-box{order:5;flex:1 1 100px;margin:0}
 .top .theme-control select{max-width:78px}
 .sidebar,.home-page .sidebar{width:min(290px,100vw)}
 .search-box input{padding:6px 7px}
}
.ds-lead{background:var(--panel);border:1px solid var(--line);border-left:3px solid var(--link);border-radius:6px;padding:12px 16px;margin:0 0 18px;font-size:14px}
.ds-lead p{margin:4px 0}
.ds-toolbar{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:20px 0 24px;display:flex;flex-direction:column;gap:12px}
.ds-filter-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.ds-filter-label{font-size:12px;font-weight:600;color:var(--muted);min-width:48px}
.ds-chips{display:flex;flex-wrap:wrap;gap:6px;flex:1}
.ds-chip{cursor:pointer;font-size:12.5px;line-height:1.4;padding:4px 10px;border-radius:999px;border:1px solid var(--line);background:var(--bg);color:var(--fg);transition:border-color .15s ease,background .15s ease}
.ds-chip:hover{border-color:var(--link)}
.ds-chip[aria-pressed=true]{background:var(--link);border-color:var(--link);color:#fff;font-weight:600}
.ds-chip small{opacity:.8;margin-left:4px;font-size:11px}
.ds-search-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.ds-search-input{flex:1;min-width:220px;padding:7px 11px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);font-size:14px}
.ds-count{font-size:13px;color:var(--muted);white-space:nowrap}
.ds-reset{cursor:pointer;font-size:12.5px;padding:6px 10px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--muted)}
.ds-reset:hover{color:var(--fg);border-color:var(--link)}
.ds-cat-group{margin:20px 0 26px}
.ds-cat-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:0 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
.ds-cat-head h3{margin:0;font-size:18px}
.ds-cat-head span{font-size:12.5px;color:var(--muted)}
.ds-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:14px}
.ds-card{display:flex;flex-direction:column;gap:8px;padding:14px 16px;border:1px solid var(--line);border-radius:8px;background:var(--bg);transition:border-color .15s ease}
.ds-card:hover{border-color:var(--link)}
.ds-card[hidden],.ds-cat-group[hidden],.ds-empty[hidden]{display:none}
.ds-card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}
.ds-card-name{font-size:15.5px;font-weight:650;line-height:1.4;color:var(--fg);margin:0}
.ds-badge{flex:0 0 auto;font-size:11.5px;font-weight:600;line-height:1.35;padding:2px 8px;border-radius:999px;border:1px solid var(--line);white-space:nowrap}
.ds-badge--ready{color:#1a7f37;border-color:#1a7f3755;background:#1a7f3714}
.ds-badge--cred{color:#9a6700;border-color:#9a670055;background:#9a670014}
.ds-badge--client{color:#0969a0;border-color:#0969a055;background:#0969a014}
.ds-badge--limited{color:#b35900;border-color:#b3590055;background:#b3590014}
.ds-badge--legacy{color:var(--muted);border-color:var(--line);background:var(--panel)}
@media(prefers-color-scheme:dark){.ds-badge--ready{color:#56d364}.ds-badge--cred{color:#e3b341}.ds-badge--client{color:#78bce5}.ds-badge--limited{color:#f0a150}}
:root[data-theme=dark] .ds-badge--ready{color:#56d364}:root[data-theme=dark] .ds-badge--cred{color:#e3b341}:root[data-theme=dark] .ds-badge--client{color:#78bce5}:root[data-theme=dark] .ds-badge--limited{color:#f0a150}
.ds-card-meta{display:flex;flex-wrap:wrap;gap:6px;font-size:12px;color:var(--muted)}
.ds-cat-tag{display:inline-block;padding:1px 7px;border-radius:4px;background:var(--panel);border:1px solid var(--line)}
.ds-field{margin:0;font-size:13.5px;line-height:1.6}
.ds-field strong{color:var(--muted);font-weight:600;margin-right:4px}
.ds-details{margin-top:auto;padding-top:6px;border-top:1px dashed var(--line);font-size:12.5px;color:var(--muted)}
.ds-details summary{cursor:pointer;font-weight:500;color:var(--link);user-select:none}
.ds-details p{margin:6px 0 0;line-height:1.55;overflow-wrap:anywhere}
.ds-legacy-group{border:1px solid var(--line);border-radius:8px;background:var(--panel);padding:12px 16px;margin:16px 0 28px}
.ds-legacy-group>summary{cursor:pointer;font-weight:600;font-size:15px;color:var(--fg)}
.ds-legacy-group .ds-cat-group{margin-top:14px;margin-bottom:4px}
.ds-empty{padding:24px;text-align:center;border:1px dashed var(--line);border-radius:8px;color:var(--muted);margin:16px 0}
@media(max-width:900px){.ds-grid{grid-template-columns:1fr}}
"""

SCRIPT = """
const themeSelect=document.getElementById('theme');
themeSelect.value=themePreference;
function themedHref(href){
 const url=new URL(href,location.href);
 if(url.origin===new URL(location.href).origin&&url.pathname.startsWith(location.pathname.slice(0,location.pathname.lastIndexOf('/')+1))&&url.pathname.endsWith('.html')){
  url.searchParams.set('theme',themePreference);return url.pathname+url.search+url.hash;
 }
 return href;
}
function themeLinks(){document.querySelectorAll('a[href]').forEach(link=>{const href=link.getAttribute('href');if(!href.startsWith('#'))link.setAttribute('href',themedHref(href));});}
themeLinks();
const currentNav=document.querySelector('.sidebar a[aria-current="page"]');
if(currentNav&&matchMedia('(min-width:761px)').matches){const panel=document.getElementById('doc-sidebar'),item=currentNav.getBoundingClientRect(),bounds=panel.getBoundingClientRect();if(item.bottom>bounds.bottom-24)panel.scrollTop+=item.top-bounds.top-60;}
themeSelect.addEventListener('change',()=>{
 themePreference=themeSelect.value;applyTheme();themeLinks();
 const url=new URL(location.href);url.searchParams.set('theme',themePreference);
 try{history.replaceState(null,'',url.href);}catch{location.replace(url.href);}
});
const search=document.getElementById('doc-search'), results=document.getElementById('search-results');
async function readSearchIndex(){
 const encoded=document.getElementById('search-data').textContent;
 const compressed=Uint8Array.from(atob(encoded),character=>character.charCodeAt(0));
 const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('deflate'));
 return new Response(stream).json();
}
let entries=[];
readSearchIndex().then(index=>{
 entries=index;
 search.disabled=false;
}).catch(()=>{
 search.placeholder='搜索索引不可用';
});
search.addEventListener('input',()=>{
 const query=search.value.trim().toLowerCase();results.replaceChildren();
 if(!query)return;
 const matches=entries.filter(entry=>entry.text.toLowerCase().includes(query)).sort((a,b)=>Number(b.label.toLowerCase().includes(query))-Number(a.label.toLowerCase().includes(query))).slice(0,16);
 if(!matches.length){const p=document.createElement('p');p.textContent='没有匹配结果，试试接口名、字段名或任务关键词。';results.append(p);}
 for(const entry of matches){const link=document.createElement('a');link.href=themedHref(entry.href);link.textContent=entry.label;const caption=document.createElement('small');caption.textContent=entry.group;link.append(caption);results.append(link);}
});
const header=document.querySelector('.top');
const sectionNav=document.getElementById('doc-sections'), sectionToggle=document.getElementById('sections-toggle');
const sidebar=document.getElementById('doc-sidebar'), sidebarToggle=document.getElementById('nav-toggle');
const menus=[...sectionNav.querySelectorAll('details')];
function syncHeaderHeight(){document.documentElement.style.setProperty('--doc-header-height',header.offsetHeight+'px');}
syncHeaderHeight();
if('ResizeObserver' in window)new ResizeObserver(syncHeaderHeight).observe(header);
function closeMenus(except){for(const item of menus)if(item!==except)item.open=false;}
function setSections(open){sectionNav.classList.toggle('open',open);sectionToggle.setAttribute('aria-expanded',String(open));if(!open)closeMenus();}
function setSidebar(open){sidebar.classList.toggle('open',open);sidebarToggle.setAttribute('aria-expanded',String(open));}
matchMedia('(max-width:1080px)').addEventListener('change',()=>setSections(false));
matchMedia('(max-width:760px)').addEventListener('change',()=>setSidebar(false));
for(const menu of menus)menu.addEventListener('toggle',()=>{if(menu.open){closeMenus(menu);results.replaceChildren();}});
sectionToggle.addEventListener('click',()=>{const open=!sectionNav.classList.contains('open');setSections(open);if(open)setSidebar(false);});
sidebarToggle.addEventListener('click',()=>{const open=!sidebar.classList.contains('open');setSidebar(open);if(open)setSections(false);});
document.addEventListener('click',event=>{if(!sectionNav.contains(event.target)&&!sectionToggle.contains(event.target))setSections(false);});
search.addEventListener('focus',()=>setSections(false));
document.addEventListener('keydown',event=>{
 if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();search.focus();}
 if(event.key!=='Escape')return;
 const menu=menus.find(item=>item.open);
 if(sectionNav.classList.contains('open')){setSections(false);sectionToggle.focus();}
 else if(menu){closeMenus();menu.querySelector('summary').focus();}
 else if(sidebar.classList.contains('open')){setSidebar(false);sidebarToggle.focus();}
 results.replaceChildren();
});
const tocLinks=[...document.querySelectorAll('.page-toc a')];
if('IntersectionObserver' in window){const headings=tocLinks.map(link=>document.getElementById(decodeURIComponent(link.hash.slice(1)))).filter(Boolean);
 const observer=new IntersectionObserver(items=>{for(const item of items)if(item.isIntersecting)tocLinks.forEach(link=>{const active=decodeURIComponent(link.hash.slice(1))===item.target.id;link.classList.toggle('current',active);if(active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');});},{rootMargin:'-60px 0px -65% 0px'});headings.forEach(heading=>observer.observe(heading));}
if(location.pathname.endsWith('/index.html')||location.pathname.endsWith('/')){
 const legacy=['overview','deployment','subsystems','flows','details','modules'];
 if(legacy.includes(location.hash.slice(1)))location.replace(themedHref('architecture.html'+location.hash));
}
const dsRoot=document.getElementById('ds-catalog');
if(dsRoot){
 let dsStatus='all',dsCat='all';
 const statusBtns=[...dsRoot.querySelectorAll('[data-ds-status]')];
 const catBtns=[...dsRoot.querySelectorAll('[data-ds-cat]')];
 const cards=[...dsRoot.querySelectorAll('.ds-card')];
 const groups=[...dsRoot.querySelectorAll('.ds-cat-group')];
 const legacyBox=document.getElementById('ds-legacy-group');
 const input=document.getElementById('ds-filter-input');
 const countEl=document.getElementById('ds-count');
 const emptyEl=document.getElementById('ds-empty');
 const resetBtn=document.getElementById('ds-reset');
 function applyDsFilter(){
  const q=(input?input.value:'').trim().toLowerCase();
  let visible=0;
  for(const card of cards){
   const okStatus=dsStatus==='all'||card.dataset.status===dsStatus;
   const okCat=dsCat==='all'||card.dataset.category===dsCat;
   const okQuery=!q||(card.dataset.search||'').includes(q);
   const show=okStatus&&okCat&&okQuery;
   card.hidden=!show;
   if(show)visible+=1;
  }
  for(const group of groups){
   const anyVisible=[...group.querySelectorAll('.ds-card')].some(c=>!c.hidden);
   group.hidden=!anyVisible;
  }
  if(legacyBox){
   const legacyHasVisible=[...legacyBox.querySelectorAll('.ds-card')].some(c=>!c.hidden);
   if((dsStatus==='legacy'||dsCat==='legacy'||q)&&legacyHasVisible)legacyBox.open=true;
  }
  if(countEl)countEl.textContent='当前显示 '+visible+' / '+cards.length+' 项';
  if(emptyEl)emptyEl.hidden=visible>0;
 }
 for(const btn of statusBtns){
  btn.addEventListener('click',()=>{
   dsStatus=btn.dataset.dsStatus||'all';
   statusBtns.forEach(b=>b.setAttribute('aria-pressed',String(b===btn)));
   applyDsFilter();
  });
 }
 for(const btn of catBtns){
  btn.addEventListener('click',()=>{
   dsCat=btn.dataset.dsCat||'all';
   catBtns.forEach(b=>b.setAttribute('aria-pressed',String(b===btn)));
   applyDsFilter();
  });
 }
 if(input)input.addEventListener('input',applyDsFilter);
 if(resetBtn){
  resetBtn.addEventListener('click',()=>{
   dsStatus='all';dsCat='all';
   if(input)input.value='';
   statusBtns.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.dsStatus==='all')));
   catBtns.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.dsCat==='all')));
   if(legacyBox)legacyBox.open=false;
   applyDsFilter();
  });
 }
}
"""


CHEVRON_SVG = (
    '<span class="chev" aria-hidden="true">'
    '<svg width="12" height="12" viewBox="0 0 12 12" fill="none" '
    'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" '
    'stroke-linejoin="round"><path d="M2.5 4.5 6 8l3.5-3.5"/></svg>'
    "</span>"
)

SKILL_CATEGORY_SLUGS = {
    "资料研究": "document-research",
    "公司": "company",
    "行业": "industry",
    "基金": "fund",
    "市场": "market",
    "因子研究": "factor-research",
    "研报与资料": "reports-and-materials",
    "事件与政策": "events-and-policy",
    "行业与主题": "industries-and-themes",
    "公司与业绩": "corporate-earnings",
    "宏观与资产": "macro-and-assets",
    "研究框架": "research-frameworks",
    "市场监控": "market-monitoring",
    "组合": "portfolio",
    "量化研究": "quantitative-research",
    "投资大师 · 国外": "investors-international",
    "投资大师 · 国内": "investors-domestic",
    "研究组合包": "research-packs",
    "研究流程": "workflows",
    "推理方法": "methods",
}


def _skill_status_badge(entry):
    initial_status = entry.get("initial_status", "enabled")
    readiness = entry.get("data_readiness") or {}
    missing = readiness.get("missing") or []
    has_contract_missing = any(
        isinstance(item, dict) and item.get("code") == "data_contract_missing" for item in missing
    )
    if has_contract_missing:
        if initial_status == "disabled":
            return (
                "mcp-badge--planned",
                "默认停用 · 缺少数据契约 (data_contract_missing)",
            )
        return (
            "mcp-badge--planned",
            "已启用 · 缺少数据契约 (data_contract_missing)",
        )
    if initial_status == "disabled":
        return ("mcp-badge--cred", "需对照回执（已声明数据契约）")
    if missing:
        return ("mcp-badge--adapter", "已启用 · 按账号数据探针准入")
    return ("mcp-badge--live", "可用 / 已启用")


def render_skill_entry(capability_id, entry):
    name = entry["name"]
    badge_cls, badge_label = _skill_status_badge(entry)
    lines = [
        f"## {name}",
        "",
        f"`{capability_id}` · {entry['kind'].title()}",
        "",
        f"**用途** {entry['purpose']}",
        "",
        "**输入字段**",
        "",
        "| 字段 | 类型 | 必填 | 说明 |",
        "| --- | --- | --- | --- |",
        *(
            f"| `{field['name']}` | `{field['type']}` | "
            f"{'是' if field['required'] else '否'} | {field['label']} |"
            for field in entry["inputs"]
        ),
        "",
        f"**所需资料** {entry['materials']}",
    ]
    if "file_fields" in entry:
        lines.extend(
            ["", "**文件必填字段** " + ", ".join(f"`{key}`" for key in entry["file_fields"])]
        )
        if entry["parameters"]:
            lines.extend(
                ["", "**参数字段** " + ", ".join(f"`{key}`" for key in entry["parameters"])]
            )
    lines.extend(["", "**使用示例**", "", "> " + entry["example"]])
    if "procedure" in entry:
        lines.extend(["", "**方法步骤** " + " → ".join(entry["procedure"])])
    if "steps" in entry:
        lines.extend(["", "**流程步骤**", ""])
        for step in entry["steps"]:
            identifiers = [*step["tools"]]
            if "skill_id" in step:
                identifiers.append(step["skill_id"])
            lines.append(f"- {step['title']} · " + ", ".join(f"`{key}`" for key in identifiers))
    if entry["data_requirements"]:
        lines.extend(
            [
                "",
                "**数据合同**",
                "",
                "| 能力 / 数据集 | 必需 | 口径 |",
                "| --- | --- | --- |",
            ]
        )
        for requirement in entry["data_requirements"]:
            scope = [
                f"`{requirement[key]}`"
                for key in ("frequency", "adjustment", "currency")
                if key in requirement
            ]
            scope.extend(f"`{key}={unit}`" for key, unit in requirement.get("units", {}).items())
            required = "是" if requirement.get("required", True) else "否"
            lines.append(
                f"| `{requirement['capability']}` / `{requirement.get('dataset') or '默认'}` | "
                f"{required} | {', '.join(scope) or '按当前数据授权'} |"
            )
    formats = ", ".join(f"`{value}`" for value in entry["default_formats"])
    tools = ", ".join(f"`{value}`" for value in entry["required_tools"])
    lines.extend(
        [
            "",
            f"**输出与核对** {entry['output']}",
            "",
            f"**默认文件格式** {formats or '无预设文件格式。'}",
            "",
            f"**工具依赖** {tools or '无额外工具声明。'}",
            "",
            f"**适用限制** {entry['limits']}",
        ]
    )
    rendered = render("\n".join(lines)).replace(
        f'<h2 id="{heading_slug(name)}">', f'<h2 id="{capability_id}">', 1
    )
    badge_bar = (
        '<div class="mcp-meta-bar">'
        f'<span class="mcp-badge skill-badge {badge_cls}">{html.escape(badge_label)}</span>'
        "</div>"
    )
    return rendered.replace("</h2>", f"</h2>\n{badge_bar}", 1)


def split_skill_reference(markdown, parent, entries):
    """Render category indexes and searchable details from the checked reference source."""
    categories = {title: [] for title in SKILL_CATEGORY_SLUGS}
    for capability_id, entry in entries.items():
        if entry["category"] not in categories:
            raise ValueError(f"Unknown Skill category for {capability_id}: {entry['category']}")
        categories[entry["category"]].append((capability_id, entry))

    subpages = []
    seen = set()
    overview = []
    for line in markdown.splitlines():
        row = re.fullmatch(r"\| ([^|]+?) \| \|", line)
        if not row or row[1] not in categories:
            overview.append(line)
            continue
        title = row[1]
        items = categories[title]
        if title in seen or not items:
            raise ValueError(f"Duplicate or empty Skill category: {title}")
        seen.add(title)
        slug = "reference-skills-" + SKILL_CATEGORY_SLUGS[title]
        overview.append(f"| [{title}]({slug}.html) | {len(items)} 项 |")
        intro = {
            "研究流程": (
                "这四项内置流程均绑定文档阅读（`document-reading`）。当前内置绑定版本缺少 DataHub 数据契约，"
                "因此准入会以 `data_contract_missing` 拒绝整条流程。实际运行前需核对运行账号下的绑定版本和每个步骤的工具准入。"
            ),
            "推理方法": "在研究任务中选择适用方法，按条目中的步骤和验收条件组织结论。",
            "研究组合包": "从相应研究场景选择已获准资料。Host 冻结并绑定输入、版本和来源，再由固定研究脚本执行，计算回执和报告质量分别检查。",
        }.get(
            title,
            "查阅[使用条件](reference-skills.html#使用条件)，并在能力中心核对当前账号的版本、依赖和准入状态。",
        )
        if title.startswith("投资大师 · "):
            intro += "明确选择视角后，在研究草稿里写明对象、截止日与证据。使用锁定版本的案例资料，并注明公开出处。"
        index_rows = []
        badge_tokens = {}
        for index_pos, (capability_id, entry) in enumerate(items):
            badge_cls, badge_label = _skill_status_badge(entry)
            token = f"SKILLSTATUS_{index_pos}_{capability_id}"
            badge_tokens[token] = (badge_cls, badge_label)
            index_rows.append(
                f"| [{entry['name']}](#{capability_id}) | {token} | {entry['purpose']} |"
            )
        index = render(
            "\n".join(
                [
                    intro,
                    "",
                    "## 分类条目",
                    "",
                    "| 条目 | 状态 | 用途 |",
                    "| --- | --- | --- |",
                    *index_rows,
                ]
            )
        )
        for token, (badge_cls, badge_label) in badge_tokens.items():
            index = index.replace(
                f'<td class="nw">{token}</td>',
                f'<td><span class="mcp-badge skill-badge {badge_cls}">{html.escape(badge_label)}</span></td>',
            ).replace(
                f"<td>{token}</td>",
                f'<td><span class="mcp-badge skill-badge {badge_cls}">{html.escape(badge_label)}</span></td>',
            )
        subpages.append(
            {
                "slug": slug,
                "title": title,
                "group": parent["group"],
                "summary": f"{title}分类的内置能力参考。",
                "parent_crumbs": [(parent["slug"], parent["title"])],
                "body": "\n".join(
                    [index, *(render_skill_entry(cid, entry) for cid, entry in items)]
                ),
            }
        )
    missing = categories.keys() - seen
    if missing:
        raise ValueError(f"Missing Skill categories: {', '.join(sorted(missing))}")
    return "\n".join(overview), subpages


MCP_DOMAIN_SPECS = (
    ("stock_data", "stock", "stock_data · 股票数据"),
    ("fund_data", "fund", "fund_data · 基金数据"),
    ("index_data", "index", "index_data · 指数与板块"),
    ("bond_data", "bond", "bond_data · 债券数据"),
    ("financial_docs", "docs", "financial_docs · 公告、资讯与研报"),
    ("economic_data", "economic", "economic_data · 宏观与行业数据"),
    ("analytics_data", "analytics", "analytics_data · 通用结构化取数"),
    ("derivatives_data", "derivatives", "derivatives_data · 衍生品与大宗商品"),
    ("industry_alt_data", "industry-alt", "industry_alt_data · 产业链与另类数据"),
    ("quant_factor_data", "quant-factor", "quant_factor_data · 量化因子与风险模型"),
)

MCP_STATUS_BADGE_CLASS = {
    "available": "mcp-badge--live",
    "credential_required": "mcp-badge--cred",
    "qa_only": "mcp-badge--adapter",
    "planned": "mcp-badge--planned",
}

MCP_DOMAIN_STATUS_LABELS = {
    "available": "公开可用",
    "credential_required": "需配置凭据",
    "qa_only": "仅问答（需金融 MCP）",
    "planned": "规划待接入",
}


def _mcp_tool_meta_bar(domain_slug, domain_title, tool_info):
    status = tool_info["availability"]
    badge_cls = MCP_STATUS_BADGE_CLASS.get(status, "mcp-badge--adapter")
    badge_label = tool_info["badge_label"]
    return (
        '<div class="mcp-meta-bar">'
        f'<span class="mcp-badge {badge_cls}">{html.escape(badge_label)}</span>'
        f'<a href="{domain_slug}.html">{html.escape(domain_title)}</a>'
        '<a href="reference-api-datahub.html">HTTP 统一执行接口</a>'
        '<a href="reference-datahub-tools.html#cli-调用入口rwb-data">CLI 调用（./rwb data）</a>'
        '<a href="reference-data-sources.html">数据源清单</a>'
        "</div>"
    )


def split_mcp_reference(markdown, parent, catalog):
    """Split docs/manual/pages/reference-datahub-tools.md into overview, domain, and tool subpages."""
    parts = re.split(r"(?m)^(?=## )", markdown)
    intro = parts[0].strip()
    sections = parts[1:]
    domain_lookup = {domain_id: (slug, title) for domain_id, slug, title in MCP_DOMAIN_SPECS}
    catalog_domains = {item["id"]: item for item in catalog.get("domains", [])}
    catalog_tools = {
        tool["name"]: tool for item in catalog.get("domains", []) for tool in item.get("tools", [])
    }
    domains = []
    subpages = []
    overview_tail = []

    for section in sections:
        first_line = section.splitlines()[0]
        match = re.match(r"^## `([a-z_]+)`", first_line)
        if not match or match.group(1) not in domain_lookup:
            overview_tail.append(section.strip())
            continue
        domain_id = match.group(1)
        if domain_id not in catalog_domains:
            raise ValueError(f"DataHub domain missing from catalog SSOT: {domain_id}")
        dom_info = catalog_domains[domain_id]
        short_slug, domain_title = domain_lookup[domain_id]
        domain_slug = "reference-datahub-tools-" + short_slug
        tool_parts = re.split(r"(?m)^(?=### )", section)
        domain_intro = re.sub(r"\A## [^\n]+\n*", "", tool_parts[0]).strip()
        tools = []
        for tool_section in tool_parts[1:]:
            tmatch = re.match(r"^### ([a-z0-9_]+)\s*\n(.*)", tool_section, re.DOTALL)
            if not tmatch:
                continue
            tool_name = tmatch.group(1)
            if tool_name not in catalog_tools:
                raise ValueError(f"DataHub tool missing from catalog SSOT: {tool_name}")
            tool_info = catalog_tools[tool_name]
            tool_slug = "reference-datahub-tools-" + tool_name.replace("_", "-")
            tool_body_md = re.sub(
                r"(?m)^#### ([^\n]+?)（" + re.escape(tool_name) + r"）\s*$",
                r"## \1",
                tmatch.group(2).strip(),
            )
            tool_body_md = re.sub(r"(?m)^#### ", "## ", tool_body_md)
            tools.append({"name": tool_name, "slug": tool_slug})
            domain_intro = re.sub(
                r"\|\s*`" + re.escape(tool_name) + r"`\s*\|",
                f"| [`{tool_name}`]({tool_slug}.html) |",
                domain_intro,
            )
            subpages.append(
                {
                    "slug": tool_slug,
                    "title": tool_name,
                    "group": "参考手册",
                    "summary": f"{domain_title} · {tool_name} 工具参数、返回值、示例与底层数据源明细。",
                    "parent_crumbs": [
                        (parent["slug"], parent["title"]),
                        (domain_slug, domain_title),
                    ],
                    "body": _mcp_tool_meta_bar(domain_slug, domain_title, tool_info)
                    + render(tool_body_md),
                }
            )
        expected_domain_tools = [tool["name"] for tool in dom_info.get("tools", [])]
        rendered_domain_tools = [tool["name"] for tool in tools]
        if rendered_domain_tools != expected_domain_tools:
            raise ValueError(
                f"Tool mismatch for {domain_id}: docs={rendered_domain_tools} vs ssot={expected_domain_tools}"
            )
        domains.append(
            {"id": domain_id, "slug": domain_slug, "title": domain_title, "tools": tools}
        )
        d_status = dom_info["status"]
        d_badge_cls = MCP_STATUS_BADGE_CLASS.get(d_status, "mcp-badge--adapter")
        d_badge_label = MCP_DOMAIN_STATUS_LABELS.get(d_status, d_status)
        domain_bar = (
            '<div class="mcp-meta-bar">'
            f'<span class="mcp-badge {d_badge_cls}">{html.escape(d_badge_label)}</span>'
            f'<span class="mcp-badge">{len(tools)} 个工具</span>'
            '<a href="reference-datahub-tools.html">返回十域总览</a>'
            '<a href="reference-data-sources.html">核对数据源状态</a>'
            "</div>"
        )
        subpages.insert(
            len(subpages) - len(tools),
            {
                "slug": domain_slug,
                "title": domain_title,
                "group": "参考手册",
                "summary": f"{domain_title} 业务域工具索引与入口。",
                "parent_crumbs": [(parent["slug"], parent["title"])],
                "body": domain_bar + render(domain_intro),
            },
        )

    expected_domain_ids = [item["id"] for item in catalog.get("domains", [])]
    rendered_domain_ids = [item["id"] for item in domains]
    if rendered_domain_ids != expected_domain_ids:
        raise ValueError(
            f"Domain mismatch: docs={rendered_domain_ids} vs ssot={expected_domain_ids}"
        )

    cards_html = "".join(
        f'<a class="mcp-domain-card" href="{domain["slug"]}.html">'
        f'<strong>{html.escape(domain["title"])}</strong>'
        f'<small>{len(domain["tools"])} 个工具 · 点击查看参数、返回口径与数据源</small></a>'
        for domain in domains
    )
    intro_and_header_md = (
        f"{intro}\n\n## DataHub 十域业务工具总览\n\n"
        "点击任意业务域进入域索引页，或直接点击工具名进入该工具的文档。"
    )
    table_rows = [
        "| 业务域 | 工具数 | 已注册工具 |",
        "| --- | --- | --- |",
    ]
    for domain in domains:
        tool_links = "、".join(
            f"[`{tool['name']}`]({tool['slug']}.html)" for tool in domain["tools"]
        )
        table_rows.append(
            f"| [{domain['title']}]({domain['slug']}.html) | {len(domain['tools'])} | {tool_links} |"
        )
    tail_md = "\n\n".join(["\n".join(table_rows), *overview_tail])
    overview_html = (
        render(intro_and_header_md)
        + f'<div class="mcp-domain-grid">{cards_html}</div>'
        + render(tail_md)
    )
    return overview_html, domains, subpages


def plain(value):
    return html.unescape(re.sub(r"<[^>]+>", " ", value))


def read(root, name):
    candidate = root
    for part in Path(name).parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise ValueError("Documentation source alias is not supported")
    return candidate.read_text(encoding="utf-8")


# The retained source is the published 17-section snapshot. Slugs are rendered
# by the same parser as before so old deep links keep their exact spelling.
DESIGN_SNAPSHOT = "docs/manual/design-weknora-datahub.md"
DESIGN_TOPICS = {
    1: "架构与职责",
    2: "选源与数据口径",
    3: "选源与数据口径",
    4: "工具目录与技能",
    5: "历史设计与实施记录",
    6: "历史设计与实施记录",
    7: "运行与验收",
    8: "历史设计与实施记录",
    9: "历史设计与实施记录",
    10: "股票-k-线与快照",
    11: "架构与职责",
    12: "工具目录与技能",
    13: "历史设计与实施记录",
    14: "选源与数据口径",
    15: "股票-k-线与快照",
    16: "股票-k-线与快照",
    17: "架构与职责",
}


def design_guide(root, body):
    aliases = {topic: [] for topic in DESIGN_TOPICS.values()}
    snapshot_body = render(read(root, DESIGN_SNAPSHOT).split("\n", 1)[1])
    topic = "工具目录与技能"
    for heading in re.finditer(r'<h([2-6]) id="([^"]+)">(.*?)</h\1>', snapshot_body):
        level, fragment, label = heading.groups()
        if level == "2" and (chapter := re.match(r"^(\d+)\.", label)):
            topic = DESIGN_TOPICS[int(chapter[1])]
        aliases[topic].append(f'<a id="{html.escape(fragment, quote=True)}"></a>')
    for topic, anchors in aliases.items():
        heading = f'<h2 id="{topic}">'
        if heading not in body:
            raise ValueError(f"Missing DataHub design topic: {topic}")
        body = body.replace(heading, "".join(anchors) + heading, 1)
    return body


def data_sources(root):
    def source_link(match):
        url = urlsplit(html.unescape(match[1]))
        if url.scheme or url.netloc or not url.path:
            return match[0]
        path = posixpath.normpath(posixpath.join("docs", unquote(url.path)))
        if path.startswith(("../", "/")) or not (root / path).is_file():
            raise ValueError(f"Invalid data source reference: {url.path}")
        href = urlunsplit(
            (
                "https",
                "github.com",
                "/Leon-Huang001208/ResearchWorkbench/blob/master/" + quote(path),
                url.query,
                url.fragment,
            )
        )
        return f'href="{html.escape(href, quote=True)}"'

    catalog = json.loads(read(root, "docs/manual/data-sources-catalog.json"))
    items = catalog["items"]
    statuses = catalog["statuses"]
    categories = catalog["categories"]

    status_counts = {"all": len(items)}
    cat_counts = {"all": len(items)}
    for item in items:
        status_counts[item["status"]] = status_counts.get(item["status"], 0) + 1
        cat_counts[item["category"]] = cat_counts.get(item["category"], 0) + 1

    def render_card(item):
        search_blob = " ".join(
            [
                item["name"],
                item["category_label"],
                item["status_label"],
                item["provides"],
                item["coverage"],
                item["details"],
            ]
        ).lower()
        status_key = html.escape(item["status"], quote=True)
        cat_key = html.escape(item["category"], quote=True)
        return (
            f'<article class="ds-card" data-status="{status_key}" '
            f'data-category="{cat_key}" data-search="{html.escape(search_blob, quote=True)}">'
            '<div class="ds-card-top">'
            f'<h4 class="ds-card-name">{html.escape(item["name"])}</h4>'
            f'<span class="ds-badge ds-badge--{status_key}">'
            f'{html.escape(item["status_label"])}</span>'
            "</div>"
            '<div class="ds-card-meta">'
            f'<span class="ds-cat-tag">{html.escape(item["category_label"])}</span>'
            "</div>"
            f'<p class="ds-field"><strong>提供数据：</strong>{html.escape(item["provides"])}</p>'
            f'<p class="ds-field"><strong>覆盖范围：</strong>{html.escape(item["coverage"])}</p>'
            '<details class="ds-details">'
            "<summary>技术入口、限制与出处</summary>"
            f'<p>{html.escape(item["details"])}</p>'
            "</details>"
            "</article>"
        )

    def render_section_groups(section_name):
        section_items = [item for item in items if item["section"] == section_name]
        blocks = []
        for cat in categories:
            if cat["id"] == "all":
                continue
            group_items = [item for item in section_items if item["category"] == cat["id"]]
            if not group_items:
                continue
            cards_html = "".join(render_card(item) for item in group_items)
            cat_slug = heading_slug(cat["label"])
            blocks.append(
                f'<section class="ds-cat-group" data-category="{html.escape(cat["id"], quote=True)}">'
                f'<div class="ds-cat-head"><h3 id="{cat_slug}">{html.escape(cat["label"])}</h3>'
                f"<span>{len(group_items)} 项</span></div>"
                f'<div class="ds-grid">{cards_html}</div>'
                "</section>"
            )
        return "".join(blocks)

    status_chips = "".join(
        f'<button type="button" class="ds-chip" data-ds-status="{html.escape(st["id"], quote=True)}" '
        f'aria-pressed="{"true" if st["id"] == "all" else "false"}">'
        f'{html.escape(st["label"])}<small>{status_counts.get(st["id"], 0)}</small></button>'
        for st in statuses
    )
    cat_chips = "".join(
        f'<button type="button" class="ds-chip" data-ds-cat="{html.escape(cat["id"], quote=True)}" '
        f'aria-pressed="{"true" if cat["id"] == "all" else "false"}">'
        f'{html.escape(cat["label"])}<small>{cat_counts.get(cat["id"], 0)}</small></button>'
        for cat in categories
    )

    markdown = read(root, "docs/DATA_SOURCES.md")
    rules_marker = "## 维护规则"
    if rules_marker not in markdown:
        raise ValueError("Missing 维护规则 section in docs/DATA_SOURCES.md")
    rules_md = rules_marker + markdown.split(rules_marker, 1)[1]
    rules_html = re.sub(r'href="([^"]+)"', source_link, render(rules_md))

    datahub_href = (
        "https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/"
        "docs/research-web-datahub.md#查询与来源"
    )
    legacy_count = sum(1 for item in items if item["section"] == "legacy")

    return (
        '<div id="ds-catalog">'
        '<div class="ds-lead">'
        f'<p>{html.escape(catalog["summary"])}</p>'
        '<p>快速跳转：<a href="#行情数据">行情数据</a> · <a href="#文本数据">文本数据</a> · '
        '<a href="#遗留与参考来源">遗留与参考来源</a> · <a href="#维护规则">维护规则</a> · '
        f'<a href="{html.escape(datahub_href, quote=True)}">DataHub 查询与来源合同</a></p>'
        "</div>"
        '<h2 id="怎么选源">怎么选源</h2>'
        "<ul>"
        "<li><strong>先看业务问题与当前状态</strong>：优先选标有「直接可用」的来源；"
        "涉及付费行情或机构研报时按需启用「需配置凭据」或「需本机客户端」来源。</li>"
        "<li><strong>行情与财务口径</strong>：A 股基础行情与估值优先本地库 / 东财 / 腾讯 / AkShare，"
        "机构级数据用 Wind / 聚源 / 同花顺 / 恒生 / 优矿等金融 MCP；"
        '详细回退顺序见 <a href="'
        f'{html.escape(datahub_href, quote=True)}">DataHub 查询与来源合同</a>。</li>'
        "<li><strong>文本与取证</strong>：官方公告、法规与原件优先，聚合新闻用于线索发现，"
        "研究结论需回溯原始发布者并留存证据。</li>"
        "</ul>"
        '<section class="ds-toolbar" id="ds-toolbar" aria-label="数据源筛选">'
        '<div class="ds-filter-row"><span class="ds-filter-label">状态</span>'
        f'<div class="ds-chips" role="group" aria-label="按可用状态筛选">{status_chips}</div></div>'
        '<div class="ds-filter-row"><span class="ds-filter-label">类别</span>'
        f'<div class="ds-chips" role="group" aria-label="按业务类别筛选">{cat_chips}</div></div>'
        '<div class="ds-search-row">'
        '<label class="sr-only" for="ds-filter-input">按关键词筛选数据源</label>'
        '<input id="ds-filter-input" class="ds-search-input" type="search" '
        'placeholder="输入关键词筛选数据源（如：K线、公募基金、公告、央行、黄金、Wind、MCP）...">'
        f'<span class="ds-count" id="ds-count">当前显示 {len(items)} / {len(items)} 项</span>'
        '<button type="button" class="ds-reset" id="ds-reset">重置筛选</button>'
        "</div>"
        "</section>"
        '<p class="ds-empty" id="ds-empty" hidden>当前筛选条件下没有匹配的数据源，请点击“重置筛选”或放宽关键词。</p>'
        '<h2 id="行情数据">行情数据</h2>'
        f'{render_section_groups("market")}'
        '<h2 id="文本数据">文本数据</h2>'
        f'{render_section_groups("text")}'
        '<h2 id="遗留与参考来源">独立 Skill、停用/遗留与纯参考来源</h2>'
        '<details class="ds-legacy-group" id="ds-legacy-group">'
        f"<summary>展开查看 {legacy_count} 组已停用 / 历史遗留 / 仅参考条目（筛选「已停用/纯参考」或搜索时自动展开）</summary>"
        f'{render_section_groups("legacy")}'
        "</details>"
        f"{rules_html}"
        "</div>"
    )


def _api_summary_counts(api):
    summary = api.get("summary")
    if isinstance(summary, dict) and all(
        key in summary
        for key in (
            "operations",
            "parameters",
            "named_response_schemas",
            "untyped_response_operations",
        )
    ):
        return (
            int(summary["parameters"]),
            int(summary["named_response_schemas"]),
            int(summary["untyped_response_operations"]),
        )
    ops_total = sum(int(domain.get("operations", 0)) for domain in api.get("domains", []))
    named = 0
    for domain in api.get("domains", []):
        named += len(re.findall(r"^\*\*响应 \d+\*\*", domain.get("markdown", ""), re.MULTILINE))
    return (0, named, max(0, ops_total - named))


def build(root, legacy):
    navigation = json.loads(read(root, "docs/manual/navigation.json"))
    api = json.loads(read(root, "docs/manual/api-reference.json"))
    datahub_catalog = json.loads(read(root, "docs/manual/datahub-tools-catalog.json"))
    pages = navigation["pages"]
    section_pages = pages.copy()
    architecture_map = json.loads(
        read(root, "docs/architecture/research-web/architecture-map.json")
    )
    architecture_links = [("architecture", "完整架构阅读页")]
    for diagram in architecture_map["diagrams"]:
        graph = json.loads(read(root, diagram["source"]))
        architecture_links.append((diagram["id"], graph["meta"]["title"]))
    skill_subpages = []
    mcp_domains = []
    mcp_subpages = []
    for page in pages:
        if not re.fullmatch(r"[a-z0-9-]+", page["slug"]):
            raise ValueError("Invalid documentation page name")
        if page["slug"] == "reference-data-sources":
            page["body"] = data_sources(root)
            continue
        raw_md = read(root, f"docs/manual/pages/{page['slug']}.md")
        if page["slug"] == "reference-datahub-tools":
            overview_html, mcp_domains, mcp_subpages = split_mcp_reference(
                raw_md, page, datahub_catalog
            )
            page["body"] = overview_html.replace(
                'href="../../../outputs/research-web-architecture/', 'href="'
            )
            continue
        if page["slug"] == "reference-skills":
            source = read(root, "docs/manual/skill-reference.md")
            reference = re.search(r"^```json\n(.*?)^```$", source, re.MULTILINE | re.DOTALL)
            if not reference:
                raise ValueError("Missing Skill reference data block")
            entries = json.loads(reference[1])
            raw_md, skill_subpages = split_skill_reference(raw_md, page, entries)
        page["body"] = render(raw_md).replace(
            'href="../../../outputs/research-web-architecture/', 'href="'
        )
        if page["slug"] == "design-weknora-datahub":
            page["body"] = design_guide(root, page["body"])
    skill_parent_index = next(
        index for index, page in enumerate(pages) if page["slug"] == "reference-skills"
    )
    pages[skill_parent_index + 1 : skill_parent_index + 1] = skill_subpages
    pages.extend(mcp_subpages)
    for domain in api["domains"]:
        pages.append(
            {
                "slug": "reference-api-" + domain["slug"],
                "title": domain["title"],
                "group": "参考手册",
                "summary": "API 参数、默认值与已登记的响应定义。",
                "body": render(domain["markdown"]),
            }
        )
    manual_body = (
        '<h2 id="领域索引">领域索引</h2><ul>'
        + "".join(
            '<li><a href="reference-api-'
            + domain["slug"]
            + '.html">'
            + html.escape(domain["title"])
            + "</a></li>"
            for domain in api["domains"]
        )
        + "</ul>"
    )
    manual_body += "".join(render(domain["markdown"]) for domain in api["domains"])
    param_count, named_count, untyped_count = _api_summary_counts(api)
    manual_body += (
        '<a id="gaps"></a><h2 id="缺口清单">缺口清单</h2>'
        f"<p>当前记录 {param_count} 个业务参数说明与 {named_count} 个已登记命名 2xx 响应结构；"
        f"其余 {untyped_count} 个操作的响应结构尚未登记。</p>"
    )
    pages.append(
        {
            "slug": "api-manual",
            "title": "HTTP API · 单页兼容版",
            "group": "参考手册",
            "summary": "原有操作锚点保持可用。新读者建议按业务域查阅。",
            "body": manual_body,
        }
    )
    search = []
    for page in pages:
        if page["slug"] == "api-manual":
            continue
        search.append(
            {
                "label": page["title"],
                "group": page["group"],
                "href": page["slug"] + ".html",
                "text": page["title"] + " " + page["summary"],
            }
        )
        headings = list(
            re.finditer(r'<h([234])[^>]*id="([^"]+)"[^>]*>(.*?)</h\1>', page["body"], re.DOTALL)
        )
        for index, heading in enumerate(headings):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(page["body"])
            search.append(
                {
                    "label": page["title"] + " · " + plain(heading.group(3)),
                    "group": page["group"],
                    "href": page["slug"] + ".html#" + heading.group(2),
                    "text": page["title"] + " " + plain(page["body"][heading.start() : end]),
                }
            )
    brand = ""
    brand_match = re.search(
        r'<img src="(data:image/png;base64,[A-Za-z0-9+/=]+)"',
        legacy["outputs/research-web-architecture/index.html"],
    )
    if brand_match:
        brand = '<img alt="" src="' + brand_match.group(1) + '">'
    groups = navigation["groups"]
    version = html.escape(navigation["version"])
    search_json = json.dumps(search, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded_search = base64.b64encode(zlib.compress(search_json, level=9)).decode("ascii")
    legacy_fragments = [
        value
        for value in re.findall(
            r'id="([^"]+)"', legacy["outputs/research-web-architecture/index.html"]
        )
        if value in {"overview", "deployment", "subsystems", "flows", "details", "modules"}
        or value.startswith("module-")
    ]

    def section_navigation(page):
        sections = []
        for group in groups:
            links = []
            for item in section_pages:
                if item["group"] != group:
                    continue
                slug = item["slug"]
                current = ' aria-current="page"' if slug == page["slug"] else ""
                links.append(
                    f'<li><a href="{slug}.html"{current}>{html.escape(item["title"])}</a></li>'
                )
            if links:
                active = ' class="current-section"' if group == page["group"] else ""
                sections.append(
                    f"<details{active}><summary>{html.escape(group)}</summary>"
                    + '<ul class="section-links">'
                    + "".join(links)
                    + "</ul></details>"
                )
        return (
            '<nav class="top-links" id="doc-sections" aria-label="文档栏目">'
            + "".join(sections)
            + "</nav>"
        )

    def navigation_child(child_slug, title, current_slug):
        current = ' aria-current="page"' if child_slug == current_slug else ""
        return f'<a class="nav-child"{current} href="{child_slug}.html">{html.escape(title)}</a>'

    def shell(page, content):
        slug = page["slug"]
        sidebar = '<a class="home" href="index.html">全部文档</a>'
        for group in groups:
            if page["group"] and group != page["group"]:
                continue
            links = [item for item in section_pages if item["group"] == group]
            sidebar += "<details open" + "><summary>" + html.escape(group) + "</summary>"
            for item in links:
                active = ' aria-current="page"' if item["slug"] == slug else ""
                link_html = (
                    "<a"
                    + active
                    + ' href="'
                    + item["slug"]
                    + '.html">'
                    + html.escape(item["title"])
                    + "</a>"
                )
                if item["slug"] == "reference-api":
                    api_open = (
                        " open" if slug.startswith("reference-api") or slug == "api-manual" else ""
                    )
                    sidebar += (
                        f'<details class="nav-branch"{api_open}>'
                        f"<summary>{link_html}{CHEVRON_SVG}</summary>"
                        '<div class="nav-children">'
                    )
                    for domain in api["domains"]:
                        sidebar += navigation_child(
                            "reference-api-" + domain["slug"], domain["title"], slug
                        )
                    sidebar += navigation_child("api-manual", "HTTP API · 单页兼容版", slug)
                    sidebar += navigation_child("api-atlas", "接口与源码索引（API Atlas）", slug)
                    sidebar += "</div></details>"
                elif item["slug"] == "architecture-guide":
                    architecture_open = " open" if slug == "architecture-guide" else ""
                    sidebar += (
                        f'<details class="nav-branch"{architecture_open}>'
                        f"<summary>{link_html}{CHEVRON_SVG}</summary>"
                        '<div class="nav-children">'
                    )
                    for child_slug, title in architecture_links:
                        sidebar += navigation_child(child_slug, title, slug)
                    sidebar += "</div></details>"
                elif item["slug"] == "reference-skills":
                    skills_open = (
                        " open"
                        if slug == "reference-skills" or slug.startswith("reference-skills-")
                        else ""
                    )
                    sidebar += (
                        f'<details class="nav-branch"{skills_open}>'
                        f"<summary>{link_html}{CHEVRON_SVG}</summary>"
                        '<div class="nav-children">'
                    )
                    for child in skill_subpages:
                        child_slug = child["slug"]
                        current = ' aria-current="page"' if slug == child_slug else ""
                        sidebar += (
                            f'<a class="nav-child"{current} href="{child_slug}.html">'
                            + html.escape(child["title"])
                            + "</a>"
                        )
                    sidebar += "</div></details>"
                elif item["slug"] == "reference-datahub-tools":
                    mcp_open = (
                        " open"
                        if slug == "reference-datahub-tools"
                        or slug.startswith("reference-datahub-tools-")
                        else ""
                    )
                    sidebar += (
                        f'<details class="nav-branch"{mcp_open}>'
                        f"<summary>{link_html}{CHEVRON_SVG}</summary>"
                        '<div class="nav-children">'
                    )
                    for domain in mcp_domains:
                        dslug = domain["slug"]
                        tool_slugs = {t["slug"] for t in domain["tools"]}
                        d_open = " open" if slug == dslug or slug in tool_slugs else ""
                        d_active = ' aria-current="page"' if slug == dslug else ""
                        sidebar += (
                            f'<details class="nav-branch"{d_open}>'
                            f'<summary><a{d_active} href="{dslug}.html">'
                            + html.escape(domain["title"])
                            + f"</a>{CHEVRON_SVG}</summary>"
                            '<div class="nav-children">'
                        )
                        for tool in domain["tools"]:
                            t_active = ' aria-current="page"' if slug == tool["slug"] else ""
                            sidebar += (
                                '<a class="nav-child"'
                                + t_active
                                + ' href="'
                                + tool["slug"]
                                + '.html">'
                                + html.escape(tool["name"])
                                + "</a>"
                            )
                        sidebar += "</div></details>"
                    for anchor, label in (
                        ("cli-调用入口rwb-data", "CLI 调用 · ./rwb data"),
                        ("后续工具与数据源接入规划roadmap", "接入规划 · Roadmap"),
                        (
                            "入站-mcp-协议配套工具与-oauth-权限分级",
                            "配套工具 · rwb_datahub_status/cancel",
                        ),
                        ("rwb_dataset_read", "只读档案读取 · rwb_dataset_read"),
                    ):
                        sidebar += (
                            '<a class="nav-child" href="reference-datahub-tools.html#'
                            + anchor
                            + '">'
                            + html.escape(label)
                            + "</a>"
                        )
                    sidebar += "</div></details>"
                else:
                    sidebar += link_html
            sidebar += "</details>"
        toc = []
        for heading in re.finditer(
            r'<h([23])[^>]*id="([^"]+)"[^>]*>(.*?)</h[23]>', content, re.DOTALL
        ):
            toc.append(
                "<a"
                + (' class="toc-sub"' if heading.group(1) == "3" else "")
                + ' href="#'
                + heading.group(2)
                + '">'
                + html.escape(plain(heading.group(3)))
                + "</a>"
            )
        siblings = [
            item
            for item in pages
            if item["group"] == page["group"] and item["slug"] != "api-manual"
        ]
        pager = ""
        if page in siblings:
            index = siblings.index(page)
            for direction, item in (
                ("上一篇", siblings[index - 1] if index else None),
                ("下一篇", siblings[index + 1] if index + 1 < len(siblings) else None),
            ):
                if item:
                    pager += (
                        '<a href="'
                        + item["slug"]
                        + '.html"><small>'
                        + direction
                        + "</small>"
                        + html.escape(item["title"])
                        + "</a>"
                    )
        crumbs = '<a href="index.html">RWB 文档</a>'
        if page["group"]:
            crumbs += " / " + html.escape(page["group"])
            for parent_slug, parent_title in page.get("parent_crumbs", ()):
                crumbs += (
                    ' / <a href="' + parent_slug + '.html">' + html.escape(parent_title) + "</a>"
                )
            crumbs += " / " + html.escape(page["title"])
        return (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>"
            + html.escape(page["title"])
            + ("" if slug == "index" else " · RWB 文档")
            + "</title><script>"
            + THEME_SCRIPT
            + "</script><style>"
            + CSS
            + '</style></head><body id="top"'
            + (
                ' class="home-page"'
                if slug == "index"
                else (' class="ds-page"' if slug == "reference-data-sources" else "")
            )
            + ">"
            '<a class="skip" href="#content">跳到正文</a><header class="top"><button class="menu" id="nav-toggle" aria-label="展开文档目录" aria-expanded="false" aria-controls="doc-sidebar">目录</button>'
            '<a class="brand" href="index.html">'
            + brand
            + 'RWB 文档</a><a class="version" href="documentation-version.html" aria-label="文档版本与覆盖范围">'
            + version
            + '</a><button class="sections-toggle" id="sections-toggle" aria-expanded="false" aria-controls="doc-sections">栏目</button>'
            + section_navigation(page)
            + '<nav class="top-tools" aria-label="文档快捷入口">'
            '<a class="return-web" href="/">返回 Research Web</a></nav>'
            '<div class="search-box"><label class="sr-only" for="doc-search">搜索文档</label><input id="doc-search" placeholder="搜索文档 · Ctrl K" type="search" disabled><div class="search-results" id="search-results" role="status" aria-live="polite"></div></div>'
            '<div class="theme-control"><label for="theme">阅读主题</label><select id="theme"><option value="auto">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></div></header>'
            '<div class="layout"><aside class="sidebar" id="doc-sidebar" aria-label="文档目录">'
            + sidebar
            + "</aside>"
            '<main id="content"><nav class="crumbs" aria-label="面包屑">'
            + crumbs
            + "</nav><h1>"
            + html.escape(page["title"])
            + "</h1>"
            + content
            + '<nav class="pager" aria-label="章节导航">'
            + pager
            + '</nav><footer class="footer">文档版本 '
            + version
            + ' · <a href="documentation-version.html">文档版本与覆盖范围</a></footer></main>'
            '<nav class="page-toc" aria-label="本页目录"><strong>本页目录</strong>'
            + "".join(toc[:30])
            + "</nav></div>"
            '<script type="application/octet-stream" id="search-data">'
            + encoded_search
            + "</script><script>"
            + SCRIPT.replace(
                "const legacy=['overview','deployment','subsystems','flows','details','modules'];",
                "const legacy=" + json.dumps(legacy_fragments) + ";",
            )
            + "</script></body></html>"
        )

    home = {"slug": "index", "title": "RWB 文档", "group": ""}
    content = (
        "<p>从一份资料开始研究，或按任务查阅操作步骤、数据口径和接口。</p>" '<ul class="catalogue">'
    )
    for index, group in enumerate(groups):
        content += (
            '<li><h2 id="'
            + ["start", "guides", "reference", "design", "operations"][index]
            + '">'
            + html.escape(group)
            + "</h2><ul>"
        )
        for page in section_pages:
            if page["group"] == group:
                content += (
                    f'<li><a href="{page["slug"]}.html">{html.escape(page["title"])}</a>'
                    f'<p>{html.escape(page["summary"])}</p></li>'
                )
        content += "</ul></li>"
    content += "</ul>"
    content += (
        "<div hidden>"
        + "".join('<a id="' + html.escape(value) + '"></a>' for value in legacy_fragments)
        + "</div>"
    )
    output = {page["slug"] + ".html": shell(page, page["body"]) for page in pages}
    output["index.html"] = shell(home, content)
    output["architecture.html"] = legacy["outputs/research-web-architecture/index.html"]
    return output


API_DOMAIN_ORDER = (
    ("sessions", "研究会话与 Runtime"),
    ("mcp", "MCP Registry"),
    ("datahub", "DataHub 与交接"),
    ("events", "事件与日历研究"),
    ("assets", "资产观察"),
    ("report-workflows", "报告 Workflow"),
    ("hot", "热点与事件"),
    ("capabilities", "能力中心"),
    ("ai-news", "AI资讯"),
    ("knowledge", "研究资料与证据"),
    ("automation", "自动化"),
    ("legacy-reports", "历史报告兼容"),
    ("local-integrations", "本机集成"),
    ("frameworks", "研究框架"),
    ("strategy", "策略验证"),
    ("operations", "运行与用量"),
    ("integrations", "集成协调器"),
    ("documentation", "架构文档"),
)

_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})


def _api_domain_for_route(route):
    if re.match(r"^/api/research/strategy-validation(?:/|$)", route):
        return "strategy"
    if re.match(
        r"^/api/research/(?:knowledge(?:/|$)|internal/data/knowledge-(?:query|read)$)", route
    ):
        return "knowledge"
    if re.match(r"^/api/research/(?:events|event-studies|market-scores)(?:/|$)", route):
        return "events"
    if route.startswith(("/api/research/ai-news/", "/api/research/aihot/")):
        return "ai-news"
    if route.startswith("/api/research/hot/"):
        return "hot"
    if "/local-integrations" in route:
        return "local-integrations"
    if route.startswith("/api/research/analytics/"):
        return "frameworks"
    if "/frameworks" in route or "/pit-cockpit" in route or "/logic" in route:
        return "frameworks"
    if "/integrations" in route:
        return "integrations"
    if "/automations" in route:
        return "automation"
    if "/mcp/" in route:
        return "mcp"
    if "/report-workflows" in route or "/report-runs" in route:
        return "report-workflows"
    if "/assets/" in route or "/watchlists" in route or "/asset-" in route:
        return "assets"
    if (
        "/data/" in route
        or "/datahub/" in route
        or "/datasets" in route
        or "/handoffs" in route
        or "/artifacts" in route
    ):
        return "datahub"
    if "/capabilities" in route or "/skills" in route or "/tools" in route or "/workflows" in route:
        return "capabilities"
    if "/operations" in route:
        return "operations"
    if "/documentation" in route:
        return "documentation"
    if "/report-projects" in route:
        return "legacy-reports"
    return "sessions"


def _openapi_format_bound(value, is_int):
    if is_int and isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _openapi_schema_constraints(schema):
    is_int = schema.get("type") == "integer"
    parts = []
    if "minLength" in schema:
        parts.append(f"≥{schema['minLength']}")
    if "maxLength" in schema:
        parts.append(f"≤{schema['maxLength']}")
    if "minimum" in schema:
        parts.append(f"≥{_openapi_format_bound(schema['minimum'], is_int)}")
    if "exclusiveMinimum" in schema:
        parts.append(f">{_openapi_format_bound(schema['exclusiveMinimum'], is_int)}")
    if "maximum" in schema:
        parts.append(f"≤{_openapi_format_bound(schema['maximum'], is_int)}")
    if "exclusiveMaximum" in schema:
        parts.append(f"<{_openapi_format_bound(schema['exclusiveMaximum'], is_int)}")
    if "minItems" in schema:
        parts.append(f"≥{schema['minItems']} 项")
    if "maxItems" in schema:
        parts.append(f"≤{schema['maxItems']} 项")
    if "pattern" in schema:
        parts.append(f"`{schema['pattern']}`")
    return ", ".join(parts)


def _openapi_format_type(schema):
    if not schema:
        return "未记载"
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return "内联" if name.startswith("Body_") else f"`{name}`"
    if "const" in schema:
        return f"`{schema['const']}`"
    if "enum" in schema:
        typ = schema.get("type", "string")
        vals = " · ".join(f"`{val}`" for val in schema["enum"])
        constraints = _openapi_schema_constraints(schema)
        base = f"{typ} enum: {vals}"
        return f"{base} ({constraints})" if constraints else base
    if "anyOf" in schema:
        return " | ".join(_openapi_format_type(sub) for sub in schema["anyOf"])
    if "oneOf" in schema:
        return " | ".join(_openapi_format_type(sub) for sub in schema["oneOf"])
    typ = schema.get("type")
    if typ == "array":
        items = schema.get("items") or {}
        base = f"{_openapi_format_type(items)}[]"
        constraints = _openapi_schema_constraints(schema)
        return f"{base} ({constraints})" if constraints else base
    if typ == "null":
        return "null"
    if typ:
        constraints = _openapi_schema_constraints(schema)
        return f"{typ} ({constraints})" if constraints else typ
    return "未记载"


def _openapi_escape_cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def _openapi_format_default(prop):
    if "default" not in prop:
        return "—"
    value = prop["default"]
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "`true`" if value else "`false`"
    if value == "":
        return "`empty`"
    return f"`{value}`"


def _openapi_collect_refs(schema, schemas, seen):
    if not isinstance(schema, dict):
        return []
    out = []
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if not name.startswith("Body_") and name not in seen and name in schemas:
            seen.add(name)
            out.append(name)
            for prop in (schemas[name].get("properties") or {}).values():
                out.extend(_openapi_collect_refs(prop, schemas, seen))
    if "items" in schema:
        out.extend(_openapi_collect_refs(schema["items"], schemas, seen))
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key) or []:
            out.extend(_openapi_collect_refs(sub, schemas, seen))
    return out


def _openapi_render_model_table(name, heading, schemas):
    sch = schemas[name]
    addl = sch.get("additionalProperties")
    if addl is False:
        header = f"**{heading}** `{name}`，`extra=forbid`。"
    elif addl is True:
        header = f"**{heading}** `{name}`，允许额外字段（`extra=allow`），下列字段是已知子集。"
    else:
        header = f"**{heading}** `{name}`。"
    lines = [
        header,
        "",
        "| 字段 | 类型 | 必填 | 默认 | 说明 |",
        "| --- | --- | --- | --- | --- |",
    ]
    req = set(sch.get("required") or [])
    for fname, prop in (sch.get("properties") or {}).items():
        desc = _openapi_escape_cell(prop.get("description") or "—")
        lines.append(
            f"| `{fname}` | {_openapi_escape_cell(_openapi_format_type(prop))} | "
            f"{'是' if fname in req else '否'} | {_openapi_escape_cell(_openapi_format_default(prop))} | {desc} |"
        )
    return "\n".join(lines)


def _openapi_render_domain(slug, title, ops, schemas):
    ops = sorted(ops, key=lambda item: (item[1], item[0]))
    lines = []
    if (any("A" <= ch <= "Z" for ch in title) and " " in title) or slug == "ai-news":
        lines.extend([f'<a id="{title.replace(" ", "-")}"></a>', ""])
    lines.extend(
        [
            f"## {title}",
            "",
            "| 操作 | 幂等键 | 请求体 | 成功 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for method, path, op in ops:
        params = op.get("parameters") or []
        idem_required = any(
            p.get("in") == "header"
            and p.get("name", "").lower() == "idempotency-key"
            and p.get("required")
            for p in params
        )
        idem = "必填" if idem_required else "—"
        content = (op.get("requestBody") or {}).get("content") or {}
        json_body = content.get("application/json") or {}
        rb_sch = json_body.get("schema")
        if not rb_sch:
            body_str = "内联" if content else "—"
        elif "$ref" in rb_sch:
            name = rb_sch["$ref"].rsplit("/", 1)[-1]
            body_str = "内联" if name.startswith("Body_") else f"`{name}`"
        elif "anyOf" in rb_sch:
            parts = []
            for sub in rb_sch["anyOf"]:
                if sub.get("type") == "null":
                    continue
                if "$ref" in sub:
                    name = sub["$ref"].rsplit("/", 1)[-1]
                    parts.append("内联" if name.startswith("Body_") else f"`{name}`")
                else:
                    parts.append("内联")
            body_str = " \\| ".join(parts) if parts else "—"
        else:
            body_str = "内联"
        succ_codes = [code for code in sorted(op.get("responses") or {}) if code.startswith("2")]
        succ_str = " · ".join(succ_codes) if succ_codes else "200"
        lines.append(f"| `{method} {path}` | {idem} | {body_str} | {succ_str} |")

    named_2xx_count = 0
    for method, path, op in ops:
        lines.extend(["", f"### {method} {path}", "", op.get("summary") or ""])
        params = op.get("parameters") or []
        idem_required = any(
            p.get("in") == "header"
            and p.get("name", "").lower() == "idempotency-key"
            and p.get("required")
            for p in params
        )
        succ_codes = [code for code in sorted(op.get("responses") or {}) if code.startswith("2")]
        lines.extend(
            [
                "",
                (
                    "- 认证：指定的 Harness 授权连接（通过 `/mcp/harness` 调用）"
                    if (method, path)
                    in {
                        ("GET", "/api/research/project-tasks/queue"),
                        ("POST", "/api/research/project-tasks/claim"),
                        ("POST", "/api/research/project-tasks/submit"),
                    }
                    else "- 认证：账号会话"
                ),
                f"- 幂等键：{'必填' if idem_required else '不需要'}",
                f"- 成功返回：{', '.join(f'`{code}`' for code in succ_codes)}",
            ]
        )
        if op.get("description"):
            lines.extend(["", op["description"].strip()])
        paths_p = [p for p in params if p.get("in") == "path"]
        queries = [p for p in params if p.get("in") == "query"]
        headers = [p for p in params if p.get("in") == "header"]
        if paths_p:
            lines.extend(["", "**路径参数**", "", "| 名称 | 类型 | 说明 |", "| --- | --- | --- |"])
            for p in paths_p:
                lines.append(
                    f"| `{p['name']}` | {_openapi_escape_cell(_openapi_format_type(p.get('schema')))} | "
                    f"{_openapi_escape_cell(p.get('description') or '—')} |"
                )
        if queries:
            lines.extend(
                [
                    "",
                    "**查询参数**",
                    "",
                    "| 名称 | 必填 | 类型 | 默认 | 说明 |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for p in queries:
                sch = p.get("schema") or {}
                lines.append(
                    f"| `{p['name']}` | {'是' if p.get('required') else '否'} | "
                    f"{_openapi_escape_cell(_openapi_format_type(sch))} | "
                    f"{_openapi_escape_cell(_openapi_format_default(sch))} | "
                    f"{_openapi_escape_cell(p.get('description') or '—')} |"
                )
        if headers:
            lines.extend(
                [
                    "",
                    "**请求头**",
                    "",
                    "| 名称 | 必填 | 约束 | 说明 |",
                    "| --- | --- | --- | --- |",
                ]
            )
            for p in headers:
                lines.append(
                    f"| `{p['name']}` | {'是' if p.get('required') else '否'} | "
                    f"{_openapi_escape_cell(_openapi_format_type(p.get('schema')))} | "
                    f"{_openapi_escape_cell(p.get('description') or '—')} |"
                )
        content = (op.get("requestBody") or {}).get("content") or {}
        if content:
            rb_sch = (content.get("application/json") or next(iter(content.values()))).get(
                "schema"
            ) or {}
            seen_refs = set()
            if "$ref" in rb_sch:
                top_name = rb_sch["$ref"].rsplit("/", 1)[-1]
                if top_name.startswith("Body_"):
                    lines.extend(["", "**请求体** 内联 schema，未登记为可复用模型。"])
                else:
                    seen_refs.add(top_name)
                    lines.extend(["", _openapi_render_model_table(top_name, "请求体", schemas)])
                    nested = []
                    for prop in (schemas[top_name].get("properties") or {}).values():
                        nested.extend(_openapi_collect_refs(prop, schemas, seen_refs))
                    for nested_name in nested:
                        lines.extend(
                            ["", _openapi_render_model_table(nested_name, "嵌套模型", schemas)]
                        )
            elif "anyOf" in rb_sch:
                non_null = [sub for sub in rb_sch["anyOf"] if sub.get("type") != "null"]
                if non_null and all("$ref" in sub for sub in non_null):
                    top_names = [sub["$ref"].rsplit("/", 1)[-1] for sub in non_null]
                    seen_refs.update(top_names)
                    for idx_t, tname in enumerate(top_names):
                        lines.extend(
                            [
                                "",
                                _openapi_render_model_table(
                                    tname, "请求体" if idx_t == 0 else "可选请求体", schemas
                                ),
                            ]
                        )
                    nested = []
                    for tname in top_names:
                        for prop in (schemas[tname].get("properties") or {}).values():
                            nested.extend(_openapi_collect_refs(prop, schemas, seen_refs))
                    for nested_name in nested:
                        lines.extend(
                            ["", _openapi_render_model_table(nested_name, "嵌套模型", schemas)]
                        )
                else:
                    lines.extend(["", "**请求体** 内联 schema，未登记为可复用模型。"])
            else:
                lines.extend(["", "**请求体** 内联 schema，未登记为可复用模型。"])
        err_codes = [code for code in sorted(op.get("responses") or {}) if not code.startswith("2")]
        if err_codes:
            lines.extend(["", "**错误返回** " + " · ".join(f"`{code}`" for code in err_codes)])
        typed_2xx = False
        for code in succ_codes:
            resp = (op.get("responses") or {}).get(code) or {}
            r_sch = ((resp.get("content") or {}).get("application/json") or {}).get("schema") or {}
            if "$ref" in r_sch:
                typed_2xx = True
                rname = r_sch["$ref"].rsplit("/", 1)[-1]
                rdesc = resp.get("description") or ""
                if rdesc and not rdesc.endswith("。"):
                    rdesc = rdesc + "。"
                lines.extend(["", f"**响应 {code}** `{rname}` — {rdesc}"])
                seen_r = {rname}
                lines.extend(["", _openapi_render_model_table(rname, "字段", schemas)])
                nested = []
                for prop in (schemas[rname].get("properties") or {}).values():
                    nested.extend(_openapi_collect_refs(prop, schemas, seen_r))
                for nested_name in nested:
                    lines.extend(
                        ["", _openapi_render_model_table(nested_name, "嵌套模型", schemas)]
                    )
        if typed_2xx:
            named_2xx_count += 1
        else:
            lines.extend(["", "<sub>响应体 schema：未记载（本接口未声明 2xx JSON schema）</sub>"])
    return "\n".join(lines), named_2xx_count


def _git_head_revision(root):
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OSError(f"git rev-parse HEAD failed: {result.stderr.strip()}")
    return result.stdout.strip()


def generate_api_reference_snapshot(root):
    """Build docs/manual/api-reference.json deterministically from live create_app().openapi()."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.research_web.main import create_app

    spec = create_app().openapi()
    schemas = spec.get("components", {}).get("schemas", {})
    by_domain = {slug: [] for slug, _ in API_DOMAIN_ORDER}
    total_ops = 0
    total_params = 0
    for route, item in (spec.get("paths") or {}).items():
        if route.startswith("/static/") or not isinstance(item, dict):
            continue
        dslug = _api_domain_for_route(route)
        for method, op in item.items():
            if method.lower() not in _HTTP_METHODS or not isinstance(op, dict):
                continue
            by_domain[dslug].append((method.upper(), route, op))
            total_ops += 1
            total_params += len(op.get("parameters") or [])

    domains_payload = []
    named_total = 0
    for slug, title in API_DOMAIN_ORDER:
        ops = by_domain[slug]
        markdown, named_count = _openapi_render_domain(slug, title, ops, schemas)
        named_total += named_count
        domains_payload.append(
            {
                "title": title,
                "slug": slug,
                "markdown": markdown,
                "operations": len(ops),
            }
        )

    return {
        "source_revision": _git_head_revision(root),
        "schema_origin": "live FastAPI OpenAPI snapshot",
        "summary": {
            "operations": total_ops,
            "parameters": total_params,
            "named_response_schemas": named_total,
            "untyped_response_operations": total_ops - named_total,
        },
        "domains": domains_payload,
    }


def generate_datahub_tools_catalog(root):
    """Build docs/manual/datahub-tools-catalog.json from datahub domain and task contracts."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.research_web.datahub.domains import DOMAINS, domain_availability
    from app.research_web.datahub.task_contracts import TASKS, tool_availability_detail

    domains_payload = []
    total_tools = 0
    for item in DOMAINS:
        tools_payload = []
        for tool_name in item.tools:
            detail = tool_availability_detail(tool_name)
            task = TASKS[tool_name]
            tools_payload.append(
                {
                    "name": tool_name,
                    "capability": task.capability,
                    "availability": detail["status"],
                    "badge_label": detail["badge_label"],
                    "implemented_sources": detail["implemented_sources"],
                    "public_sources": detail["public_sources"],
                    "credential_sources": detail["credential_sources"],
                    "supports_qa": detail["supports_qa"],
                }
            )
            total_tools += 1
        domains_payload.append(
            {
                "id": item.id,
                "name": item.name,
                "status": domain_availability(item.id),
                "tool_count": len(tools_payload),
                "tools": tools_payload,
            }
        )

    return {
        "schemaVersion": 1,
        "source_revision": _git_head_revision(root),
        "summary": {
            "domains": len(domains_payload),
            "tools": total_tools,
        },
        "domains": domains_payload,
    }


def sync_skill_reference_readiness(root):
    """Sync initial_status and data_readiness into docs/manual/skill-reference.md."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.research_web.capabilities.models import data_preflight
    from app.research_web.capabilities.seeds import builtin_initial_status, seed_packages

    path = root / "docs/manual/skill-reference.md"
    raw = path.read_text(encoding="utf-8")
    match = re.search(r"(^```json\n)(.*?)(^```$)", raw, re.MULTILINE | re.DOTALL)
    if not match:
        raise ValueError("Missing Skill reference JSON block")
    entries = json.loads(match.group(2))
    seeds = dict(seed_packages())
    if set(entries) != set(seeds):
        raise ValueError("Skill reference keys do not match seed_packages()")
    empty_catalog = {"sources": [], "bindings": []}
    for cid, entry in entries.items():
        package = seeds[cid]
        metadata = package["metadata"]
        entry["kind"] = package["kind"]
        entry["initial_status"] = builtin_initial_status(cid)
        entry["data_readiness"] = data_preflight(metadata, empty_catalog)
        for key in (
            "name",
            "category",
            "inputs",
            "required_tools",
            "default_formats",
            "data_requirements",
        ):
            entry[key] = metadata.get(key, [])
        if "method_spec" in package:
            entry["procedure"] = package["method_spec"]["procedure"]
        if package["steps"]:
            entry["steps"] = [
                {key: step[key] for key in ("title", "tools", "skill_id") if key in step}
                for step in package["steps"]
            ]
        elif "steps" in entry:
            del entry["steps"]
    updated_json = json.dumps(entries, ensure_ascii=False, indent=2)
    updated_md = raw[: match.start(2)] + updated_json + "\n" + raw[match.start(3) :]
    path.write_text(updated_md, encoding="utf-8")
    return len(entries)


def _count_mcp_protocol_tools(root):
    source = ast.parse((root / "app/research_web/mcp_facade/tools.py").read_text(encoding="utf-8"))
    names = {
        node.name
        for node in ast.walk(source)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("rwb_")
    }
    return len(names)


def _skill_summary_counts(entries):
    skill_count = sum(1 for entry in entries.values() if entry.get("kind") == "skill")
    workflow_count = sum(1 for entry in entries.values() if entry.get("kind") == "workflow")
    method_count = sum(1 for entry in entries.values() if entry.get("kind") == "method")
    master_count = sum(
        1
        for entry in entries.values()
        if entry.get("kind") == "skill" and str(entry.get("category") or "").startswith("投资大师")
    )
    return {
        "total": len(entries),
        "skills": skill_count,
        "masters": master_count,
        "workflows": workflow_count,
        "methods": method_count,
    }


def _live_skill_entries(root):
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.research_web.capabilities.seeds import seed_packages

    entries = {}
    for cid, package in seed_packages():
        metadata = package["metadata"]
        entries[cid] = {
            "kind": package["kind"],
            "category": metadata.get("category", ""),
        }
    return entries


def expected_navigation_summaries(api_snapshot, tools_catalog, skill_counts, protocol_tool_count):
    api_summary = api_snapshot["summary"]
    tools_summary = tools_catalog["summary"]
    return {
        "reference-api": (
            f"按 {len(api_snapshot['domains'])} 个业务域查 {api_summary['operations']} 个 HTTP 操作、"
            f"{api_summary['parameters']} 个参数说明和已登记响应结构。"
        ),
        "reference-skills": (
            f"按类别查 {skill_counts['total']} 项内置能力（{skill_counts['skills']} 项 Skill 含 "
            f"{skill_counts['masters']} 位投资大师、{skill_counts['workflows']} 项 Workflow、"
            f"{skill_counts['methods']} 项 Method）与使用条件。"
        ),
        "reference-datahub-tools": (
            f"HTTP API、MCP（/mcp）、内部 DSH Agent 与 ./rwb data CLI 四通道共用同一 "
            f"{tools_summary['domains']} 域 {tools_summary['tools']} 工具契约，"
            f"另有 {protocol_tool_count} 个 rwb_* MCP 协议配套工具。"
        ),
    }


def _expected_reference_api_clause(api_summary):
    return (
        f"当前覆盖 {api_summary['operations']} 个操作（含 `local_store` 的 "
        "`/api/research/data/local-store/{status,datasets/{dataset_id}/gaps,sync}` "
        f"三条路由与 UI Phase 2 新增接口）、{api_summary['parameters']} 个业务参数说明和 "
        f"{api_summary['named_response_schemas']} 个已登记命名 `$ref` 2xx 成功响应结构"
        f"（其余 {api_summary['untyped_response_operations']} 个操作的响应 schema 尚未登记）。"
    )


def _expected_doc_version_clauses(api_summary, tools_summary, protocol_tool_count):
    api_clause = (
        f"目前收录 {api_summary['operations']} 个操作（含 3 条 `local_store` 路由与 UI Phase 2 接口）、"
        f"{api_summary['parameters']} 个业务参数说明和 {api_summary['named_response_schemas']} 个已登记的命名 "
        f"`$ref` 2xx 成功响应结构（其余 {api_summary['untyped_response_operations']} 个操作的响应 schema 尚未登记）。"
    )
    tools_clause = (
        f"完整收录 {tools_summary['domains']} 个业务域共 {tools_summary['tools']} 个工具及 "
        f"{protocol_tool_count} 个 `rwb_*` MCP 协议配套工具契约；"
    )
    return api_clause, tools_clause


def sync_navigation_and_summary_pages(
    root, *, api_snapshot, tools_catalog, skill_counts, protocol_tool_count
):
    """Synchronize live counts in docs/manual/navigation.json and summary markdown pages."""
    nav_path = root / "docs/manual/navigation.json"
    navigation = json.loads(nav_path.read_text(encoding="utf-8"))
    navigation["source_revision"] = api_snapshot["source_revision"]
    expected = expected_navigation_summaries(
        api_snapshot, tools_catalog, skill_counts, protocol_tool_count
    )
    for page in navigation.get("pages", []):
        slug = page.get("slug")
        if slug in expected:
            page["summary"] = expected[slug]
    nav_path.write_text(
        json.dumps(navigation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    api_summary = api_snapshot["summary"]
    tools_summary = tools_catalog["summary"]

    ref_api_path = root / "docs/manual/pages/reference-api.md"
    ref_api_md = ref_api_path.read_text(encoding="utf-8")
    new_ref_clause = _expected_reference_api_clause(api_summary)
    updated_ref_md, n_ref = re.subn(
        r"当前覆盖 \d+ 个操作（含 `local_store` 的 "
        r"`/api/research/data/local-store/\{status,datasets/\{dataset_id\}/gaps,sync\}` "
        r"三条路由与 UI Phase 2 新增接口）、\d+ 个业务参数说明和 \d+ 个已登记命名 `\$ref` 2xx 成功响应结构"
        r"（其余 \d+ 个操作的响应 schema 尚未登记）。",
        new_ref_clause,
        ref_api_md,
        count=1,
    )
    if n_ref != 1:
        raise ValueError(
            "Unable to locate API count summary clause in docs/manual/pages/reference-api.md"
        )
    ref_api_path.write_text(updated_ref_md, encoding="utf-8")

    doc_ver_path = root / "docs/manual/pages/documentation-version.md"
    doc_ver_md = doc_ver_path.read_text(encoding="utf-8")
    new_ver_api, new_ver_tools = _expected_doc_version_clauses(
        api_summary, tools_summary, protocol_tool_count
    )
    updated_ver_md, n_ver_api = re.subn(
        r"目前收录 \d+ 个操作（含 3 条 `local_store` 路由与 UI Phase 2 接口）、"
        r"\d+ 个业务参数说明和 \d+ 个已登记的命名 `\$ref` 2xx 成功响应结构"
        r"（其余 \d+ 个操作的响应 schema 尚未登记）。",
        new_ver_api,
        doc_ver_md,
        count=1,
    )
    updated_ver_md, n_ver_tools = re.subn(
        r"完整收录 \d+ 个业务域共 \d+ 个工具及 \d+ 个 `rwb_\*` MCP 协议配套工具契约；",
        new_ver_tools,
        updated_ver_md,
        count=1,
    )
    if n_ver_api != 1 or n_ver_tools != 1:
        raise ValueError(
            "Unable to locate count summary clauses in docs/manual/pages/documentation-version.md"
        )
    doc_ver_path.write_text(updated_ver_md, encoding="utf-8")
    return expected


def check(root):
    """Verify docs/manual/navigation.json and checked-in SSOT summaries match live code."""
    api_snapshot = generate_api_reference_snapshot(root)
    tools_catalog = generate_datahub_tools_catalog(root)
    skill_counts = _skill_summary_counts(_live_skill_entries(root))
    protocol_tool_count = _count_mcp_protocol_tools(root)

    drifts = []
    expected_nav = expected_navigation_summaries(
        api_snapshot, tools_catalog, skill_counts, protocol_tool_count
    )
    navigation = json.loads((root / "docs/manual/navigation.json").read_text(encoding="utf-8"))
    nav_by_slug = {page["slug"]: page for page in navigation.get("pages", [])}
    for slug, expected_summary in expected_nav.items():
        actual_summary = (nav_by_slug.get(slug) or {}).get("summary")
        if actual_summary != expected_summary:
            drifts.append(
                {
                    "file": "docs/manual/navigation.json",
                    "slug": slug,
                    "expected": expected_summary,
                    "actual": actual_summary,
                }
            )

    checked_api = json.loads((root / "docs/manual/api-reference.json").read_text(encoding="utf-8"))
    if checked_api.get("summary") != api_snapshot["summary"]:
        drifts.append(
            {
                "file": "docs/manual/api-reference.json",
                "field": "summary",
                "expected": api_snapshot["summary"],
                "actual": checked_api.get("summary"),
            }
        )

    checked_tools = json.loads(
        (root / "docs/manual/datahub-tools-catalog.json").read_text(encoding="utf-8")
    )
    if checked_tools.get("summary") != tools_catalog["summary"]:
        drifts.append(
            {
                "file": "docs/manual/datahub-tools-catalog.json",
                "field": "summary",
                "expected": tools_catalog["summary"],
                "actual": checked_tools.get("summary"),
            }
        )

    ref_api_md = (root / "docs/manual/pages/reference-api.md").read_text(encoding="utf-8")
    expected_ref_clause = _expected_reference_api_clause(api_snapshot["summary"])
    if expected_ref_clause not in ref_api_md:
        drifts.append(
            {
                "file": "docs/manual/pages/reference-api.md",
                "expected": expected_ref_clause,
            }
        )

    doc_ver_md = (root / "docs/manual/pages/documentation-version.md").read_text(encoding="utf-8")
    expected_ver_api, expected_ver_tools = _expected_doc_version_clauses(
        api_snapshot["summary"], tools_catalog["summary"], protocol_tool_count
    )
    for label, clause in (("api_summary", expected_ver_api), ("tools_summary", expected_ver_tools)):
        if clause not in doc_ver_md:
            drifts.append(
                {
                    "file": "docs/manual/pages/documentation-version.md",
                    "field": label,
                    "expected": clause,
                }
            )

    return {
        "ok": not drifts,
        "drifts": drifts,
        "api_summary": api_snapshot["summary"],
        "tools_summary": tools_catalog["summary"],
        "skills": skill_counts,
        "mcp_protocol_tools": protocol_tool_count,
    }


def sync(root):
    """Synchronize checked-in SSOT JSON and readiness snapshots from live application code."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from core.observability import configure_logging, get_logger

    configure_logging()
    log = get_logger(__name__)

    api_snapshot = generate_api_reference_snapshot(root)
    api_path = root / "docs/manual/api-reference.json"
    api_path.write_text(
        json.dumps(api_snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    tools_catalog = generate_datahub_tools_catalog(root)
    catalog_path = root / "docs/manual/datahub-tools-catalog.json"
    catalog_path.write_text(
        json.dumps(tools_catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    skill_count = sync_skill_reference_readiness(root)
    skill_counts = _skill_summary_counts(_live_skill_entries(root))
    protocol_tool_count = _count_mcp_protocol_tools(root)
    nav_summaries = sync_navigation_and_summary_pages(
        root,
        api_snapshot=api_snapshot,
        tools_catalog=tools_catalog,
        skill_counts=skill_counts,
        protocol_tool_count=protocol_tool_count,
    )
    log.info(
        "documentation_ssot_synced",
        operations=api_snapshot["summary"]["operations"],
        parameters=api_snapshot["summary"]["parameters"],
        tools=tools_catalog["summary"]["tools"],
        skills=skill_count,
        mcp_protocol_tools=protocol_tool_count,
    )
    return {
        "ok": True,
        "api_summary": api_snapshot["summary"],
        "tools_summary": tools_catalog["summary"],
        "skills": skill_count,
        "mcp_protocol_tools": protocol_tool_count,
        "navigation_summaries": nav_summaries,
    }


if __name__ == "__main__":
    try:
        if len(sys.argv) >= 2 and sys.argv[1] == "--sync":
            target_root = Path(sys.argv[2] if len(sys.argv) > 2 else ".").resolve()
            print(json.dumps(sync(target_root), ensure_ascii=False))
        elif len(sys.argv) >= 2 and sys.argv[1] == "--check":
            target_root = Path(sys.argv[2] if len(sys.argv) > 2 else ".").resolve()
            report = check(target_root)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if not report["ok"]:
                raise SystemExit(1)
        else:
            print(
                json.dumps(
                    build(Path(sys.argv[1]).resolve(), json.loads(sys.stdin.readline())),
                    ensure_ascii=False,
                )
            )
    except (OSError, ValueError, KeyError, IndexError) as error:
        print(f"Documentation build failed: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(1) from error
