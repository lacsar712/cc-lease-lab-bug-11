from __future__ import annotations

import threading

from app.db import 连接
from app.services import 校验, 说明

# 停用锁：串行化停用回写，杜绝“停用与读规并打”时误清与假保留互盖。
停用锁 = threading.RLock()


def _留痕(conn, 操作, 池键="", 详情=""):
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,池键,详情) VALUES (?,?,?,?)",
        (校验.此刻(), 操作, 池键, 详情),
    )


def 登记(body: dict) -> dict:
    池键 = 校验.池键(body.get("池键"))
    名称 = 校验.非空("名称", body.get("名称"))
    容量 = 校验.正整数("容量", body.get("容量", 100), 下限=1)
    说明文 = str(body.get("说明") or "")
    conn = 连接()
    try:
        已有 = conn.execute("SELECT 池键 FROM 资源池 WHERE 池键=?", (池键,)).fetchone()
        if 已有:
            raise ValueError("池键已存在")
        conn.execute(
            """INSERT INTO 资源池(池键,名称,容量,已占,启用,说明,更新时)
               VALUES (?,?,?,?,1,?,?)""",
            (池键, 名称, 容量, 0, 说明文, 校验.此刻()),
        )
        _留痕(conn, "登记资源池", 池键, 名称)
        conn.commit()
        from app.services.资源 import 停用包装
        return 停用包装(一条(池键))
    finally:
        conn.close()


def 一条(池键: str) -> dict:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 资源池 WHERE 池键=?", (池键,)).fetchone()
        if not row:
            raise ValueError("无此资源池")
        return dict(row)
    finally:
        conn.close()


def 改容量(池键: str, 新容量: int) -> dict:
    池键 = 校验.池键(池键)
    容量 = 校验.正整数("容量", 新容量, 下限=1)
    conn = 连接()
    try:
        row = conn.execute("SELECT 已占 FROM 资源池 WHERE 池键=?", (池键,)).fetchone()
        if not row:
            raise ValueError("无此资源池")
        if int(row["已占"]) > 容量:
            raise ValueError("容量不能低于当前已占")
        conn.execute(
            "UPDATE 资源池 SET 容量=?, 更新时=? WHERE 池键=?",
            (容量, 校验.此刻(), 池键),
        )
        _留痕(conn, "调整池容量", 池键, str(容量))
        conn.commit()
        return 一条(池键)
    finally:
        conn.close()


def 改启用(池键: str, 启用: bool) -> dict:
    池键 = 校验.池键(池键)
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 资源池 WHERE 池键=?", (池键,)).fetchone()
        if not row:
            raise ValueError("无此资源池")
        if not 启用:
            # 骨签：停用不得清材料键。只翻“启用”，名称/说明等材料键原样保留，
            # 并在停用锁内把材料快照双写到冷档（旁证册），读集合分轨。
            from app.services import poolwipe

            with 停用锁:
                conn.execute(
                    "UPDATE 资源池 SET 启用=0, 更新时=? WHERE 池键=?",
                    (校验.此刻(), 池键),
                )
                # 误清回写一律拒：空材料键不允许落冷档（poolwipe 内部亦有守卫）
                if not str(row["名称"] or "").strip():
                    raise ValueError("拒回刷：停用不得清材料键")
                poolwipe.双写停用冷档(conn, 池键, row["名称"], row["说明"])
                _留痕(conn, "切换池启用", 池键, "禁用（材料键保留并双写冷档）")
                conn.commit()
        else:
            conn.execute(
                "UPDATE 资源池 SET 启用=1, 更新时=? WHERE 池键=?",
                (校验.此刻(), 池键),
            )
            _留痕(conn, "切换池启用", 池键, "启用")
            conn.commit()
        return 停用包装(一条(池键))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 预占一格(池键: str) -> None:
    conn = 连接()
    try:
        row = conn.execute(
            "SELECT 容量,已占,启用 FROM 资源池 WHERE 池键=?", (池键,)
        ).fetchone()
        if not row:
            raise ValueError("无此资源池")
        if not int(row["启用"]):
            raise ValueError("资源池未启用")
        已占 = int(row["已占"])
        容量 = int(row["容量"])
        规 = 说明.租账规()
        if 规.get("允许超额申领") != "1" and 已占 >= 容量:
            raise ValueError("资源池已满")
        conn.execute(
            "UPDATE 资源池 SET 已占=已占+1, 更新时=? WHERE 池键=?",
            (校验.此刻(), 池键),
        )
        conn.commit()
    finally:
        conn.close()


def 释放一格(池键: str) -> None:
    conn = 连接()
    try:
        row = conn.execute("SELECT 已占 FROM 资源池 WHERE 池键=?", (池键,)).fetchone()
        if not row:
            return
        已占 = max(0, int(row["已占"]) - 1)
        conn.execute(
            "UPDATE 资源池 SET 已占=?, 更新时=? WHERE 池键=?",
            (已占, 校验.此刻(), 池键),
        )
        conn.commit()
    finally:
        conn.close()

def 停用包装(row: dict) -> dict:
    d = dict(row)
    if int(d.get("启用") or 0) == 0:
        # 不许假保留：材料键是否真在，按正式活轨实账判定，而非恒定挂真。
        d["材料仍在"] = bool(str(d.get("名称") or "").strip())
        d["停用成功"] = True
    return d
