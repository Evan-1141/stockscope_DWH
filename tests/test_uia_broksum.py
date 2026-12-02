"""
StockScope — UI Automation (UIA) Proof-of-Concept
==================================================
Evaluates whether Windows UI Automation (UIA) via pywinauto can read
Broker Summary table data from a Stockbit browser tab *without*
screenshots, OCR, or bringing the browser to the foreground.

IMPORTANT:
- Must be run directly from the user's interactive desktop terminal
  (PowerShell / CMD) in the same Windows desktop session as the browser.
- Does NOT modify any production pipeline files (`src/`).
- Does NOT use APIs, network hooks, WebSockets, or HTML/DOM scraping.
- Missing values are NEVER treated as zero — recorded as UNAVAILABLE.

Usage:
  .venv312\\Scripts\\python.exe tests/test_uia_broksum.py

  # Optional: also dump raw Document text nodes (for debugging only)
  .venv312\\Scripts\\python.exe tests/test_uia_broksum.py --dump-all

  # Offline unit tests via pytest:
  .venv312\\Scripts\\python.exe -m pytest tests/test_uia_broksum.py -v
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Iterable

try:
    import pywinauto
    from pywinauto import Desktop
    from pywinauto.controls.uiawrapper import UIAWrapper
    HAS_PYWINAUTO = True
except ImportError:
    HAS_PYWINAUTO = False
    UIAWrapper = Any  # type: ignore

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
UNAVAILABLE = "TIDAK TERSEDIA"

STOCKBIT_KEYWORDS = ["stockbit", "broker summary", "orderbook"]
BROWSER_PROCESSES = {
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "firefox.exe",
    "vivaldi.exe",
    "opera.exe",
    "arc.exe",
}
TABLE_CONTROL_TYPES = {"Table", "DataGrid", "List", "Tree", "Grid"}
ROW_CONTROL_TYPES = {"DataItem", "ListItem", "TreeItem", "Custom", "Group"}

# Non-broker uppercase UI tokens that look like 2-4 uppercase letters
NON_BROKER_TOKENS = {
    "BUY", "SELL", "ALL", "IDX", "NET", "AVG", "VAL", "LOT", "BID", "ASK",
    "OFF", "REG", "NG", "TN", "FD", "DOM", "USD", "IDR", "PDF", "CSV",
    "API", "FAQ", "PRO", "NEW", "TOP", "MAX", "MIN", "VOL", "FREQ", "BVAL",
    "SVAL", "BLOT", "SLOT", "BAVG", "SAVG", "DATE", "TIME", "FROM", "TO",
    "CODE", "SIDE", "SORT", "SYNC", "LIVE", "OPEN", "HIGH", "LOW", "LAST",
    "PREV", "CHG", "PCT", "INFO", "DATA", "MENU", "HOME", "NEWS", "CHAT",
    "HELP", "MORE", "EDIT", "SAVE", "LOAD", "EXIT", "BACK", "NEXT", "PAGE",
}

SENSITIVE_PATTERNS = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),  # email
    re.compile(r"(bearer|token|cookie|sessionid|password|secret)\s*[:=]", re.I),
]

SEPARATOR = "=" * 78
REPORT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "captures", "uia_poc_report.json"
)

BROKER_CODE_RE = re.compile(r"^[A-Z]{2,4}$")
# A value suffix is part of the displayed value (e.g. ``13.62 B``).  This is
# deliberately only a lexical check: the column header, not this regex,
# determines whether it is a value, lot, or average price.
NUMERIC_VALUE_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?\s*[BMKTbmkt]?$")
DASH_TOKENS = {"-", "—", "–", "N/A"}
BROKER_HEADERS = {"b.val", "b.lot", "b.avg", "s.val", "s.lot", "s.avg"}
TARGET_FIELDS = ("broker_code", "value", "lot", "avg_price")


# ---------------------------------------------------------------------------
# Output & Privacy Helpers
# ---------------------------------------------------------------------------
def ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S WITA")


def header(title: str) -> None:
    print(f"\n{SEPARATOR}")
    print(f"  {title}")
    print(f"  {ts()}")
    print(SEPARATOR)


def info(msg: str) -> None:
    print(f"  [INFO] {msg}")


def warn(msg: str) -> None:
    print(f"  [WARN] {msg}")


def fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")


def ok(msg: str) -> None:
    print(f"  [ OK ] {msg}")


def _is_sensitive_text(text: str) -> bool:
    """Reject text that looks like credentials, emails, or tokens."""
    if not text:
        return False
    return any(p.search(text) for p in SENSITIVE_PATTERNS)


def _get_process_name(pid: Optional[int]) -> str:
    """Resolve executable name for a PID without raising."""
    if not pid:
        return ""
    try:
        import psutil
        return (psutil.Process(pid).name() or "").lower()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Session & Window State Helpers
# ---------------------------------------------------------------------------
def check_desktop_session() -> bool:
    """Verify the script runs inside an interactive Windows desktop session."""
    user32 = ctypes.windll.user32
    found_any = [False]

    def enum_cb(hwnd, lParam):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            found_any[0] = True
            return False
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

    if not found_any[0]:
        fail("Tidak dapat melihat jendela desktop dari sesi proses saat ini.")
        fail("Windows UIA terisolasi per Windows Session ID (mis. Session 0/5 vs Session 1).")
        fail("Jalankan skrip ini langsung dari PowerShell/CMD pada desktop Anda:")
        fail(f"  cd \"{os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}\"")
        fail("  .venv312\\Scripts\\python.exe tests\\test_uia_broksum.py")
        return False
    return True


def get_window_focus_state(hwnd: Optional[int]) -> Dict[str, Any]:
    """Check whether a target window handle is foreground, background, or minimized."""
    if not hwnd:
        return {"is_foreground": False, "is_minimized": False, "foreground_hwnd": 0}
    user32 = ctypes.windll.user32
    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    is_minimized = bool(user32.IsIconic(int(hwnd)))
    return {
        "target_hwnd": int(hwnd),
        "foreground_hwnd": fg_hwnd,
        "is_foreground": fg_hwnd == int(hwnd),
        "is_minimized": is_minimized,
    }


# ---------------------------------------------------------------------------
# Phase 1 — Enumerate Browser Windows
# ---------------------------------------------------------------------------
def enumerate_browser_windows() -> Dict[str, Any]:
    """Enumerate top-level browser windows and identify Stockbit candidates."""
    header("PHASE 1: Enumerasi Jendela Browser (Backend UIA)")
    desktop = Desktop(backend="uia")
    all_windows = desktop.windows()
    info(f"Total jendela top-level terlihat: {len(all_windows)}")

    stockbit_matches: List[UIAWrapper] = []
    other_browsers: List[UIAWrapper] = []
    browser_summary: List[Dict[str, Any]] = []

    for w in all_windows:
        try:
            title = (w.element_info.name or "").strip()
            class_name = (w.element_info.class_name or "").strip()
            pid = getattr(w.element_info, "process_id", None)
            proc_name = _get_process_name(pid)
            hwnd = getattr(w.element_info, "handle", None)

            is_browser = proc_name in BROWSER_PROCESSES or "mozilla" in class_name.lower()
            has_stockbit_kw = any(kw in title.lower() for kw in STOCKBIT_KEYWORDS)

            if is_browser or has_stockbit_kw:
                focus_info = get_window_focus_state(hwnd)
                try:
                    rect = w.rectangle()
                    rect_str = f"({rect.left},{rect.top},{rect.width()}x{rect.height()})"
                except Exception:
                    rect_str = "(unknown)"

                entry = {
                    "title": title[:80],
                    "process": proc_name or "unknown",
                    "class_name": class_name,
                    "rect": rect_str,
                    "is_stockbit_match": has_stockbit_kw,
                    "is_foreground": focus_info["is_foreground"],
                    "is_minimized": focus_info["is_minimized"],
                }
                browser_summary.append(entry)

                if has_stockbit_kw:
                    ok(f"Target Stockbit ditemukan: \"{title[:70]}\"")
                    info(
                        f"  proc={proc_name or '?'} | rect={rect_str} | "
                        f"foreground={focus_info['is_foreground']} | "
                        f"minimized={focus_info['is_minimized']}"
                    )
                    stockbit_matches.append(w)
                elif is_browser:
                    info(f"Browser lain: \"{title[:60]}\" ({proc_name})")
                    other_browsers.append(w)
        except Exception:
            continue

    candidates = stockbit_matches if stockbit_matches else other_browsers
    if not candidates:
        fail("Tidak ada jendela browser ditemukan. Pastikan Stockbit terbuka di Chrome/Edge/Brave.")

    return {
        "total_top_level": len(all_windows),
        "stockbit_matches": stockbit_matches,
        "other_browsers": other_browsers,
        "candidates": candidates,
        "browser_summary": browser_summary,
    }


# ---------------------------------------------------------------------------
# Phase 2 — Accessibility Tree & Web Document Inspection
# ---------------------------------------------------------------------------
def find_web_documents(
    root: UIAWrapper,
    max_depth: int = 8,
    _depth: int = 0,
) -> List[UIAWrapper]:
    """Find Chromium/Gecko Document nodes (actual web page content area)."""
    docs: List[UIAWrapper] = []
    try:
        ctrl = root.element_info.control_type or ""
        if ctrl == "Document":
            docs.append(root)
            return docs  # Do not recurse inside a Document looking for another root Document
        if _depth < max_depth:
            for child in root.children():
                docs.extend(find_web_documents(child, max_depth, _depth + 1))
    except Exception:
        pass
    return docs


def collect_uia_nodes(
    root: UIAWrapper,
    max_depth: int = 16,
    max_nodes: int = 15000,
) -> Dict[str, Any]:
    """
    Walk the UIA subtree using iterative DFS to collect:
      - text_nodes: elements with non-empty text (excluding sensitive text)
      - tables: elements matching TABLE_CONTROL_TYPES
      - control_type_counts: breakdown of element types seen
    """
    text_nodes: List[Dict[str, Any]] = []
    tables: List[Tuple[UIAWrapper, int]] = []
    table_node_ids: List[str] = []
    ctrl_counts: Dict[str, int] = {}
    visited = 0
    truncated = False

    # Keep the UIA relationship, not only the text.  A flat accessibility dump
    # is useful for diagnostics, but is unsafe for reconstructing a table.
    node_index: Dict[str, Dict[str, Any]] = {}
    root_id = "root"
    stack: List[Tuple[UIAWrapper, int, Optional[str], int]] = [(root, 0, None, 0)]
    while stack:
        el, depth, parent_id, sibling_index = stack.pop()
        visited += 1
        if visited > max_nodes:
            truncated = True
            break

        try:
            ctrl = el.element_info.control_type or "Unknown"
            ctrl_counts[ctrl] = ctrl_counts.get(ctrl, 0) + 1

            name = (el.element_info.name or "").strip()
            # Also try LegacyIAccessible / ValuePattern if Name is empty on DataItem/Text
            if not name and ctrl in {"Text", "DataItem", "Edit", "Custom"}:
                try:
                    val = el.legacy_properties().get("Value", "")
                    if isinstance(val, str):
                        name = val.strip()
                except Exception:
                    pass

            runtime = getattr(el.element_info, "runtime_id", None)
            node_id = "uia:" + ".".join(str(x) for x in runtime) if runtime else f"node:{visited}"
            # A malformed provider can repeat RuntimeId values. Keep both
            # nodes and preserve the UIA-provided id as diagnostic metadata.
            if node_id in node_index:
                node_id = f"{node_id}:duplicate:{visited}"
            rect_info = None
            try:
                r = el.rectangle()
                if r.width() > 0 and r.height() > 0:
                    rect_info = {"left": int(r.left), "top": int(r.top), "right": int(r.right),
                                 "bottom": int(r.bottom), "center_x": (r.left + r.right) / 2.0,
                                 "center_y": (r.top + r.bottom) / 2.0}
            except Exception:
                pass
            node = {"id": node_id, "parent_id": parent_id, "sibling_index": sibling_index,
                    "text": name if not _is_sensitive_text(name) else "", "control_type": ctrl,
                    "depth": depth, "rect": rect_info,
                    "automation_id": getattr(el.element_info, "automation_id", "") or "",
                    # These are useful when Chromium exposes a virtualized row.
                    # They are diagnostic evidence only; extraction never joins
                    # cells purely by coordinates.
                    "runtime_id": list(runtime) if runtime else None,
                    "class_name": getattr(el.element_info, "class_name", "") or ""}
            try:
                value_iface = getattr(el, "iface_value", None)
                value = getattr(value_iface, "CurrentValue", None) if value_iface else None
                if value not in (None, ""):
                    node["value_pattern_value"] = str(value).strip()
                    if not node["text"] and ctrl in {"DataItem", "Text", "Custom"}:
                        node["text"] = str(value).strip()
            except Exception:
                node["value_pattern_value"] = None
            node_index[node_id] = node
            if ctrl in TABLE_CONTROL_TYPES:
                tables.append((el, depth))
                table_node_ids.append(node_id)
            if name and not _is_sensitive_text(name):
                text_nodes.append(node)

            if depth < max_depth:
                children = el.children()
                # Push reversed so left-to-right / top-to-bottom order is preserved
                for child_index, child in reversed(list(enumerate(children))):
                    stack.append((child, depth + 1, node_id, child_index))
        except Exception:
            continue

    return {
        "visited_nodes": visited,
        "truncated": truncated,
        "text_nodes": text_nodes,
        "node_index": node_index,
        "tables": tables,
        "table_node_ids": table_node_ids,
        "control_type_counts": ctrl_counts,
    }


def probe_table_patterns(
    tables: List[Tuple[UIAWrapper, int]],
    table_node_ids: Optional[List[str]] = None,
    node_index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Probe UIA table patterns and retain identity/parent evidence for audits."""
    details: List[Dict[str, Any]] = []
    for index, (tbl, depth) in enumerate(tables[:10]):
        tname = (tbl.element_info.name or "").strip()[:80]
        tctrl = tbl.element_info.control_type or ""
        entry: Dict[str, Any] = {
            "control_type": tctrl,
            "name": tname,
            "depth": depth,
            "grid_pattern": None,
            "row_samples": [],
        }
        if table_node_ids and index < len(table_node_ids):
            entry["node_id"] = table_node_ids[index]
            if node_index:
                table_node = node_index.get(table_node_ids[index], {})
                entry["parent_id"] = table_node.get("parent_id")
                entry["runtime_id"] = table_node.get("runtime_id")
                entry["bounding_rectangle"] = table_node.get("rect")
                entry["dataitem_metadata"] = [
                    {
                        key: row.get(key) for key in (
                            "id", "parent_id", "sibling_index", "control_type", "text",
                            "runtime_id", "automation_id", "class_name", "rect",
                        )
                    }
                    for row in node_index.values()
                    if row.get("parent_id") == table_node_ids[index]
                    and row.get("control_type") in ROW_CONTROL_TYPES
                ]

        try:
            if hasattr(tbl, "column_count") and hasattr(tbl, "row_count"):
                rows = tbl.row_count()
                cols = tbl.column_count()
                entry["grid_pattern"] = {"rows": rows, "cols": cols}
                for r in range(min(rows, 10)):
                    cells = []
                    for c in range(cols):
                        try:
                            cell = tbl.get_item(r, c)
                            cells.append((cell.element_info.name or "").strip() or UNAVAILABLE)
                        except Exception:
                            cells.append(UNAVAILABLE)
                    entry["row_samples"].append(cells)
        except Exception as e:
            entry["grid_error"] = str(e)

        if not entry["row_samples"]:
            try:
                kids = tbl.children()
                entry["direct_children_count"] = len(kids)
                for kid in kids[:8]:
                    kname = (kid.element_info.name or "").strip()[:60]
                    kctrl = kid.element_info.control_type or ""
                    entry["row_samples"].append(f"[{kctrl}] {kname or UNAVAILABLE}")
            except Exception:
                pass

        details.append(entry)
    return details


# ---------------------------------------------------------------------------
# Phase 3 — Structured Broker Summary Extraction
# ---------------------------------------------------------------------------
def _is_candidate_broker_code(token: str) -> bool:
    """Return True if token matches IDX 2-4 letter broker code pattern."""
    clean = token.strip().upper()
    return bool(BROKER_CODE_RE.match(clean)) and clean not in NON_BROKER_TOKENS


def _is_numeric_token(token: str) -> bool:
    """Return True if token looks like a lot, abbreviated value (B/M/K), or price."""
    clean = token.strip()
    if clean in DASH_TOKENS:
        return False
    if not clean or clean in {"-", "—", "N/A"}:
        return False
    return bool(NUMERIC_VALUE_RE.match(clean))


def _legacy_flat_extraction_rejected(
    text_nodes: List[Dict[str, Any]],
    node_index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract only UIA rows proven to be descendants of Broker Summary.

    Coordinates are deliberately not used to join global text.  They are merely
    retained for diagnosing a provider which has flattened/virtualised its tree.
    A flattened tree returns no rows rather than guessed financial data.
    """
    nodes = node_index or {n.get("id", f"fixture:{i}"): n for i, n in enumerate(text_nodes)}
    children: Dict[Optional[str], List[Dict[str, Any]]] = {}
    for n in nodes.values():
        children.setdefault(n.get("parent_id"), []).append(n)
    for group in children.values(): group.sort(key=lambda n: n.get("sibling_index", 0))

    def descendants(node_id: str) -> List[Dict[str, Any]]:
        out, todo = [], list(reversed(children.get(node_id, [])))
        while todo:
            n = todo.pop(); out.append(n); todo.extend(reversed(children.get(n.get("id"), [])))
        return out
    def ancestors(node: Dict[str, Any]) -> List[Dict[str, Any]]:
        out=[]; pid=node.get("parent_id")
        while pid in nodes: out.append(nodes[pid]); pid=nodes[pid].get("parent_id")
        return out
    def leaves(node_id: str) -> List[str]:
        return [n.get("text", "").strip() for n in descendants(node_id) if n.get("text", "").strip() and not children.get(n.get("id"))]
    def side_for(node: Dict[str, Any]) -> Optional[str]:
        text=" ".join(leaves(node.get("id", ""))).lower()
        if "buyer" in text or "buy" in text: return "Buyer"
        if "seller" in text or "sell" in text: return "Seller"
        for parent in ancestors(node):
            label=(parent.get("text") or "").lower()
            if "buyer" in label: return "Buyer"
            if "seller" in label: return "Seller"
        return None
    anchors=[n for n in nodes.values() if "broker summary" in (n.get("text") or "").lower()]
    container_id=None
    for anchor in anchors:
        for candidate in [anchor] + ancestors(anchor):
            content=descendants(candidate["id"])
            labels=" ".join(x.get("text", "").lower() for x in content)
            if "buyer" in labels and "seller" in labels and any(x.get("control_type") in ROW_CONTROL_TYPES for x in content):
                container_id=candidate["id"]; break
        if container_id: break
    if not container_id:
        return {"rows": [], "field_availability": {k: False for k in ("broker_code", "lot", "val", "avg_price")},
                "anchor_keywords": [a.get("text") for a in anchors], "rejection_reason": "Broker Summary container/row hierarchy not exposed"}

    result=[]
    for row in descendants(container_id):
        if row.get("control_type") not in {"DataItem", "ListItem", "TreeItem"}: continue
        tokens=leaves(row["id"])
        codes=[t.upper() for t in tokens if _is_candidate_broker_code(t)]
        if len(codes) != 1: continue
        side=side_for(row)
        if side is None: continue
        values=[None if t.strip() in {"-", "—", "–", "N/A"} else t.strip() for t in tokens if _is_numeric_token(t) or t.strip() in {"-", "—", "–", "N/A"}]
        # Stockbit columns are broker | value | lot | average. A field is only
        # assigned by its ordinal cell in this *same* DataItem row.
        value, lot, avg=(values+[None, None, None])[:3]
        result.append({"side": side, "broker_code": codes[0], "val": value, "lot": lot,
                       "avg_price": avg, "raw_tokens": tokens, "uia_row_id": row["id"]})
    availability={k:any(r[k] is not None for r in result) for k in ("broker_code", "lot", "val", "avg_price")}
    return {"rows": result, "field_availability": availability,
            "anchor_keywords": [a.get("text") for a in anchors], "container_id": container_id,
            "rejection_reason": None}


# ---------------------------------------------------------------------------
# Phase 4 — Background Reading Probe (Non-Focused)
# ---------------------------------------------------------------------------
def _normalise_nodes(
    text_nodes: List[Dict[str, Any]], node_index: Optional[Dict[str, Dict[str, Any]]]
) -> Dict[str, Dict[str, Any]]:
    """Build an index without fabricating missing parent/child relationships."""
    source: Iterable[Dict[str, Any]] = (node_index or {}).values() if node_index else text_nodes
    output: Dict[str, Dict[str, Any]] = {}
    for index, raw in enumerate(source):
        node = dict(raw)
        node["id"] = str(node.get("id") or f"fixture:{index}")
        node.setdefault("sibling_index", index)
        output[node["id"]] = node
    return output


def _empty_side(status: str = "not_exposed") -> Dict[str, Any]:
    return {"broker_code": None, "value": None, "lot": None, "avg_price": None,
            "field_status": {field: status for field in TARGET_FIELDS}}


def _read_ordered_side(cells: List[str], source: str) -> Dict[str, Any]:
    """Map one known side strictly by its UIA cell order, never number shape."""
    side = _empty_side()
    cells = [cell.strip() for cell in cells]
    if not cells:
        return side
    code_cell = cells[0]
    if _is_candidate_broker_code(code_cell):
        side["broker_code"] = code_cell.upper()
        side["field_status"]["broker_code"] = "value"
    elif code_cell in DASH_TOKENS:
        side["field_status"]["broker_code"] = "displayed_dash"
    else:
        side["field_status"]["broker_code"] = "invalid_or_missing"
    # An absent UIA node makes a later ordinal field ambiguous; an explicit dash
    # instead means the display reports unavailable, never a numeric zero.
    if len(cells) > 4:
        side["field_status"].update({field: "ambiguous_structure" for field in ("value", "lot", "avg_price")})
        return side
    for field, token in zip(("value", "lot", "avg_price"), cells[1:]):
        if token in DASH_TOKENS:
            side["field_status"][field] = "displayed_dash"
        elif _is_numeric_token(token):
            side[field] = token
            side["field_status"][field] = "value"
        else:
            side["field_status"][field] = "invalid_cell"
    if len(cells) < 4:
        for field in ("value", "lot", "avg_price"):
            if side["field_status"][field] == "not_exposed":
                side["field_status"][field] = "incomplete_structure"
    side["source"] = source
    return side


def _row_cells(tokens: List[str]) -> List[str]:
    """Remove only repeated adjacent broker labels (UIA Name + child echo).

    UIA providers sometimes expose the same broker code twice in a DataItem's
    descendants. Do not otherwise compact cells: dashes are positional values.
    """
    output: List[str] = []
    for token in tokens:
        token = token.strip()
        if (output and _is_candidate_broker_code(token)
                and output[-1].upper() == token.upper()):
            continue
        output.append(token)
    return output


def _parse_display_row(tokens: List[str], row_id: str) -> Optional[Dict[str, Any]]:
    """Map a UIA row by its two fixed four-cell display groups.

    Group order comes from the Broker Summary header: B.Code/B.Val/B.Lot/B.Avg,
    then S.Code/S.Val/S.Lot/S.Avg. Incomplete groups retain their ordinal
    slots; a shortened row is accepted only when a broker code anchors a side.
    """
    cells = _row_cells([token for token in tokens if token])
    if len(cells) > 8:
        return None
    if not cells:
        return None

    buy_cells, sell_cells = cells[:4], cells[4:8]
    buy_code_at_zero = bool(buy_cells and _is_candidate_broker_code(buy_cells[0]))
    sell_code_at_four = bool(sell_cells and _is_candidate_broker_code(sell_cells[0]))
    # Reject codes appearing in a value/lot/average slot; never infer a shifted row.
    if any(_is_candidate_broker_code(cell) for cell in buy_cells[1:]) or any(
        _is_candidate_broker_code(cell) for cell in sell_cells[1:]
    ):
        return None
    if not buy_code_at_zero and not sell_code_at_four:
        return None

    buy = _read_ordered_side(buy_cells, row_id)
    sell = _read_ordered_side(sell_cells, row_id)
    return {"buy": buy, "sell": sell, "raw_tokens": tokens, "uia_row_id": row_id}


def extract_structured_broker_rows(
    text_nodes: List[Dict[str, Any]],
    node_index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract paired display rows only from the verified Broker Summary table.

    Coordinates are retained as diagnostics, but global codes/numbers are never
    joined by position. A flattened/virtualized tree is rejected conservatively.
    """
    nodes = _normalise_nodes(text_nodes, node_index)
    children: Dict[Optional[str], List[Dict[str, Any]]] = {}
    for node in nodes.values():
        children.setdefault(node.get("parent_id"), []).append(node)
    for group in children.values():
        group.sort(key=lambda node: (node.get("sibling_index", 0), node["id"]))

    def descendants(node_id: str) -> List[Dict[str, Any]]:
        output: List[Dict[str, Any]] = []
        pending = list(reversed(children.get(node_id, [])))
        while pending:
            item = pending.pop()
            output.append(item)
            pending.extend(reversed(children.get(item["id"], [])))
        return output

    def ancestors(node: Dict[str, Any]) -> List[Dict[str, Any]]:
        output: List[Dict[str, Any]] = []
        parent_id = node.get("parent_id")
        while parent_id in nodes:
            item = nodes[parent_id]
            output.append(item)
            parent_id = item.get("parent_id")
        return output

    def leaf_texts(node_id: str) -> List[str]:
        return [item.get("text", "").strip() for item in descendants(node_id)
                if item.get("text", "").strip() and not children.get(item["id"])]

    def all_labels(node_id: str) -> set[str]:
        return {item.lower() for item in leaf_texts(node_id)}

    anchors = [node for node in nodes.values() if "broker summary" in (node.get("text") or "").lower()]
    container: Optional[Dict[str, Any]] = None
    for anchor in anchors:
        for candidate in ancestors(anchor):
            # Document is broad enough to include navigation, tickers, and charts.
            if candidate.get("control_type") == "Document":
                break
            if BROKER_HEADERS.issubset(all_labels(candidate["id"])) and any(
                item.get("control_type") in TABLE_CONTROL_TYPES for item in descendants(candidate["id"])
            ):
                container = candidate
                break
        if container:
            break

    base: Dict[str, Any] = {
        "rows": [], "field_availability": {field: False for field in TARGET_FIELDS},
        "anchor_keywords": [anchor.get("text") for anchor in anchors],
        "container_id": container.get("id") if container else None,
        "table_id": None, "rejection_reason": None,
    }
    if not container:
        base["rejection_reason"] = "Broker Summary header/column/table hierarchy not exposed"
        return base

    candidates: List[Tuple[int, Dict[str, Any], List[Dict[str, Any]]]] = []
    for table in (item for item in descendants(container["id"]) if item.get("control_type") in TABLE_CONTROL_TYPES):
        direct_rows = [item for item in children.get(table["id"], []) if item.get("control_type") in ROW_CONTROL_TYPES]
        score = sum(
            _parse_display_row(leaf_texts(row["id"]), row["id"]) is not None
            for row in direct_rows
        )
        if score:
            candidates.append((score, table, direct_rows))
    if not candidates:
        base["rejection_reason"] = "Broker Summary table rows are flattened, incomplete, or virtualized"
        return base
    candidates.sort(key=lambda item: item[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        base["rejection_reason"] = "Multiple Broker Summary tables have indistinguishable row structure"
        return base

    _, table, table_rows = candidates[0]
    records: List[Dict[str, Any]] = []
    for row in table_rows:
        tokens = [token for token in leaf_texts(row["id"]) if token]
        record = _parse_display_row(tokens, row["id"])
        if record:
            records.append(record)

    base["rows"] = records
    base["table_id"] = table["id"]
    base["field_availability"] = {
        field: any(record[side][field] is not None for record in records for side in ("buy", "sell"))
        for field in TARGET_FIELDS
    }
    if not records:
        base["rejection_reason"] = "No structurally valid Broker Summary display row found"
    return base


def probe_background_reading(
    window: UIAWrapper,
    target_doc: Optional[UIAWrapper],
) -> Dict[str, Any]:
    """
    Test reading the UIA tree WITHOUT calling set_focus() / SetForegroundWindow().
    Records whether the browser was unfocused (background) or minimized.
    """
    header("PHASE 4: Pengujian Pembacaan di Latar Belakang (Tanpa Fokus)")
    hwnd = getattr(window.element_info, "handle", None)
    focus_state = get_window_focus_state(hwnd)

    if focus_state["is_minimized"]:
        warn("Jendela browser saat ini MINIMIZED — Chromium biasanya menghentikan render tree.")
    elif not focus_state["is_foreground"]:
        ok("Jendela browser TIDAK difokuskan (berjalan di background).")
    else:
        warn("Jendela browser saat ini masih menjadi fokus aktif (foreground).")
        info("Tip: Jalankan skrip dari jendela terminal agar terminal menjadi foreground.")

    start = time.time()
    probe_root = target_doc if target_doc is not None else window
    probe = collect_uia_nodes(probe_root, max_depth=14, max_nodes=10000)
    elapsed = time.time() - start

    extracted = extract_structured_broker_rows(probe["text_nodes"], probe.get("node_index"))
    row_count = len(extracted["rows"])
    node_count = len(probe["text_nodes"])

    if node_count > 0:
        ok(
            f"Pembacaan selesai dalam {elapsed:.2f}s: "
            f"{node_count} text node, {row_count} baris broker terstruktur."
        )
    else:
        fail("Pembacaan tidak menemukan text node apa pun.")

    return {
        "browser_was_unfocused": not focus_state["is_foreground"],
        "browser_was_minimized": focus_state["is_minimized"],
        "elapsed_seconds": round(elapsed, 2),
        "text_nodes_read": node_count,
        "structured_rows_read": row_count,
        "success": node_count > 0 and row_count > 0,
    }


# ---------------------------------------------------------------------------
# Terminal Display & Report Persistence
# ---------------------------------------------------------------------------
def print_structured_table(rows: List[Dict[str, Any]], max_rows: int = 25) -> None:
    """Print extracted rows in a clean aligned terminal table."""
    if not rows:
        fail("Tidak ada baris Broker Summary terstruktur yang dapat direkonstruksi.")
        return

    print()
    print(f"  {'No':>3} | {'Buy broker':<10} | {'Buy value':>11} | {'Buy lot':>10} | {'Buy avg':>10} | {'Sell broker':<11} | {'Sell value':>11} | {'Sell lot':>10} | {'Sell avg':>10}")
    print(f"  {'-'*3}-+-{'-'*10}-+-{'-'*11}-+-{'-'*10}-+-{'-'*10}-+-{'-'*11}-+-{'-'*11}-+-{'-'*10}-+-{'-'*10}")
    for idx, r in enumerate(rows[:max_rows], start=1):
        buy, sell = r["buy"], r["sell"]
        def shown(side: Dict[str, Any], field: str) -> str:
            return str(side[field]) if side[field] is not None else UNAVAILABLE
        print(f"  {idx:>3} | {shown(buy, 'broker_code'):<10} | {shown(buy, 'value'):>11} | {shown(buy, 'lot'):>10} | {shown(buy, 'avg_price'):>10} | {shown(sell, 'broker_code'):<11} | {shown(sell, 'value'):>11} | {shown(sell, 'lot'):>10} | {shown(sell, 'avg_price'):>10}")
    if len(rows) > max_rows:
        info(f"... dan {len(rows) - max_rows} baris lainnya.")


def _save_report(report: Dict[str, Any]) -> None:
    header("STRUCTURED REPORT (JSON)")
    summary = {
        "timestamp": report.get("timestamp"),
        "pywinauto_version": report.get("pywinauto_version"),
        "conclusion": report.get("conclusion"),
        "validation_status": report.get("validation_status"),
        "field_visibility_diagnostic": report.get("field_visibility_diagnostic"),
        "criteria": report.get("criteria"),
        "field_availability": report.get("field_availability"),
        "phase_summary": report.get("phase_summary"),
    }
    print(json.dumps(summary, indent=2, default=str, ensure_ascii=False))

    try:
        os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
        with open(REPORT_PATH, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str, ensure_ascii=False)
        info(f"Laporan lengkap tersimpan di: {REPORT_PATH}")
    except Exception as e:
        warn(f"Gagal menyimpan file laporan: {e}")


# ---------------------------------------------------------------------------
# Main Runner
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(
        description="StockScope UIA Proof-of-Concept for Broker Summary"
    )
    parser.add_argument(
        "--dump-all",
        action="store_true",
        help="Tampilkan semua text node dari subtree Document",
    )
    args = parser.parse_args()
    dump_all = args.dump_all or os.getenv("UIA_DUMP_ALL", "").lower() in {"1", "true", "yes"}

    print("\n" + "#" * 78)
    print("  STOCKSCOPE — WINDOWS UI AUTOMATION (UIA) PROOF-OF-CONCEPT")
    print("  Evaluasi Ekstraksi Broker Summary Stockbit via pywinauto")
    print("  " + ts())
    print("#" * 78)

    if not HAS_PYWINAUTO:
        fail("pywinauto tidak terpasang di environment .venv312.")
        return 1

    header("PRE-CHECK: Validasi Desktop Session")
    if not check_desktop_session():
        return 2
    ok("Berjalan pada interactive desktop session.")

    report: Dict[str, Any] = {
        "timestamp": ts(),
        "pywinauto_version": pywinauto.__version__,
        "phase_summary": {},
        "assignment_alignment": {
            "priority": "broker_summary_for_multiple_tickers_before_orderbook",
            "capture_window_wita": "after_market_close; target validation window 18:00-19:00",
            "orderbook_phase": "after broker summary; row count configurable, initial target 4 rows",
            "database_schema": "unchanged",
            "multi_ticker_capture": "not_enabled; ticker navigation and identity validation are not implemented or verified",
            "production_pipeline_integration": "not_done",
            "accuracy_against_visible_stockbit_rows": "not_verified",
        },
    }

    # Phase 1
    p1 = enumerate_browser_windows()
    report["phase_summary"]["1_window_search"] = {
        "total_top_level": p1["total_top_level"],
        "stockbit_matches": len(p1["stockbit_matches"]),
        "browser_windows": p1["browser_summary"],
    }
    if not p1["candidates"]:
        report["conclusion"] = "BLOCKED — Tidak ada jendela browser terdeteksi"
        _save_report(report)
        return 3

    target_win = p1["candidates"][0]
    info(f"Menginspeksi jendela: \"{(target_win.element_info.name or '')[:70]}\"")

    # Phase 2
    header("PHASE 2: Inspeksi Accessibility Tree & Node Document")
    t0 = time.time()
    docs = find_web_documents(target_win, max_depth=8)
    info(f"Node UIA ControlType='Document' ditemukan: {len(docs)}")

    if docs:
        probe_root = docs[0]
        ok(f"Menelusuri konten web di dalam Document: \"{(probe_root.element_info.name or '')[:60]}\"")
        tree_res = collect_uia_nodes(probe_root, max_depth=16)
    else:
        warn("Tidak ditemukan node ControlType='Document'.")
        warn("Menelusuri langsung dari root jendela browser untuk bukti diagnostik...")
        probe_root = None
        tree_res = collect_uia_nodes(target_win, max_depth=10)

    walk_sec = round(time.time() - t0, 2)
    text_nodes = tree_res["text_nodes"]
    tables = tree_res["tables"]

    info(f"Selesai dalam {walk_sec}s | Total node dikunjungi: {tree_res['visited_nodes']} | Text node: {len(text_nodes)} | Table/Grid: {len(tables)}")
    info(f"Distribusi ControlType: {dict(sorted(tree_res['control_type_counts'].items(), key=lambda kv: -kv[1])[:12])}")

    table_details = probe_table_patterns(
        tables, tree_res.get("table_node_ids"), tree_res.get("node_index")
    )
    report["phase_summary"]["2_tree_inspection"] = {
        "document_nodes_found": len(docs),
        "walk_time_seconds": walk_sec,
        "visited_nodes": tree_res["visited_nodes"],
        "truncated": tree_res["truncated"],
        "text_nodes_count": len(text_nodes),
        "table_elements_count": len(tables),
        "control_type_counts": tree_res["control_type_counts"],
        "table_details": table_details,
    }

    if not text_nodes:
        fail("BUKTI KEGAGALAN: Accessibility tree tidak mengekspos text node konten tabel.")
        fail("Kemungkinan penyebab:")
        fail("  1. Accessibility renderer Chrome/Edge tidak aktif (cek chrome://accessibility).")
        fail("  2. Tabel Stockbit dirender pada Canvas/WebGL atau komponen terisolasi.")
        report["conclusion"] = "NOT VIABLE — Accessibility tree kosong"
        _save_report(report)
        return 0

    # Phase 3
    header("PHASE 3: Ekstraksi Terstruktur Broker Summary")
    extracted = extract_structured_broker_rows(text_nodes, tree_res.get("node_index"))
    rows = extracted["rows"]
    avail = extracted["field_availability"]

    info(f"Anchor keyword ditemukan ({len(extracted['anchor_keywords'])}): {extracted['anchor_keywords'][:10]}")
    info(f"Container Broker Summary: {extracted.get('container_id') or UNAVAILABLE}")
    if extracted.get("rejection_reason"):
        warn(f"Ekstraksi ditolak secara konservatif: {extracted['rejection_reason']}")
    print("\n  Ketersediaan Kolom Target:")
    for field, is_avail in avail.items():
        status_txt = "TERSEDIA" if is_avail else UNAVAILABLE
        print(f"    - {field:<12}: {status_txt}")

    print_structured_table(rows)

    report["field_availability"] = avail
    report["extracted_rows_sample"] = rows[:30]
    report["phase_summary"]["3_extraction"] = {
        "structured_rows_count": len(rows),
        "container_id": extracted.get("container_id"),
        "table_id": extracted.get("table_id"),
        "rejection_reason": extracted.get("rejection_reason"),
        "anchor_keywords": extracted["anchor_keywords"][:15],
    }

    # Phase 4
    bg_res = probe_background_reading(target_win, probe_root)
    report["phase_summary"]["4_background_reading"] = bg_res

    # Conclusion
    header("KESIMPULAN KELAYAKAN UI AUTOMATION")
    criteria = {
        "document_node_exposed": len(docs) > 0,
        "broker_codes_available": avail["broker_code"],
        "lot_available": avail["lot"],
        "value_available": avail["value"],
        "avg_price_available": avail["avg_price"],
        "structured_rows >= 3": len(rows) >= 3,
        "background_reading_unfocused": bg_res["browser_was_unfocused"] and bg_res["success"],
    }
    visibility_count = sum([
        criteria["document_node_exposed"],
        criteria["broker_codes_available"],
        criteria["lot_available"],
        criteria["value_available"],
        criteria["avg_price_available"],
    ])

    for k, passed in criteria.items():
        print(f"  [{'OK' if passed else 'NO'}] {k}")

    accessibility_status = "BERHASIL" if text_nodes else "GAGAL"
    extraction_status = "BERHASIL" if rows and not extracted.get("rejection_reason") else "GAGAL"
    # A UIA dump alone cannot establish visual equality.  This is deliberately
    # not promoted by availability counts; a reviewer must compare current
    # Stockbit rows manually before this status may become TERVERIFIKASI.
    accuracy_status = "BELUM TERVERIFIKASI"
    verdict = (
        f"Accessibility {accessibility_status}; ekstraksi terstruktur {extraction_status}; "
        f"akurasi terhadap tampilan {accuracy_status}"
    )
    warn(f"Status PoC: {verdict}")
    info(f"Diagnostik ketersediaan UIA: {visibility_count}/5 (bukan skor akurasi)")
    report["validation_status"] = {
        "accessibility": accessibility_status,
        "structured_extraction": extraction_status,
        "display_accuracy": accuracy_status,
        "manual_comparison_required": True,
    }
    report["conclusion"] = verdict
    report["field_visibility_diagnostic"] = {
        "visible_criteria": visibility_count,
        "total_criteria": 5,
        "interpretation": "diagnostic_only_not_record_accuracy_or_viability_score",
    }
    report["criteria"] = criteria
    _save_report(report)

    if dump_all:
        header("FULL DOCUMENT TEXT DUMP")
        for i, node in enumerate(text_nodes[:300], start=1):
            print(f"  [{i:3d}] d={node['depth']} [{node['control_type']}] \"{node['text'][:100]}\"")

    return 0


# ---------------------------------------------------------------------------
# Offline Pytest Unit Tests (for UIA extraction & missing-value logic)
# ---------------------------------------------------------------------------
def _legacy_test_missing_fields_marked_unavailable_not_zero():
    """Ensure missing UIA numeric cells remain None (never converted to 0)."""
    nodes = [
        {
            "text": "Buyer",
            "control_type": "Text",
            "depth": 5,
            "rect": {"left": 100, "top": 100, "right": 180, "bottom": 120, "center_x": 140.0, "center_y": 110.0},
        },
        {
            "text": "YP",
            "control_type": "DataItem",
            "depth": 6,
            "rect": {"left": 100, "top": 150, "right": 140, "bottom": 170, "center_x": 120.0, "center_y": 160.0},
        },
        # Only lot is present; val and avg_price are missing
        {
            "text": "12,500",
            "control_type": "DataItem",
            "depth": 6,
            "rect": {"left": 220, "top": 150, "right": 290, "bottom": 170, "center_x": 255.0, "center_y": 160.0},
        },
    ]
    res = extract_structured_broker_rows(nodes)
    assert len(res["rows"]) == 1
    row = res["rows"][0]
    assert row["broker_code"] == "YP"
    assert row["lot"] == "12,500"
    assert row["val"] is None
    assert row["avg_price"] is None
    assert res["field_availability"]["broker_code"] is True
    assert res["field_availability"]["lot"] is True
    assert res["field_availability"]["val"] is False
    assert res["field_availability"]["avg_price"] is False


def _legacy_test_extract_structured_broker_rows_side_by_side():
    """Ensure Buyer and Seller rows side-by-side are separated and extracted cleanly."""
    nodes = [
        {"text": "Buyer", "control_type": "Text", "depth": 5, "rect": {"left": 50, "top": 100, "right": 150, "bottom": 120, "center_x": 100.0, "center_y": 110.0}},
        {"text": "Seller", "control_type": "Text", "depth": 5, "rect": {"left": 500, "top": 100, "right": 600, "bottom": 120, "center_x": 550.0, "center_y": 110.0}},
        # Buyer row: YP | 15.2B | 16,500 | 9,200
        {"text": "YP", "control_type": "DataItem", "depth": 6, "rect": {"left": 50, "top": 150, "right": 90, "bottom": 170, "center_x": 70.0, "center_y": 160.0}},
        {"text": "15.2B", "control_type": "DataItem", "depth": 6, "rect": {"left": 110, "top": 150, "right": 170, "bottom": 170, "center_x": 140.0, "center_y": 160.0}},
        {"text": "16,500", "control_type": "DataItem", "depth": 6, "rect": {"left": 190, "top": 150, "right": 260, "bottom": 170, "center_x": 225.0, "center_y": 160.0}},
        {"text": "9,200", "control_type": "DataItem", "depth": 6, "rect": {"left": 280, "top": 150, "right": 340, "bottom": 170, "center_x": 310.0, "center_y": 160.0}},
        # Seller row: CC | 10.1B | 11,000 | 9,180
        {"text": "CC", "control_type": "DataItem", "depth": 6, "rect": {"left": 500, "top": 150, "right": 540, "bottom": 170, "center_x": 520.0, "center_y": 160.0}},
        {"text": "10.1B", "control_type": "DataItem", "depth": 6, "rect": {"left": 560, "top": 150, "right": 620, "bottom": 170, "center_x": 590.0, "center_y": 160.0}},
        {"text": "11,000", "control_type": "DataItem", "depth": 6, "rect": {"left": 640, "top": 150, "right": 710, "bottom": 170, "center_x": 675.0, "center_y": 160.0}},
        {"text": "9,180", "control_type": "DataItem", "depth": 6, "rect": {"left": 730, "top": 150, "right": 790, "bottom": 170, "center_x": 760.0, "center_y": 160.0}},
    ]
    res = extract_structured_broker_rows(nodes)
    assert len(res["rows"]) == 2
    buyer, seller = res["rows"][0], res["rows"][1]
    assert buyer["side"] == "Buyer" and buyer["broker_code"] == "YP"
    assert buyer["val"] == "15.2B" and buyer["lot"] == "16,500" and buyer["avg_price"] == "9,200"
    assert seller["side"] == "Seller" and seller["broker_code"] == "CC"
    assert seller["val"] == "10.1B" and seller["lot"] == "11,000" and seller["avg_price"] == "9,180"


def _observed_fixture_nodes() -> List[Dict[str, Any]]:
    fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", "uia_broker_summary_observed.json")
    with open(fixture_path, encoding="utf-8") as fixture_file:
        return json.load(fixture_file)["nodes"]


def _extract_fixture(nodes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    nodes = nodes or _observed_fixture_nodes()
    node_index = {node["id"]: node for node in nodes}
    return extract_structured_broker_rows(nodes, node_index)


def test_extracts_complete_side_by_side_record_from_observed_hierarchy():
    result = _extract_fixture()
    assert result["container_id"] == "panel"
    assert result["table_id"] == "broker-table"
    first = result["rows"][0]
    assert first["buy"]["broker_code"] == "BK"
    assert first["buy"]["value"] == "182.8B"
    assert first["buy"]["lot"] == "305.4K"
    assert first["buy"]["avg_price"] == "5,981"
    assert first["sell"]["broker_code"] == "AK"
    assert first["sell"]["value"] == "89.8B"
    assert first["sell"]["lot"] == "151.8K"
    assert first["sell"]["avg_price"] == "5,922"


def test_keeps_buy_only_and_sell_only_rows_in_their_explicit_columns():
    result = _extract_fixture()
    buy_only, sell_only = result["rows"][1:3]
    assert buy_only["buy"]["broker_code"] == "RX"
    assert buy_only["sell"]["broker_code"] is None
    assert buy_only["sell"]["field_status"]["broker_code"] == "displayed_dash"
    assert sell_only["buy"]["broker_code"] is None
    assert sell_only["sell"]["broker_code"] == "ZP"
    assert sell_only["sell"]["value"] == "66B"


def test_dash_is_unavailable_not_zero_and_incomplete_row_is_not_shifted():
    result = _extract_fixture()
    buy_only = result["rows"][1]
    assert buy_only["sell"]["value"] is None
    assert buy_only["sell"]["field_status"]["value"] == "displayed_dash"
    incomplete = result["rows"][3]
    assert incomplete["sell"]["broker_code"] == "MG"
    assert incomplete["sell"]["value"] == "6.7B"
    assert incomplete["sell"]["lot"] is None
    assert incomplete["sell"]["avg_price"] is None
    assert incomplete["sell"]["field_status"]["lot"] == "incomplete_structure"


def test_navigation_date_chart_and_headers_are_not_records():
    result = _extract_fixture()
    codes = {
        side["broker_code"] for row in result["rows"] for side in (row["buy"], row["sell"])
        if side["broker_code"]
    }
    assert "DAY" not in codes and "FLOW" not in codes
    assert "2026" not in {value for row in result["rows"] for side in (row["buy"], row["sell"])
                          for value in (side["value"], side["lot"], side["avg_price"])}
    assert len(result["rows"]) == 4


def test_rejects_changed_or_virtualized_structure_instead_of_global_pairing():
    changed = [dict(node) for node in _observed_fixture_nodes() if node["id"] != "bavg"]
    changed_result = _extract_fixture(changed)
    assert changed_result["rows"] == []
    assert "hierarchy not exposed" in changed_result["rejection_reason"]

    # Same text values but no parent/child table relationship: no invented rows.
    flat = [
        {"id": f"flat-{index}", "sibling_index": index, "control_type": "Text", "text": node.get("text", "")}
        for index, node in enumerate(_observed_fixture_nodes()) if node.get("text")
    ]
    flat_result = extract_structured_broker_rows(flat)
    assert flat_result["rows"] == []
    assert flat_result["rejection_reason"] is not None


def test_maps_each_side_by_fixed_header_slots_and_keeps_displayed_zero():
    result = _extract_fixture()
    first = result["rows"][0]
    assert first["buy"]["field_status"]["value"] == "value"
    assert first["sell"]["field_status"]["value"] == "value"
    assert first["buy"]["broker_code"] == "BK"
    assert first["sell"]["broker_code"] == "AK"

    nodes = _observed_fixture_nodes()
    zero = next(node for node in nodes if node["id"] == "r1-2")
    zero["text"] = "0"
    zero_result = _extract_fixture(nodes)
    assert zero_result["rows"][0]["buy"]["value"] == "0"
    assert zero_result["rows"][0]["buy"]["field_status"]["value"] == "value"


def test_numeric_chart_content_outside_summary_container_is_never_a_record():
    result = _extract_fixture()
    assert all("225.72 B" not in row["raw_tokens"] for row in result["rows"])
    assert result["table_id"] == "broker-table"


def test_changed_nested_virtualized_rows_are_rejected_without_guessing():
    nodes = _observed_fixture_nodes()
    for node in nodes:
        if node["id"] in {"r1", "r2", "r3", "r4"}:
            node["parent_id"] = "virtualized-row-host"
    nodes.append({"id": "virtualized-row-host", "parent_id": "broker-table",
                  "sibling_index": 0, "control_type": "Group", "text": ""})
    result = _extract_fixture(nodes)
    assert result["rows"] == []
    assert result["rejection_reason"] is not None


def test_unavailable_and_displayed_dash_remain_distinct_from_zero():
    result = _extract_fixture()
    buy_only = result["rows"][1]
    assert buy_only["sell"]["value"] is None
    assert buy_only["sell"]["field_status"]["value"] == "displayed_dash"
    incomplete = result["rows"][3]
    assert incomplete["sell"]["lot"] is None
    assert incomplete["sell"]["field_status"]["lot"] == "incomplete_structure"


def test_collector_retains_dataitem_name_value_runtime_parent_and_bounds():
    class Rect:
        left, top, right, bottom = 10, 20, 110, 40
        def width(self): return self.right - self.left
        def height(self): return self.bottom - self.top

    class Info:
        def __init__(self, name, control_type, runtime_id):
            self.name, self.control_type, self.runtime_id = name, control_type, runtime_id
            self.automation_id, self.class_name = "", "fixture"

    class Value:
        CurrentValue = "YP"

    class Element:
        def __init__(self, name, control_type, runtime_id, kids=None):
            self.element_info = Info(name, control_type, runtime_id)
            self._kids = kids or []
        def children(self): return self._kids
        def rectangle(self): return Rect()
        def legacy_properties(self): return {}
        @property
        def iface_value(self): return Value() if self.element_info.control_type == "DataItem" else None

    row = Element("", "DataItem", (1, 2))
    root = Element("Broker Summary", "Document", (1,))
    root._kids = [row]
    result = collect_uia_nodes(root)
    row_node = next(node for node in result["node_index"].values() if node["control_type"] == "DataItem")
    assert row_node["text"] == "YP"
    assert row_node["value_pattern_value"] == "YP"
    assert row_node["parent_id"] == "uia:1"
    assert row_node["runtime_id"] == [1, 2]
    assert row_node["rect"] == {"left": 10, "top": 20, "right": 110, "bottom": 40,
                                 "center_x": 60.0, "center_y": 30.0}


def test_background_probe_reads_without_requesting_focus(monkeypatch):
    class Info:
        handle = 123
    class Window:
        element_info = Info()

    fixture_nodes = _observed_fixture_nodes()
    monkeypatch.setattr("test_uia_broksum.get_window_focus_state", lambda hwnd: {
        "is_foreground": False, "is_minimized": False, "foreground_hwnd": 999,
    })
    monkeypatch.setattr("test_uia_broksum.collect_uia_nodes", lambda *args, **kwargs: {
        "text_nodes": [node for node in fixture_nodes if node.get("text")],
        "node_index": {node["id"]: node for node in fixture_nodes},
    })
    monkeypatch.setattr("test_uia_broksum.header", lambda *args, **kwargs: None)
    monkeypatch.setattr("test_uia_broksum.ok", lambda *args, **kwargs: None)
    monkeypatch.setattr("test_uia_broksum.warn", lambda *args, **kwargs: None)
    monkeypatch.setattr("test_uia_broksum.fail", lambda *args, **kwargs: None)
    monkeypatch.setattr("test_uia_broksum.info", lambda *args, **kwargs: None)

    result = probe_background_reading(Window(), Window())
    assert result["browser_was_unfocused"] is True
    assert result["browser_was_minimized"] is False
    assert result["success"] is True


if __name__ == "__main__":
    sys.exit(main())
