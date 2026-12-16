from datetime import datetime, date
from sqlalchemy import String, Integer, Float, Date, DateTime, ForeignKey, UniqueConstraint, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

class DimStore(Base):
    __tablename__ = "dim_store"
    store_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    region: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cluster_name: Mapped[str | None] = mapped_column(String(120), nullable=True)

class DimProduct(Base):
    __tablename__ = "dim_product"
    product_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_name: Mapped[str] = mapped_column(String(240), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    price: Mapped[float] = mapped_column(Float, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0)
    salvage: Mapped[float] = mapped_column(Float, default=0)
    discount: Mapped[float] = mapped_column(Float, default=0)
    is_perishable: Mapped[bool] = mapped_column(Boolean, default=False)
    shelf_life_days: Mapped[int] = mapped_column(Integer, default=0)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=5)
    review_days: Mapped[int] = mapped_column(Integer, default=7)

class DimDate(Base):
    __tablename__ = "dim_date"
    date_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    calendar_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False, index=True)
    day_of_week: Mapped[int] = mapped_column(Integer)
    week_number: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    quarter: Mapped[int] = mapped_column(Integer)
    seasonality: Mapped[str] = mapped_column(String(30), default="Normal")

class DimExternal(Base):
    __tablename__ = "dim_external"
    external_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discount: Mapped[float] = mapped_column(Float, default=0)
    weather: Mapped[str] = mapped_column(String(40), default="Unknown")
    seasonality: Mapped[str] = mapped_column(String(30), default="Normal")
    __table_args__ = (UniqueConstraint("discount", "weather", "seasonality", name="uq_external_factors"),)

class FactInventoryDaily(Base):
    __tablename__ = "fact_inventory_daily"
    fact_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date_id: Mapped[int] = mapped_column(ForeignKey("dim_date.date_id"), nullable=False)
    store_id: Mapped[str] = mapped_column(ForeignKey("dim_store.store_id"), nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("dim_product.product_id"), nullable=False)
    external_id: Mapped[int] = mapped_column(ForeignKey("dim_external.external_id"), nullable=False)
    units_sold: Mapped[float] = mapped_column(Float, default=0)
    estimated_demand: Mapped[float | None] = mapped_column(Float, nullable=True)
    censored_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    inventory_level: Mapped[float] = mapped_column(Float, default=0)
    units_ordered: Mapped[float] = mapped_column(Float, default=0)
    effective_price: Mapped[float] = mapped_column(Float, default=0)
    holding_cost: Mapped[float] = mapped_column(Float, default=0)
    stockout_cost: Mapped[float] = mapped_column(Float, default=0)
    spoilage_cost: Mapped[float] = mapped_column(Float, default=0)
    __table_args__ = (UniqueConstraint("date_id", "store_id", "product_id", name="uq_fact_date_store_product"),)

class InventoryLot(Base):
    __tablename__ = "inventory_lot"
    lot_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lot_code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("dim_product.product_id"), nullable=False, index=True)
    quantity: Mapped[float] = mapped_column(Float, default=0)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    received_date: Mapped[date | None] = mapped_column(Date, nullable=True)

class PurchaseOrder(Base):
    __tablename__ = "purchase_order"
    order_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("dim_product.product_id"), nullable=False, index=True)
    qrec: Mapped[int] = mapped_column(Integer, default=0)
    qfinal: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(40), default="APPROVED")
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class DecisionLog(Base):
    __tablename__ = "decision_log"
    log_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("dim_product.product_id"), nullable=False, index=True)
    qrec: Mapped[int] = mapped_column(Integer, default=0)
    qfinal: Mapped[int] = mapped_column(Integer, default=0)
    delta: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(40), default="APPROVED")
    reason: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(120), default="manager")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
