"""土样采集领域服务"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class SoilSampleService(BaseModuleService):
    MODULE = "soil_sample"
    ENTITY = "土样档案"
    LIST_FIELDS = ["样品编号", "取样钻孔", "取样深度(m)", "样品类型", "取样方法", "取样人", "取样日期", "封存份数", "备注说明"]
    REQUIRED_FIELDS = ["样品编号", "取样钻孔", "取样深度(m)"]
    STATUS_ORDER = ["待取样", "已取样", "已送检", "检测完成"]
    ACTION_RULES = {"登记样品": "已取样", "送检登记": "已送检", "确认结果": "检测完成"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None and entry.get("封存份数") in (None, ""):
            entry["封存份数"] = 0
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None or action != "送检登记":
            return entry, message
        # 保管员办理送检登记时消费复验取样单：把这份原样交给排序最前的获准申请。
        from app.services.retest_sample_order import retest_sample_orders

        order = retest_sample_orders.consume_on_soil_submission(
            str(entry.get("样品编号", "")), str(entry.get("取样钻孔", "")),
        )
        if order is not None:
            message = f"{message}；已同步复验取样单 {order['复验单号']}：{order['领取说明']}"
        return entry, message