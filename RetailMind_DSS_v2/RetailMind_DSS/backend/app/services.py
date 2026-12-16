from __future__ import annotations
from datetime import date, timedelta
from math import sqrt, ceil
from statistics import mean, pstdev
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .models import DimDate, DimStore, DimProduct, DimExternal, FactInventoryDaily, InventoryLot


def get_history(db: Session, product_id: str):
    rows = db.execute(
        select(DimDate.calendar_date, FactInventoryDaily.units_sold, FactInventoryDaily.inventory_level,
               FactInventoryDaily.units_ordered, DimExternal.discount, DimExternal.weather,
               DimExternal.seasonality)
        .join(FactInventoryDaily, FactInventoryDaily.date_id == DimDate.date_id)
        .join(DimExternal, DimExternal.external_id == FactInventoryDaily.external_id)
        .where(FactInventoryDaily.product_id == product_id)
        .order_by(DimDate.calendar_date)
    ).all()
    return rows


def classify_catalog(db: Session):
    products = db.execute(select(DimProduct)).scalars().all()
    stats = []
    for p in products:
        rows = get_history(db, p.product_id)
        sales = [float(r.units_sold or 0) for r in rows]
        revenue = sum(sales) * p.price * (1 - p.discount / 100)
        nz = [x for x in sales if x > 0]
        avg_nz = mean(nz) if nz else 0
        cv2 = (pstdev(nz) / avg_nz) ** 2 if len(nz) > 1 and avg_nz else 0
        adi = len(sales) / len(nz) if nz else None
        adi_for_rule = adi if adi is not None else float("inf")
        xyz = "X" if adi_for_rule < 1.32 and cv2 < .49 else ("Z" if adi_for_rule >= 1.32 and cv2 >= .49 else "Y")
        stats.append({"product_id": p.product_id, "product_name": p.product_name, "category": p.category,
                      "units_sold": sum(sales),
                      "revenue": revenue, "adi": adi, "cv2": cv2, "xyz": xyz, "rows": len(rows)})
    stats.sort(key=lambda x: x["revenue"], reverse=True)
    total = sum(x["revenue"] for x in stats) or 1
    cumulative = 0
    for item in stats:
        before = cumulative / total
        item["abc"] = "A" if before < .8 else ("B" if before < .95 else "C")
        item["class"] = item["abc"] + item["xyz"]
        cumulative += item["revenue"]
    return stats


def croston_sba(values: list[float], alpha: float = .2) -> float:
    nonzero = [(i, float(v)) for i, v in enumerate(values) if v > 0]
    if not nonzero:
        return 0.0
    z = nonzero[0][1]
    p = (nonzero[1][0] - nonzero[0][0]) if len(nonzero) > 1 else max(1, len(values))
    previous = nonzero[0][0]
    for idx, value in nonzero[1:]:
        gap = idx - previous
        z = alpha * value + (1 - alpha) * z
        p = alpha * gap + (1 - alpha) * p
        previous = idx
    return max(0.0, (1 - alpha / 2) * z / max(1.0, p))


def _lightgbm_forecast(rows):
    """Train three quantile LightGBM regressors when enough chronological data exists."""
    try:
        import numpy as np
        import pandas as pd
        from lightgbm import LGBMRegressor
    except Exception:
        return None
    sales = [float(r.units_sold or 0) for r in rows]
    if len(sales) < 60:
        return None
    X, y = [], []
    for i in range(7, len(sales)):
        hist = sales[:i]
        current = rows[i]
        X.append([
            hist[-1], hist[-7], mean(hist[-7:]), pstdev(hist[-7:]),
            current.calendar_date.weekday(), current.calendar_date.month,
            float(current.discount or 0),
            1 if (current.weather or "").lower() == "rainy" else 0,
            1 if (current.seasonality or "").lower() == "high" else 0,
        ])
        y.append(sales[i])
    if len(y) < 40:
        return None
    feature_names = ["lag_1", "lag_7", "rolling_mean_7", "rolling_std_7", "day_of_week", "month", "discount", "weather_rainy", "seasonality_high"]
    latest = sales
    last_date = rows[-1].calendar_date
    latest_x = np.array([[latest[-1], latest[-7], mean(latest[-7:]), pstdev(latest[-7:]),
                          (last_date + timedelta(days=1)).weekday(), (last_date + timedelta(days=1)).month,
                          float(rows[-1].discount or 0),
                          1 if (rows[-1].weather or "").lower() == "rainy" else 0,
                          1 if (rows[-1].seasonality or "").lower() == "high" else 0]])
    predictions = {}
    fitted = {}
    for alpha in (.1, .5, .9):
        model = LGBMRegressor(objective="quantile", alpha=alpha, n_estimators=180,
                              learning_rate=.04, max_depth=-1, num_leaves=15,
                              min_child_samples=8, verbosity=-1, random_state=42)
        train_frame = pd.DataFrame(X, columns=feature_names)
        latest_frame = pd.DataFrame(latest_x, columns=feature_names)
        model.fit(train_frame, np.asarray(y))
        predictions[alpha] = max(0.0, float(model.predict(latest_frame)[0]))
        fitted[alpha] = model
    vals = sorted(predictions.values())
    shap_values = []
    shap_available = False
    try:
        import shap
        explainer = shap.TreeExplainer(fitted[.5])
        sv = explainer.shap_values(latest_frame)
        raw = sv[0] if getattr(sv, "ndim", 1) > 1 else sv
        shap_values = [{"feature": feature_names[i], "value": float(raw[i])} for i in range(len(feature_names))]
        shap_values.sort(key=lambda x: abs(x["value"]), reverse=True)
        shap_available = True
    except Exception:
        pass
    return {"p10": vals[0], "p50": vals[1], "p90": vals[2], "model": "LightGBM Quantile",
            "model_status": "trained", "shap_available": shap_available,
            "shap_values": shap_values[:8],
            "note": "Mô hình LightGBM Quantile được huấn luyện trên dữ liệu lịch sử theo thứ tự thời gian." if not shap_available else "Dự báo LightGBM và giải thích SHAP TreeExplainer đã được tính từ mô hình P50."}


def forecast_product(db: Session, product_id: str, group_xyz: str | None = None):
    rows = get_history(db, product_id)
    if not rows:
        raise KeyError(product_id)
    sales = [float(r.units_sold or 0) for r in rows]
    if group_xyz is None:
        classification = {x["product_id"]: x for x in classify_catalog(db)}
        group_xyz = classification.get(product_id, {}).get("xyz", "Y")
    if group_xyz == "Z":
        p50 = croston_sba(sales)
        nonzero = [v for v in sales if v > 0]
        spread = pstdev(nonzero) if len(nonzero) > 1 else max(.25, p50)
        p10 = max(0.0, p50 - .8 * spread)
        p90 = max(p50, p50 + 1.28 * spread)
        return {"p10": p10, "p50": p50, "p90": p90, "model": "Croston SBA",
                "model_status": "implemented", "shap_available": False, "shap_values": [],
                "note": "Croston SBA được tính trực tiếp từ chuỗi nhu cầu ngắt quãng; SHAP không áp dụng cho nhánh này."}
    trained = _lightgbm_forecast(rows)
    if trained:
        return trained
    tail = sales[-28:]
    p50 = mean(tail[-7:]) if tail else 0
    positive = [x for x in tail if x > 0]
    spread = pstdev(positive) if len(positive) > 1 else max(.25, p50 * .25)
    return {"p10": max(0.0, p50 - 1.28 * spread), "p50": max(0.0, p50), "p90": max(0.0, p50 + 1.28 * spread),
            "model": "Quantile baseline (fallback)", "model_status": "insufficient_data_or_lightgbm_missing",
            "shap_available": False, "shap_values": [],
            "note": f"Chưa huấn luyện LightGBM: hiện có {len(sales)} ngày dữ liệu. Cần tối thiểu 60 ngày và cài LightGBM; P10/P50/P90 hiện là baseline thống kê, không phải kết quả ML."}


def normal_inv(p: float) -> float:
    # Acklam's inverse-normal approximation
    p = min(.999, max(.001, p))
    a = [-39.6968302866538, 220.946098424521, -275.928510446969, 138.357751867269, -30.6647980661472, 2.50662827745924]
    b = [-54.4760987982241, 161.585836858041, -155.698979859887, 66.8013118877197, -13.2806815528857]
    c = [-.00778489400243029, -.322396458041136, -2.400758277161136, -2.54973253934373, 4.37466414146497, 2.93816398269878]
    d = [.00778469570904146, .32246712907004, 2.445134137143, 3.75440866190742]
    if p < .02425:
        q = sqrt(-2 * __import__('math').log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > 1-.02425:
        q = sqrt(-2 * __import__('math').log(1-p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p-.5
    r = q*q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q/(((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)


def recommend_order(db: Session, product_id: str, lead_time_days: int | None = None,
                    review_days: int | None = None, demand_multiplier: float = 1.0):
    product = db.get(DimProduct, product_id)
    if not product:
        raise KeyError(product_id)
    rows = get_history(db, product_id)
    if not rows:
        raise KeyError(product_id)
    history = [float(r.units_sold or 0) for r in rows]
    forecast = forecast_product(db, product_id)
    lead = max(1, lead_time_days if lead_time_days is not None else product.lead_time_days)
    review = max(1, review_days if review_days is not None else product.review_days)
    on_hand = float(rows[-1].inventory_level or 0)
    on_order = float(rows[-1].units_ordered or 0)
    position = on_hand + on_order
    p50 = forecast["p50"] * demand_multiplier
    p10 = forecast["p10"] * demand_multiplier
    p90 = forecast["p90"] * demand_multiplier
    if product.is_perishable:
        effective_price = product.price * (1 - product.discount / 100)
        cu = max(.01, effective_price - product.cost)
        co = max(.01, product.cost - product.salvage)
        cr = cu / (cu + co)
        horizon = max(1, product.shelf_life_days or 4)
        mu = p50 * horizon
        sigma_daily = max(.1, (p90 - p10) / 2.563)
        target = max(0.0, mu + normal_inv(cr) * sigma_daily * sqrt(horizon))
        method = "Newsvendor + FEFO"
    else:
        horizon = lead + review
        safety_stock = max(0.0, (p90 - p50) * sqrt(horizon))
        target = p50 * horizon + safety_stock
        cr = None
        method = "Periodic review (R, S)"
    qrec = max(0, ceil(target - position))
    baseline_mean = mean(history[-28:]) if history else 0
    baseline = max(0, ceil(baseline_mean * demand_multiplier * (lead + review) * 1.15 - position))
    return {"product_id": product_id, "model": forecast["model"], "model_status": forecast["model_status"],
            "method": method, "p10": p10, "p50": p50, "p90": p90, "lead_time_days": lead,
            "review_days": review, "inventory_position": position, "target_stock": target,
            "critical_ratio": cr, "qrec": qrec, "baseline_q": baseline}
