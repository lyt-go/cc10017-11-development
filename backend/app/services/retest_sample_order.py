"""复验取样单领域服务。

试验员在“室内试验”里按项目、试验方法筛到已报告试验后，可以发起一张复验取样单；
土样保管员凭单办理原样取用，封存样已经用完时转为补采。这里集中处理三件事：

1. 申请校验：项目、原取样钻孔、样品编号、原试验必须互相对得上，
   不允许拿另一工程里的同名样品来复验。
2. 原样发样：最后一份封存样只能被一张有效复验取样单耗用；重复办理送检登记
   不会重复扣减封存份数。
3. 补采续办：没领到原样的单子保留“申请重做”的回执，按原孔原深度补采，
   补采样品送到后才能开始复验试验。

已报告的原试验只读：复验只新建试验单，不覆盖原试验的试验日期和试验结果。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

PURPOSE_LAB_REDO = "室内试验重做"
PURPOSE_QUALITY_RETEST = "质量复验"

# 允许前端用更口语的写法，落库统一成两种标准用途。
PURPOSE_ALIASES = {
    "室内试验重做": PURPOSE_LAB_REDO,
    "室内试验申请重做": PURPOSE_LAB_REDO,
    "申请重做": PURPOSE_LAB_REDO,
    "重做": PURPOSE_LAB_REDO,
    "质量复验": PURPOSE_QUALITY_RETEST,
    "质量复验用样": PURPOSE_QUALITY_RETEST,
    "复验": PURPOSE_QUALITY_RETEST,
}

# 最后一份封存样的发放次序：数字越小越优先。
# 质量复验要核对的是“已报告结果对应的那份封存原样”，必须用原样做；
# 室内试验重做可以在原孔原深度补采后继续，所以冲突时让质量复验先领原样。
# 同一用途内仍按申请先后（单据 id）排队。
PURPOSE_PRIORITY = {
    PURPOSE_QUALITY_RETEST: 0,
    PURPOSE_LAB_REDO: 1,
}

WAITING = "待领取"
GOT_ORIGINAL = "已领取原样"
NEED_RESAMPLE = "待补采"
RESAMPLED = "已补采"
TESTING = "试验中"
FINISHED = "已完成"


class RetestOrderError(ValueError):
    """申请或办理不合法，路由层转成可读的失败结果。"""


class RetestSampleOrderService(BaseModuleService):
    MODULE = "retest_sample_order"
    ENTITY = "复验取样单"
    LIST_FIELDS = [
        "复验单号", "所属项目", "取样钻孔", "样品编号", "原试验编号",
        "试验项目", "试验方法", "申请用途", "申请人", "申请日期",
        "收样试验编号", "补采样品编号", "原试验日期", "原试验结果",
        "领取说明", "备注说明",
    ]
    REQUIRED_FIELDS = [
        "复验单号", "所属项目", "取样钻孔", "样品编号",
        "原试验编号", "申请用途", "申请人",
    ]
    STATUS_ORDER = [WAITING, GOT_ORIGINAL, NEED_RESAMPLE, RESAMPLED, TESTING, FINISHED]
    ACTION_RULES: dict[str, str] = {}

    # 重复提交时给路由层一句可读提示，不改变“只登记一次”的结果。
    notice: str = ""

    # ------------------------------------------------------------------ 查询
    def _find_by_no(self, order_no: str) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if str(row.get("复验单号", "")).strip() == order_no:
                return row
        return None

    def _find_sample(self, sample_no: str, borehole: str) -> dict[str, Any] | None:
        """按“样品编号 + 取样钻孔”找样，同名样品不能跨钻孔/工程顶替。"""
        for row in store.rows("soil_sample"):
            if (str(row.get("样品编号", "")).strip() == sample_no
                    and str(row.get("取样钻孔", "")).strip() == borehole):
                return row
        return None

    def _find_borehole(self, borehole: str) -> dict[str, Any] | None:
        for row in store.rows("borehole_record"):
            if str(row.get("钻孔编号", "")).strip() == borehole:
                return row
        return None

    def _find_lab_test(self, test_no: str) -> dict[str, Any] | None:
        for row in store.rows("lab_test"):
            if str(row.get("试验编号", "")).strip() == test_no:
                return row
        return None

    # -------------------------------------------------------------- 登记校验
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        self.notice = ""
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        with store.lock:
            order_no = str(values.get("复验单号")).strip()
            # 同一张复验取样单重复提交只保留一次，领取时也只生效一次。
            duplicated = self._find_by_no(order_no)
            if duplicated is not None:
                self.notice = (
                    f"复验取样单 {order_no} 已存在，本次不重复受理；"
                    "同一张单只保留一次领取效力"
                )
                return duplicated, []

            normalized = self._validate(values)
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
            entry.update(normalized)
            entry.update({
                "status": WAITING,
                "pending": True,
                "abnormal": False,
                "办理状态": "",
                "领取说明": (
                    "等待土样保管员办理送检登记；最后一份封存样优先给质量复验，"
                    "同用途按申请先后。"
                ),
            })
            rows.append(entry)
            return entry, []

    def _validate(self, values: dict[str, Any]) -> dict[str, Any]:
        order_no = str(values.get("复验单号")).strip()
        project = str(values.get("所属项目")).strip()
        borehole_no = str(values.get("取样钻孔")).strip()
        sample_no = str(values.get("样品编号")).strip()
        original_test_no = str(values.get("原试验编号")).strip()
        raw_purpose = str(values.get("申请用途")).strip()
        purpose = PURPOSE_ALIASES.get(raw_purpose)
        if purpose is None:
            raise RetestOrderError(
                f"申请用途「{raw_purpose}」不合法，只能是「{PURPOSE_LAB_REDO}」或「{PURPOSE_QUALITY_RETEST}」"
            )

        project_row = next(
            (row for row in store.rows("project_register")
             if str(row.get("项目编号", "")).strip() == project),
            None,
        )
        if project_row is None:
            raise RetestOrderError(f"项目 {project} 不存在，不能登记复验取样单")
        borehole = self._find_borehole(borehole_no)
        if borehole is None:
            raise RetestOrderError(f"原取样钻孔 {borehole_no} 不存在，复验必须能核对原取样钻孔")
        if str(borehole.get("所属项目", "")).strip() != project:
            raise RetestOrderError(
                f"钻孔 {borehole_no} 属于项目 {borehole.get('所属项目')}，不属于 {project}，"
                "不能拿另一工程的样品办理复验"
            )

        sample = self._find_sample(sample_no, borehole_no)
        if sample is None:
            raise RetestOrderError(
                f"样品 {sample_no} 不在钻孔 {borehole_no} 的取样记录中，"
                "不能用另一工程同名样品完成复验"
            )

        original_test = self._find_lab_test(original_test_no)
        if original_test is None:
            raise RetestOrderError(f"原试验 {original_test_no} 不存在，复验请求必须指向已报告的原试验")
        if str(original_test.get("样品编号", "")).strip() != sample_no:
            raise RetestOrderError(
                f"原试验 {original_test_no} 的样品是 {original_test.get('样品编号')}，"
                f"与复验样品 {sample_no} 不一致"
            )
        test_borehole = str(original_test.get("取样钻孔", "")).strip()
        if test_borehole and test_borehole != borehole_no:
            raise RetestOrderError(
                f"原试验 {original_test_no} 取自钻孔 {test_borehole}，与复验申请的 {borehole_no} 不一致"
            )
        test_project = str(original_test.get("所属项目", "")).strip()
        if test_project and test_project != project:
            raise RetestOrderError(
                f"原试验 {original_test_no} 属于项目 {test_project}，与复验申请的项目 {project} 不一致"
            )
        if str(original_test.get("status", "")).strip() not in {"已报告", "需重做"}:
            raise RetestOrderError(
                f"原试验 {original_test_no} 当前状态为 {original_test.get('status')}，"
                "只有已报告或已申请重做的试验才能复验"
            )
        if not str(original_test.get("试验结果") or "").strip():
            raise RetestOrderError(f"原试验 {original_test_no} 没有试验结果，无法保留原始结果做复验")

        test_name = str(values.get("试验项目") or original_test.get("试验项目") or "").strip()
        test_method = str(values.get("试验方法") or original_test.get("试验方法") or "").strip()
        if test_name != str(original_test.get("试验项目", "")).strip():
            raise RetestOrderError(
                f"复验试验项目「{test_name}」与原试验「{original_test.get('试验项目')}」不一致"
            )
        if test_method != str(original_test.get("试验方法", "")).strip():
            raise RetestOrderError(
                f"复验试验方法「{test_method}」与原试验「{original_test.get('试验方法')}」不一致"
            )

        return {
            "复验单号": order_no,
            "所属项目": project,
            "取样钻孔": borehole_no,
            "样品编号": sample_no,
            "原试验编号": original_test_no,
            "试验项目": test_name,
            "试验方法": test_method,
            "申请用途": purpose,
            "申请人": str(values.get("申请人")).strip(),
            "申请日期": str(values.get("申请日期") or date.today().isoformat()).strip(),
            "收样试验编号": "",
            "补采样品编号": "",
            # 原试验只做快照，复验不改写这些字段。
            "原试验日期": str(original_test.get("试验日期", "")),
            "原试验结果": str(original_test.get("试验结果", "")),
            "备注说明": str(values.get("备注说明") or ""),
        }

    # -------------------------------------------------------------- 动作分派
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.lock:
            order = store.find(self.MODULE, entry_id)
            if order is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "送检登记":
                return self._issue(order)
            if action == "补采登记":
                return self._resample(order)
            if action == "开始试验":
                return self._start_test(order)
            if action == "完成复验":
                return self._finish(order)
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    @staticmethod
    def _rank(order: dict[str, Any]) -> tuple[int, int]:
        return (
            PURPOSE_PRIORITY.get(str(order.get("申请用途", "")), 9),
            int(order.get("id", 0)),
        )

    def _contenders(self, order: dict[str, Any]) -> list[dict[str, Any]]:
        """同一份原样上所有还在等原样的申请，按发放次序排列。"""
        rivals = [
            row for row in store.rows(self.MODULE)
            if str(row.get("样品编号", "")) == str(order.get("样品编号"))
            and str(row.get("取样钻孔", "")) == str(order.get("取样钻孔"))
            and row.get("status") == WAITING
        ]
        if not any(row is order for row in rivals):
            rivals.append(order)
        return sorted(rivals, key=self._rank)

    def _blocking_order(self, order: dict[str, Any]) -> dict[str, Any] | None:
        """排在本单前面、会先拿到原样的申请。"""
        for rival in self._contenders(order):
            if rival is order:
                return None
            return rival
        return None

    def _issue(self, order: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        status = str(order.get("status", ""))
        if status in {GOT_ORIGINAL, RESAMPLED, TESTING, FINISHED}:
            return order, (
                f"复验取样单 {order['复验单号']} 已办理过送检登记，本次不重复发样；"
                f"原样只按第一次领取生效，收样试验单：{order.get('收样试验编号') or '—'}"
            )
        if status == NEED_RESAMPLE:
            return order, (
                f"复验取样单 {order['复验单号']} 已判定需补采，不能再领最后封存样；"
                "请按补采回执办理补采登记"
            )

        sample = self._find_sample(str(order["样品编号"]), str(order["取样钻孔"]))
        if sample is None:
            return None, (
                f"样品 {order['样品编号']} 在钻孔 {order['取样钻孔']} 下不存在，"
                "不能用另一工程同名样品发样"
            )

        sealed = int(sample.get("封存份数", 0) or 0)
        contenders = self._contenders(order)
        # 序位靠前的申请先占用一份封存样，轮不到本单就只能补采。
        winner = contenders.index(order) < sealed

        test_no = self._next_test_no(str(order["原试验编号"]), order)
        if winner:
            sample["封存份数"] = sealed - 1
            sample["最后领取单号"] = order["复验单号"]
            sample["最后领取日期"] = date.today().isoformat()
            if sample["封存份数"] <= 0:
                sample["封存状态"] = "已耗尽"
                sample["pending"] = False
            reason = (
                f"已将原样 {order['样品编号']}（最后一份封存样）交给试验单 {test_no}，"
                f"收样人：{order['申请人']}；用途：{order['申请用途']}。"
                f"该原样封存份数剩余 {sample['封存份数']}。"
            )
            target = GOT_ORIGINAL
            order["补采样品编号"] = ""
        else:
            blocker = self._blocking_order(order)
            if blocker is not None:
                reason = (
                    f"复验取样单 {blocker['复验单号']}（{blocker['申请用途']}）"
                    f"按规定次序优先领取这份原样，本单 {order['复验单号']} 本次轮不到。"
                )
            else:
                reason = (
                    f"原样 {order['样品编号']} 的最后一份封存样已被 "
                    f"{sample.get('最后领取单号') or '其他复验申请'} 耗用。"
                )
            reason += (
                f"本单转为待补采：请凭申请重做回执 {order['复验单号']}，"
                f"在钻孔 {order['取样钻孔']} 原取样深度 {sample.get('取样深度(m)', '')} 补采，"
                f"补采样品送到后再开始试验。已预留试验单 {test_no}。"
            )
            target = NEED_RESAMPLE

        # 复验只新建试验单，原试验的试验日期和结果保持不动。
        self._create_retest(order, test_no, sample if winner else None)
        order["收样试验编号"] = test_no
        order["status"] = target
        order["pending"] = True
        order["领取说明"] = reason
        if target == GOT_ORIGINAL:
            order["办理状态"] = "已发原样"
        else:
            order["办理状态"] = "待补采"
        return order, reason

    def consume_on_soil_submission(self, sample_no: str, borehole: str) -> dict[str, Any] | None:
        """土样保管员在土样档案上点“送检登记”时，顺带消费排在最前、且还有原样可领的复验单。

        封存份数已经耗尽时不自动改判，留在复验台账里由保管员逐单办理补采，
        避免一次送检登记把后面所有申请都打成待补采。
        """
        with store.lock:
            sample = self._find_sample(sample_no, borehole)
            if sample is None or int(sample.get("封存份数", 0) or 0) <= 0:
                return None
            waiting = [
                row for row in store.rows(self.MODULE)
                if str(row.get("样品编号", "")) == sample_no
                and str(row.get("取样钻孔", "")) == borehole
                and row.get("status") == WAITING
            ]
            if not waiting:
                return None
            waiting.sort(key=self._rank)
            order, _ = self._issue(waiting[0])
            return order

    def _resample(self, order: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        status = str(order.get("status", ""))
        if status in {RESAMPLED, TESTING, FINISHED}:
            return order, (
                f"复验取样单 {order['复验单号']} 已办理补采，补采样品："
                f"{order.get('补采样品编号') or '—'}，请勿重复补采"
            )
        if status != NEED_RESAMPLE:
            return None, (
                f"复验取样单 {order['复验单号']} 当前为 {status}，只有待补采的单子才能办理补采登记"
            )

        original_sample = self._find_sample(str(order["样品编号"]), str(order["取样钻孔"]))
        if original_sample is None:
            return None, f"原样品 {order['样品编号']} 在钻孔 {order['取样钻孔']} 下不存在，无法补采"
        sample_no = self._next_sample_no(str(order["样品编号"]))
        rows = store.rows("soil_sample")
        supplement = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "已取样",
            "pending": True,
            "abnormal": False,
            "样品编号": sample_no,
            "取样钻孔": order["取样钻孔"],
            "取样深度(m)": original_sample.get("取样深度(m)", ""),
            "样品类型": original_sample.get("样品类型", "原状样"),
            "取样方法": "原孔补采",
            "取样人": order.get("申请人", ""),
            "取样日期": date.today().isoformat(),
            "封存份数": 0,
            "来源复验单号": order["复验单号"],
            "备注说明": (
                f"复验补采，替代最后封存样；对应申请重做回执 {order['复验单号']}，"
                f"原样 {order['样品编号']}"
            ),
        }
        rows.append(supplement)
        order["补采样品编号"] = sample_no
        order["status"] = RESAMPLED
        order["pending"] = True
        order["办理状态"] = "已补采送达"
        order["领取说明"] = (
            f"补采样品 {sample_no} 已按原孔 {order['取样钻孔']}、"
            f"原深度 {supplement['取样深度(m)']} 送到，可以开始试验。"
        )
        linked_test = self._find_lab_test(str(order.get("收样试验编号") or ""))
        if linked_test is not None:
            linked_test["样品编号"] = sample_no
            linked_test["备注说明"] = (
                f"{linked_test.get('备注说明', '')}；补采样品 {sample_no} 已送达".strip("；")
            )
        return order, order["领取说明"]

    def _start_test(self, order: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        status = str(order.get("status", ""))
        if status in {TESTING, FINISHED}:
            return order, f"复验取样单 {order['复验单号']} 的试验已经开始，不重复开始"
        if status == NEED_RESAMPLE:
            return None, (
                f"复验取样单 {order['复验单号']} 尚未补采到样，不能开始试验；"
                "请先办理补采登记"
            )
        if status == WAITING:
            return None, f"复验取样单 {order['复验单号']} 尚未办理送检登记，不能开始试验"

        test = self._find_lab_test(str(order.get("收样试验编号") or ""))
        if test is None:
            return None, f"复验取样单 {order['复验单号']} 还没有对应的试验单，不能开始试验"
        test["status"] = "试验中"
        test["pending"] = True
        if not str(test.get("试验日期") or "").strip():
            test["试验日期"] = date.today().isoformat()
        if not str(test.get("试验人") or "").strip():
            test["试验人"] = order.get("申请人", "")
        order["status"] = TESTING
        order["pending"] = True
        order["办理状态"] = "试验中"
        order["领取说明"] = (
            f"试验单 {test['试验编号']} 已开始试验，试验人：{test.get('试验人', '')}，"
            f"样品：{test.get('样品编号', '')}"
        )
        return order, order["领取说明"]

    def _finish(self, order: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if str(order.get("status")) != TESTING:
            return None, f"复验取样单 {order['复验单号']} 只有试验中才能完成复验"
        order["status"] = FINISHED
        order["pending"] = False
        order["办理状态"] = "复验完成"
        order["领取说明"] = "复验完成，原试验的试验日期和结果仍保留在原试验记录中。"
        return order, order["领取说明"]

    # -------------------------------------------------------------- 试验单生成
    def _next_test_no(self, original_no: str, order: dict[str, Any]) -> str:
        if str(order.get("收样试验编号") or "").strip():
            return str(order["收样试验编号"])
        existing = {
            str(row.get("试验编号", ""))
            for row in store.rows("lab_test")
        }
        index = 1
        while True:
            candidate = f"{original_no}-FY{index:02d}"
            if candidate not in existing:
                return candidate
            index += 1

    def _create_retest(
        self, order: dict[str, Any], test_no: str,
        sample: dict[str, Any] | None,
    ) -> dict[str, Any]:
        rows = store.rows("lab_test")
        test = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "待试验",
            "pending": True,
            "abnormal": False,
            "试验编号": test_no,
            "样品编号": sample.get("样品编号", "") if sample is not None else "待补采",
            "取样钻孔": order["取样钻孔"],
            "所属项目": order["所属项目"],
            "试验项目": order["试验项目"],
            "试验方法": order["试验方法"],
            "试验结果": "",
            "试验人": order.get("申请人", ""),
            "试验日期": "",
            "来源复验单号": order["复验单号"],
            "原试验编号": order["原试验编号"],
            "备注说明": (
                f"复验试验（{order['申请用途']}），来源复验取样单 {order['复验单号']}；"
                f"原试验 {order['原试验编号']} 的日期 {order.get('原试验日期', '')} 和结果仅作留档，不被覆盖"
            ),
        }
        rows.append(test)
        return test

    def _next_sample_no(self, original_no: str) -> str:
        existing = {
            str(row.get("样品编号", ""))
            for row in store.rows("soil_sample")
        }
        index = 1
        while True:
            candidate = f"{original_no}-BC{index:02d}"
            if candidate not in existing:
                return candidate
            index += 1


retest_sample_orders = RetestSampleOrderService()
