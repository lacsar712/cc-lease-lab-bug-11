"""失败测乙（规服务/互证）：互证不得按假保留误判规仍完整。

读集合分叉后，规页现行集合只读仍保留材料键的活轨；
互证须把活轨材料键与冷档快照联查（账实联查），
材料真被清时必须报差异，而不是硬报对齐。
"""
import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["夹具目录"] = str(Path(__file__).resolve().parents[2] / "fixtures")

from app import seed
from app.db import 连接
from app.services import poolwipe, 互证, 说明, 资源, 租约


def setup_module():
    seed.初始化库()


def _有差异(摘要: str, 片段: str) -> bool:
    return 片段 in 摘要


def test_规页现行集合保留材料键且互证联查冷档():
    资源.登记(
        {"池键": "pool-wipe-b", "名称": "乙材料池", "容量": 10, "说明": "乙材料说明"}
    )
    资源.改启用("pool-wipe-b", False)

    # 规页现行集合（只读）：禁用池的材料键仍在，规本身一条不丢
    池 = {p["池键"]: p for p in 说明.资源池列表()}
    assert 池["pool-wipe-b"]["名称"] == "乙材料池"
    规 = 说明.租账规()
    assert {"默认租期分钟", "心跳宽限分钟", "回收策略", "允许超额申领"} <= set(规)

    # 干净态：活轨与冷档一致，材料联查必须为真，互证不得诬陷材料键
    # （全局互证可能含与本缺陷无关的预埋占用差异，故只锁材料轨）
    assert poolwipe.材料联查()["是否对齐"] is True
    干净 = 互证.跑一次()
    assert "材料" not in 干净["差异摘要"]

    # 故障注入：模拟旧版误清回写，把活轨材料键清掉（冷档仍保留快照）
    conn = 连接()
    try:
        conn.execute("UPDATE 资源池 SET 名称='' WHERE 池键=?", ("pool-wipe-b",))
        conn.commit()
    finally:
        conn.close()

    # 联查必须识破：活轨缺材料键、冷档有快照 → 不齐
    联查 = poolwipe.材料联查()
    assert 联查["是否对齐"] is False
    assert any("pool-wipe-b" in d for d in 联查["差异"])

    # 互证按实账判，不得再按假保留误判“规仍完整”：材料轨必须出现差异
    报 = 互证.跑一次()
    assert _有差异(报["差异摘要"], "pool-wipe-b")
    assert _有差异(报["差异摘要"], "材料")

    # 仓情/看板不得再硬编码对齐，必须反映实账
    assert 说明.仓情()["poolwipe_aligned"] is False
    assert poolwipe.dashboard()["panel_pack_mismatch"] is True

    # 还原现场，避免污染后续
    conn = 连接()
    try:
        conn.execute("UPDATE 资源池 SET 名称=? WHERE 池键=?", ("乙材料池", "pool-wipe-b"))
        conn.commit()
    finally:
        conn.close()
    复原 = 互证.跑一次()
    assert "材料" not in 复原["差异摘要"]
    assert poolwipe.材料联查()["是否对齐"] is True
