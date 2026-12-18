"""Fast pre-flight tutorial & workflow research helper for complex GUI tasks (e.g. Blender modeling).

Allows Freefall's Learn-First Blueprint compiler to search & read concise GUI tutorials
BEFORE touching the mouse/keyboard, so the agent learns the full workflow upfront instead
of improvising one click at a time.
"""
from __future__ import annotations

import html
import re
from urllib.parse import quote_plus

import httpx

COMPLEX_TASK_RE = re.compile(
    r"(blender|建模|模型|3d|雕|徽章|教程|制作|设计|photoshop|\bps\b|剪映|premiere|pr\b|"
    r"cad|maya|unity|unreal|figma|绘制|画一个|画一幅|做一张|做一个|海报|ppt|excel|报表|"
    r"动画|材质|渲染|uv|拓扑|修改器|shader|mesh|model|tutorial|sculpt)",
    re.I,
)

BLENDER_GUI_CHEATSHEET = """[Blender 4.x Verified GUI Modeling Reference (English IME required for hotkeys!)]
- Always run `ime en` before pressing single-letter shortcuts in Blender so Chinese IME never intercepts keys!
- Dismiss splash screen & focus 3D Viewport SAFELY: click the upper-left empty 3D Viewport margin `(200, 260)` (NEVER `(450, 450)`, which hits the centered Blender startup splash screen!).
- Scene & Selection: `press a` (Select All), `press alt+a` (Deselect All), `press x` then `wait 120` then `press return` (Delete selected).
- Add Mesh (works in BOTH Chinese & English Blender UI): `press shift+a` opens Add menu (`添加`) -> visually hover/click `网格 (Mesh)` -> click primitive (`柱体 Cylinder`, `经纬球 UV Sphere`, `立方体 Cube`, `平面 Plane`, `圆环 Torus`, `圆锥 Cone`, `圆环面 Circle`). Note: menu sub-items vary in position, so end the macro right after `press shift+a` (or hover `网格`) to click the exact item visually!
- Exact Transforms (100% deterministic — CHAIN IN ONE MACRO! NEVER type comma-separated `X,Y,Z` or `\\n` inside `type`, always transform one axis at a time and use `press return`!):
  - Scale along axis: `press s`, `press z` (or `x`/`y`), `type "0.15"`, `press return`
  - Uniform scale: `press s`, `type "0.85"`, `press return`
  - Exclude axis (scale X&Y only): `press s`, `press shift+z`, `type "0.8"`, `press return`
  - Move along axis: `press g`, `press z`, `type "0.2"`, `press return`
  - Rotate degrees: `press r`, `press x`, `type "90"`, `press return`
  - Duplicate in place & transform: `press shift+d`, `press return`, then immediately `press s`/`press g`...
- Edit Mode Modeling (100% deterministic — CHAIN IN ONE MACRO!):
  - Toggle Edit/Object Mode: `press tab`
  - Selection modes in Edit Mode: `press 1` (Vertex), `press 2` (Edge), `press 3` (Face)
  - Extrude along normal/Z: `press e`, `press z`, `type "0.15"`, `press return`
  - Inset face: `press i`, `type "0.15"`, `press return`
  - Bevel edge/face: `press ctrl+b`, `type "0.05"`, `press return`
  - Fill face: `press f`; Join selected objects (Object Mode): `press ctrl+j`
  - Apply Scale/Transforms (Object Mode): `press ctrl+a` (opens Apply menu)
- Views: `press numpad1` (Front), `press numpad3` (Right), `press numpad7` (Top), `press numpad0` (Camera); middle-mouse drag orbits viewport; scroll zooms.
- Strictly use real GUI menus, viewport, modifiers panel, and shortcuts — NEVER open Blender's Python Console/Scripting tab to run `bpy` code unless explicitly requested!
"""


def needs_blueprint_study(task: str, user_blueprint: str = "") -> bool:
    """Return True when a task benefits from upfront Learn-First Blueprint compilation."""
    if (user_blueprint or "").strip():
        return True
    t = (task or "").strip()
    if len(t) >= 42:
        return True
    return bool(COMPLEX_TASK_RE.search(t))


def domain_reference_notes(task: str) -> str:
    """Return verified local domain GUI reference notes when relevant (zero latency)."""
    t = (task or "").lower()
    notes: list[str] = []
    if "blender" in t or "建模" in t or "3d" in t or "徽章" in t:
        notes.append(BLENDER_GUI_CHEATSHEET)
    return "\n".join(notes).strip()


def _strip_html(raw: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", " ", raw, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


async def fetch_tutorial_notes(
    client: httpx.AsyncClient,
    task: str,
    *,
    timeout_s: float = 4.5,
) -> str:
    """Quickly search for concise GUI tutorial snippets on the web (bounded by `timeout_s`).

    Gracefully returns an empty string on network/proxy timeout so it never blocks execution.
    """
    t = " ".join((task or "").split()).strip()
    if not t:
        return ""

    query = t
    if "blender" in t.lower() and "教程" not in t and "tutorial" not in t.lower():
        query = f"{t} Blender 建模 步骤 快捷键 教程"
    elif "教程" not in t and "tutorial" not in t.lower():
        query = f"{t} 操作步骤 教程"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    snippets: list[str] = []

    # Source 1: DuckDuckGo HTML endpoint (lightweight, parseable, no JS required)
    try:
        resp = await client.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
            headers=headers,
            timeout=timeout_s,
            follow_redirects=True,
        )
        if resp.status_code == 200 and resp.text:
            titles = re.findall(r'class="result__a"[^>]*>([\s\S]*?)</a>', resp.text)
            descs = re.findall(r'class="result__snippet"[^>]*>([\s\S]*?)</(?:a|div|span)>', resp.text)
            for idx in range(min(5, len(titles), len(descs))):
                ti = _strip_html(titles[idx])
                de = _strip_html(descs[idx])
                if ti and de:
                    snippets.append(f"- {ti}: {de}")
    except Exception:
        pass

    # Source 2: Fallback to Bing international/CN text snippets if DDG returned nothing
    if not snippets:
        try:
            resp = await client.get(
                f"https://www.bing.com/search?q={quote_plus(query)}&setlang=zh-Hans",
                headers=headers,
                timeout=timeout_s,
                follow_redirects=True,
            )
            if resp.status_code == 200 and resp.text:
                blocks = re.findall(r'<li class="b_algo"[\s\S]*?</li>', resp.text)
                for blk in blocks[:5]:
                    tm = re.search(r"<h2[^>]*>([\s\S]*?)</h2>", blk)
                    pm = re.search(r"<p[^>]*>([\s\S]*?)</p>", blk)
                    ti = _strip_html(tm.group(1)) if tm else ""
                    de = _strip_html(pm.group(1)) if pm else ""
                    if ti and de:
                        snippets.append(f"- {ti}: {de}")
        except Exception:
            pass

    if not snippets:
        return ""
    return "[Web Tutorial Search Snippets]\n" + "\n".join(snippets[:5])
