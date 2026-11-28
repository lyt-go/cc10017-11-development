"""复验取样单业务测试：最后封存样冲突、补采续办、原试验留档和防重复领取。

场景固定使用种子里的 TY-A1-01：钻孔 ZK-A1 取的原状样只剩 1 份封存样，
同一压缩试验 SY-A1-04 收到两笔合法复验申请：
  FY-A1-01 室内试验重做（先提交）
  FY-A1-02 质量复验（后提交，但要核对已报告结果必须用封存原样）
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_store():
    store.reset()
    yield
    store.reset()


def _order(entry_id: int) -> dict:
    return store.find("retest_sample_order", entry_id)


def _sample(sample_no: str = "TY-A1-01", borehole: str = "ZK-A1") -> dict:
    return next(
        row for row in store.rows("soil_sample")
        if row["样品编号"] == sample_no and row["取样钻孔"] == borehole
    )


def _test(test_no: str) -> dict:
    return next(row for row in store.rows("lab_test") if row["试验编号"] == test_no)


def _issue(entry_id: int) -> dict:
    response = client.post(
        f"/api/retest_sample_order/{entry_id}/actions", json={"action": "送检登记"})
    assert response.status_code == 200
    return response.json()


class TestSeedScenario:
    def test_last_sealed_sample_and_two_orders(self):
        sample = _sample()
        assert sample["封存份数"] == 1
        orders = store.rows("retest_sample_order")
        assert [row["复验单号"] for row in orders] == ["FY-A1-01", "FY-A1-02"]
        assert {row["原试验编号"] for row in orders} == {"SY-A1-04"}
        assert {row["申请用途"] for row in orders} == {"室内试验重做", "质量复验"}

    def test_original_test_keeps_reported_result(self):
        original = _test("SY-A1-04")
        assert original["status"] == "已报告"
        assert original["试验日期"] == "2026-09-18"
        assert "压缩系数" in original["试验结果"]


class TestIssueOriginal:
    def test_quality_retest_wins_the_last_sealed_sample(self):
        payload = _issue(2)  # 后提交的质量复验先办理
        assert payload["ok"] is True
        order = _order(2)
        assert order["status"] == "已领取原样"
        assert order["收样试验编号"] == "SY-A1-04-FY01"
        sample = _sample()
        assert sample["封存份数"] == 0
        assert sample["最后领取单号"] == "FY-A1-02"

    def test_first_red_redo_gets_resample_receipt(self):
        _issue(2)
        payload = _issue(1)
        assert payload["ok"] is True
        order = _order(1)
        assert order["status"] == "待补采"
        assert "补采" in order["领取说明"]
        assert "FY-A1-01" in order["领取说明"]
        # 预留了一张待试验的新试验单
        reserved = _test(order["收样试验编号"])
        assert reserved["status"] == "待试验"
        assert reserved["来源复验单号"] == "FY-A1-01"

    def test_only_one_consumption_for_last_sealed_sample(self):
        _issue(2)
        _issue(1)
        assert _sample()["封存份数"] == 0
        # 改日复核/重放也不允许把封存份数扣成负数
        _issue(1)
        _issue(1)
        _issue(2)
        assert _sample()["封存份数"] == 0
        assert _order(1)["status"] == "待补采"
        assert _order(2)["status"] == "已领取原样"

    def test_duplicate_issue_is_idempotent(self):
        _issue(2)
        order = _order(2)
        test_no = order["收样试验编号"]
        again = _issue(2)
        assert again["ok"] is True
        assert "不重复发样" in again["message"]
        assert _order(2)["收样试验编号"] == test_no
        assert _sample()["封存份数"] == 0
        # 只生成一张复验试验单
        retests = [row for row in store.rows("lab_test") if row.get("来源复验单号") == "FY-A1-02"]
        assert len(retests) == 1

    def test_original_result_not_overwritten_by_retest_start(self):
        _issue(2)
        client.post("/api/retest_sample_order/2/actions", json={"action": "开始试验"})
        original = _test("SY-A1-04")
        assert original["试验日期"] == "2026-09-18"
        assert "压缩系数" in original["试验结果"]
        assert original["status"] == "已报告"
        retest = _test(_order(2)["收样试验编号"])
        assert retest["status"] == "试验中"
        assert retest["试验日期"] != "2026-09-18"
        assert retest["样品编号"] == "TY-A1-01"


class TestResampleContinuation:
    def test_redo_continues_after_resample_arrives(self):
        _issue(2)
        _issue(1)
        # 未补采前不能开始试验
        early = client.post(
            "/api/retest_sample_order/1/actions", json={"action": "开始试验"})
        assert early.json()["ok"] is False
        assert "补采" in early.json()["message"]

        response = client.post(
            "/api/retest_sample_order/1/actions", json={"action": "补采登记"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["ok"] is True
        order = _order(1)
        assert order["status"] == "已补采"
        supplement = _sample(order["补采样品编号"])
        assert supplement["取样钻孔"] == "ZK-A1"
        assert supplement["取样深度(m)"] == "5.0-5.5"
        assert supplement["来源复验单号"] == "FY-A1-01"

        started = client.post(
            "/api/retest_sample_order/1/actions", json={"action": "开始试验"})
        assert started.json()["ok"] is True
        assert _order(1)["status"] == "试验中"
        assert _test(_order(1)["收样试验编号"])["样品编号"] == order["补采样品编号"]

    def test_duplicate_resample_does_not_add_sample(self):
        _issue(2)
        _issue(1)
        first = client.post("/api/retest_sample_order/1/actions", json={"action": "补采登记"})
        assert first.json()["ok"] is True
        count = len(store.rows("soil_sample"))
        second = client.post("/api/retest_sample_order/1/actions", json={"action": "补采登记"})
        assert second.json()["ok"] is True
        assert "勿重复补采" in second.json()["message"]
        assert len(store.rows("soil_sample")) == count

    def test_got_original_cannot_resample(self):
        _issue(2)
        blocked = client.post(
            "/api/retest_sample_order/2/actions", json={"action": "补采登记"})
        assert blocked.json()["ok"] is False


class TestIllegalApplications:
    def _payload(self, **overrides) -> dict:
        values = {
            "复验单号": "FY-X-01", "所属项目": "PROJ-0001", "取样钻孔": "ZK-A1",
            "样品编号": "TY-A1-01", "原试验编号": "SY-A1-04",
            "申请用途": "质量复验", "申请人": "质检部",
        }
        values.update(overrides)
        return {"values": values}

    def test_rejects_same_name_sample_from_another_project(self):
        # PROJ-0002 的 ZK-B1 上没有 TY-A1-01，不能拿同名样品顶替
        payload = self._payload(所属项目="PROJ-0002", 取样钻孔="ZK-B1")
        response = client.post("/api/retest_sample_order", json=payload)
        body = response.json()
        assert body["ok"] is False
        assert "ZK-B1" in body["message"]
        assert len(store.rows("retest_sample_order")) == 2

    def test_rejects_borehole_from_other_project(self):
        payload = self._payload(所属项目="PROJ-0001", 取样钻孔="ZK-B1")
        body = client.post("/api/retest_sample_order", json=payload).json()
        assert body["ok"] is False
        assert "不属于" in body["message"]

    def test_rejects_mismatched_original_test(self):
        payload = self._payload(原试验编号="SY-B1-01")
        body = client.post("/api/retest_sample_order", json=payload).json()
        assert body["ok"] is False
        assert "不一致" in body["message"]

    def test_rejects_unknown_purpose(self):
        payload = self._payload(申请用途="随便看看")
        body = client.post("/api/retest_sample_order", json=payload).json()
        assert body["ok"] is False
        assert "不合法" in body["message"]

    def test_duplicate_order_no_only_created_once(self):
        payload = self._payload(复验单号="FY-A1-01")
        body = client.post("/api/retest_sample_order", json=payload).json()
        assert body["ok"] is True
        assert len(store.rows("retest_sample_order")) == 2

    def test_issue_duplicate_submission_consumes_once(self):
        # 重复提交同一单号没有新建第二张单，送检登记也只生效一次
        seeded = _order(2)
        payload = self._payload(
            复验单号="FY-A1-02", 申请人=seeded["申请人"])
        body = client.post("/api/retest_sample_order", json=payload).json()
        assert body["ok"] is True
        assert body["entry"]["id"] == 2
        assert len(store.rows("retest_sample_order")) == 2

        _issue(2)
        _issue(2)
        assert _sample()["封存份数"] == 0
        assert _order(2)["status"] == "已领取原样"
        retests = [row for row in store.rows("lab_test") if row.get("来源复验单号") == "FY-A1-02"]
        assert len(retests) == 1


class TestLedgerViews:
    def test_candidates_filtered_by_project_and_method(self):
        response = client.get(
            "/api/retest-candidates?project=PROJ-0001&method=GB/T 50123")
        data = response.json()
        assert data["total"] >= 1
        numbers = {item["test"]["试验编号"] for item in data["items"]}
        assert "SY-A1-04" in numbers
        assert "SY-B1-01" not in numbers

    def test_candidates_require_project_and_method(self):
        response = client.get("/api/retest-candidates?project=PROJ-0001")
        assert response.status_code == 400

    def test_ledger_shows_destination_and_preserved_result(self):
        _issue(2)
        _issue(1)
        response = client.get("/api/retest-sample-orders?project=PROJ-0001")
        data = response.json()
        assert data["total"] == 2
        by_no = {item["order"]["复验单号"]: item for item in data["items"]}
        assert by_no["FY-A1-02"]["order"]["status"] == "已领取原样"
        assert by_no["FY-A1-02"]["retest_test"]["试验编号"] == "SY-A1-04-FY01"
        assert by_no["FY-A1-01"]["order"]["status"] == "待补采"
        for item in data["items"]:
            assert item["original_result_preserved"] is True
            assert item["source_borehole"]["钻孔编号"] == "ZK-A1"
            assert item["source_sample"]["取样钻孔"] == "ZK-A1"

    def test_ledger_single_order(self):
        response = client.get("/api/retest-sample-orders/1")
        assert response.status_code == 200
        data = response.json()
        assert data["order"]["复验单号"] == "FY-A1-01"
        assert data["sealed_remaining"] == 1

    def test_core_module_count_unchanged(self):
        assert len(store.module_names()) == 18
        overview = client.get("/api/overview").json()
        assert len(overview["modules"]) == 18
        assert client.get("/api/health").json()["modules"] == 18


class TestSoilSubmissionBridge:
    def test_soil_submission_consumes_priority_order_once(self):
        # 保管员也可以从土样档案直接办理送检登记，同样只消费一张复验单。
        sample_id = _sample()["id"]
        response = client.post(
            f"/api/soil_sample/{sample_id}/actions", json={"action": "送检登记"})
        assert response.status_code == 200
        message = response.json()["message"]
        assert "FY-A1-02" in message
        assert _sample()["封存份数"] == 0
        # 先提交的重做申请还在待领取：封存样已经耗尽，由保管员在台账里逐单补采
        assert _order(1)["status"] == "待领取"
        assert _order(2)["status"] == "已领取原样"

        second = client.post(
            f"/api/soil_sample/{sample_id}/actions", json={"action": "确认结果"})
        assert "复验取样单" not in second.json()["message"]
        assert _sample()["封存份数"] == 0
