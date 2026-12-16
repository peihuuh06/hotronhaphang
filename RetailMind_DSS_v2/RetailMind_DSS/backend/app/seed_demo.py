"""Populate the local database with clearly synthetic 365-day retail demo data."""
from datetime import date, timedelta
from random import Random
from pathlib import Path
import csv

from .database import Base, engine, SessionLocal
from .schemas import ProductSyncIn, LotIn
from .main import upsert_product

PROFILES = [
    ("SKU-GR-001", "Sữa tươi nguyên chất 1L", "Groceries", 42000, 27000, 7, 68, 8, 16, 2, 6, "S001", "steady"),
    ("SKU-GR-002", "Chuối tiêu kg", "Groceries", 32000, 18000, 0, 24, 5, 12, 1, 4, "S001", "variable"),
    ("SKU-GR-003", "Dâu tây hộp 500g", "Groceries", 78000, 46000, 10, 12, 3, 8, 2, 3, "S002", "intermittent"),
    ("SKU-GR-004", "Rau xà lách túi", "Groceries", 25000, 12000, 5, 19, 2, 10, 1, 3, "S003", "variable"),
    ("SKU-GR-005", "Thịt gà phi lê 500g", "Groceries", 89000, 59000, 5, 31, 6, 14, 2, 4, "S002", "steady"),
    ("SKU-EL-001", "Tai nghe Bluetooth", "Electronics", 590000, 330000, 0, 17, 9, 5, 5, 0, "S001", "steady"),
    ("SKU-EL-002", "Chuột không dây", "Electronics", 245000, 128000, 5, 32, 11, 7, 5, 0, "S002", "variable"),
    ("SKU-EL-003", "Sạc USB-C 30W", "Electronics", 390000, 210000, 0, 8, 4, 3, 6, 0, "S003", "intermittent"),
    ("SKU-CL-001", "Áo thun basic", "Clothing", 179000, 78000, 10, 41, 12, 10, 6, 0, "S001", "steady"),
    ("SKU-CL-002", "Quần jogger", "Clothing", 329000, 155000, 0, 13, 4, 6, 7, 0, "S002", "intermittent"),
    ("SKU-FU-001", "Đèn bàn LED", "Furniture", 420000, 235000, 0, 9, 6, 4, 8, 0, "S003", "steady"),
    ("SKU-FU-002", "Kệ để bàn mini", "Furniture", 285000, 150000, 5, 6, 2, 3, 9, 0, "S001", "intermittent"),
    ("SKU-TY-001", "Bộ xếp hình 120 chi tiết", "Toys", 199000, 92000, 0, 27, 7, 9, 4, 0, "S002", "variable"),
    ("SKU-TY-002", "Xe đồ chơi mini", "Toys", 89000, 39000, 0, 15, 8, 5, 5, 0, "S003", "intermittent"),
    ("SKU-EL-004", "Bàn phím cơ mini", "Electronics", 850000, 490000, 5, 5, 2, 2, 8, 0, "S001", "intermittent"),
    ("SKU-GR-006", "Nước cam tươi 1L", "Groceries", 55000, 29000, 5, 7, 2, 5, 1, 5, "S003", "intermittent"),
]

def main():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    rng = Random(20261215)
    today = date.today()
    rows_for_csv = []
    for idx, prof in enumerate(PROFILES):
        pid, name, category, price, cost, discount, stock, ordered, base, lead, shelf, store, pattern = prof
        daily = []
        weather = []
        seasonality = []
        for day_i in range(365):
            d = today - timedelta(days=364-day_i)
            annual = 1 + .14 * __import__("math").sin(2 * __import__("math").pi * d.timetuple().tm_yday / 365)
            weekly = 1.12 if d.weekday() in (4, 5) else .94
            seasonal = 1.12 if d.month in (11, 12, 1) else (0.92 if d.month in (2, 3) else 1.0)
            if pattern == "steady":
                value = max(0, round(base * annual * weekly * seasonal * rng.uniform(.78, 1.22)))
            elif pattern == "variable":
                promo = 1.45 if day_i % 31 in (0, 1, 2) else 1.0
                value = max(0, round(base * annual * weekly * seasonal * promo * rng.uniform(.45, 1.55)))
            else:
                # Intermittent demand: many zero-demand days and occasional positive orders.
                probability = .20
                # Exponential order-size variation keeps ADI high and CV² above the Z threshold.
                value = max(1, round(rng.expovariate(1 / max(1, base)))) if rng.random() < probability else 0
            daily.append(float(value))
            weather.append("Rainy" if (day_i + idx) % 9 == 0 else ("Sunny" if (day_i + idx) % 4 == 0 else "Cloudy"))
            seasonality.append("High" if d.month in (11, 12, 1) else ("Low" if d.month in (2, 3) else "Normal"))
        batches = []
        if category == "Groceries":
            batches = [LotIn(lot=f"LOT-{pid[-3:]}-A", qty=max(1, stock * .4), exp=2 + idx % 3),
                       LotIn(lot=f"LOT-{pid[-3:]}-B", qty=max(1, stock * .6), exp=6 + idx % 5)]
        p = ProductSyncIn(id=pid, name=name, category=category, store=store, price=price,
                          cost=cost, salvage=round(cost*.35), discount=discount, stock=stock,
                          ordered=ordered, lead=lead, review=7, shelf=shelf, daily=daily,
                          batches=batches, weather=weather[-1], seasonality=seasonality[-1])
        upsert_product(db, p, today=today)
        rows_for_csv.append({"product_id":pid,"product_name":name,"category":category,"store_id":store,
            "price":price,"cost":cost,"salvage":round(cost*.35),"discount":discount,
            "inventory_level":stock,"units_ordered":ordered,"lead_time_days":lead,"review_days":7,
            "shelf_life_days":shelf,"daily_sales":"|".join(str(int(x)) for x in daily)})
    db.commit()
    db.close()
    out = Path(__file__).resolve().parents[2] / "data" / "retailmind_demo_365d.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_for_csv[0].keys()))
        writer.writeheader(); writer.writerows(rows_for_csv)
    print(f"Đã tạo dữ liệu mô phỏng 365 ngày cho {len(PROFILES)} SKU.")
    print(f"Database: {engine.url}")
    print(f"CSV: {out}")

if __name__ == "__main__":
    main()
