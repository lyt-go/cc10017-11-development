"""复验取样台账：给试验员和土样保管员一眼看清“原样归谁、另一笔怎么补”的接口。

资源接口每模块统一分页，复验场景需要把一张单的原样去向、排队情况、
补采回执和原试验留档放在一起看，所以单独提供一个只读聚合视图。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.store import store

router = APIRouter(prefix="/api", tags=["复验取样"])


def _order_view(order: dict[str, Any]) -> dict[str, Any]:
    """把一张复验取样单展开成保管员可核对的台账行。"""
    sample = next(
        (
            row for row in store.rows("soil_sample")
            if str(row.get("样品编号", "")) == str(order.get("样品编号"))
            and str(row.get("取样钻孔", "")) == str(order.get("取样钻孔"))
        ),
        None,
    )
    borehole = next(
        (row for row in store.rows("borehole_record")
         if str(row.get("钻孔编号", "")) == str(order.get("取样钻孔"))),
        None,
    )
    original_test = next(
        (row for row in store.rows("lab_test")
         if str(row.get("试验编号", "")) == str(order.get("原试验编号"))),
        None,
    )
    retest = next(
        (row for row in store.rows("lab_test")
         if str(row.get("试验编号", "")) == str(order.get("收样试验编号"))),
        None,
    )
    supplement = next(
        (row for row in store.rows("soil_sample")
         if str(row.get("样品编号", "")) == str(order.get("补采样品编号"))),
        None,
    )
    return {
        "order": order,
        "source_sample": sample,
        "source_borehole": borehole,
        "original_test": original_test,
        "retest_test": retest,
        "supplement_sample": supplement,
        "sealed_remaining": int(sample.get("封存份数", 0) or 0) if sample else 0,
        "original_result_preserved": bool(
            original_test
            and str(original_test.get("试验日期", "")) == str(order.get("原试验日期", ""))
            and str(original_test.get("试验结果", "")) == str(order.get("原试验结果", ""))
        ),
    }


@router.get("/retest-sample-orders")
def list_retest_orders(
    project: str = Query(default="", description="按项目编号过滤"),
    method: str = Query(default="", description="按试验方法过滤"),
    test_item: str = Query(default="", description="按试验项目过滤"),
    sample_no: str = Query(default="", description="按原样品编号过滤"),
    status: str = Query(default="", description="按单据状态过滤"),
) -> dict[str, Any]:
    """复验取样台账：支持按项目、试验方法、样品编号筛选，包含原样去向和留档核对。"""
    rows = list(store.rows("retest_sample_order"))
    if project:
        rows = [row for row in rows if row.get("所属项目") == project]
    if method:
        rows = [row for row in rows if method.casefold() in str(row.get("试验方法", "")).casefold()]
    if test_item:
        rows = [row for row in rows if test_item.casefold() in str(row.get("试验项目", "")).casefold()]
    if sample_no:
        rows = [row for row in rows if row.get("样品编号") == sample_no]
    if status:
        rows = [row for row in rows if row.get("status") == status]
    views = [_order_view(row) for row in rows]
    return {
        "items": views,
        "total": len(views),
        "waiting_for_original": sum(1 for v in views if v["order"].get("status") == "待领取"),
        "needs_resample": sum(1 for v in views if v["order"].get("status") == "待补采"),
        "sealed_used": sum(1 for v in views if v["order"].get("status") != "待领取"
                           and v["order"].get("status") != "待补采"),
    }


@router.get("/retest-sample-orders/{entry_id}")
def get_retest_order(entry_id: int) -> dict[str, Any]:
    """单张复验取样单的完整核对视图。"""
    order = store.find("retest_sample_order", entry_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"复验取样单 {entry_id} 不存在")
    return _order_view(order)


@router.get("/retest-candidates")
def list_retest_candidates(
    project: str = Query(default="", description="项目编号，必填"),
    method: str = Query(default="", description="试验方法，必填"),
) -> dict[str, Any]:
    """按项目 + 试验方法筛出可复验的已报告试验，带出原取样钻孔和封存份数。"""
    if not project or not method:
        raise HTTPException(status_code=400, detail="请同时提供项目编号和试验方法")
    boreholes = {
        str(row.get("钻孔编号", "")): row
        for row in store.rows("borehole_record")
    }
    samples = {
        (str(row.get("样品编号", "")), str(row.get("取样钻孔", ""))): row
        for row in store.rows("soil_sample")
    }
    candidates: list[dict[str, Any]] = []
    for test in store.rows("lab_test"):
        if str(test.get("所属项目", "")) != project:
            continue
        if method.casefold() not in str(test.get("试验方法", "")).casefold():
            continue
        if str(test.get("status", "")) not in {"已报告", "需重做"}:
            continue
        if not str(test.get("试验结果") or "").strip():
            continue
        sample = samples.get((str(test.get("样品编号", "")), str(test.get("取样钻孔", ""))))
        borehole = boreholes.get(str(test.get("取样钻孔", "")))
        candidates.append({
            "test": test,
            "source_sample": sample,
            "source_borehole": borehole,
            "sealed_remaining": int(sample.get("封存份数", 0) or 0) if sample else 0,
            "can_use_original": bool(sample and int(sample.get("封存份数", 0) or 0) > 0),
        })
    return {
        "project": project,
        "method": method,
        "items": candidates,
        "total": len(candidates),
    }
