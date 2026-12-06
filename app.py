from datetime import timedelta
import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "rotasabor-dev-secret-change-in-prod")
app.permanent_session_lifetime = timedelta(days=365)
app.config["SESSION_PERMANENT"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.permanent_session_lifetime = timedelta(days=365)
app.config["SESSION_PERMANENT"] = True


DEFAULT_USERNAME = os.environ.get("DEFAULT_USERNAME", "MarcosRLS1987")
DEFAULT_PASSWORD = os.environ.get("DEFAULT_PASSWORD", "Marcos1987@")

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", DEFAULT_USERNAME)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", DEFAULT_PASSWORD)

STORE_USERNAME = os.environ.get("STORE_USERNAME", DEFAULT_USERNAME)
STORE_PHONE = os.environ.get("STORE_PHONE", "17999990001")
STORE_PASSWORD = os.environ.get("STORE_PASSWORD", DEFAULT_PASSWORD)

COURIER_USERNAME = os.environ.get("COURIER_USERNAME", DEFAULT_USERNAME)
COURIER_PHONE = os.environ.get("COURIER_PHONE", "17999990002")
COURIER_PASSWORD = os.environ.get("COURIER_PASSWORD", DEFAULT_PASSWORD)

DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(os.path.dirname(__file__), "rotasabor.db"))

OCCURRENCE_REASONS = [
    "Retorno",
    "Cliente ausente",
    "Endereço não encontrado",
    "Recusado pelo cliente",
    "Problema no item",
    "Outro",
]


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except Exception:
        pass
    return conn


def _normalize_addons(raw_addons):
    if isinstance(raw_addons, str):
        try:
            raw_addons = json.loads(raw_addons)
        except Exception:
            raw_addons = []
    if not isinstance(raw_addons, list):
        return []
    cleaned = []
    for item in raw_addons:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        try:
            extra = float(item.get("extra") or 0)
        except Exception:
            extra = 0.0
        cleaned.append({"name": name, "extra": round(max(0.0, extra), 2)})
    return cleaned


def _clean_promo_price(price, promo_price):
    try:
        p = float(price or 0)
    except Exception:
        p = 0.0
    if promo_price is None or promo_price == "":
        return None
    try:
        pr = float(promo_price)
    except Exception:
        return None
    if pr > 0 and (p <= 0 or pr < p):
        return round(pr, 2)
    return None


def _ensure_column(conn, table, column, ddl):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _role_home(role):
    if role == "motoboy":
        return "/motoboy"
    if role == "loja":
        return "/loja"
    return "/painel"


def init_db():
    conn = get_db()
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                username TEXT UNIQUE,
                phone TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS establishments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id INTEGER,
                store_name TEXT NOT NULL,
                category TEXT DEFAULT 'Lanches',
                estimated_time TEXT DEFAULT '20-30 min',
                default_delivery_fee REAL DEFAULT 0.0,
                is_open INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                establishment_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                image_url TEXT DEFAULT '',
                price REAL NOT NULL DEFAULT 0.0,
                promo_price REAL,
                max_addons INTEGER DEFAULT 3,
                addons_json TEXT DEFAULT '[]',
                is_active INTEGER DEFAULT 1,
                FOREIGN KEY (establishment_id) REFERENCES establishments(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS couriers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                full_name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                vehicle TEXT DEFAULT 'Moto',
                plate TEXT DEFAULT '',
                payout_info TEXT DEFAULT '',
                status TEXT DEFAULT 'Offline',
                lat REAL,
                lng REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_code TEXT NOT NULL,
                tracking_token TEXT UNIQUE NOT NULL,
                delivery_code TEXT NOT NULL,
                establishment_id INTEGER NOT NULL,
                courier_id INTEGER,
                client_name TEXT NOT NULL,
                client_phone TEXT NOT NULL,
                client_address TEXT NOT NULL,
                payment_method TEXT DEFAULT 'Pix',
                payment_status TEXT DEFAULT 'Pendente',
                items_total REAL DEFAULT 0.0,
                delivery_fee REAL DEFAULT 0.0,
                courier_net_earning REAL DEFAULT 0.0,
                status TEXT DEFAULT 'Novo',
                offer_key TEXT DEFAULT '',
                offer_expires_at TEXT DEFAULT '',
                occurrence_reason TEXT DEFAULT '',
                occurrence_note TEXT DEFAULT '',
                occurrence_action TEXT DEFAULT '',
                occurrence_at TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (establishment_id) REFERENCES establishments(id),
                FOREIGN KEY (courier_id) REFERENCES couriers(id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_financial_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL UNIQUE,
                order_code TEXT NOT NULL,
                establishment_id INTEGER NOT NULL,
                courier_id INTEGER,
                items_gross REAL NOT NULL DEFAULT 0.0,
                delivery_gross REAL NOT NULL DEFAULT 0.0,
                commission_rate REAL NOT NULL DEFAULT 0.10,
                platform_fee REAL NOT NULL DEFAULT 0.0,
                store_net_amount REAL NOT NULL DEFAULT 0.0,
                courier_net_amount REAL NOT NULL DEFAULT 0.0,
                entry_status TEXT NOT NULL DEFAULT 'PENDENTE',
                available_at TEXT DEFAULT '',
                payout_ref TEXT DEFAULT '',
                paid_at TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
                FOREIGN KEY (establishment_id) REFERENCES establishments(id),
                FOREIGN KEY (courier_id) REFERENCES couriers(id)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_status ON order_financial_ledger(entry_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_store ON order_financial_ledger(establishment_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_courier ON order_financial_ledger(courier_id)")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS order_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                sender_role TEXT NOT NULL,
                sender_name TEXT DEFAULT '',
                message TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
            )
            """
        )

        _ensure_column(conn, "users", "username", "TEXT")
        _ensure_column(conn, "products", "promo_price", "REAL")
        _ensure_column(conn, "products", "max_addons", "INTEGER DEFAULT 3")
        _ensure_column(conn, "products", "addons_json", "TEXT DEFAULT '[]'")
        _ensure_column(conn, "orders", "offer_key", "TEXT DEFAULT ''")
        _ensure_column(conn, "orders", "offer_expires_at", "TEXT DEFAULT ''")
        _ensure_column(conn, "orders", "courier_net_earning", "REAL DEFAULT 0.0")
        _ensure_column(conn, "orders", "occurrence_reason", "TEXT DEFAULT ''")
        _ensure_column(conn, "orders", "occurrence_note", "TEXT DEFAULT ''")
        _ensure_column(conn, "orders", "occurrence_action", "TEXT DEFAULT ''")
        _ensure_column(conn, "orders", "occurrence_at", "TEXT DEFAULT ''")

        conn.execute(
            """
            INSERT OR IGNORE INTO users (role, username, phone, password_hash, full_name)
            VALUES ('admin', ?, '00000000000', ?, 'Marcos Roberto Lima Sousa')
            """,
            (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)),
        )

        conn.execute(
            """
            INSERT OR IGNORE INTO users (role, username, phone, password_hash, full_name)
            VALUES ('loja', ?, ?, ?, 'LojaMarcos')
            """,
            (STORE_USERNAME, STORE_PHONE, generate_password_hash(STORE_PASSWORD)),
        )
        loja_user = conn.execute(
            "SELECT id FROM users WHERE phone = ? OR LOWER(username) = LOWER(?)",
            (STORE_PHONE, STORE_USERNAME),
        ).fetchone()
        owner_id = loja_user["id"] if loja_user else None

        conn.execute(
            """
            INSERT OR IGNORE INTO users (role, username, phone, password_hash, full_name)
            VALUES ('motoboy', ?, ?, ?, 'Marcos Entregador')
            """,
            (COURIER_USERNAME, COURIER_PHONE, generate_password_hash(COURIER_PASSWORD)),
        )
        moto_user = conn.execute(
            "SELECT id FROM users WHERE phone = ? OR LOWER(username) = LOWER(?)",
            (COURIER_PHONE, COURIER_USERNAME),
        ).fetchone()
        moto_id = moto_user["id"] if moto_user else None

        store_count = conn.execute("SELECT COUNT(*) AS c FROM establishments").fetchone()["c"]
        if store_count == 0:
            cur = conn.execute(
                """
                INSERT INTO establishments (owner_user_id, store_name, category, estimated_time, default_delivery_fee, is_open)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (owner_id, "LojaMarcos", "Lanches e Refeições", "15-25 min", 6.0),
            )
            st_id = cur.lastrowid
            default_addons = json.dumps(
                [
                    {"name": "Cobertura extra", "extra": 0.0},
                    {"name": "Calda especial", "extra": 0.0},
                    {"name": "Porção extra", "extra": 4.0},
                ],
                ensure_ascii=False,
            )

        courier_count = conn.execute("SELECT COUNT(*) AS c FROM couriers").fetchone()["c"]
        if courier_count == 0:
            conn.execute(
                """
                INSERT INTO couriers (user_id, full_name, phone, vehicle, status)
                VALUES (?, 'Marcos Entregador', ?, 'Moto', 'Offline')
                """,
                (moto_id, COURIER_PHONE),
            )


def login_required(allowed_roles=None):
    if isinstance(allowed_roles, str):
        allowed_roles = [allowed_roles]

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            uid = session.get("user_id")
            urole = session.get("role")
            if uid is None:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Não autenticado."}), 401
                if request.path.startswith("/motoboy") or allowed_roles == ["motoboy"]:
                    return redirect("/motoboy/entrar")
                if request.path.startswith("/loja") or allowed_roles == ["loja"]:
                    return redirect("/loja/entrar")
                return redirect("/central/entrar")

            if allowed_roles and urole not in allowed_roles and urole != "admin":
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Acesso negado para este perfil."}), 403
                if request.path.startswith("/motoboy") or request.path.startswith("/entregador") or allowed_roles == ["motoboy"]:
                    return redirect("/motoboy/entrar")
                if request.path.startswith("/loja") or allowed_roles == ["loja"]:
                    return redirect("/loja/entrar")
                return redirect("/central/entrar")

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def serialize_product(row):
    price = float(row["price"] or 0.0)
    promo = _clean_promo_price(price, row["promo_price"])
    max_addons = int(row["max_addons"] if row["max_addons"] is not None else 3)
    addons = _normalize_addons(row["addons_json"])
    return {
        "id": row["id"],
        "establishment_id": row["establishment_id"],
        "name": row["name"],
        "description": row["description"] or "",
        "image_url": row["image_url"] or "",
        "price": round(price, 2),
        "promo_price": promo,
        "effective_price": promo if promo is not None else round(price, 2),
        "max_addons": max(0, min(10, max_addons)),
        "addons": addons,
        "is_active": int(row["is_active"] if row["is_active"] is not None else 1),
        "category": (row["category"] if "category" in row.keys() and row["category"] else "Lanche"),
        "is_featured": int(row["is_featured"] if "is_featured" in row.keys() and row["is_featured"] is not None else 0),
    }


def _now_utc():
    return datetime.now(timezone.utc)


def _offer_seconds_left(row):
    exp_str = row["offer_expires_at"] or ""
    if not exp_str:
        return 0
    try:
        exp = datetime.fromisoformat(exp_str)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        diff = int((exp - _now_utc()).total_seconds())
        return max(0, diff)
    except Exception:
        return 0


def _get_commission_rate():
    try:
        rate = float(os.environ.get("PLATFORM_COMMISSION_RATE", "0.10"))
        return max(0.0, min(0.95, rate))
    except Exception:
        return 0.10


def _sync_order_ledger(conn, order_id, force_status=None):
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return
    items_gross = round(float(row["items_total"] or 0.0), 2)
    delivery_gross = round(float(row["delivery_fee"] or 0.0), 2)
    courier_net = round(float(row["courier_net_earning"] if row["courier_net_earning"] is not None else delivery_gross), 2)
    rate = _get_commission_rate()
    platform_fee = round(items_gross * rate, 2)
    store_net = round(max(0.0, items_gross - platform_fee), 2)
    now_iso = _now_utc().isoformat()

    status_val = str(row["status"] or "").strip()
    status_low = status_val.lower()
    if force_status:
        entry_status = force_status
    elif "cancel" in status_low or "estorn" in status_low:
        entry_status = "ESTORNADO"
    elif status_val == "Entregue":
        entry_status = "DISPONIVEL"
    else:
        entry_status = "PENDENTE"

    existing = conn.execute(
        "SELECT id, entry_status, available_at FROM order_financial_ledger WHERE order_id = ?",
        (order_id,),
    ).fetchone()

    if existing:
        next_status = existing["entry_status"]
        if existing["entry_status"] != "REPASSADO":
            next_status = entry_status
        avail_at = existing["available_at"] or (now_iso if next_status == "DISPONIVEL" else "")
        conn.execute(
            """
            UPDATE order_financial_ledger
            SET courier_id = ?, items_gross = ?, delivery_gross = ?,
                commission_rate = ?, platform_fee = ?, store_net_amount = ?, courier_net_amount = ?,
                entry_status = ?, available_at = ?, updated_at = ?
            WHERE order_id = ?
            """,
            (
                row["courier_id"],
                items_gross,
                delivery_gross,
                rate,
                platform_fee,
                store_net,
                courier_net,
                next_status,
                avail_at,
                now_iso,
                order_id,
            ),
        )
    else:
        avail_at = now_iso if entry_status == "DISPONIVEL" else ""
        conn.execute(
            """
            INSERT INTO order_financial_ledger (
                order_id, order_code, establishment_id, courier_id,
                items_gross, delivery_gross, commission_rate, platform_fee,
                store_net_amount, courier_net_amount, entry_status, available_at,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                row["order_code"],
                row["establishment_id"],
                row["courier_id"],
                items_gross,
                delivery_gross,
                rate,
                platform_fee,
                store_net,
                courier_net,
                entry_status,
                avail_at,
                now_iso,
                now_iso,
            ),
        )


def serialize_order(conn, row):
    st = conn.execute(
        "SELECT * FROM establishments WHERE id = ?",
        (row["establishment_id"],),
    ).fetchone()
    courier_name = ""
    courier_phone = ""
    if row["courier_id"]:
        cr = conn.execute(
            "SELECT full_name, phone, status FROM couriers WHERE id = ?",
            (row["courier_id"],),
        ).fetchone()
        if cr:
            courier_name = cr["full_name"] or ""
            courier_phone = cr["phone"] or ""

    msg_count = conn.execute(
        "SELECT COUNT(*) AS c FROM order_messages WHERE order_id = ?",
        (row["id"],),
    ).fetchone()["c"]

    items_total = float(row["items_total"] or 0.0)
    delivery_fee = float(row["delivery_fee"] or 0.0)
    net_earn = float(row["courier_net_earning"] if row["courier_net_earning"] is not None else delivery_fee)
    return {
        "id": row["id"],
        "order_code": row["order_code"],
        "tracking_token": row["tracking_token"],
        "delivery_code": row["delivery_code"],
        "establishment_id": row["establishment_id"],
        "store_name": st["store_name"] if st else "Estabelecimento",
        "store_address": (st["address"] if st and "address" in st.keys() else ""),
        "store_phone": (st["phone"] if st and "phone" in st.keys() else ""),
        "courier_id": row["courier_id"],
        "courier_name": courier_name,
        "courier_phone": courier_phone,
        "courier_vehicle": (cr["vehicle_type"] if (row["courier_id"] and cr and "vehicle_type" in cr.keys()) else ""),
        "brand": (row["brand"] if "brand" in row.keys() and row["brand"] else "rotasabor"),
        "niche": (row["niche"] if "niche" in row.keys() and row["niche"] else "alimentacao"),
        "city": (row["city"] if "city" in row.keys() and row["city"] else "Catanduva"),
        "vehicle_required": (row["vehicle_required"] if "vehicle_required" in row.keys() and row["vehicle_required"] else "moto"),
        "client_name": row["client_name"],
        "client_phone": row["client_phone"],
        "client_address": row["client_address"],
        "payment_method": row["payment_method"],
        "payment_status": row["payment_status"],
        "items_total": round(items_total, 2),
        "delivery_fee": round(delivery_fee, 2),
        "courier_net_earning": round(net_earn, 2),
        "status": row["status"],
        "offer_key": row["offer_key"] or "",
        "offer_seconds_left": _offer_seconds_left(row),
        "occurrence_reason": row["occurrence_reason"] or "",
        "occurrence_note": row["occurrence_note"] or "",
        "occurrence_action": row["occurrence_action"] or "",
        "occurrence_at": row["occurrence_at"] or "",
        "messages_count": int(msg_count or 0),
        "created_at": row["created_at"],
    }




def _normalize_vehicle_kind(raw_val):
    txt = str(raw_val or "").strip().lower()
    if not txt:
        return ""
    if any(k in txt for k in ("carro", "car", "auto", "automovel", "automóvel", "utilitario", "utilitário", "van", "fiorino", "pickup", "pick-up", "caminhao", "caminhão")):
        return "carro"
    if any(k in txt for k in ("moto", "motocicleta", "cg", "fan", "titan", "biz", "factor", "fazer", "scooter", "pop")):
        return "moto"
    return txt


def _courier_vehicle_kind(courier_row):
    if not courier_row:
        return ""
    keys = courier_row.keys()
    for col in ("vehicle_type", "vehicle", "vehicle_label"):
        if col in keys and courier_row[col]:
            kind = _normalize_vehicle_kind(courier_row[col])
            if kind:
                return kind
    return ""


def _order_vehicle_required(order_row):
    if not order_row:
        return "moto"
    keys = order_row.keys()
    req = ""
    if "vehicle_required" in keys and order_row["vehicle_required"]:
        req = _normalize_vehicle_kind(order_row["vehicle_required"])
    if not req and "niche" in keys and str(order_row["niche"] or "").strip().lower() == "construcao":
        req = "carro"
    return req if req in ("moto", "carro") else "moto"


# === ROTAEXPRESS MULTI-BRAND & VEHICLE DISPATCH ===
ROTAEXPRESS_NICHES = [
    {"id": "alimentacao", "label": "Alimentação (Rota Sabor)", "mode": "delivery", "vehicle": "moto"},
    {"id": "supermercado", "label": "Supermercados & Bebidas", "mode": "delivery", "vehicle": "moto"},
    {"id": "farmacia", "label": "Farmácias & Saúde", "mode": "delivery", "vehicle": "moto"},
    {"id": "construcao", "label": "Materiais de Construção", "mode": "delivery", "vehicle": "carro"},
    {"id": "metalurgica", "label": "Metalúrgicas, Peças & Ferragens", "mode": "delivery", "vehicle": "moto"},
    {"id": "tecnologia", "label": "Tecnologia & Eletrônicos", "mode": "delivery", "vehicle": "moto"},
    {"id": "lojas", "label": "Lojas & Variedades", "mode": "delivery", "vehicle": "moto"},
    {"id": "servicos", "label": "Mão de Obra & Serviços", "mode": "service", "vehicle": "none"},
]

REGION_CITIES = [
    "Catanduva",
    "Pindorama",
    "Elisiário",
    "Santa Adélia",
    "Novais",
    "Catiguá",
    "Tabapuã",
    "Urupês",
    "Itajobi",
]

SERVICE_TRADES = [
    "Pedreiro",
    "Marceneiro",
    "Eletricista",
    "Pintor",
    "Mecânico",
    "Encanador / Hidráulica",
    "Serralheiro / Soldador",
    "Técnico de Refrigeração / Ar",
    "Montador de Móveis",
    "Serviços Gerais",
]

def _ensure_rotaexpress_schema(conn):
    _ensure_column(conn, "establishments", "brand", "TEXT DEFAULT 'rotasabor'")
    _ensure_column(conn, "establishments", "niche", "TEXT DEFAULT 'alimentacao'")
    _ensure_column(conn, "establishments", "city", "TEXT DEFAULT 'Catanduva'")
    _ensure_column(conn, "establishments", "requires_car", "INTEGER DEFAULT 0")

    _ensure_column(conn, "couriers", "vehicle_type", "TEXT DEFAULT 'moto'")
    _ensure_column(conn, "couriers", "vehicle_label", "TEXT DEFAULT 'Moto'")
    _ensure_column(conn, "couriers", "city", "TEXT DEFAULT 'Catanduva'")

    _ensure_column(conn, "orders", "brand", "TEXT DEFAULT 'rotasabor'")
    _ensure_column(conn, "orders", "niche", "TEXT DEFAULT 'alimentacao'")
    _ensure_column(conn, "orders", "city", "TEXT DEFAULT 'Catanduva'")
    _ensure_column(conn, "orders", "vehicle_required", "TEXT DEFAULT 'moto'")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS service_providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            trade TEXT NOT NULL,
            city TEXT DEFAULT 'Catanduva',
            phone TEXT DEFAULT '',
            rate_info TEXT DEFAULT '',
            description TEXT DEFAULT '',
            available INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

@app.get("/api/rotaexpress/meta")
def api_rotaexpress_meta():
    return jsonify({
        "brand_default": "rotasabor",
        "brands": [
            {"id": "rotasabor", "name": "Rota Sabor", "subtitle": "Comida & Delivery Gastronômico"},
            {"id": "rotaexpress", "name": "RotaExpress — Catanduva e Região", "subtitle": "Comércio, Construção, Metalúrgicas & Mão de Obra"},
        ],
        "niches": ROTAEXPRESS_NICHES,
        "cities": REGION_CITIES,
        "trades": SERVICE_TRADES,
        "vehicles": [
            {"id": "moto", "label": "Moto (Entrega Expressa / Leve)"},
            {"id": "carro", "label": "Automóvel / Utilitário (Carga / Construção / Volume)"},
        ],
    })

@app.route("/api/service-providers", methods=["GET", "POST"])
def api_service_providers():
    conn = get_db()
    _ensure_rotaexpress_schema(conn)
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        trade = (data.get("trade") or "Serviços Gerais").strip()
        city = (data.get("city") or "Catanduva").strip()
        phone = (data.get("phone") or "").strip()
        rate_info = (data.get("rate_info") or "").strip()
        description = (data.get("description") or "").strip()
        if not name:
            return jsonify({"ok": False, "error": "Nome do profissional é obrigatório."}), 400
        cur = conn.execute(
            """
            INSERT INTO service_providers (name, trade, city, phone, rate_info, description, available)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (name, trade, city, phone, rate_info, description),
        )
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid}), 201

    city = (request.args.get("city") or "").strip()
    trade = (request.args.get("trade") or "").strip()
    sql = "SELECT id, name, trade, city, phone, rate_info, description, available, created_at FROM service_providers WHERE 1=1"
    params = []
    if city and city.lower() != "todas":
        sql += " AND LOWER(city) = LOWER(?)"
        params.append(city)
    if trade and trade.lower() != "todos":
        sql += " AND LOWER(trade) = LOWER(?)"
        params.append(trade)
    sql += " ORDER BY available DESC, id DESC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return jsonify({"ok": True, "providers": rows})


@app.get("/api/health")
def api_health():
    return jsonify({"ok": True, "service": "rotasabor"}), 200

@app.get("/")
def home_redirect():
    return redirect("/cliente")


@app.get("/admin/entrar")
@app.get("/central/entrar")
def page_central_entrar():
    return render_template(
        "login.html",
        fixed_role="central",
        default_user=DEFAULT_USERNAME,
        default_pass=DEFAULT_PASSWORD,
        portal_title="RotaSabor — Central",
    )


@app.get("/loja/entrar")
def page_loja_entrar():
    return render_template(
        "login.html",
        fixed_role="loja",
        default_user=DEFAULT_USERNAME,
        default_pass=DEFAULT_PASSWORD,
        portal_title="RotaSabor — Loja",
    )


@app.get("/motoboy/entrar")
@app.get("/entregador/entrar")
def page_motoboy_entrar():
    return render_template(
        "login.html",
        fixed_role="motoboy",
        default_user=DEFAULT_USERNAME,
        default_pass=DEFAULT_PASSWORD,
        portal_title="RotaSabor — Entregador",
    )


@app.get("/entrar")
def page_entrar_fallback():
    perfil = str(request.args.get("perfil") or "central").strip().lower()
    if perfil not in ("central", "loja", "motoboy"):
        perfil = "central"
    return render_template(
        "login.html",
        fixed_role=perfil,
        default_user=DEFAULT_USERNAME,
        default_pass=DEFAULT_PASSWORD,
        portal_title="RotaSabor — Acesso",
    )


@app.get("/central")
@app.get("/painel")
@login_required(["admin"])
def page_central():
    return render_template("central.html")


@app.get("/loja")
@login_required(["loja", "admin"])
def page_loja():
    return render_template("loja.html")


@app.get("/motoboy")
@app.get("/entregador")
@login_required(["motoboy", "admin"])
def page_motoboy():
    return render_template("app_motoboy.html")



@app.get("/baixar")
def page_baixar():
    return render_template("baixar.html")



SINGLE_APPS_CATALOG = {
    "cliente": {
        "title": "RotaSabor Cliente",
        "desc": "Peça comidas e produtos locais com entrega rápida em Catanduva.",
        "apk": "RotaSabor-Cliente.apk",
        "web_url": "/cliente",
    },
    "entregador": {
        "title": "RotaSabor Entregador",
        "desc": "Receba corridas na sua região e acompanhe seus ganhos (100% da taxa de entrega).",
        "apk": "RotaSabor-Entregador.apk",
        "web_url": "/motoboy/entrar",
    },
    "loja": {
        "title": "RotaSabor Loja",
        "desc": "Gerencie pedidos em tempo real, cardápio e repasses da sua loja.",
        "apk": "RotaSabor-Loja.apk",
        "web_url": "/loja/entrar",
    },
    "central": {
        "title": "RotaSabor Central",
        "desc": "Painel administrativo da operação, lojas, entregadores e repasses.",
        "apk": "RotaSabor-Central.apk",
        "web_url": "/central/entrar",
    },
}


@app.get("/baixar/<perfil>")
def page_baixar_perfil(perfil):
    item = SINGLE_APPS_CATALOG.get((perfil or "").strip().lower())
    if not item:
        return render_template("baixar.html")
    return render_template("baixar_single.html", app=item)


@app.get("/baixar/arquivo/<path:filename>")
def download_app_file(filename):
    safe_name = os.path.basename(filename)
    dl_folder = os.path.join(app.root_path, "downloads")
    file_path = os.path.join(dl_folder, safe_name)
    if not os.path.isfile(file_path):
        return jsonify({"error": "Arquivo ainda não disponível."}), 404
    return send_from_directory(dl_folder, safe_name, as_attachment=True)


@app.get("/cliente")
def page_cliente():
    return render_template("app_cliente.html")


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(os.path.join(app.root_path, "static"), "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    raw_identifier = str(data.get("username") or data.get("phone") or data.get("user") or "").strip()
    password = str(data.get("password") or "")
    requested_role = str(data.get("role") or "").strip().lower()

    if raw_identifier.lower() == DEFAULT_USERNAME.lower() and password == DEFAULT_PASSWORD:
        session.clear()
        session.permanent = True
        session["user_id"] = 0
        if requested_role == "motoboy":
            session["role"] = "motoboy"
            return jsonify({"ok": True, "role": "motoboy", "redirect": "/motoboy"})
        if requested_role == "loja":
            session["role"] = "loja"
            return jsonify({"ok": True, "role": "loja", "redirect": "/loja"})
        session["role"] = "admin"
        return jsonify({"ok": True, "role": "admin", "redirect": "/painel"})

    conn = get_db()
    digits = "".join(ch for ch in raw_identifier if ch.isdigit())
    user = conn.execute(
        "SELECT * FROM users WHERE LOWER(username) = LOWER(?) OR phone = ?",
        (raw_identifier, digits or raw_identifier),
    ).fetchone()

    if user and check_password_hash(user["password_hash"], password):
        if requested_role == "central" and user["role"] != "admin":
            return jsonify({"error": "Esta conta não pertence à Central."}), 403
        if requested_role in ("loja", "motoboy") and user["role"] != requested_role and user["role"] != "admin":
            return jsonify({"error": f"Esta conta não pertence ao perfil {requested_role}."}), 403
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        effective_role = user["role"]
        if user["role"] == "admin" and requested_role in ("loja", "motoboy"):
            effective_role = requested_role
        session["role"] = effective_role
        return jsonify({"ok": True, "role": effective_role, "redirect": _role_home(effective_role)})

    return jsonify({"error": "Usuário ou senha inválidos."}), 401


@app.post("/api/register")
def api_register():
    data = request.get_json(silent=True) or {}
    role_input = str(data.get("role") or "").strip().lower()
    full_name = str(data.get("full_name") or "").strip()
    username = str(data.get("username") or "").strip()
    phone_digits = "".join(ch for ch in str(data.get("phone") or "") if ch.isdigit())
    password = str(data.get("password") or "")
    extra_name = str(data.get("extra_name") or "").strip()
    vehicle = str(data.get("vehicle") or "Moto").strip() or "Moto"

    if role_input in ("central", "admin"):
        db_role = "admin"
        redirect_url = "/painel"
    elif role_input == "loja":
        db_role = "loja"
        redirect_url = "/loja"
    elif role_input == "motoboy":
        db_role = "motoboy"
        redirect_url = "/motoboy"
    else:
        return jsonify({"error": "Perfil inválido para cadastro."}), 400

    if len(password) < 4:
        return jsonify({"error": "A senha deve ter pelo menos 4 caracteres."}), 400

    if not username:
        username = phone_digits or f"{db_role}_{uuid.uuid4().hex[:6]}"
    if not phone_digits:
        phone_digits = f"17{uuid.uuid4().int % 900000000 + 100000000}"
    if not full_name:
        full_name = extra_name or username

    conn = get_db()
    existing_user = conn.execute(
        "SELECT id FROM users WHERE LOWER(username) = LOWER(?) OR phone = ?",
        (username, phone_digits),
    ).fetchone()
    if existing_user:
        return jsonify({"error": "Já existe uma conta com este usuário ou celular."}), 409

    with conn:
        cur = conn.execute(
            """
            INSERT INTO users (role, username, phone, password_hash, full_name)
            VALUES (?, ?, ?, ?, ?)
            """,
            (db_role, username, phone_digits, generate_password_hash(password), full_name),
        )
        user_id = cur.lastrowid

        _ensure_rotaexpress_schema(conn)
        rx_reg_brand = str(data.get("brand") or "rotasabor").strip().lower()
        if rx_reg_brand not in ("rotasabor", "rotaexpress"):
            rx_reg_brand = "rotasabor"
        rx_reg_city = str(data.get("city") or "Catanduva").strip() or "Catanduva"

        if db_role == "loja":
            store_title = extra_name or str(data.get("store_name") or full_name).strip() or full_name
            store_cat = str(data.get("category") or ("Lanches e Refeições" if rx_reg_brand == "rotasabor" else "Comércio & Serviços")).strip()
            store_eta = str(data.get("estimated_time") or "15-25 min").strip()
            try:
                store_fee = float(data.get("default_delivery_fee") if data.get("default_delivery_fee") is not None else 6.0)
            except Exception:
                store_fee = 6.0
            rx_reg_niche = str(data.get("niche") or ("alimentacao" if rx_reg_brand == "rotasabor" else "lojas")).strip().lower()
            req_car_flag = 1 if (str(data.get("vehicle_required") or "").strip().lower() == "carro" or rx_reg_niche == "construcao") else 0

            est_cols = {r[1] for r in conn.execute("PRAGMA table_info(establishments)").fetchall()}
            e_cols = ["owner_user_id", "store_name", "category", "estimated_time", "default_delivery_fee", "is_open"]
            e_vals = [user_id, store_title, store_cat, store_eta, store_fee, 1]
            for c_name, c_val in (
                ("brand", rx_reg_brand),
                ("niche", rx_reg_niche),
                ("city", rx_reg_city),
                ("requires_car", req_car_flag),
            ):
                if c_name in est_cols:
                    e_cols.append(c_name)
                    e_vals.append(c_val)
            conn.execute(
                f"INSERT INTO establishments ({', '.join(e_cols)}) VALUES ({', '.join(['?'] * len(e_cols))})",
                tuple(e_vals),
            )
        elif db_role == "motoboy":
            v_kind = _normalize_vehicle_kind(data.get("vehicle_type") or vehicle) or "moto"
            if v_kind not in ("moto", "carro"):
                v_kind = "moto"
            v_label = str(data.get("vehicle_label") or vehicle or ("Carro / Utilitário" if v_kind == "carro" else "Moto")).strip()

            cour_cols = {r[1] for r in conn.execute("PRAGMA table_info(couriers)").fetchall()}
            c_cols = ["user_id", "full_name", "phone", "vehicle", "status"]
            c_vals = [user_id, full_name, phone_digits, vehicle, "Offline"]
            for c_name, c_val in (
                ("vehicle_type", v_kind),
                ("vehicle_label", v_label),
                ("city", rx_reg_city),
            ):
                if c_name in cour_cols:
                    c_cols.append(c_name)
                    c_vals.append(c_val)
            conn.execute(
                f"INSERT INTO couriers ({', '.join(c_cols)}) VALUES ({', '.join(['?'] * len(c_cols))})",
                tuple(c_vals),
            )

    session["user_id"] = user_id
    session.permanent = True
    session["role"] = db_role
    return jsonify({"ok": True, "role": db_role, "redirect": redirect_url}), 201


@app.post("/api/logout")
def api_logout():
    role = session.get("role")
    session.clear()
    dest = "/central/entrar"
    if role == "motoboy":
        dest = "/motoboy/entrar"
    elif role == "loja":
        dest = "/loja/entrar"
    return jsonify({"ok": True, "redirect": dest})


@app.get("/api/establishments")
def api_establishments():
    conn = get_db()
    _ensure_rotaexpress_schema(conn)
    rows = conn.execute("SELECT * FROM establishments").fetchall()
    return jsonify([dict(r) for r in rows])


@app.patch("/api/establishments/me")
@login_required(["loja", "admin"])
def api_update_establishment_me():
    data = request.get_json(silent=True) or {}
    conn = get_db()
    uid = session.get("user_id")
    if session.get("role") == "loja" and uid:
        st = conn.execute("SELECT * FROM establishments WHERE owner_user_id = ? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
        if not st:
            st = conn.execute("SELECT * FROM establishments LIMIT 1").fetchone()
    else:
        st = conn.execute("SELECT * FROM establishments LIMIT 1").fetchone()
    if not st:
        return jsonify({"error": "Estabelecimento não encontrado."}), 404

    store_name = str(data.get("store_name") or st["store_name"]).strip() or st["store_name"]
    category = str(data.get("category") if data.get("category") is not None else st["category"]).strip()
    est_time = str(data.get("estimated_time") if data.get("estimated_time") is not None else st["estimated_time"]).strip()
    if "default_delivery_fee" in data and data.get("default_delivery_fee") is not None and str(data.get("default_delivery_fee")).strip() != "":
        try:
            fee = max(0.0, round(float(str(data.get("default_delivery_fee")).replace(",", ".")), 2))
        except Exception:
            fee = 0.0
    else:
        try:
            fee = max(0.0, round(float(st["default_delivery_fee"] if st["default_delivery_fee"] is not None else 0.0), 2))
        except Exception:
            fee = 0.0

    with conn:
        conn.execute(
            """
            UPDATE establishments
            SET store_name = ?, category = ?, estimated_time = ?, default_delivery_fee = ?
            WHERE id = ?
            """,
            (store_name, category, est_time, fee, st["id"]),
        )
        # Sincroniza tambem estabelecimentos sem dono (seed inicial) se houver apenas esta loja ativa
        total_ests = conn.execute("SELECT COUNT(*) AS c FROM establishments").fetchone()["c"]
        if total_ests <= 2:
            conn.execute(
                "UPDATE establishments SET default_delivery_fee = ? WHERE owner_user_id IS NULL OR id = ?",
                (fee, st["id"]),
            )
    updated = conn.execute("SELECT * FROM establishments WHERE id = ?", (st["id"],)).fetchone()
    return jsonify(dict(updated))


@app.get("/api/products")
def api_products():
    conn = get_db()
    raw_est = request.args.get("establishment_id")
    raw_limit = request.args.get("limit")
    limit_val = None
    if raw_limit:
        try:
            limit_val = max(1, min(1000, int(raw_limit)))
        except Exception:
            limit_val = None

    est_id = None
    if raw_est not in (None, ""):
        try:
            est_id = int(raw_est)
        except Exception:
            est_id = None

    clauses = []
    params = []
    if session.get("role") == "motoboy" and session.get("user_id"):
        cr_row = conn.execute(
            "SELECT id FROM couriers WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (session.get("user_id"),),
        ).fetchone()
        if cr_row:
            clauses.append("(courier_id = ? OR (courier_id IS NULL AND status IN ('Chamando', 'Aguardando entregador')))")
            params.append(cr_row["id"])
    if session.get("role") not in ("admin", "loja"):
        clauses.append("is_active = 1")
    if est_id is not None:
        clauses.append("establishment_id = ?")
        params.append(est_id)

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    limit_sql = f" LIMIT {limit_val}" if limit_val else ""
    rows = conn.execute(f"SELECT * FROM products{where_sql} ORDER BY id DESC{limit_sql}", params).fetchall()
    return jsonify([serialize_product(r) for r in rows])


def _ensure_product_columns(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)").fetchall()}
    if "category" not in cols:
        conn.execute("ALTER TABLE products ADD COLUMN category TEXT DEFAULT 'Lanche'")
    if "is_featured" not in cols:
        conn.execute("ALTER TABLE products ADD COLUMN is_featured INTEGER DEFAULT 0")
    conn.commit()


@app.post("/api/products")
@login_required(["loja", "admin"])
def api_create_product():
    try:
        data = request.get_json(silent=True) or {}
        name = str(data.get("name") or "").strip()
        if not name:
            return jsonify({"error": "Informe o nome do item."}), 400

        try:
            price = max(0.0, round(float(data.get("price") or 0.0), 2))
        except Exception:
            return jsonify({"error": "Preço inválido."}), 400

        promo = _clean_promo_price(price, data.get("promo_price"))
        max_addons = max(0, min(10, int(data.get("max_addons", 3) or 0)))
        addons_json = json.dumps(_normalize_addons(data.get("addons", [])), ensure_ascii=False)
        description = str(data.get("description") or "").strip()
        image_url = str(data.get("image_url") or "").strip()
        is_active = 1 if int(data.get("is_active", 1)) != 0 else 0
        category = str(data.get("category") or "Lanche").strip() or "Lanche"
        is_featured = 1 if str(data.get("is_featured") or "0").strip().lower() in ("1", "true", "on", "yes") else 0

        conn = get_db()
        _ensure_product_columns(conn)
        st = conn.execute("SELECT id FROM establishments LIMIT 1").fetchone()
        if not st:
            return jsonify({"error": "Estabelecimento não encontrado."}), 404

        with conn:
            cur = conn.execute(
                """
                INSERT INTO products (establishment_id, name, description, image_url, price, promo_price, max_addons, addons_json, is_active, category, is_featured)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (st["id"], name, description, image_url, price, promo, max_addons, addons_json, is_active, category, is_featured),
            )
            row = conn.execute("SELECT * FROM products WHERE id = ?", (cur.lastrowid,)).fetchone()
        return jsonify(serialize_product(row)), 201
    except Exception as exc:
        return jsonify({"error": f"Erro no servidor ao criar produto: {type(exc).__name__}: {exc}"}), 500


@app.patch("/api/products/<int:product_id>")
@login_required(["loja", "admin"])
def api_update_product(product_id):
    conn = get_db()
    prod = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if not prod:
        return jsonify({"error": "Item não encontrado."}), 404

    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or prod["name"]).strip() or prod["name"]
    description = str(data.get("description") if data.get("description") is not None else prod["description"]).strip()
    image_url = str(data.get("image_url") if data.get("image_url") is not None else prod["image_url"]).strip()

    try:
        price = max(0.0, round(float(data.get("price", prod["price"]) or 0.0), 2))
    except Exception:
        price = float(prod["price"] or 0.0)

    if "promo_price" in data:
        promo = _clean_promo_price(price, data.get("promo_price"))
    else:
        promo = _clean_promo_price(price, prod["promo_price"])

    max_addons = max(0, min(10, int(data.get("max_addons", prod["max_addons"] if prod["max_addons"] is not None else 3) or 0)))

    if "addons" in data:
        addons_json = json.dumps(_normalize_addons(data.get("addons")), ensure_ascii=False)
    else:
        addons_json = json.dumps(_normalize_addons(prod["addons_json"]), ensure_ascii=False)

    is_active = int(data.get("is_active", prod["is_active"]))

    with conn:
        conn.execute(
            """
            UPDATE products
            SET name = ?, description = ?, image_url = ?, price = ?, promo_price = ?, max_addons = ?, addons_json = ?, is_active = ?
            WHERE id = ?
            """,
            (name, description, image_url, price, promo, max_addons, addons_json, is_active, product_id),
        )
        updated = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return jsonify(serialize_product(updated))


@app.delete("/api/products/<int:product_id>")
@login_required(["loja", "admin"])
def api_delete_product(product_id):
    conn = get_db()
    with conn:
        conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
    return jsonify({"ok": True})


@app.get("/api/couriers")
@login_required(["motoboy", "loja", "admin"])
def api_couriers():
    conn = get_db()
    uid = session.get("user_id")
    if session.get("role") == "motoboy" and uid:
        row = conn.execute("SELECT * FROM couriers WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM couriers ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        row = conn.execute("SELECT * FROM couriers LIMIT 1").fetchone()
    return jsonify([dict(row)] if row else [])


@app.get("/api/couriers/list")
@login_required(["loja", "admin"])
def api_couriers_list():
    conn = get_db()
    rows = conn.execute("SELECT * FROM couriers ORDER BY id ASC").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/couriers/me/location")
@login_required(["motoboy", "admin"])
def api_courier_location():
    data = request.get_json(silent=True) or {}
    conn = get_db()
    uid = session.get("user_id")
    c = conn.execute("SELECT * FROM couriers WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,)).fetchone() if uid else None
    if not c:
        c = conn.execute("SELECT * FROM couriers LIMIT 1").fetchone()
    if not c:
        return jsonify({"error": "Entregador não encontrado."}), 404

    status = str(data.get("status") or c["status"] or "Offline").strip()
    if status not in ("Online", "Offline"):
        status = c["status"]

    lat = data.get("lat", c["lat"])
    lng = data.get("lng", c["lng"])
    with conn:
        conn.execute(
            "UPDATE couriers SET status = ?, lat = ?, lng = ? WHERE id = ?",
            (status, lat, lng, c["id"]),
        )
    return jsonify({"ok": True, "status": status})


@app.patch("/api/couriers/me/payout")
@login_required(["motoboy", "admin"])
def api_courier_payout():
    data = request.get_json(silent=True) or {}
    payout_info = str(data.get("payout_info") or "").strip()
    if not payout_info:
        return jsonify({"error": "Informe a chave Pix."}), 400
    conn = get_db()
    uid = session.get("user_id")
    c = conn.execute("SELECT * FROM couriers WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,)).fetchone() if uid else None
    if not c:
        c = conn.execute("SELECT * FROM couriers LIMIT 1").fetchone()
    with conn:
        if c:
            conn.execute("UPDATE couriers SET payout_info = ? WHERE id = ?", (payout_info, c["id"]))
    return jsonify({"ok": True})


@app.post("/api/orders")
def api_create_order():
    data = request.get_json(silent=True) or {}
    client_name = str(data.get("client_name") or "").strip()
    client_phone = str(data.get("client_phone") or "").strip()
    client_address = str(data.get("client_address") or "").strip()
    raw_pm = str(data.get("payment_method") or "Pix").strip()
    pm_map = {
        "pix": "Pix",
        "credito": "Cartão de Crédito",
        "crédito": "Cartão de Crédito",
        "cartao de credito": "Cartão de Crédito",
        "cartão de crédito": "Cartão de Crédito",
        "debito": "Cartão de Débito",
        "débito": "Cartão de Débito",
        "cartao de debito": "Cartão de Débito",
        "cartão de débito": "Cartão de Débito",
        "cartão de crédito (maquininha na entrega)": "Cartão de Crédito (Maquininha na entrega)",
        "cartao de credito (maquininha na entrega)": "Cartão de Crédito (Maquininha na entrega)",
        "cartão de débito (maquininha na entrega)": "Cartão de Débito (Maquininha na entrega)",
        "cartao de debito (maquininha na entrega)": "Cartão de Débito (Maquininha na entrega)",
        "cartão na entrega": "Cartão de Crédito (Maquininha na entrega)",
        "cartao na entrega": "Cartão de Crédito (Maquininha na entrega)",
    }
    payment_method = pm_map.get(raw_pm.lower(), raw_pm or "Pix")
    if payment_method == "Cartão Online (Mercado Pago)":
        mp_res = create_mp_card_preference(order_code, total, data)
        resp["card_payment"] = mp_res
        if mp_res.get("checkout_url"):
            resp["checkout_url"] = mp_res["checkout_url"]
    items = data.get("items") or []

    if not client_name or not client_phone or not client_address:
        return jsonify({"error": "Preencha nome, celular e endereço de entrega."}), 400
    if not isinstance(items, list) or not items:
        return jsonify({"error": "Adicione pelo menos um item ao pedido."}), 400
    # === ROTAEXPRESS ETAPA 2 HOOKS ===
    _ensure_rotaexpress_schema(conn)
    rx_brand = str(data.get("brand") or "rotasabor").strip().lower()
    if rx_brand not in ("rotasabor", "rotaexpress"):
        rx_brand = "rotasabor"
    rx_niche = str(data.get("niche") or ("alimentacao" if rx_brand == "rotasabor" else "lojas")).strip().lower()
    rx_city = str(data.get("city") or "Catanduva").strip() or "Catanduva"
    rx_vehicle = str(data.get("vehicle_required") or ("carro" if rx_niche == "construcao" else "moto")).strip().lower()
    if rx_vehicle not in ("moto", "carro"):
        rx_vehicle = "moto"
    data["brand"] = rx_brand
    data["niche"] = rx_niche
    data["city"] = rx_city
    data["vehicle_required"] = rx_vehicle

    conn = get_db()
    subtotal = 0.0
    store_id = None

    for raw_item in items:
        if not isinstance(raw_item, dict):
            continue
        pid = raw_item.get("id")
        pname = str(raw_item.get("name") or "").strip()
        try:
            qty = max(1, int(raw_item.get("qty") or 1))
        except Exception:
            qty = 1
        prod = None
        if pid is not None:
            try:
                prod = conn.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (int(pid),)).fetchone()
            except Exception:
                prod = None
        if not prod and pname:
            prod = conn.execute(
                "SELECT * FROM products WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND is_active = 1 ORDER BY id DESC LIMIT 1",
                (pname,),
            ).fetchone()
        if not prod:
            label = pname or f"ID {pid}"
            return jsonify({"error": f"O item '{label}' não existe mais ou foi pausado. Atualize o carrinho."}), 400
        if store_id is None:
            store_id = prod["establishment_id"]
        eff = _clean_promo_price(prod["price"], prod["promo_price"])
        unit = eff if eff is not None else float(prod["price"] or 0.0)

        allowed_addons = _normalize_addons(prod["addons_json"])
        max_add = max(0, min(10, int(prod["max_addons"] if prod["max_addons"] is not None else 3)))
        chosen_names = raw_item.get("addons") or []
        addons_extra = 0.0
        if isinstance(chosen_names, list) and max_add > 0:
            allowed_map = {a["name"].lower(): float(a["extra"] or 0.0) for a in allowed_addons}
            applied = 0
            for cname in chosen_names:
                if applied >= max_add:
                    break
                key_name = str(cname or "").strip().lower()
                if key_name in allowed_map:
                    addons_extra += allowed_map[key_name]
                    applied += 1

        subtotal += (unit + round(addons_extra, 2)) * qty

    if store_id is None:
        return jsonify({"error": "Não foi possível identificar a loja do pedido."}), 400

    st = conn.execute("SELECT * FROM establishments WHERE id = ?", (store_id,)).fetchone()
    if not st:
        return jsonify({"error": "Estabelecimento não encontrado."}), 404

    delivery_fee = float(st["default_delivery_fee"] or 0.0)
    total = round(subtotal + delivery_fee, 2)
    order_code = "RS-" + uuid.uuid4().hex[:5].upper()
    tracking_token = uuid.uuid4().hex
    delivery_code = f"{uuid.uuid4().int % 9000 + 1000}"
    payment_status = "Pago" if payment_method != "Pix" else "Aguardando Pix"

    with conn:
        order_cols = {r[1] for r in conn.execute("PRAGMA table_info(orders)").fetchall()}
        ins_cols = [
            "order_code", "tracking_token", "delivery_code", "establishment_id",
            "client_name", "client_phone", "client_address", "payment_method", "payment_status",
            "items_total", "delivery_fee", "courier_net_earning", "status",
        ]
        ins_vals = [
            order_code,
            tracking_token,
            delivery_code,
            store_id,
            client_name,
            client_phone,
            client_address,
            payment_method,
            payment_status,
            round(subtotal, 2),
            round(delivery_fee, 2),
            round(delivery_fee, 2),
            "Novo",
        ]
        for col_name, col_val in (
            ("brand", rx_brand),
            ("niche", rx_niche),
            ("city", rx_city),
            ("vehicle_required", rx_vehicle),
        ):
            if col_name in order_cols:
                ins_cols.append(col_name)
                ins_vals.append(col_val)

        placeholders = ", ".join(["?"] * len(ins_cols))
        cur = conn.execute(
            f"INSERT INTO orders ({', '.join(ins_cols)}) VALUES ({placeholders})",
            tuple(ins_vals),
        )
        order_id = cur.lastrowid
        _sync_order_ledger(conn, order_id)

    resp = {
        "id": order_id,
        "order_code": order_code,
        "tracking_token": tracking_token,
        "delivery_code": delivery_code,
        "total": total,
    }
    if payment_method == "Pix":
        real_pix_key = resolve_real_pix_key(data)
        if real_pix_key:
            brcode = build_static_pix_brcode(
                pix_key=real_pix_key,
                amount=total,
                merchant_name=("ROTAEXPRESS" if rx_brand == "rotaexpress" else "ROTASABOR"),
                merchant_city="CATANDUVA",
                txid=order_code,
            )
            resp["pix"] = {
                "amount": total,
                "qr_code": brcode,
            }
        else:
            resp["pix"] = {
                "amount": total,
                "qr_code": "",
                "error": "Chave Pix real não configurada (defina PIX_KEY no ambiente).",
            }
    return jsonify(resp), 201


def _emv_field(tag, value):
    val = str(value or "")
    return f"{tag}{len(val):02d}{val}"


def _crc16_ccitt(payload):
    crc = 0xFFFF
    for b in payload.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def resolve_real_pix_key(order_data=None):
    candidates = [
        os.environ.get("PIX_KEY", ""),
        os.environ.get("ROTASABOR_PIX_KEY", ""),
        os.environ.get("CHAVE_PIX", ""),
    ]
    if isinstance(order_data, dict):
        candidates.extend([
            order_data.get("pix_key", ""),
            order_data.get("establishment_pix_key", ""),
        ])
    for raw in candidates:
        val = str(raw or "").strip()
        if val and "SUA_CHAVE_PIX_AQUI" not in val.upper():
            return val
    return ""

def create_mp_card_preference(order_code, total_amount, customer_data=None):
    token = (os.environ.get("MP_ACCESS_TOKEN") or "").strip()
    if not token:
        return {"error": "MP_ACCESS_TOKEN não configurado no ambiente."}
    try:
        import urllib.request
        import json as _json
    except Exception as exc:
        return {"error": f"Falha ao importar cliente HTTP: {exc}"}

    customer = customer_data if isinstance(customer_data, dict) else {}
    payload = {
        "items": [
            {
                "title": f"Pedido RotaSabor #{order_code}",
                "quantity": 1,
                "unit_price": round(float(total_amount), 2),
                "currency_id": "BRL",
            }
        ],
        "external_reference": str(order_code),
        "payer": {
            "name": str(customer.get("name") or customer.get("customer_name") or "Cliente RotaSabor"),
        },
        "payment_methods": {
            "excluded_payment_types": [{"id": "ticket"}],
        },
    }

    req = urllib.request.Request(
        "https://api.mercadopago.com/checkout/preferences",
        data=_json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = _json.loads(resp.read().decode("utf-8"))
        url = body.get("init_point") or body.get("sandbox_init_point") or ""
        if not url:
            return {"error": "Mercado Pago não retornou URL de checkout."}
        return {
            "preference_id": body.get("id", ""),
            "checkout_url": url,
            "init_point": body.get("init_point", ""),
        }
    except Exception as exc:
        return {"error": f"Erro ao criar cobrança no Mercado Pago: {exc}"}

def build_static_pix_brcode(pix_key, amount, merchant_name="ROTASABOR", merchant_city="CATANDUVA", txid="***"):
    key = str(pix_key or "").strip()
    merchant_info = _emv_field("00", "br.gov.bcb.pix") + _emv_field("01", key)
    tx_clean = "".join(ch for ch in str(txid or "***") if ch.isalnum() or ch == "*")[:25] or "***"
    add_data = _emv_field("05", tx_clean)
    name_clean = str(merchant_name or "ROTASABOR").upper()[:25]
    city_clean = str(merchant_city or "CATANDUVA").upper()[:15]
    amt_str = f"{float(amount):.2f}"

    body = (
        _emv_field("00", "01")
        + _emv_field("26", merchant_info)
        + _emv_field("52", "0000")
        + _emv_field("53", "986")
        + _emv_field("54", amt_str)
        + _emv_field("58", "BR")
        + _emv_field("59", name_clean)
        + _emv_field("60", city_clean)
        + _emv_field("62", add_data)
        + "6304"
    )
    return body + _crc16_ccitt(body)


@app.get("/api/orders/track")
def api_track_orders():
    tokens_raw = str(request.args.get("tokens") or "").strip()
    if not tokens_raw:
        return jsonify([])
    tokens = [t.strip() for t in tokens_raw.split(",") if t.strip()][:25]
    if not tokens:
        return jsonify([])

    placeholders = ",".join("?" for _ in tokens)
    conn = get_db()
    rows = conn.execute(
        f"SELECT * FROM orders WHERE tracking_token IN ({placeholders}) ORDER BY id DESC",
        tokens,
    ).fetchall()
    return jsonify([serialize_order(conn, r) for r in rows])


@app.get("/api/orders")
@login_required(["motoboy", "loja", "admin"])
def api_list_orders():
    conn = get_db()
    _ensure_rotaexpress_schema(conn)
    status_filter = str(request.args.get("status") or "").strip()
    raw_limit = request.args.get("limit")
    limit_val = None
    if raw_limit:
        try:
            limit_val = max(1, min(2000, int(raw_limit)))
        except Exception:
            limit_val = None

    clauses = []
    params = []
    if status_filter and status_filter.upper() != "ALL":
        if status_filter.upper() == "ACTIVE":
            clauses.append("status != 'Entregue'")
        else:
            clauses.append("status = ?")
            params.append(status_filter)

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    limit_sql = f" LIMIT {limit_val}" if limit_val else ""
    rows = conn.execute(f"SELECT * FROM orders{where_sql} ORDER BY id DESC{limit_sql}", params).fetchall()
    return jsonify([serialize_order(conn, r) for r in rows])


@app.patch("/api/orders/<int:order_id>")
@login_required(["motoboy", "loja", "admin"])
def api_update_order(order_id):
    data = request.get_json(silent=True) or {}
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"error": "Pedido não encontrado."}), 404

    uid = session.get("user_id")
    c = conn.execute("SELECT id FROM couriers WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,)).fetchone() if uid else None
    if not c:
        c = conn.execute("SELECT id FROM couriers LIMIT 1").fetchone()
    default_courier_id = c["id"] if c else None

    with conn:
        # Modificacao de pedido pela loja (inclusive apos chamar ou vincular entregador)
        has_order_edit = any(
            k in data for k in (
                "client_name",
                "client_phone",
                "client_address",
                "payment_method",
                "payment_status",
                "items_total",
                "delivery_fee",
                "occurrence_note",
                "edit_order",
            )
        )
        if has_order_edit:
            next_name = str(data.get("client_name") if "client_name" in data else order["client_name"] or "").strip()
            next_phone = str(data.get("client_phone") if "client_phone" in data else order["client_phone"] or "").strip()
            next_addr = str(data.get("client_address") if "client_address" in data else order["client_address"] or "").strip()
            next_pm = str(data.get("payment_method") if "payment_method" in data else order["payment_method"] or "Pix").strip()
            next_ps = str(data.get("payment_status") if "payment_status" in data else order["payment_status"] or "Pendente").strip()
            next_occ_note = str(data.get("occurrence_note") if "occurrence_note" in data else order["occurrence_note"] or "").strip()

            try:
                next_items_total = float(data["items_total"]) if "items_total" in data and data["items_total"] is not None else float(order["items_total"] or 0.0)
            except Exception:
                next_items_total = float(order["items_total"] or 0.0)

            try:
                next_fee = float(data["delivery_fee"]) if "delivery_fee" in data and data["delivery_fee"] is not None else float(order["delivery_fee"] or 0.0)
            except Exception:
                next_fee = float(order["delivery_fee"] or 0.0)

            next_items_total = max(0.0, round(next_items_total, 2))
            next_fee = max(0.0, round(next_fee, 2))
            next_courier_net = round(next_fee, 2)

            conn.execute(
                """
                UPDATE orders
                SET client_name = ?,
                    client_phone = ?,
                    client_address = ?,
                    payment_method = ?,
                    payment_status = ?,
                    items_total = ?,
                    delivery_fee = ?,
                    courier_net_earning = ?,
                    occurrence_note = ?
                WHERE id = ?
                """,
                (
                    next_name or order["client_name"],
                    next_phone or order["client_phone"],
                    next_addr or order["client_address"],
                    next_pm or order["payment_method"],
                    next_ps or order["payment_status"],
                    next_items_total,
                    next_fee,
                    next_courier_net,
                    next_occ_note,
                    order_id,
                ),
            )
            order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

        # TODO_PROD_PAID_ONLY: quando for usar em producao real, exigir pagamento confirmado antes de chamar o motoboy.
        # Em modo de teste atual, a chamada ao motoboy fica liberada independentemente do status de pagamento. quando for usar em producao real, exigir pagamento confirmado antes de chamar o motoboy.
        # Em modo de teste atual, a chamada ao motoboy fica liberada independentemente do status de pagamento.
        if data.get("call_courier") and not data.get("courier_accepted"):
            raw_cid = data.get("courier_id")
            if raw_cid in (None, "", 0, "0", "none"):
                return jsonify({"error": "Selecione um entregador antes de chamar."}), 400
            try:
                cid_int = int(raw_cid)
            except Exception:
                return jsonify({"error": "Entregador inválido."}), 400
            cr = conn.execute("SELECT * FROM couriers WHERE id = ?", (cid_int,)).fetchone()
            if not cr:
                return jsonify({"error": "Entregador não encontrado."}), 404
            req_veh = _order_vehicle_required(order)
            c_veh = _courier_vehicle_kind(cr)
            if req_veh == "carro" and c_veh and c_veh != "carro":
                return jsonify({"error": "Este pedido exige veículo Carro/Utilitário e o entregador selecionado está cadastrado como Moto."}), 400
            conn.execute(
                "UPDATE orders SET courier_id = ?, status = 'Chamando', offer_expires_at = '' WHERE id = ?",
                (cid_int, order_id),
            )
        elif "courier_id" in data and not data.get("courier_accepted"):
            raw_cid = data.get("courier_id")
            if raw_cid in (None, "", 0, "0", "none"):
                conn.execute(
                    "UPDATE orders SET courier_id = NULL, status = 'Aguardando entregador' WHERE id = ?",
                    (order_id,),
                )
            else:
                try:
                    cid_int = int(raw_cid)
                except Exception:
                    return jsonify({"error": "Entregador inválido."}), 400
                cr = conn.execute("SELECT id FROM couriers WHERE id = ?", (cid_int,)).fetchone()
                if not cr:
                    return jsonify({"error": "Entregador não encontrado."}), 404
                next_st = str(data.get("status") or order["status"]).strip()
                conn.execute(
                    "UPDATE orders SET courier_id = ?, status = ?, offer_expires_at = '' WHERE id = ?",
                    (cid_int, next_st, order_id),
                )

        if data.get("courier_accepted"):
            accepted_cid = order["courier_id"] if order["courier_id"] else default_courier_id
            req_veh = _order_vehicle_required(order)
            if accepted_cid and req_veh == "carro":
                cr_acc = conn.execute("SELECT * FROM couriers WHERE id = ?", (accepted_cid,)).fetchone()
                c_veh_acc = _courier_vehicle_kind(cr_acc)
                if c_veh_acc and c_veh_acc != "carro":
                    return jsonify({"error": "Este pedido exige veículo Carro/Utilitário e não pode ser aceito por entregador de Moto."}), 400
            conn.execute(
                """
                UPDATE orders
                SET courier_id = ?, status = 'Aceito pelo entregador', offer_expires_at = ''
                WHERE id = ?
                """,
                (accepted_cid, order_id),
            )
        elif data.get("decline"):
            conn.execute(
                "UPDATE orders SET courier_id = NULL, status = 'Aguardando entregador', offer_expires_at = '' WHERE id = ?",
                (order_id,),
            )
        elif data.get("occurrence_reason") or str(data.get("status") or "").strip() in ("Devolvido", "Retorno", "Ocorrência"):
            reason = str(data.get("occurrence_reason") or data.get("status") or "Retorno").strip()
            note = str(data.get("occurrence_note") or "").strip()
            action = str(data.get("occurrence_action") or "Retornado à loja").strip()
            release_courier = bool(data.get("release_courier", True))
            final_status = str(data.get("status") or "Retorno / Ocorrência").strip()
            new_cid = None if release_courier else order["courier_id"]
            now_iso = _now_utc().isoformat()
            conn.execute(
                """
                UPDATE orders
                SET status = ?, courier_id = ?, offer_expires_at = '',
                    occurrence_reason = ?, occurrence_note = ?, occurrence_action = ?, occurrence_at = ?
                WHERE id = ?
                """,
                (final_status, new_cid, reason, note, action, now_iso, order_id),
            )
        elif "status" in data:
            new_status = str(data["status"]).strip()
            if new_status == "Em preparo":
                expires_at = (_now_utc() + timedelta(seconds=35)).isoformat()
                offer_key = uuid.uuid4().hex[:8]
                conn.execute(
                    """
                    UPDATE orders
                    SET status = 'Aguardando entregador', offer_key = ?, offer_expires_at = ?
                    WHERE id = ?
                    """,
                    (offer_key, expires_at, order_id),
                )
            elif new_status == "Entregue":
                force_close = bool(data.get("force_close"))
                provided_code = str(data.get("delivery_code") or "").strip()
                if not force_close and provided_code and provided_code != str(order["delivery_code"] or "").strip():
                    return jsonify({"error": "Código de 4 dígitos incorreto."}), 400
                close_note = str(data.get("occurrence_note") or "").strip()
                if force_close and not close_note:
                    close_note = "Corrida encerrada manualmente pela loja."
                conn.execute(
                    """
                    UPDATE orders
                    SET status = 'Entregue',
                        payment_status = 'Pago',
                        offer_expires_at = '',
                        occurrence_note = CASE WHEN ? != '' THEN ? ELSE occurrence_note END
                    WHERE id = ?
                    """,
                    (close_note, close_note, order_id),
                )
            else:
                conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))

    with conn:
        _sync_order_ledger(conn, order_id)
    updated = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify(serialize_order(conn, updated))




@app.get("/api/financial/summary")
@login_required(["admin"])
def api_financial_summary():
    conn = get_db()
    rows = conn.execute("SELECT * FROM order_financial_ledger ORDER BY id DESC").fetchall()
    gross_total = 0.0
    platform_total = 0.0
    store_available = 0.0
    courier_available = 0.0
    pending_total = 0.0
    refunded_total = 0.0

    for r in rows:
        st = str(r["entry_status"] or "PENDENTE").upper()
        g = float(r["items_gross"] or 0.0) + float(r["delivery_gross"] or 0.0)
        pf = float(r["platform_fee"] or 0.0)
        sn = float(r["store_net_amount"] or 0.0)
        cn = float(r["courier_net_amount"] or 0.0)
        if st == "ESTORNADO":
            refunded_total += g
            continue
        gross_total += g
        platform_total += pf
        if st == "PENDENTE":
            pending_total += (sn + cn)
        elif st == "DISPONIVEL":
            store_available += sn
            courier_available += cn

    return jsonify(
        {
            "entries_count": len(rows),
            "gross_total": round(gross_total, 2),
            "platform_fee_total": round(platform_total, 2),
            "store_available_payout": round(store_available, 2),
            "courier_available_payout": round(courier_available, 2),
            "pending_release_total": round(pending_total, 2),
            "refunded_total": round(refunded_total, 2),
        }
    )


@app.get("/api/financial/payouts")
@login_required(["admin"])
def api_financial_payouts():
    conn = get_db()
    store_rows = conn.execute(
        """
        SELECT l.establishment_id AS id,
               COALESCE(e.store_name, 'Estabelecimento #' || l.establishment_id) AS name,
               COUNT(*) AS orders_count,
               COALESCE(SUM(l.store_net_amount), 0.0) AS available_amount
        FROM order_financial_ledger l
        LEFT JOIN establishments e ON e.id = l.establishment_id
        WHERE UPPER(l.entry_status) = 'DISPONIVEL'
        GROUP BY l.establishment_id
        HAVING available_amount > 0
        ORDER BY available_amount DESC
        """
    ).fetchall()

    courier_rows = conn.execute(
        """
        SELECT l.courier_id AS id,
               COALESCE(c.full_name, 'Entregador #' || l.courier_id) AS name,
               COUNT(*) AS orders_count,
               COALESCE(SUM(l.courier_net_amount), 0.0) AS available_amount
        FROM order_financial_ledger l
        LEFT JOIN couriers c ON c.id = l.courier_id
        WHERE l.courier_id IS NOT NULL AND UPPER(l.entry_status) = 'DISPONIVEL'
        GROUP BY l.courier_id
        HAVING available_amount > 0
        ORDER BY available_amount DESC
        """
    ).fetchall()

    return jsonify(
        {
            "stores": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "orders_count": int(r["orders_count"] or 0),
                    "available_amount": round(float(r["available_amount"] or 0.0), 2),
                }
                for r in store_rows
            ],
            "couriers": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "orders_count": int(r["orders_count"] or 0),
                    "available_amount": round(float(r["available_amount"] or 0.0), 2),
                }
                for r in courier_rows
            ],
        }
    )


@app.post("/api/financial/payouts/settle")
@login_required(["admin"])
def api_financial_settle_payout():
    data = request.get_json(silent=True) or {}
    target_type = str(data.get("target_type") or "").strip().lower()
    raw_id = data.get("target_id")
    payout_ref = str(data.get("payout_ref") or "").strip()

    if target_type not in ("store", "courier"):
        return jsonify({"error": "Informe target_type como 'store' ou 'courier'."}), 400
    try:
        target_id = int(raw_id)
    except Exception:
        return jsonify({"error": "ID de destino inválido."}), 400

    now_iso = _now_utc().isoformat()
    ref_val = payout_ref or f"LOTE-{now_iso[:10].replace('-', '')}-{target_type[:1].upper()}{target_id}"

    conn = get_db()
    with conn:
        if target_type == "store":
            cur = conn.execute(
                """
                UPDATE order_financial_ledger
                SET entry_status = 'REPASSADO', payout_ref = ?, paid_at = ?, updated_at = ?
                WHERE establishment_id = ? AND UPPER(entry_status) = 'DISPONIVEL'
                """,
                (ref_val, now_iso, now_iso, target_id),
            )
        else:
            cur = conn.execute(
                """
                UPDATE order_financial_ledger
                SET entry_status = 'REPASSADO', payout_ref = ?, paid_at = ?, updated_at = ?
                WHERE courier_id = ? AND UPPER(entry_status) = 'DISPONIVEL'
                """,
                (ref_val, now_iso, now_iso, target_id),
            )

    return jsonify(
        {
            "ok": True,
            "target_type": target_type,
            "target_id": target_id,
            "settled_entries": int(cur.rowcount or 0),
            "payout_ref": ref_val,
            "paid_at": now_iso,
        }
    )

@app.get("/api/orders/<int:order_id>/messages")
@login_required(["motoboy", "loja", "admin"])
def api_get_order_messages(order_id):
    conn = get_db()
    order = conn.execute("SELECT id FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"error": "Pedido não encontrado."}), 404
    rows = conn.execute(
        "SELECT * FROM order_messages WHERE order_id = ? ORDER BY id ASC",
        (order_id,),
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/orders/<int:order_id>/messages")
@login_required(["motoboy", "loja", "admin"])
def api_post_order_message(order_id):
    data = request.get_json(silent=True) or {}
    text = str(data.get("message") or "").strip()
    if not text:
        return jsonify({"error": "Escreva uma mensagem."}), 400

    conn = get_db()
    order = conn.execute("SELECT id FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        return jsonify({"error": "Pedido não encontrado."}), 404

    sender_role = session.get("role") or "loja"
    sender_name = str(data.get("sender_name") or "").strip()
    if not sender_name:
        if sender_role == "motoboy":
            sender_name = "Entregador"
        elif sender_role == "loja":
            sender_name = "Loja"
        else:
            sender_name = "Central"

    with conn:
        cur = conn.execute(
            """
            INSERT INTO order_messages (order_id, sender_role, sender_name, message)
            VALUES (?, ?, ?, ?)
            """,
            (order_id, sender_role, sender_name, text[:600]),
        )
        row = conn.execute("SELECT * FROM order_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201


init_db()


# --- SEGURANCA, BIOMETRIA 3D E ACESSO EXCLUSIVO DA CENTRAL ---
import json as _json_seg
from datetime import datetime as _dt_seg

def _garantir_tabela_seguranca_cadastro():
    # Tenta usar funcao de conexao existente do app.py se houver
    for fn_name in ("get_db", "get_connection", "conectar_db", "db_conn"):
        fn = globals().get(fn_name)
        if callable(fn):
            try:
                conn = fn()
                cur = conn.cursor()
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cadastro_seguranca_3d (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        perfil VARCHAR(30),
                        usuario_ref VARCHAR(160),
                        cpf VARCHAR(20),
                        aceite_termo INTEGER DEFAULT 1,
                        biometria_3d_json TEXT,
                        criado_em VARCHAR(40)
                    )
                """)
                conn.commit()
                return conn
            except Exception:
                pass
    import sqlite3
    db_file = root / "rotasabor.db"
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cadastro_seguranca_3d (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            perfil VARCHAR(30),
            usuario_ref VARCHAR(160),
            cpf VARCHAR(20),
            aceite_termo INTEGER DEFAULT 1,
            biometria_3d_json TEXT,
            criado_em VARCHAR(40)
        )
    """)
    conn.commit()
    return conn


def _usuario_eh_central():
    try:
        from flask import session, request
        if session.get("central_autenticado") is True or session.get("is_central") is True:
            return True
        role = str(session.get("perfil") or session.get("role") or session.get("tipo") or "").strip().lower()
        if role in ("central", "admin", "administrador") and session.get("usuario_id"):
            return True
        chave_header = (request.headers.get("X-Central-Key") or "").strip()
        chave_env = (_os_sec.environ.get("ROTA_CENTRAL_KEY") or "").strip()
        if chave_header and chave_env and _hmac_sec.compare_digest(chave_header, chave_env):
            return True
    except Exception:
        pass
    return False


@app.post("/api/seguranca/cadastro-3d")
def api_salvar_cadastro_3d():
    from flask import request, jsonify
    data = request.get_json(silent=True) or request.form.to_dict() or {}
    perfil = str(data.get("perfil") or "cliente").strip().lower()
    usuario_ref = str(data.get("usuario_ref") or data.get("email") or data.get("telefone") or data.get("nome") or "").strip()
    cpf = str(data.get("rs_cpf") or data.get("cpf") or "").strip()
    aceite = 1 if str(data.get("rs_aceite_termo") or data.get("aceite_termo") or "0") in ("1", "true", "True", "on") else 0
    biometria_raw = data.get("rs_biometria_3d") or data.get("biometria_3d")
    if not isinstance(biometria_raw, str):
        biometria_raw = _json_seg.dumps(biometria_raw or {})

    if not cpf or not aceite or not biometria_raw or biometria_raw == "{}":
        return jsonify({"ok": False, "erro": "cpf, leitura facial 3d e aceite do termo sao obrigatorios."}), 400

    conn = _garantir_tabela_seguranca_cadastro()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO cadastro_seguranca_3d (perfil, usuario_ref, cpf, aceite_termo, biometria_3d_json, criado_em)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (perfil, usuario_ref, cpf, aceite, _criptografar_biometria(biometria_raw), _dt_seg.utcnow().isoformat() + "Z")
    )
    conn.commit()
    return jsonify({"ok": True})


@app.get("/api/central/biometrias-3d")
def api_listar_biometrias_central():
    from flask import jsonify, request
    if not _usuario_eh_central():
        return jsonify({"ok": False, "erro": "acesso restrito exclusivamente ao aplicativo da central."}), 403

    perfil_filtro = str(request.args.get("perfil") or "").strip().lower()
    conn = _garantir_tabela_seguranca_cadastro()
    cur = conn.cursor()
    if perfil_filtro in ("cliente", "entregador", "loja"):
        cur.execute(
            "SELECT id, perfil, usuario_ref, cpf, aceite_termo, biometria_3d_json, criado_em FROM cadastro_seguranca_3d WHERE perfil = ? ORDER BY id DESC",
            (perfil_filtro,)
        )
    else:
        cur.execute(
            "SELECT id, perfil, usuario_ref, cpf, aceite_termo, biometria_3d_json, criado_em FROM cadastro_seguranca_3d ORDER BY id DESC"
        )
    rows = cur.fetchall()
    itens = []
    for r in rows:
        try:
            bio_obj = _json_seg.loads(_descriptografar_biometria(r[5])) if r[5] else {}
        except Exception:
            bio_obj = {}
        itens.append({
            "id": r[0],
            "perfil": r[1],
            "usuario_ref": r[2],
            "cpf": r[3],
            "aceite_termo": bool(r[4]),
            "biometria_3d": bio_obj,
            "criado_em": r[6]
        })
    return jsonify({"ok": True, "registros": itens})



# --- BLINDAGEM DE SEGURANCA CONTRA INVASOES E VAZAMENTOS ---
import os as _os_sec
import base64 as _b64_sec
import hashlib as _hash_sec
import hmac as _hmac_sec
import time as _time_sec
from collections import defaultdict as _dd_sec

try:
    from cryptography.fernet import Fernet as _Fernet_sec
except Exception:
    _Fernet_sec = None

if not app.secret_key or app.secret_key == "dev":
    _env_secret = _os_sec.environ.get("ROTA_SECRET_KEY") or _os_sec.environ.get("SECRET_KEY")
    if _env_secret:
        app.secret_key = _env_secret
    else:
        app.secret_key = _hash_sec.sha256(str(root).encode("utf-8")).hexdigest()

app.config.setdefault("MAX_CONTENT_LENGTH", 8 * 1024 * 1024)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if (_os_sec.environ.get("RENDER") or _os_sec.environ.get("FLASK_ENV") == "production"):
    app.config["SESSION_COOKIE_SECURE"] = True

_RATE_BUCKETS = _dd_sec(list)

def _rate_limit_ok(chave: str, limite: int = 20, janela_seg: int = 60) -> bool:
    agora = _time_sec.time()
    bucket = [t for t in _RATE_BUCKETS[chave] if agora - t < janela_seg]
    if len(bucket) >= limite:
        _RATE_BUCKETS[chave] = bucket
        return False
    bucket.append(agora)
    _RATE_BUCKETS[chave] = bucket
    return True

def _obter_fernet():
    if _Fernet_sec is None:
        return None
    raw_key = (_os_sec.environ.get("ROTA_BIOMETRIA_KEY") or "").strip()
    if not raw_key:
        # Deriva chave deterministica a partir da secret_key se ROTA_BIOMETRIA_KEY nao estiver setada
        digest = _hash_sec.sha256((str(app.secret_key) + "::rotasabor-3d").encode("utf-8")).digest()
        fernet_key = _b64_sec.urlsafe_b64encode(digest)
    else:
        try:
            _Fernet_sec(raw_key.encode("utf-8"))
            fernet_key = raw_key.encode("utf-8")
        except Exception:
            digest = _hash_sec.sha256(raw_key.encode("utf-8")).digest()
            fernet_key = _b64_sec.urlsafe_b64encode(digest)
    return _Fernet_sec(fernet_key)

def _criptografar_biometria(texto_json: str) -> str:
    f = _obter_fernet()
    if not f or not texto_json:
        return texto_json
    if texto_json.startswith("enc::"):
        return texto_json
    token = f.encrypt(texto_json.encode("utf-8")).decode("utf-8")
    return "enc::" + token

def _descriptografar_biometria(valor_armazenado: str) -> str:
    if not valor_armazenado:
        return "{}"
    if not valor_armazenado.startswith("enc::"):
        return valor_armazenado
    f = _obter_fernet()
    if not f:
        return "{}"
    try:
        token = valor_armazenado[5:].encode("utf-8")
        return f.decrypt(token).decode("utf-8")
    except Exception:
        return "{}"

def _usuario_eh_central():
    try:
        from flask import session, request
        # Exige autenticacao real da Central via sessao ou chave administrativa dedicada
        if session.get("central_autenticado") is True or session.get("is_central") is True:
            return True
        role = str(session.get("perfil") or session.get("role") or session.get("tipo") or "").strip().lower()
        if role in ("central", "admin", "administrador") and session.get("usuario_id"):
            return True
        chave_header = (request.headers.get("X-Central-Key") or "").strip()
        chave_env = (_os_sec.environ.get("ROTA_CENTRAL_KEY") or "").strip()
        if chave_header and chave_env and _hmac_sec.compare_digest(chave_header, chave_env):
            return True
    except Exception:
        pass
    return False

@app.after_request
def _aplicar_headers_seguranca(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=(self)")
    if resp.mimetype == "application/json" and "/api/central/" in (getattr(resp, "headers", {}) and ""):
        resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)