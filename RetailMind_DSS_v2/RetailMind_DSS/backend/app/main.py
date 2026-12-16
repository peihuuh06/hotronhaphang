from __future__ import annotations
from datetime import date, datetime, timedelta
from collections import defaultdict
from math import sqrt
from statistics import mean
from typing import Optional
import csv, io

from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, func, desc
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import DimDate, DimStore, DimProduct, DimExternal, FactInventoryDaily, InventoryLot, PurchaseOrder, DecisionLog
from .schemas import SyncPayload, ApproveIn, WhatIfIn
from .services import classify_catalog, forecast_product, recommend_order, get_history

app = FastAPI(
    title="RetailMind DSS API",
    description="Backend hỗ trợ quyết định tồn kho bán lẻ: dữ liệu, phân tích, dự báo, tối ưu và ghi nhận phê duyệt.",
    version="2.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500", "http://127.0.0.1:8000", "http://localhost:8000" , "http://retailmind.test:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)


def get_or_create_date(db: Session, d: date, seasonality: str = "Normal") -> DimDate:
    obj = db.execute(select(DimDate).where(DimDate.calendar_date == d)).scalar_one_or_none()
    if obj:
        return obj
    iso = d.isocalendar()
    obj = DimDate(calendar_date=d, day_of_week=d.weekday(), week_number=iso.week,
                  month=d.month, quarter=(d.month - 1)//3 + 1, seasonality=seasonality)
    db.add(obj); db.flush()
    return obj


def get_or_create_external(db: Session, discount: float, weather: str, seasonality: str) -> DimExternal:
    obj = db.execute(select(DimExternal).where(
        DimExternal.discount == discount,
        DimExternal.weather == weather,
        DimExternal.seasonality == seasonality
    )).scalar_one_or_none()
    if obj:
        return obj
    obj = DimExternal(discount=discount, weather=weather, seasonality=seasonality)
    db.add(obj); db.flush()
    return obj


def upsert_product(db: Session, p, today: date | None = None):
    today = today or date.today()
    product = db.get(DimProduct, p.id)
    if not product:
        product = DimProduct(product_id=p.id, product_name=p.name, category=p.category)
        db.add(product)
    product.product_name = p.name
    product.category = p.category
    product.price = p.price
    product.cost = p.cost
    product.salvage = p.salvage
    product.discount = p.discount
    product.is_perishable = p.category == "Groceries"
    product.shelf_life_days = p.shelf
    product.lead_time_days = p.lead
    product.review_days = p.review
    store = db.get(DimStore, p.store)
    if not store:
        db.add(DimStore(store_id=p.store, region="Demo region", cluster_name="Demo cluster"))
    db.flush()
    n = len(p.daily)
    for idx, sales in enumerate(p.daily):
        d = today - timedelta(days=n - 1 - idx)
        dt = get_or_create_date(db, d, p.seasonality)
        ext = get_or_create_external(db, p.discount, p.weather, p.seasonality)
        fact = db.execute(select(FactInventoryDaily).where(
            FactInventoryDaily.date_id == dt.date_id,
            FactInventoryDaily.store_id == p.store,
            FactInventoryDaily.product_id == p.id
        )).scalar_one_or_none()
        if not fact:
            fact = FactInventoryDaily(date_id=dt.date_id, store_id=p.store, product_id=p.id, external_id=ext.external_id)
            db.add(fact)
        fact.external_id = ext.external_id
        fact.units_sold = float(sales)
        fact.inventory_level = float(p.stock)
        fact.units_ordered = float(p.ordered)
        fact.effective_price = float(p.price * (1 - p.discount / 100))
        fact.holding_cost = float(p.stock * p.cost * .015)
        fact.stockout_cost = 0.0
        fact.spoilage_cost = 0.0
    # Upsert supplied lots, preserving a compact FEFO view.
    for lot in p.batches:
        existing = db.execute(select(InventoryLot).where(InventoryLot.lot_code == lot.lot)).scalar_one_or_none()
        if not existing:
            existing = InventoryLot(lot_code=lot.lot, product_id=p.id, quantity=lot.qty,
                                    expiry_date=today + timedelta(days=lot.exp), received_date=today)
            db.add(existing)
        else:
            existing.quantity = lot.qty
            existing.expiry_date = today + timedelta(days=lot.exp)


def product_payload(db: Session, product: DimProduct):
    rows = get_history(db, product.product_id)
    store_id = db.execute(select(FactInventoryDaily.store_id).where(
        FactInventoryDaily.product_id == product.product_id
    ).order_by(desc(FactInventoryDaily.fact_id))).scalars().first() or "S001"
    lots = db.execute(select(InventoryLot).where(InventoryLot.product_id == product.product_id)
                      .order_by(InventoryLot.expiry_date)).scalars().all()
    latest = rows[-1] if rows else None
    return {
        "id": product.product_id, "name": product.product_name, "category": product.category,
        "store": store_id, "price": product.price, "cost": product.cost, "salvage": product.salvage,
        "discount": product.discount, "stock": latest.inventory_level if latest else 0,
        "ordered": latest.units_ordered if latest else 0, "lead": 5, "review": 7,
        "shelf": product.shelf_life_days, "lead": product.lead_time_days, "review": product.review_days,
        "daily": [r.units_sold for r in rows[-28:]], "history_days": len(rows),
        "batches": [{"lot": l.lot_code, "qty": l.quantity, "exp": max(0, (l.expiry_date-date.today()).days)} for l in lots],
        "weather": latest.weather if latest else "Unknown", "seasonality": latest.seasonality if latest else "Normal"
    }


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    count = db.scalar(select(func.count()).select_from(DimProduct)) or 0
    return {"status": "ok", "project": "RetailMind DSS", "version": app.version,
            "database": "connected", "product_count": count, "server_date": date.today().isoformat()}


@app.get("/api/products")
def list_products(db: Session = Depends(get_db)):
    products = db.execute(select(DimProduct).order_by(DimProduct.product_id)).scalars().all()
    return {"items": [product_payload(db, p) for p in products], "count": len(products)}


@app.get("/api/products/{product_id}")
def get_product(product_id: str, db: Session = Depends(get_db)):
    p = db.get(DimProduct, product_id)
    if not p:
        raise HTTPException(404, "Không tìm thấy SKU")
    return product_payload(db, p)


@app.post("/api/sync")
def sync_frontend(payload: SyncPayload, db: Session = Depends(get_db)):
    try:
        for p in payload.products:
            upsert_product(db, p)
        db.commit()
        return {"status": "ok", "synced_products": len(payload.products),
                "message": "Đã đồng bộ dữ liệu SKU và lịch sử bán hàng gần nhất vào Data Warehouse."}
    except Exception as exc:
        db.rollback()
        raise HTTPException(400, f"Không thể đồng bộ: {exc}")


@app.post("/api/import-csv")
async def import_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Chỉ chấp nhận tệp CSV")
    try:
        content = (await file.read()).decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(content))
        required = {"product_id", "product_name", "category", "price", "inventory_level", "daily_sales"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise HTTPException(400, f"Thiếu cột bắt buộc: {', '.join(sorted(required))}")
        from .schemas import ProductSyncIn
        items = []
        for line, row in enumerate(reader, start=2):
            daily = [float(x) for x in row["daily_sales"].replace(";", "|").split("|") if x.strip()]
            if not daily:
                raise HTTPException(400, f"Dòng {line}: daily_sales không hợp lệ")
            items.append(ProductSyncIn(
                id=row["product_id"], name=row["product_name"], category=row["category"],
                store=row.get("store_id") or "S001", price=float(row["price"]),
                cost=float(row.get("cost") or 0), salvage=float(row.get("salvage") or 0),
                discount=float(row.get("discount") or 0), stock=float(row["inventory_level"]),
                ordered=float(row.get("units_ordered") or 0), lead=int(row.get("lead_time_days") or 5),
                review=int(row.get("review_days") or 7), shelf=int(row.get("shelf_life_days") or 0),
                daily=daily, batches=[], weather=row.get("weather") or "Unknown",
                seasonality=row.get("seasonality") or "Normal"
            ))
        for p in items:
            upsert_product(db, p)
        db.commit()
        return {"status": "ok", "imported": len(items)}
    except HTTPException:
        db.rollback(); raise
    except Exception as exc:
        db.rollback(); raise HTTPException(400, f"Lỗi CSV: {exc}")


@app.get("/api/analysis/abc-xyz")
def abc_xyz(db: Session = Depends(get_db)):
    items = classify_catalog(db)
    return {"items": [{k: v for k, v in x.items() if k != "rows"} for x in items], "count": len(items),
            "rules": {"abc": "A: doanh thu tích lũy đến 80%; B: đến 95%; C: phần còn lại",
                      "xyz": "X: ADI<1.32 và CV²<0.49; Y: một trong hai vượt ngưỡng; Z: ADI>=1.32 và CV²>=0.49"}}


@app.post("/api/analysis/prepare-censored/{product_id}")
def prepare_censored(product_id: str, db: Session = Depends(get_db)):
    rows = db.execute(select(DimDate, FactInventoryDaily).join(
        FactInventoryDaily, FactInventoryDaily.date_id == DimDate.date_id
    ).where(FactInventoryDaily.product_id == product_id).order_by(DimDate.calendar_date)).all()
    if not rows:
        raise HTTPException(404, "Không tìm thấy lịch sử SKU")
    sales = [float(f.units_sold or 0) for _, f in rows]
    flagged = 0
    for i, (dt, fact) in enumerate(rows):
        fact.censored_flag = fact.inventory_level <= 0 and fact.units_sold <= 0
        if fact.censored_flag:
            previous = sales[max(0, i-7):i]
            fact.estimated_demand = mean(previous) if previous else 0.0
            flagged += 1
        else:
            fact.estimated_demand = fact.units_sold
    db.commit()
    return {"product_id": product_id, "censored_days": flagged,
            "method": "Khi tồn kho và bán hàng đều bằng 0, ước lượng bằng trung bình 7 ngày trước đó."}


@app.get("/api/forecast/{product_id}")
def forecast(product_id: str, db: Session = Depends(get_db)):
    try:
        classes = {x["product_id"]: x["xyz"] for x in classify_catalog(db)}
        result = forecast_product(db, product_id, classes.get(product_id))
        return {"product_id": product_id, "group_xyz": classes.get(product_id, "Y"), **result}
    except KeyError:
        raise HTTPException(404, "Không tìm thấy SKU hoặc chưa có lịch sử bán hàng")


@app.get("/api/replenishment/recommend/{product_id}")
def replenishment(product_id: str, lead_time_days: Optional[int] = Query(None, ge=1, le=90),
                  review_days: Optional[int] = Query(None, ge=1, le=60),
                  demand_multiplier: float = Query(1.0, ge=.1, le=3), db: Session = Depends(get_db)):
    try:
        return recommend_order(db, product_id, lead_time_days, review_days, demand_multiplier)
    except KeyError:
        raise HTTPException(404, "Không tìm thấy SKU hoặc chưa có lịch sử")


@app.post("/api/simulation/what-if")
def what_if(payload: WhatIfIn, db: Session = Depends(get_db)):
    try:
        rec = recommend_order(db, payload.product_id, payload.lead_time_days,
                              payload.review_days, payload.demand_multiplier)
        return {"scenario": payload.model_dump(), "baseline_q": rec["baseline_q"],
                "dss_q": rec["qrec"], "delta": rec["qrec"] - rec["baseline_q"],
                "target_stock": rec["target_stock"], "forecast": {"p10": rec["p10"], "p50": rec["p50"], "p90": rec["p90"]},
                "method": rec["method"], "model_status": rec["model_status"]}
    except KeyError:
        raise HTTPException(404, "Không tìm thấy SKU hoặc chưa có lịch sử")


@app.post("/api/orders/approve")
def approve_order(payload: ApproveIn, db: Session = Depends(get_db)):
    product = db.get(DimProduct, payload.product_id)
    if not product:
        raise HTTPException(404, "Không tìm thấy SKU")
    now = datetime.utcnow()
    log = DecisionLog(product_id=payload.product_id, qrec=payload.qrec, qfinal=payload.qfinal,
                      delta=payload.qfinal-payload.qrec, reason=payload.reason,
                      actor=payload.actor, status="APPROVED", created_at=now)
    order = PurchaseOrder(product_id=payload.product_id, qrec=payload.qrec,
                          qfinal=payload.qfinal, reason=payload.reason,
                          status="APPROVED", created_at=now)
    db.add(log); db.add(order)
    latest = db.execute(select(FactInventoryDaily).where(
        FactInventoryDaily.product_id == payload.product_id
    ).order_by(desc(FactInventoryDaily.fact_id))).scalars().first()
    if latest:
        latest.units_ordered = float(latest.units_ordered or 0) + payload.qfinal
    db.commit()
    return {"status": "approved", "log_id": log.log_id, "order_id": order.order_id,
            "product_id": payload.product_id, "qrec": payload.qrec, "qfinal": payload.qfinal,
            "delta": payload.qfinal-payload.qrec}


@app.get("/api/decision-logs")
def decision_logs(limit: int = Query(100, ge=1, le=1000), db: Session = Depends(get_db)):
    rows = db.execute(select(DecisionLog).order_by(desc(DecisionLog.created_at)).limit(limit)).scalars().all()
    return {"items": [{"id": x.log_id, "product_id": x.product_id, "qrec": x.qrec,
                       "qfinal": x.qfinal, "delta": x.delta, "status": x.status,
                       "reason": x.reason, "actor": x.actor, "created_at": x.created_at.isoformat()} for x in rows],
            "count": len(rows)}


@app.get("/api/products/{product_id}/lots/fefo")
def fefo_lots(product_id: str, db: Session = Depends(get_db)):
    if not db.get(DimProduct, product_id):
        raise HTTPException(404, "Không tìm thấy SKU")
    lots = db.execute(select(InventoryLot).where(InventoryLot.product_id == product_id,
        InventoryLot.quantity > 0).order_by(InventoryLot.expiry_date)).scalars().all()
    return {"product_id": product_id, "policy": "FEFO", "items": [
        {"lot": x.lot_code, "quantity": x.quantity, "expiry_date": x.expiry_date.isoformat(),
         "days_to_expiry": (x.expiry_date-date.today()).days} for x in lots]}


@app.get("/api/olap/summary")
def olap_summary(group_by: str = Query("category", pattern="^(category|store|abc|xyz|product)$"),
                 store_id: Optional[str] = None, category: Optional[str] = None, db: Session = Depends(get_db)):
    classified = {x["product_id"]: x for x in classify_catalog(db)}
    fact_rows = db.execute(
        select(FactInventoryDaily, DimDate.calendar_date, DimProduct, DimStore)
        .join(DimDate, FactInventoryDaily.date_id == DimDate.date_id)
        .join(DimProduct, FactInventoryDaily.product_id == DimProduct.product_id)
        .join(DimStore, FactInventoryDaily.store_id == DimStore.store_id)
        .order_by(DimDate.calendar_date)
    ).all()
    buckets = defaultdict(lambda: {"sku_ids": set(), "units_sold": 0.0, "revenue": 0.0, "inventory_by_sku_store": {}})
    for fact, calendar_date, product, store in fact_rows:
        if category and product.category != category:
            continue
        if store_id and store.store_id != store_id:
            continue
        cls = classified.get(product.product_id, {})
        key = {"category": product.category, "store": store.store_id,
               "abc": cls.get("abc", "C"), "xyz": cls.get("xyz", "Y"),
               "product": product.product_id}[group_by]
        bucket = buckets[key]
        bucket["sku_ids"].add(product.product_id)
        bucket["units_sold"] += float(fact.units_sold or 0)
        bucket["revenue"] += float(fact.units_sold or 0) * float(fact.effective_price or 0)
        inv_key = (product.product_id, store.store_id)
        previous = bucket["inventory_by_sku_store"].get(inv_key)
        if previous is None or calendar_date > previous[0]:
            bucket["inventory_by_sku_store"][inv_key] = (calendar_date, float(fact.inventory_level or 0))
    items = []
    for key, value in sorted(buckets.items()):
        items.append({"key": key, "sku_count": len(value["sku_ids"]),
                      "units_sold": value["units_sold"], "revenue": value["revenue"],
                      "inventory": sum(v[1] for v in value["inventory_by_sku_store"].values())})
    return {"group_by": group_by, "items": items}


@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    products = db.execute(select(DimProduct)).scalars().all()
    sales = revenue = inventory = 0.0
    for p in products:
        rows = get_history(db, p.product_id)
        sales += sum(float(r.units_sold or 0) for r in rows[-28:])
        revenue += sum(float(r.units_sold or 0) for r in rows[-28:]) * p.price * (1-p.discount/100)
        inventory += float(rows[-1].inventory_level or 0) if rows else 0
    return {"product_count": len(products), "units_sold_28d": sales,
            "revenue_28d": revenue, "inventory_units": inventory,
            "database": "PostgreSQL" if engine.dialect.name == "postgresql" else "SQLite"}


@app.get("/api/evaluation/backtest/{product_id}")
def backtest(product_id: str, folds: int = Query(5, ge=2, le=10), db: Session = Depends(get_db)):
    rows = get_history(db, product_id)
    y = [float(r.units_sold or 0) for r in rows]
    if len(y) < 30:
        raise HTTPException(400, "Backtesting cần tối thiểu 30 ngày dữ liệu; nên có 365 ngày trở lên.")
    from sklearn.model_selection import TimeSeriesSplit
    from sklearn.metrics import mean_absolute_error, mean_squared_error
    import numpy as np
    split = TimeSeriesSplit(n_splits=folds, test_size=max(1, min(7, len(y)//(folds+2))))
    actual, predicted = [], []
    for train_idx, test_idx in split.split(np.asarray(y)):
        train = [y[i] for i in train_idx]
        for idx in test_idx:
            pred = mean(train[-7:]) if train else 0.0
            predicted.append(max(0.0, pred)); actual.append(y[idx])
            train.append(y[idx])
    mae = float(mean_absolute_error(actual, predicted))
    rmse = float(sqrt(mean_squared_error(actual, predicted)))
    wape = float(sum(abs(a-p) for a,p in zip(actual,predicted)) / max(1e-9, sum(actual)) * 100)
    return {"product_id": product_id, "evaluation_model": "7-day moving average baseline",
            "split": "Rolling-Origin / TimeSeriesSplit", "folds": folds,
            "observations": len(actual), "mae": mae, "rmse": rmse, "wape_percent": wape,
            "note": "Đây là backtest baseline thời gian để kiểm tra pipeline. Chưa phải đánh giá LightGBM."}
