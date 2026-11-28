"""失败测甲（材料服务）：停用回写不得清掉材料键。

骨签：停用不得清材料键。
当前缺陷：资源.改启用 停用时把 名称='' 一并回写，材料键正式行被清空，
回包却仍挂“材料仍在”。本测试先红，且只改停用文案的半修无法救绿。
"""
import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["夹具目录"] = str(Path(__file__).resolve().parents[2] / "fixtures")

from app import seed
from app.services import poolwipe, 资源


def setup_module():
    seed.初始化库()


def test_停用不得清材料键_正式行与双写冷档():
    资源.登记(
        {
            "池键": "pool-wipe-a",
            "名称": "甲材料池",
            "容量": 10,
            "说明": "甲的租账材料说明",
        }
    )
    原行 = 资源.一条("pool-wipe-a")

    回包 = 资源.改启用("pool-wipe-a", False)

    行 = 资源.一条("pool-wipe-a")
    # 停用事实成立
    assert int(行["启用"]) == 0
    # 骨签：停用不得清材料键——正式活轨上的名称、说明必须原样保留
    assert 行["名称"] == "甲材料池"
    assert 行["说明"] == "甲的租账材料说明"
    assert 行["名称"] == 原行["名称"]
    assert 行["说明"] == 原行["说明"]

    # 双写第二轨：停用材料快照必须进冷档（旁证册），与活轨分册存放
    冷档 = [r for r in poolwipe.archive_rows() if r["键"].endswith("pool-wipe-a")]
    assert len(冷档) == 1, "停用应把材料快照双写一份到冷档"

    # 回包不许假保留、不许静默成功：声称必须与实账一致
    assert 回包.get("材料仍在") is True
    assert 回包.get("停用成功") is True
    assert bool(行["名称"]) == bool(回包.get("材料仍在"))
