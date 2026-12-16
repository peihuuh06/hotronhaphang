from datetime import date
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal

Category = Literal["Groceries", "Electronics", "Clothing", "Furniture", "Toys"]

class LotIn(BaseModel):
    lot: str
    qty: float = Field(ge=0)
    exp: int = Field(ge=0, description="Số ngày còn lại đến hạn sử dụng")

class ProductSyncIn(BaseModel):
    id: str
    name: str
    category: Category
    store: str = "S001"
    price: float = Field(ge=0)
    cost: float = Field(default=0, ge=0)
    salvage: float = Field(default=0, ge=0)
    discount: float = Field(default=0, ge=0, le=100)
    stock: float = Field(default=0, ge=0)
    ordered: float = Field(default=0, ge=0)
    lead: int = Field(default=5, ge=0)
    review: int = Field(default=7, ge=1)
    shelf: int = Field(default=0, ge=0)
    daily: list[float] = Field(min_length=1)
    batches: list[LotIn] = []
    weather: str = "Unknown"
    seasonality: str = "Normal"

class SyncPayload(BaseModel):
    products: list[ProductSyncIn]

class ApproveIn(BaseModel):
    product_id: str
    qrec: int = Field(ge=0)
    qfinal: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=2000)
    actor: str = "manager"

class WhatIfIn(BaseModel):
    product_id: str
    demand_multiplier: float = Field(default=1, ge=0.1, le=3)
    lead_time_days: int = Field(ge=1, le=90)
    review_days: int = Field(ge=1, le=60)

class ForecastOut(BaseModel):
    product_id: str
    group_xyz: str
    model: str
    model_status: str
    p10: float
    p50: float
    p90: float
    shap_available: bool = False
    shap_values: list[dict] = []
    note: str
