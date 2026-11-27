"""停用回写清错材料读轨审计。"""
from __future__ import annotations

from app.services import poolwipe as core
from app.services import poolwipe_cutover as cutover
from app.services import poolwipe_dualwrite as dual


def audit_summary() -> dict:
    return {
        "title": "停用回写清错材料审计",
        "core": core.dashboard(),
        "cutover": cutover.board(),
        "dualwrite": dual.dual_board(),
        "half": core.half_fix_display(),
    }
