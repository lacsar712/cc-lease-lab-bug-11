"""失败测丙（材料服务×规服务争用）：停用与读规并打，不得互盖。

缺陷：停用回写无锁，与读规/互证并发时误清与假保留互盖、静默成功。
修后须有停用锁串行化停用回写，且并发全程材料键不丢、冷档只落一份、
读规与互证读到的始终是“保留材料键”的那一轨。
"""
import os
import tempfile
import threading
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["夹具目录"] = str(Path(__file__).resolve().parents[2] / "fixtures")

from app import seed
from app.services import poolwipe, 互证, 资源, 说明


def setup_module():
    seed.初始化库()


def test_停用与读规并发_材料键不被互盖():
    # 停用锁是收口面的硬要求：产品码须暴露可复用的停用锁
    assert hasattr(资源, "停用锁"), "停用回写必须由停用锁串行化"
    assert isinstance(资源.停用锁, type(threading.RLock()))

    资源.登记(
        {"池键": "pool-wipe-c", "名称": "丙材料池", "容量": 10, "说明": "丙材料说明"}
    )
    障碍 = threading.Barrier(3)
    异常: list[Exception] = []

    def 停用路():
        try:
            障碍.wait()
            for _ in range(5):
                资源.改启用("pool-wipe-c", False)
        except Exception as e:  # pragma: no cover - 留证
            异常.append(e)

    def 读规路():
        try:
            障碍.wait()
            for _ in range(50):
                # 规页现行集合：任何一瞬都不能读到材料键被清空
                池 = {p["池键"]: p for p in 说明.资源池列表()}
                行 = 池["pool-wipe-c"]
                if int(行["启用"]) == 0:
                    assert 行["名称"] == "丙材料池", "并发读轨读到被误清的材料键"
                assert 说明.租账规(), "并发期间租账规集合不得丢失"
        except Exception as e:  # pragma: no cover - 留证
            异常.append(e)

    def 互证路():
        try:
            障碍.wait()
            for _ in range(20):
                互证.跑一次()
        except Exception as e:  # pragma: no cover - 留证
            异常.append(e)

    ts = [threading.Thread(target=停用路), threading.Thread(target=读规路), threading.Thread(target=互证路)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()

    assert not 异常, f"并发互盖导致异常: {异常!r}"

    # 终态：停用成立，材料键仍在
    终 = 资源.一条("pool-wipe-c")
    assert int(终["启用"]) == 0
    assert 终["名称"] == "丙材料池"
    assert 终["说明"] == "丙材料说明"

    # 冷档幂等：并发多次停用只允许一份该池冷档
    冷档 = [r for r in poolwipe.archive_rows() if r["键"].endswith("pool-wipe-c")]
    assert len(冷档) == 1, f"冷档重复落册: {冷档!r}"

    # 收尾联查对齐，无静默失败（全局互证或含与本缺陷无关的预埋占用差，只锁材料轨）
    assert poolwipe.材料联查()["是否对齐"] is True
    assert "材料" not in 互证.跑一次()["差异摘要"]
