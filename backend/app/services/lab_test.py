"""室内试验领域服务"""
from __future__ import annotations

from app.services.base import BaseModuleService


class LabTestService(BaseModuleService):
    MODULE = "lab_test"
    ENTITY = "试验记录"
    LIST_FIELDS = ["试验编号", "样品编号", "取样钻孔", "所属项目", "试验项目", "试验方法", "试验结果", "试验人", "试验日期", "备注说明"]
    REQUIRED_FIELDS = ["试验编号", "样品编号", "试验项目"]
    STATUS_ORDER = ["待试验", "试验中", "已报告", "需重做"]
    ACTION_RULES = {"开始试验": "试验中", "提交报告": "已报告", "申请重做": "需重做"}
    NEGATIVE_ACTIONS = []