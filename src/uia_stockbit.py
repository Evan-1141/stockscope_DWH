"""Read the visible Stockbit Broker Summary via Windows UI Automation.

This module is deliberately read-only.  It never focuses a window, sends keys,
clicks, uses a browser DOM, or falls back to OCR.  Its verified result is
persisted separately by ``uia_capture``.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from pywinauto import Desktop
    from pywinauto.controls.uiawrapper import UIAWrapper
    HAS_PYWINAUTO = True
except ImportError:  # Allows the Streamlit app to report a useful diagnosis.
    Desktop = None  # type: ignore
    UIAWrapper = Any  # type: ignore
    HAS_PYWINAUTO = False


TABLE_TYPES = {"Table", "DataGrid", "List", "Grid"}
ROW_TYPES = {"DataItem", "ListItem", "TreeItem"}
BROKER_HEADERS = {"b.val", "b.lot", "b.avg", "s.val", "s.lot", "s.avg"}
NON_BROKER = {
    "BUY", "SELL", "BUYER", "SELLER", "ALL", "AVG", "LOT", "VALUE", "DATE",
    "TIME", "DAY", "FLOW", "NET", "IDX", "IDR", "USD", "YTD", "NEWS", "CHAT",
}
BROKER_RE = re.compile(r"^[A-Z]{2,4}$")
NUMBER_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?\s*[BMKTbmkt]?$")
DASHES = {"-", "--", "\u2013", "\u2014", "N/A"}


def _is_broker(value: str) -> bool:
    token = value.strip().upper()
    return bool(BROKER_RE.match(token)) and token not in NON_BROKER


def _is_number(value: str) -> bool:
    return bool(value.strip()) and value.strip() not in DASHES and bool(NUMBER_RE.match(value.strip()))


def _empty_side() -> Dict[str, Any]:
    return {
        "broker_code": None,
        "value": None,
        "lot": None,
        "avg_price": None,
        "field_status": {"broker_code": "not_exposed", "value": "not_exposed", "lot": "not_exposed", "avg_price": "not_exposed"},
    }


def _read_side(cells: List[str], row_id: str) -> Dict[str, Any]:
    """Map one side from known ordered cells; do not infer fields by magnitude."""
    side = _empty_side()
    cells = [cell.strip() for cell in cells]
    if not cells:
        return side
    if _is_broker(cells[0]):
        side["broker_code"] = cells[0].upper()
        side["field_status"]["broker_code"] = "value"
    elif cells[0] in DASHES:
        side["field_status"]["broker_code"] = "displayed_dash"
    else:
        side["field_status"]["broker_code"] = "invalid_or_missing"
    if len(cells) > 4:
        side["field_status"].update({field: "ambiguous_structure" for field in ("value", "lot", "avg_price")})
        return side
    for field, value in zip(("value", "lot", "avg_price"), cells[1:]):
        if value in DASHES:
            side["field_status"][field] = "displayed_dash"
        elif _is_number(value):
            side[field] = value
            side["field_status"][field] = "value"
        else:
            side["field_status"][field] = "invalid_cell"
    if len(cells) < 4:
        for field in ("value", "lot", "avg_price"):
            if side["field_status"][field] == "not_exposed":
                side["field_status"][field] = "incomplete_structure"
    side["source_row_id"] = row_id
    return side


def extract_broker_summary_rows(node_index: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Extract only rows under a structurally verified Broker Summary table."""
    children: Dict[Optional[str], List[Dict[str, Any]]] = {}
    for node in node_index.values():
        children.setdefault(node.get("parent_id"), []).append(node)
    for group in children.values():
        group.sort(key=lambda node: (node.get("sibling_index", 0), node["id"]))

    def descendants(node_id: str) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        stack = list(reversed(children.get(node_id, [])))
        while stack:
            current = stack.pop()
            result.append(current)
            stack.extend(reversed(children.get(current["id"], [])))
        return result

    def ancestors(node: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
        parent_id = node.get("parent_id")
        while parent_id in node_index:
            parent = node_index[parent_id]
            yield parent
            parent_id = parent.get("parent_id")

    def leaves(node_id: str) -> List[str]:
        return [
            child.get("text", "").strip() for child in descendants(node_id)
            if child.get("text", "").strip() and not children.get(child["id"])
        ]

    base: Dict[str, Any] = {"rows": [], "container_id": None, "table_id": None, "error": None}
    anchors = [node for node in node_index.values() if "broker summary" in (node.get("text") or "").lower()]
    container = None
    for anchor in anchors:
        for candidate in ancestors(anchor):
            if candidate.get("control_type") == "Document":
                break
            labels = {text.lower() for text in leaves(candidate["id"])}
            if BROKER_HEADERS.issubset(labels) and any(
                item.get("control_type") in TABLE_TYPES for item in descendants(candidate["id"])
            ):
                container = candidate
                break
        if container:
            break
    if not container:
        base["error"] = "Header Broker Summary, enam kolom B./S., dan Table tidak ditemukan dalam satu container UIA."
        return base
    base["container_id"] = container["id"]

    table_candidates: List[Tuple[int, Dict[str, Any], List[Dict[str, Any]]]] = []
    for table in (item for item in descendants(container["id"]) if item.get("control_type") in TABLE_TYPES):
        direct_rows = [item for item in children.get(table["id"], []) if item.get("control_type") in ROW_TYPES]
        score = 0
        for row in direct_rows:
            codes = [text.upper() for text in leaves(row["id"]) if _is_broker(text)]
            compact = [code for i, code in enumerate(codes) if i == 0 or code != codes[i - 1]]
            if len(compact) == 2:
                score += 1
        if score:
            table_candidates.append((score, table, direct_rows))
    if not table_candidates:
        base["error"] = "Baris Table UIA tidak mempertahankan struktur Buyer/Seller; mungkin virtualized atau flattened."
        return base
    table_candidates.sort(key=lambda item: item[0], reverse=True)
    if len(table_candidates) > 1 and table_candidates[0][0] == table_candidates[1][0]:
        base["error"] = "Lebih dari satu Table memiliki struktur Broker Summary yang sama; target ambigu."
        return base

    _, table, direct_rows = table_candidates[0]
    base["table_id"] = table["id"]
    for row in direct_rows:
        tokens = leaves(row["id"])
        positions = [(i, token.upper()) for i, token in enumerate(tokens) if _is_broker(token)]
        compact: List[Tuple[int, str]] = []
        for pos, code in positions:
            if not compact or compact[-1][1] != code:
                compact.append((pos, code))
        if len(compact) == 2:
            buy_cells, sell_cells = tokens[compact[0][0]:compact[1][0]], tokens[compact[1][0]:]
            if len(buy_cells) > 1 and buy_cells[0].upper() == buy_cells[1].upper():
                buy_cells.pop(1)
            if len(sell_cells) > 1 and sell_cells[0].upper() == sell_cells[1].upper():
                sell_cells.pop(1)
        elif len(compact) == 1 and len(tokens) == 8:
            buy_cells, sell_cells = tokens[:4], tokens[4:]
        else:
            continue
        buy, sell = _read_side(buy_cells, row["id"]), _read_side(sell_cells, row["id"])
        if buy["broker_code"] or sell["broker_code"]:
            base["rows"].append({"buy": buy, "sell": sell, "uia_row_id": row["id"]})
    if not base["rows"]:
        base["error"] = "Tidak ada baris broker yang dapat dipetakan tanpa tebakan."
    return base


def _extract_fixed_slot_rows(node_index: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Fallback for Chromium's eight-cell Broker Summary display rows.

    Some Chromium versions expose each UIA row as a fixed sequence instead of
    nested Buyer/Seller groups.  This keeps the table hierarchy requirement and
    maps fields only by header-confirmed ordinal slots.
    """
    children: Dict[Optional[str], List[Dict[str, Any]]] = {}
    for node in node_index.values():
        children.setdefault(node.get("parent_id"), []).append(node)
    for group in children.values():
        group.sort(key=lambda item: (item.get("sibling_index", 0), item["id"]))

    def descendants(node_id: str) -> List[Dict[str, Any]]:
        output, stack = [], list(reversed(children.get(node_id, [])))
        while stack:
            item = stack.pop(); output.append(item)
            stack.extend(reversed(children.get(item["id"], [])))
        return output

    def ancestors(node: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
        parent_id = node.get("parent_id")
        while parent_id in node_index:
            parent = node_index[parent_id]
            yield parent
            parent_id = parent.get("parent_id")

    def leaves(node_id: str) -> List[str]:
        return [item.get("text", "").strip() for item in descendants(node_id)
                if item.get("text", "").strip() and not children.get(item["id"])]

    def parse(tokens: List[str], row_id: str) -> Optional[Dict[str, Any]]:
        cells: List[str] = []
        for token in tokens:
            if token and not (cells and _is_broker(token) and cells[-1].upper() == token.upper()):
                cells.append(token)
        if not cells or len(cells) > 8:
            return None
        buy_cells, sell_cells = cells[:4], cells[4:8]
        buy_ok = bool(buy_cells and _is_broker(buy_cells[0]))
        sell_ok = bool(sell_cells and _is_broker(sell_cells[0]))
        if not buy_ok and not sell_ok:
            return None
        if any(_is_broker(cell) for cell in buy_cells[1:] + sell_cells[1:]):
            return None
        return {"buy": _read_side(buy_cells, row_id), "sell": _read_side(sell_cells, row_id), "uia_row_id": row_id}

    anchors = [node for node in node_index.values() if "broker summary" in (node.get("text") or "").lower()]
    container = None
    for anchor in anchors:
        for candidate in ancestors(anchor):
            if candidate.get("control_type") == "Document":
                break
            labels = {label.lower() for label in leaves(candidate["id"])}
            if BROKER_HEADERS.issubset(labels):
                container = candidate; break
        if container:
            break
    base = {"rows": [], "container_id": container["id"] if container else None, "table_id": None, "error": None}
    if not container:
        base["error"] = "Header Broker Summary dan struktur tabel UIA tidak ditemukan."
        return base
    candidates = []
    for table in (item for item in descendants(container["id"]) if item.get("control_type") in TABLE_TYPES):
        rows = [item for item in children.get(table["id"], []) if item.get("control_type") in ROW_TYPES]
        score = sum(parse(leaves(row["id"]), row["id"]) is not None for row in rows)
        if score:
            candidates.append((score, table, rows))
    if not candidates:
        base["error"] = "Baris Broker Summary UIA tidak mempertahankan slot kolom yang aman."
        return base
    candidates.sort(key=lambda item: item[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        base["error"] = "Lebih dari satu tabel Broker Summary cocok; target ambigu."
        return base
    _, table, rows = candidates[0]
    base["table_id"] = table["id"]
    base["rows"] = [record for row in rows if (record := parse(leaves(row["id"]), row["id"]))]
    if not base["rows"]:
        base["error"] = "Tidak ada baris Broker Summary yang dapat dipetakan tanpa tebakan."
    return base


def _find_document(window: UIAWrapper) -> Optional[UIAWrapper]:
    stack: List[Tuple[UIAWrapper, int]] = [(window, 0)]
    while stack:
        element, depth = stack.pop()
        try:
            if (element.element_info.control_type or "") == "Document":
                return element
            if depth < 8:
                stack.extend((child, depth + 1) for child in element.children())
        except Exception:
            continue
    return None


def _collect_nodes(root: UIAWrapper, max_nodes: int = 12000) -> Tuple[Dict[str, Dict[str, Any]], bool]:
    nodes: Dict[str, Dict[str, Any]] = {}
    stack: List[Tuple[UIAWrapper, Optional[str], int, int]] = [(root, None, 0, 0)]
    visited, truncated = 0, False
    while stack:
        element, parent_id, depth, sibling_index = stack.pop()
        visited += 1
        if visited > max_nodes:
            truncated = True
            break
        try:
            info = element.element_info
            runtime = getattr(info, "runtime_id", None)
            node_id = "uia:" + ".".join(str(part) for part in runtime) if runtime else f"node:{visited}"
            text = (info.name or "").strip()
            if not text and (info.control_type or "") in {"Text", "DataItem", "Custom"}:
                try:
                    text = str(element.legacy_properties().get("Value", "")).strip()
                except Exception:
                    pass
            rect = None
            try:
                bounds = element.rectangle()
                if bounds.width() > 0 and bounds.height() > 0:
                    rect = {"left": bounds.left, "top": bounds.top, "right": bounds.right, "bottom": bounds.bottom}
            except Exception:
                pass
            nodes[node_id] = {
                "id": node_id, "parent_id": parent_id, "sibling_index": sibling_index,
                "control_type": info.control_type or "Unknown", "text": text, "depth": depth,
                "runtime_id": list(runtime) if runtime else None, "automation_id": info.automation_id or "",
                "rect": rect,
            }
            if depth < 16:
                child_list = list(element.children())
                for index, child in reversed(list(enumerate(child_list))):
                    stack.append((child, node_id, depth + 1, index))
        except Exception:
            continue
    return nodes, truncated


def probe_stockbit_connection() -> Dict[str, Any]:
    """Inspect a separate Stockbit browser window without changing focus."""
    result: Dict[str, Any] = {
        "browser_found": False, "broker_summary_detected": False, "rows_extracted": 0,
        "validation_status": "NOT_VALIDATED", "error": None, "window_title": None,
        "window_handle": None, "is_foreground": False, "tree_truncated": False, "records": [],
    }
    if os.name != "nt":
        result["error"] = "UIA Stockbit hanya tersedia pada desktop Windows."
        return result
    if not HAS_PYWINAUTO:
        result["error"] = "pywinauto belum terpasang pada environment Streamlit."
        return result
    try:
        windows = Desktop(backend="uia").windows()
        candidates = []
        for window in windows:
            title = (window.element_info.name or "").strip()
            lower_title = title.lower()
            if ("stockbit" in lower_title or "broker summary" in lower_title) and "localhost" not in lower_title and "stockscope" not in lower_title:
                candidates.append(window)
        if not candidates:
            result["error"] = "Jendela Stockbit tidak ditemukan. Buka Stockbit terpisah, login, dan tampilkan Broker Summary."
            return result
        # A tab titled Stockbit is selected only after its own Document exposes
        # the Broker Summary structure.  Streamlit's localhost window is never
        # a candidate even when it is foreground.
        foreground = int(__import__("ctypes").windll.user32.GetForegroundWindow() or 0)
        for window in candidates:
            document = _find_document(window)
            if not document:
                continue
            nodes, truncated = _collect_nodes(document)
            extracted = extract_broker_summary_rows(nodes)
            if not extracted["rows"]:
                extracted = _extract_fixed_slot_rows(nodes)
            if extracted["container_id"] or "broker summary" in " ".join(node["text"].lower() for node in nodes.values()):
                result.update({
                    "browser_found": True,
                    "window_title": window.element_info.name or "",
                    "window_handle": getattr(window.element_info, "handle", None),
                    "is_foreground": getattr(window.element_info, "handle", None) == foreground,
                    "tree_truncated": truncated,
                    "broker_summary_detected": extracted["container_id"] is not None,
                    "rows_extracted": len(extracted["rows"]),
                    "records": extracted["rows"],
                    "error": extracted["error"],
                })
                if extracted["rows"] and not extracted["error"] and not truncated:
                    result["validation_status"] = "STRUCTURE_VALID__DISPLAY_COMPARISON_REQUIRED"
                elif extracted["container_id"]:
                    result["validation_status"] = "STRUCTURE_INVALID"
                return result
        result["browser_found"] = True
        result["error"] = "Jendela Stockbit ditemukan, tetapi halaman Broker Summary belum terdeteksi dari UIA."
        return result
    except Exception as exc:
        result["error"] = f"UIA gagal membaca jendela Stockbit: {exc}"
        return result
