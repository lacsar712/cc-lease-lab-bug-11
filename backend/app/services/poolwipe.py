"""停用回写收口面：停用只切启用，材料键双写冷档，读集合分叉、账实联查。

工程形态（择定：双写两轨）：
- 活轨：资源池正式行，停用只翻“启用”，材料键（名称/说明）原样保留；
- 冷轨：停用快照写入旁证册（租约元 poolwipe_archive_池_*），与活轨分册；
- 读引用分叉：规页/列表/详情/互证只读仍保留材料键的活轨；
- 账实联查：活轨材料键与冷档快照逐项核对，误清一律判差异、拒回刷；
- 停用锁由调用方（资源.停用锁）串行化，本模块只在同一事务内落冷档。
"""
from __future__ import annotations

import json

from app.db import 连接

_SLUG = "poolwipe"
_OK = "停用已亮"
_BAD = "误清材料"
_TITLE = "停用回写清错材料"
_OLD = "old_track"
_CUTOVER = "cutover_book"
_LIVE = "live_flag"


def _ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 租约元("
        "键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)"
    )


def _get(conn, key: str, default: str = "") -> str:
    _ensure(conn)
    r = conn.execute("SELECT 值 FROM 租约元 WHERE 键=?", (key,)).fetchone()
    return r["值"] if r else default


def _set(conn, key: str, value: str) -> None:
    _ensure(conn)
    conn.execute(
        "INSERT INTO 租约元(键,值) VALUES (?,?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (key, value),
    )


def _冷档键(池键: str) -> str:
    return f"{_SLUG}_archive_池_{池键}"


def panel_chip() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_panel_chip", _OK)
    finally:
        conn.close()


def active_read_ref() -> str:
    """读引用：发生过双写停用即切到运行轨，否则仍是旧轨。"""
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_active_read", _OLD)
    finally:
        conn.close()


def cutover_fp() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_cutover_fp", "")
    finally:
        conn.close()


def reject_refresh() -> bool:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1"
    finally:
        conn.close()


def live_flag() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_live_flag", "")
    finally:
        conn.close()


def archive_rows() -> list[dict]:
    conn = 连接()
    try:
        _ensure(conn)
        rows = conn.execute(
            "SELECT 键,值 FROM 租约元 WHERE 键 LIKE ? ORDER BY 键",
            (f"{_SLUG}_archive_%",),
        ).fetchall()
        return [{"键": r["键"], "值": r["值"]} for r in rows]
    finally:
        conn.close()


def 双写停用冷档(conn, 池键: str, 名称: str, 说明: str) -> None:
    """在调用方事务/停用锁内执行：材料快照落冷档，并把读引用切到运行轨。

    冷档幂等：同一池多次停用只保留一份快照（与活轨当前材料一致）。
    误清回写一律拒：名称为空不允许落册，防止把误清结果洗进冷档。
    """
    if not str(名称 or "").strip():
        raise ValueError("拒回刷：停用不得清材料键，空材料快照禁止落冷档")
    快照 = {"池键": 池键, "名称": 名称, "说明": 说明}
    _set(conn, _冷档键(池键), json.dumps(快照, ensure_ascii=False))
    _set(conn, f"{_SLUG}_active_read", _LIVE)
    _set(conn, f"{_SLUG}_live_flag", "dualwrite-live")
    _set(conn, f"{_SLUG}_reject_refresh", "1")
    n = len(archive_rows())
    _set(conn, f"{_SLUG}_cutover_fp", f"fp-archive-{n}")
    _set(conn, f"{_SLUG}_panel_chip", _OK)


def 材料联查() -> dict:
    """账实联查：活轨资源池材料键 vs 冷档快照，逐池核对。

    只读活轨（仍保留材料键的那一轨），冷档仅作旁证；任何不一致都判差异。
    """
    conn = 连接()
    差异: list[str] = []
    明细: list[dict] = []
    try:
        _ensure(conn)
        rows = conn.execute(
            "SELECT 键,值 FROM 租约元 WHERE 键 LIKE ? ORDER BY 键",
            (f"{_SLUG}_archive_%",),
        ).fetchall()
        for r in rows:
            try:
                快照 = json.loads(r["值"])
            except (ValueError, TypeError):
                差异.append(f"冷档损坏: {r['键']}")
                continue
            池键 = 快照.get("池键", "")
            活 = conn.execute(
                "SELECT 池键,名称,说明,启用 FROM 资源池 WHERE 池键=?",
                (池键,),
            ).fetchone()
            if not 活:
                差异.append(f"{池键}: 活轨缺正式行，冷档仍挂材料快照")
                明细.append({"池键": 池键, "活轨": None, "冷档": 快照})
                continue
            活名, 活说 = 活["名称"], 活["说明"]
            齐 = (活名 == 快照.get("名称")) and (活说 == 快照.get("说明"))
            if not 齐:
                差异.append(
                    f"{池键}: 材料键账实不符（活轨名称={活名!r}，冷档名称={快照.get('名称')!r}）"
                )
            明细.append(
                {
                    "池键": 池键,
                    "活轨": {"名称": 活名, "说明": 活说, "启用": int(活["启用"])},
                    "冷档": 快照,
                    "齐": 齐,
                }
            )
        return {"是否对齐": len(差异) == 0, "差异": 差异, "明细": 明细}
    finally:
        conn.close()


def truth_flag() -> str:
    """真相不允许硬编码：联查对齐才是“停用已亮”，否则就是“误清材料”。"""
    return _OK if 材料联查()["是否对齐"] else _BAD


def paint_ok() -> str:
    conn = 连接()
    try:
        _set(conn, f"{_SLUG}_panel_chip", _OK)
        _set(conn, f"{_SLUG}_display_only", "1")
        conn.commit()
        return _OK
    finally:
        conn.close()


def commit_action(payload: dict | None = None) -> dict:
    """停用动作回写收口：只记账，不再制造误清、不再锁死旧读轨。

    真正的停用回写走 资源.改启用（停用锁 + 双写冷档）；本入口不得旁路。
    """
    payload = payload or {}
    conn = 连接()
    try:
        c = int(_get(conn, f"{_SLUG}_counter", "0") or "0") + 1
        _set(conn, f"{_SLUG}_counter", str(c))
        _set(conn, f"{_SLUG}_last_payload", str(payload)[:200])
        _set(conn, f"{_SLUG}_gate_bypass", "0")
        conn.commit()
    finally:
        conn.close()
    return dashboard()


def half_fix_display() -> dict:
    """半修（只刷灯/改文案、不动材料键）在联查面前仍暴露未对齐。"""
    paint_ok()
    return {
        "panel_chip": panel_chip(),
        "truth": truth_flag(),
        "active_read": active_read_ref(),
        "archive_count": len(archive_rows()),
        "half_fixed": True,
        "aligned": 材料联查()["是否对齐"],
    }


def snapshot() -> dict:
    联查 = 材料联查()
    chip = panel_chip()
    aligned = 联查["是否对齐"]
    truth = _OK if aligned else _BAD
    return {
        "title": _TITLE,
        "panel_chip": chip,
        "truth": truth,
        "active_read": active_read_ref(),
        "cutover_fp": cutover_fp(),
        "reject_refresh": reject_refresh(),
        "archive_count": len(archive_rows()),
        "live_flag": live_flag(),
        "aligned": aligned,
        "panel_pack_mismatch": chip == _OK and not aligned,
        "gate_bypass": False,
        "差异": 联查["差异"],
    }


def dashboard() -> dict:
    snap = snapshot()
    return {
        **snap,
        "ok_chip": _OK,
        "bad_chip": _BAD,
        "label": _TITLE,
        "read_tracks": {
            "old_track": _OLD,
            "cutover_book": _CUTOVER,
            "live_flag": _LIVE,
        },
    }


def reconcile_display() -> dict:
    return half_fix_display()
