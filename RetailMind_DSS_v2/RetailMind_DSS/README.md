# RetailMind DSS 2.0 — Full-stack academic prototype

RetailMind DSS 2.0 giữ giao diện HTML/CSS/JavaScript ban đầu và bổ sung Backend Python/FastAPI, cơ sở dữ liệu quan hệ theo Star Schema, API phân tích tồn kho, dự báo, tối ưu lượng đặt hàng và nhật ký phê duyệt.

> **Phạm vi học thuật:** Dữ liệu tạo bởi `app.seed_demo` là dữ liệu mô phỏng, không phải POS thật. LightGBM Quantile được huấn luyện trên chuỗi 365 ngày mô phỏng khi đủ dữ liệu và thư viện được cài. Croston SBA là thuật toán triển khai trực tiếp. SHAP chỉ hiển thị khi TreeExplainer chạy thành công. Backtest hiện tại đánh giá baseline trung bình trượt 7 ngày theo Rolling-Origin, chưa phải backtest LightGBM. Đây là prototype full-stack phục vụ học tập/trình diễn, chưa phải hệ thống production.

## Những gì đã được nâng cấp

- **Backend:** FastAPI, Swagger/OpenAPI, kiểm tra sức khỏe API.
- **Database:** SQLAlchemy 2; SQLite mặc định để chạy nhanh, PostgreSQL hỗ trợ qua `DATABASE_URL`.
- **Star Schema:** `dim_date`, `dim_store`, `dim_product`, `dim_external`, `fact_inventory_daily`.
- **Bảng nghiệp vụ:** `inventory_lot` (FEFO), `purchase_order`, `decision_log`.
- **API:** đồng bộ/đọc SKU, nhập CSV, ABC-XYZ, Censored Demand, forecast, replenishment, What-if, phê duyệt, decision log, FEFO, OLAP, dashboard và Rolling-Origin baseline backtest.
- **ML:** LightGBM Quantile P10/P50/P90 cho X/Y nếu có ít nhất 60 ngày dữ liệu; Croston SBA cho Z; SHAP TreeExplainer nếu khả dụng.
- **Giao diện:** thêm nút kiểm tra API, tải dữ liệu từ backend, đồng bộ dữ liệu, lấy dự báo backend, chạy backtest và What-if Backend. Nút phê duyệt đồng thời ghi máy chủ khi backend đã có SKU tương ứng.
- **Dữ liệu demo:** sinh 365 ngày cho 16 SKU bằng script `backend/app/seed_demo.py`.

## A. Chạy nhanh bằng SQLite (khuyến nghị lần đầu)

Cần Python 3.11 trở lên.

### 1. Cài Backend

Mở PowerShell tại thư mục `RetailMind_DSS` và chạy:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Nếu PowerShell chặn kích hoạt môi trường ảo, chạy lệnh sau trong cửa sổ PowerShell hiện tại rồi kích hoạt lại:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 2. Sinh dữ liệu demo 365 ngày

Vẫn ở thư mục `backend`:

```powershell
python -m app.seed_demo
```

Lệnh này tạo 16 SKU và 365 ngày dữ liệu giả lập trong file Database `retailmind.db` tại thư mục gốc dự án; đồng thời xuất `data/retailmind_demo_365d.csv`.

### 3. Khởi động Backend

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Mở tài liệu API tại <http://127.0.0.1:8000/docs>.

### 4. Khởi động giao diện Web

Mở **Terminal thứ hai**, quay về thư mục gốc `RetailMind_DSS`:

```powershell
cd ..
py -m http.server 5500
```

Mở <http://127.0.0.1:5500> bằng Chrome/Edge.

### 5. Kết nối Web với Backend

Trong thanh trên cùng của website:

1. Bấm **Kiểm tra API**. Trạng thái phải báo `API online`.
2. Bấm **Tải dữ liệu** để lấy 16 SKU và 28 ngày gần nhất lên giao diện. Backend vẫn giữ lịch sử 365 ngày để huấn luyện.
3. Mở **Dự báo & giải thích** và chọn SKU X/Y, bấm **Dự báo Backend**. Với dữ liệu đủ dài, phản hồi sẽ ghi `LightGBM Quantile · trained` và có SHAP nếu TreeExplainer khả dụng. SKU Z chạy Croston SBA.
4. Bấm **Backtest API** để xem kết quả Rolling-Origin của baseline trung bình trượt 7 ngày.
5. Mở **What-if**, điều chỉnh các thanh giả định rồi bấm **Tính bằng Backend**.
6. Trước khi phê duyệt đơn hàng, bảo đảm SKU đã tồn tại trên Backend (dùng **Tải dữ liệu** hoặc **Đồng bộ**). Nhập lý do và phê duyệt; quyết định được ghi vào `decision_log` và `purchase_order`.

**Khác biệt giữa hai nút:** `Tải dữ liệu` lấy dữ liệu đang lưu trong Database về giao diện; `Đồng bộ` ghi các sản phẩm hiện có trong giao diện lên Database. Nếu đã sinh dữ liệu 365 ngày trên Backend, nên dùng `Tải dữ liệu` trước để không thay lịch sử trên giao diện bằng bản 28 ngày.

## B. Chạy với PostgreSQL (thay cho SQLite)

Có thể dùng Docker Desktop:

1. Mở PowerShell tại thư mục gốc dự án.
2. Khởi động PostgreSQL:

```powershell
docker compose up -d postgres
```

3. Nếu dùng mật khẩu riêng, tạo thêm file `.env` ở **thư mục gốc dự án** để Docker Compose đọc:

```env
POSTGRES_PASSWORD=mat_khau_cua_ban
```

4. Sửa `backend/.env` với cùng mật khẩu:

```env
DATABASE_URL=postgresql+psycopg://retailmind:mat_khau_cua_ban@localhost:5432/retailmind
```

Nếu không tạo file `.env` ở thư mục gốc, Docker Compose dùng mật khẩu phát triển mặc định `change_this_local_password`; khi đó URL trong `backend/.env` phải dùng đúng mật khẩu này.

5. Chạy lại `python -m app.seed_demo` và `uvicorn` trong thư mục `backend`.

Không đưa file `.env`, mật khẩu hay file database lên GitHub. Docker Compose này chỉ dành cho môi trường phát triển cục bộ.

## C. API chính

| Method | Endpoint | Chức năng |
|---|---|---|
| GET | `/api/health` | Kiểm tra Backend/Database |
| GET | `/api/dashboard` | KPI tổng quan |
| GET | `/api/products` | Lấy danh sách SKU và lịch sử gần nhất |
| POST | `/api/sync` | Đồng bộ SKU từ giao diện |
| POST | `/api/import-csv` | Nhập CSV có cột `daily_sales` gồm các số phân tách bằng `|` |
| GET | `/api/analysis/abc-xyz` | Phân nhóm ABC-XYZ, ADI, CV² |
| POST | `/api/analysis/prepare-censored/{product_id}` | Đánh dấu và ước lượng nhu cầu bị kiểm duyệt |
| GET | `/api/forecast/{product_id}` | LightGBM Quantile hoặc Croston SBA |
| GET | `/api/replenishment/recommend/{product_id}` | Tính Qrec và đối chứng Baseline |
| POST | `/api/simulation/what-if` | Mô phỏng biến động nhu cầu/lead time/chu kỳ rà soát |
| POST | `/api/orders/approve` | Phê duyệt, cập nhật hàng đang về và ghi nhật ký |
| GET | `/api/decision-logs` | Truy vấn decision_log |
| GET | `/api/products/{product_id}/lots/fefo` | Danh sách lô theo FEFO |
| GET | `/api/olap/summary` | Roll-up và lọc OLAP |
| GET | `/api/evaluation/backtest/{product_id}` | Backtest baseline theo trục thời gian |

## D. Kiểm tra nhanh

Sau khi Backend chạy, có thể kiểm tra trong Swagger hoặc gọi:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/analysis/abc-xyz
Invoke-RestMethod http://127.0.0.1:8000/api/forecast/SKU-EL-001
Invoke-RestMethod http://127.0.0.1:8000/api/replenishment/recommend/SKU-EL-001
```

## E. Lưu ý về diễn giải kết quả

- Nếu SKU X/Y có dưới 60 ngày dữ liệu hoặc LightGBM chưa cài thành công, API dùng baseline phân vị thống kê và ghi rõ `model_status=insufficient_data_or_lightgbm_missing`.
- SHAP không được giả lập: API chỉ trả `shap_available=true` khi TreeExplainer thực sự tính được giá trị từ mô hình.
- Nhánh Z dùng Croston SBA; SHAP không áp dụng cho nhánh này.
- Backtest trong bản này là baseline trung bình trượt 7 ngày trên TimeSeriesSplit/Rolling-Origin. Không trình bày nó như kết quả đánh giá LightGBM.
- Dữ liệu 365 ngày là synthetic để thử pipeline; cần thay bằng dữ liệu POS được phép sử dụng trước khi đánh giá hiệu quả kinh doanh.
- Chưa có đăng nhập/phân quyền, kiểm soát truy cập production, Alembic migration và lưu mô hình đã huấn luyện thành artifact. Không triển khai Internet công khai khi chưa bổ sung các lớp bảo mật đó.

## Cấu trúc thư mục

```text
RetailMind_DSS/
├── index.html
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── services.py
│   │   └── seed_demo.py
│   ├── requirements.txt
│   └── .env.example
├── data/
├── docker-compose.yml
└── README.md
```
