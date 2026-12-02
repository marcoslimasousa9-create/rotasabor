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
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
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

        # Conta Central inicial
        conn.execute(
            """
            INSERT OR IGNORE INTO users (role, username, phone, password_hash, full_name)
            VALUES ('admin', ?, '00000000000', ?, 'Marcos Roberto Lima Sousa')
            """,
            (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)),
        )

        # Conta Loja inicial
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

        # Conta Motoboy inicial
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
            conn.execute(
                """
                INSERT INTO products (establishment_id, name, description, price, promo_price, max_addons, addons_json, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (st_id, "X-Sabor Especial", "Hambúrguer artesanal com queijo e molho da casa", 24.0, 18.9, 3, default_addons),
            )
            conn.execute(
                """
                INSERT INTO products (establishment_id, name, description, price, promo_price, max_addons, addons_json, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (st_id, "Marmita Executiva", "Arroz, feijão, carne grelhada e salada", 22.0, None, 2, default_addons),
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
                return redirect(_role_home(urole))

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


def serialize_order(conn, row):
    st = conn.execute(
        "SELECT store_name, default_delivery_fee FROM establishments WHERE id = ?",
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
        "courier_id": row["courier_id"],
        "courier_name": courier_name,
        "courier_phone": courier_phone,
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


# ---------- Rotas dos 4 Aplicativos e Seus Portais Exclusivos ----------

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
@login_required(["motoboy", "admin"])
def page_motoboy():
    return render_template("app_motoboy.html")


@app.get("/cliente")
def page_cliente():
    return render_template("app_cliente.html")


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(os.path.join(app.root_path, "static"), "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


# ---------- Autenticação e Cadastro por Perfil ----------

@app.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    raw_identifier = str(data.get("username") or data.get("phone") or data.get("user") or "").strip()
    password = str(data.get("password") or "")
    requested_role = str(data.get("role") or "").strip().lower()

    if raw_identifier.lower() == DEFAULT_USERNAME.lower() and password == DEFAULT_PASSWORD:
        if requested_role == "motoboy":
            session["user_id"] = 0
            session["role"] = "motoboy"
            return jsonify({"ok": True, "role": "motoboy", "redirect": "/motoboy"})
        if requested_role == "loja":
            session["user_id"] = 0
            session["role"] = "loja"
            return jsonify({"ok": True, "role": "loja", "redirect": "/loja"})
        session["user_id"] = 0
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
        session["user_id"] = user["id"]
        session["role"] = user["role"]
        return jsonify({"ok": True, "role": user["role"], "redirect": _role_home(user["role"])})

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

        if db_role == "loja":
            store_title = extra_name or full_name
            conn.execute(
                """
                INSERT INTO establishments (owner_user_id, store_name, category, estimated_time, default_delivery_fee, is_open)
                VALUES (?, ?, 'Lanches e Refeições', '15-25 min', 6.0, 1)
                """,
                (user_id, store_title),
            )
        elif db_role == "motoboy":
            conn.execute(
                """
                INSERT INTO couriers (user_id, full_name, phone, vehicle, status)
                VALUES (?, ?, ?, ?, 'Offline')
                """,
                (user_id, full_name, phone_digits, vehicle),
            )

    session["user_id"] = user_id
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


# ---------- Estabelecimentos e Produtos ----------

@app.get("/api/establishments")
def api_establishments():
    conn = get_db()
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
    try:
        fee = max(0.0, round(float(data.get("default_delivery_fee", st["default_delivery_fee"]) or 0.0), 2))
    except Exception:
        fee = float(st["default_delivery_fee"] or 0.0)

    with conn:
        conn.execute(
            """
            UPDATE establishments
            SET store_name = ?, category = ?, estimated_time = ?, default_delivery_fee = ?
            WHERE id = ?
            """,
            (store_name, category, est_time, fee, st["id"]),
        )
    updated = conn.execute("SELECT * FROM establishments WHERE id = ?", (st["id"],)).fetchone()
    return jsonify(dict(updated))


@app.get("/api/products")
def api_products():
    conn = get_db()
    if session.get("role") in ("admin", "loja"):
        rows = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
        return jsonify([serialize_product(r) for r in rows])
    rows = conn.execute("SELECT * FROM products WHERE is_active = 1 ORDER BY id DESC").fetchall()
    return jsonify([serialize_product(r) for r in rows])


@app.post("/api/products")
@login_required(["loja", "admin"])
def api_create_product():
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

    conn = get_db()
    st = conn.execute("SELECT id FROM establishments LIMIT 1").fetchone()
    if not st:
        return jsonify({"error": "Estabelecimento não encontrado."}), 404

    with conn:
        cur = conn.execute(
            """
            INSERT INTO products (establishment_id, name, description, image_url, price, promo_price, max_addons, addons_json, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (st["id"], name, description, image_url, price, promo, max_addons, addons_json, is_active),
        )
        row = conn.execute("SELECT * FROM products WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(serialize_product(row)), 201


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


# ---------- Entregadores ----------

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


# ---------- Pedidos, Baixa/Ocorrências e Chat Loja <-> Entregador ----------

@app.post("/api/orders")
def api_create_order():
    data = request.get_json(silent=True) or {}
    client_name = str(data.get("client_name") or "").strip()
    client_phone = str(data.get("client_phone") or "").strip()
    client_address = str(data.get("client_address") or "").strip()
    payment_method = str(data.get("payment_method") or "Pix").strip()
    items = data.get("items") or []

    if not client_name or not client_phone or not client_address:
        return jsonify({"error": "Preencha nome, celular e endereço de entrega."}), 400
    if not isinstance(items, list) or not items:
        return jsonify({"error": "Adicione pelo menos um item ao pedido."}), 400

    conn = get_db()
    subtotal = 0.0
    store_id = None

    for raw_item in items:
        if not isinstance(raw_item, dict):
            continue
        pid = raw_item.get("id")
        try:
            qty = max(1, int(raw_item.get("qty") or 1))
        except Exception:
            qty = 1
        prod = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
        if not prod:
            return jsonify({"error": "Um dos itens selecionados não existe mais."}), 400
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
        cur = conn.execute(
            """
            INSERT INTO orders (
                order_code, tracking_token, delivery_code, establishment_id,
                client_name, client_phone, client_address, payment_method, payment_status,
                items_total, delivery_fee, courier_net_earning, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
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
            ),
        )
        order_id = cur.lastrowid

    resp = {
        "id": order_id,
        "order_code": order_code,
        "tracking_token": tracking_token,
        "delivery_code": delivery_code,
        "total": total,
    }
    if payment_method == "Pix":
        resp["pix"] = {
            "amount": total,
            "qr_code": f"00020101021226840014br.gov.bcb.pix2562rotasabor.local/{order_code}/5204000053039865802BR5910ROTASABOR6009CATANDUVA62070503***6304",
        }
    return jsonify(resp), 201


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
    rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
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
        # Vínculo / atribuição / liberação de entregador pela loja ou central
        if "courier_id" in data and not data.get("courier_accepted"):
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
                next_st = str(data.get("status") or ("Aceito pelo entregador" if order["status"] in ("Novo", "Em preparo", "Aguardando entregador") else order["status"])).strip()
                conn.execute(
                    "UPDATE orders SET courier_id = ?, status = ?, offer_expires_at = '' WHERE id = ?",
                    (cid_int, next_st, order_id),
                )

        if data.get("courier_accepted"):
            conn.execute(
                """
                UPDATE orders
                SET courier_id = ?, status = 'Aceito pelo entregador', offer_expires_at = ''
                WHERE id = ?
                """,
                (default_courier_id, order_id),
            )
        elif data.get("decline"):
            conn.execute("UPDATE orders SET offer_expires_at = '' WHERE id = ?", (order_id,))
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
                provided_code = str(data.get("delivery_code") or "").strip()
                if provided_code and provided_code != str(order["delivery_code"] or "").strip():
                    return jsonify({"error": "Código de 4 dígitos incorreto."}), 400
                conn.execute(
                    "UPDATE orders SET status = 'Entregue', payment_status = 'Pago' WHERE id = ?",
                    (order_id,),
                )
            else:
                conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))

    updated = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify(serialize_order(conn, updated))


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

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
```[cite: 8]

### 2. `templates/loja.html` (completo)

```html
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#0096ff" />
  <link rel="manifest" href="/static/manifest-loja.json" />
  <title>RotaSabor — Loja</title>
  <style>
    :root {
      --bg: #0f141c;
      --card: #171f2b;
      --card-elev: #1e2838;
      --border: #2a3648;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --green: #16a34a;
      --blue: #0096ff;
      --red: #dc2626;
      --amber: #d97706;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background: var(--bg); color: var(--text); min-height: 100vh; padding: 18px 16px 48px; }
    .container { max-width: 1040px; margin: 0 auto; }
    .topbar {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; padding: 14px 18px; margin-bottom: 18px;
    }
    .topbar h1 { font-size: 20px; }
    .topbar p { font-size: 13px; color: var(--muted); margin-top: 2px; }
    .actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .btn {
      padding: 8px 13px; border-radius: 9px; border: 1px solid var(--border);
      background: var(--card-elev); color: var(--text); font-size: 12.5px; font-weight: 700; cursor: pointer;
    }
    .btn-primary { background: var(--blue); border-color: var(--blue); color: #fff; }
    .btn-green { background: var(--green); border-color: var(--green); color: #fff; }
    .btn-danger { background: var(--red); border-color: var(--red); color: #fff; }
    .btn-amber { background: var(--amber); border-color: var(--amber); color: #fff; }
    .panel {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; padding: 16px; margin-bottom: 18px;
    }
    .panel h2 { font-size: 16px; margin-bottom: 12px; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
    .field { margin-bottom: 12px; }
    label { display: block; font-size: 13px; color: #cbd5e1; margin-bottom: 5px; }
    input, select, textarea {
      width: 100%; padding: 10px 12px; border-radius: 9px;
      border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 14px;
    }
    .item-row {
      background: var(--card-elev); border: 1px solid var(--border);
      border-radius: 12px; padding: 14px; margin-bottom: 12px;
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 12px;
    }
    .item-row:last-child { margin-bottom: 0; }
    .prod-thumb {
      width: 64px; height: 64px; border-radius: 10px; object-fit: cover;
      background: var(--bg); border: 1px solid var(--border); flex-shrink: 0;
    }
    .muted { color: var(--muted); font-size: 13px; margin-top: 3px; }
    .badge {
      padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
      background: rgba(0, 150, 255, 0.2); color: #7dd3fc;
    }
    .badge-warn {
      background: rgba(217, 119, 6, 0.22); color: #fcd34d;
    }
    .link-meta {
      margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border);
      font-size: 12.5px; color: #cbd5e1; display: flex; flex-wrap: wrap; gap: 12px;
    }
    .courier-select {
      padding: 7px 10px; border-radius: 8px; font-size: 12.5px;
      background: var(--bg); color: var(--text); border: 1px solid var(--border); width: auto;
    }
    .modal-backdrop {
      position: fixed; inset: 0; background: rgba(0, 0, 0, 0.72);
      z-index: 50; display: none; align-items: center; justify-content: center; padding: 14px;
    }
    .modal-backdrop.open { display: flex; }
    .modal-card {
      width: 100%; max-width: 520px; max-height: 86vh; overflow-y: auto;
      background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px;
    }
    .modal-head {
      display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;
    }
    .close-x {
      background: transparent; border: none; color: var(--muted); font-size: 22px; cursor: pointer;
    }
    .chat-box {
      background: var(--bg); border: 1px solid var(--border); border-radius: 10px;
      padding: 10px; max-height: 260px; overflow-y: auto; margin-bottom: 12px;
      display: flex; flex-direction: column; gap: 8px;
    }
    .chat-msg {
      background: var(--card-elev); border: 1px solid var(--border);
      border-radius: 9px; padding: 8px 10px; font-size: 13px;
    }
    .chat-msg small { display: block; color: var(--muted); font-size: 11px; margin-bottom: 3px; }
  </style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <div>
        <h1>RotaSabor — Painel da Loja</h1>
        <p id="storeSubtitle">Gerencie seu cardápio, taxa de entrega, vínculos e pedidos.</p>
      </div>
      <div class="actions">
        <button class="btn btn-primary" type="button" id="refreshBtn">Atualizar</button>
        <button class="btn btn-danger" type="button" id="logoutBtn">Sair</button>
      </div>
    </header>

    <section class="panel">
      <h2>Dados do estabelecimento</h2>
      <form id="storeForm">
        <div class="grid-2">
          <div class="field">
            <label for="storeName">Nome da loja</label>
            <input id="storeName" type="text" required />
          </div>
          <div class="field">
            <label for="storeCategory">Categoria</label>
            <input id="storeCategory" type="text" placeholder="Ex.: Lanches, Marmitas, Pizzas" />
          </div>
          <div class="field">
            <label for="storeTime">Tempo estimado</label>
            <input id="storeTime" type="text" placeholder="20-30 min" />
          </div>
          <div class="field">
            <label for="storeFee">Taxa de entrega (R$)</label>
            <input id="storeFee" type="number" step="0.5" min="0" />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">Salvar dados da loja</button>
      </form>
    </section>

    <section class="panel">
      <h2>Novo item no cardápio</h2>
      <form id="productForm">
        <div class="grid-2">
          <div class="field">
            <label for="prodName">Nome do item</label>
            <input id="prodName" type="text" required placeholder="Ex.: X-Bacon" />
          </div>
          <div class="field">
            <label for="prodPrice">Preço normal (R$)</label>
            <input id="prodPrice" type="number" step="0.5" min="0" required />
          </div>
          <div class="field">
            <label for="prodPromo">Preço promocional (opcional)</label>
            <input id="prodPromo" type="number" step="0.5" min="0" />
          </div>
          <div class="field">
            <label for="prodMaxAddons">Máximo de adicionais (0 a 10)</label>
            <input id="prodMaxAddons" type="number" min="0" max="10" value="3" />
          </div>
        </div>
        <div class="grid-2">
          <div class="field">
            <label for="prodImage">Foto do produto (URL da imagem)</label>
            <input id="prodImage" type="url" placeholder="https://exemplo.com/imagem.jpg" />
          </div>
          <div class="field">
            <label for="prodDesc">Descrição</label>
            <input id="prodDesc" type="text" placeholder="Ingredientes ou detalhes" />
          </div>
        </div>
        <div class="field">
          <label for="prodAddonsText">Adicionais / Complementos (um por linha: Nome | Valor extra — ex.: Bacon | 4.00)</label>
          <textarea id="prodAddonsText" rows="3" placeholder="Cobertura extra | 0
Calda especial | 0
Porção extra | 4.00"></textarea>
        </div>
        <button class="btn btn-green" type="submit">Adicionar item</button>
      </form>
      <div id="productsBox" style="margin-top:16px;" class="muted">Carregando cardápio...</div>
    </section>

    <section class="panel">
      <h2>Pedidos, vínculo Loja ↔ Entregador ↔ Cliente e ocorrências</h2>
      <div id="ordersBox" class="muted">Carregando pedidos...</div>
    </section>
  </div>

  <!-- Modal Baixa / Ocorrência -->
  <div class="modal-backdrop" id="occurrenceModal">
    <div class="modal-card">
      <div class="modal-head">
        <h3 id="occTitle">Baixa / Ocorrência do pedido</h3>
        <button class="close-x" type="button" id="closeOccBtn">×</button>
      </div>
      <form id="occurrenceForm">
        <div class="field">
          <label for="occReason">Motivo da ocorrência</label>
          <select id="occReason">
            <option value="Retorno">Retorno</option>
            <option value="Cliente ausente">Cliente ausente</option>
            <option value="Endereço não encontrado">Endereço não encontrado</option>
            <option value="Recusado pelo cliente">Recusado pelo cliente</option>
            <option value="Problema no item">Problema no item</option>
            <option value="Outro">Outro</option>
          </select>
        </div>
        <div class="field">
          <label for="occAction">Destino / Resolução</label>
          <select id="occAction">
            <option value="Retornado à loja">Retornado à loja</option>
            <option value="Aguardando novo envio">Aguardando novo envio</option>
            <option value="Pedido cancelado">Pedido cancelado</option>
          </select>
        </div>
        <div class="field">
          <label for="occNote">Observação</label>
          <textarea id="occNote" rows="2" placeholder="Ex.: entregador retornou pedido no balcão..."></textarea>
        </div>
        <div class="field">
          <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
            <input id="occReleaseCourier" type="checkbox" checked style="width:auto;" />
            <span>Liberar vínculo do entregador neste pedido</span>
          </label>
        </div>
        <div class="actions">
          <button class="btn btn-amber" type="submit">Registrar baixa / ocorrência</button>
          <button class="btn" type="button" id="cancelOccBtn">Cancelar</button>
        </div>
      </form>
    </div>
  </div>

  <!-- Modal Chat Loja <-> Entregador -->
  <div class="modal-backdrop" id="chatModal">
    <div class="modal-card">
      <div class="modal-head">
        <h3 id="chatTitle">Chat Loja ↔ Entregador</h3>
        <button class="close-x" type="button" id="closeChatBtn">×</button>
      </div>
      <div class="chat-box" id="chatMessages">
        <div class="muted">Carregando mensagens...</div>
      </div>
      <form id="chatForm" style="display:flex;gap:8px;">
        <input id="chatInput" type="text" placeholder="Escreva para o entregador..." required />
        <button class="btn btn-primary" type="submit">Enviar</button>
      </form>
    </div>
  </div>

  <script>
    let couriersCache = [];
    let currentOrderId = null;
    let chatPollTimer = null;

    function fmtBRL(v) {
      return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
    }

    function escapeHtml(str) {
      return String(str || "")
        .replace(/&/g, "&")
        .replace(/</g, "<")
        .replace(/>/g, ">")
        .replace(/"/g, """);
    }

    function parseAddonsTextarea(rawText) {
      const lines = String(rawText || "").split(/\r?\n/);
      const list = [];
      for (const line of lines) {
        const clean = line.trim();
        if (!clean) continue;
        const parts = clean.split("|");
        const name = (parts[0] || "").trim();
        if (!name) continue;
        const rawExtra = parts.length > 1 ? String(parts[1]).replace(",", ".").trim() : "0";
        const parsedExtra = Number(rawExtra);
        const extra = Number.isFinite(parsedExtra) && parsedExtra > 0 ? Math.round(parsedExtra * 100) / 100 : 0;
        list.push({ name, extra });
      }
      return list;
    }

    async function loadStoreData() {
      const prodBox = document.getElementById("productsBox");
      const ordersBox = document.getElementById("ordersBox");

      try {
        const [stRes, prRes, orRes, crRes] = await Promise.all([
          fetch("/api/establishments").catch(() => null),
          fetch("/api/products").catch(() => null),
          fetch("/api/orders").catch(() => null),
          fetch("/api/couriers/list").catch(() => null),
        ]);

        const stores = stRes && stRes.ok ? await stRes.json() : [];
        const products = prRes && prRes.ok ? await prRes.json() : [];
        const orders = orRes && orRes.ok ? await orRes.json() : [];
        couriersCache = crRes && crRes.ok ? await crRes.json() : [];

        if (stores.length) {
          const s = stores[0];
          document.getElementById("storeName").value = s.store_name || "";
          document.getElementById("storeCategory").value = s.category || "";
          document.getElementById("storeTime").value = s.estimated_time || "";
          document.getElementById("storeFee").value = s.default_delivery_fee ?? 0;
          document.getElementById("storeSubtitle").textContent = `${s.store_name} • ${s.estimated_time || "20-30 min"} • Taxa: ${fmtBRL(s.default_delivery_fee)}`;
        }

        if (!products.length) {
          prodBox.innerHTML = '<div class="muted">Nenhum item cadastrado.</div>';
        } else {
          prodBox.innerHTML = products
            .map((p) => {
              const addons = Array.isArray(p.addons) ? p.addons : [];
              const addonsInfo = addons.length
                ? ` • Adicionais (${p.max_addons ?? 3} máx.): ${addons.map((a) => `${a.name} (${a.extra > 0 ? "+" + fmtBRL(a.extra) : "Grátis"})`).join(", ")}`
                : "";
              const thumb = p.image_url
                ? `<img class="prod-thumb" src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" />`
                : `<div class="prod-thumb" style="display:flex;align-items:center;justify-content:center;color:var(--muted);font-size:11px;">Sem foto</div>`;
              return `
                <div class="item-row">
                  <div style="display:flex;gap:12px;align-items:flex-start;flex:1;min-width:240px;">
                    ${thumb}
                    <div>
                      <strong>${escapeHtml(p.name)}</strong>
                      <div class="muted">${escapeHtml(p.description || "")} • Preço: ${fmtBRL(p.effective_price ?? p.price)}${p.promo_price ? ` (De ${fmtBRL(p.price)})` : ""}</div>
                      ${addonsInfo ? `<div class="muted">${escapeHtml(addonsInfo)}</div>` : ""}
                    </div>
                  </div>
                  <div class="actions">
                    <button class="btn" type="button" onclick="toggleProduct(${p.id}, ${p.is_active ? 0 : 1})">${p.is_active ? "Pausar" : "Ativar"}</button>
                    <button class="btn btn-danger" type="button" onclick="deleteProduct(${p.id})">Excluir</button>
                  </div>
                </div>
              `;
            })
            .join("");
        }

        if (!orders.length) {
          ordersBox.innerHTML = '<div class="muted">Nenhum pedido recebido.</div>';
        } else {
          ordersBox.innerHTML = orders
            .map((o) => {
              const total = Number(o.items_total || 0) + Number(o.delivery_fee || 0);
              const canPrep = o.status === "Novo";
              const courierOptions = [
                `<option value="">Sem entregador</option>`,
                ...couriersCache.map(
                  (c) => `<option value="${c.id}" ${Number(o.courier_id) === Number(c.id) ? "selected" : ""}>${escapeHtml(c.full_name)} (${escapeHtml(c.status || "Offline")})</option>`
                ),
              ].join("");

              const occBadge = o.occurrence_reason
                ? `<span class="badge badge-warn">Ocorrência: ${escapeHtml(o.occurrence_reason)}</span>`
                : "";

              const occDetails = o.occurrence_reason
                ? `<div class="muted" style="color:#fcd34d;margin-top:6px;">Motivo: <strong>${escapeHtml(o.occurrence_reason)}</strong>${o.occurrence_action ? " • " + escapeHtml(o.occurrence_action) : ""}${o.occurrence_note ? " — " + escapeHtml(o.occurrence_note) : ""}</div>`
                : "";

              return `
                <div class="item-row">
                  <div style="flex:1;min-width:260px;">
                    <strong>${escapeHtml(o.order_code)} • ${escapeHtml(o.client_name)}</strong>
                    <div class="muted">${escapeHtml(o.client_address)} • Tel: ${escapeHtml(o.client_phone)} • Cód.: <strong>${escapeHtml(o.delivery_code || "")}</strong></div>
                    <div class="muted">Total: ${fmtBRL(total)} • Pagamento: ${escapeHtml(o.payment_method)} (${escapeHtml(o.payment_status)})</div>
                    ${occDetails}
                    <div class="link-meta">
                      <span><strong>Entregador:</strong> ${escapeHtml(o.courier_name || "Não atribuído")}</span>
                      <label style="display:inline-flex;align-items:center;gap:6px;margin:0;font-size:12px;">
                        <span>Vincular:</span>
                        <select class="courier-select" onchange="assignCourier(${o.id}, this.value)">${courierOptions}</select>
                      </label>
                    </div>
                  </div>
                  <div class="actions">
                    <span class="badge">${escapeHtml(o.status)}</span>
                    ${occBadge}
                    ${canPrep ? `<button class="btn btn-green" type="button" onclick="advanceOrder(${o.id}, 'Em preparo')">Preparar e chamar entregador</button>` : ""}
                    <button class="btn btn-primary" type="button" onclick="openChat(${o.id}, '${escapeHtml(o.order_code)}')">Chat (${Number(o.messages_count || 0)})</button>
                    <button class="btn btn-amber" type="button" onclick="openOccurrence(${o.id}, '${escapeHtml(o.order_code)}')">Baixa / Ocorrência</button>
                  </div>
                </div>
              `;
            })
            .join("");
        }
      } catch (err) {
        prodBox.innerHTML = '<div class="muted">Não foi possível carregar o cardápio. Clique em Atualizar.</div>';
        ordersBox.innerHTML = '<div class="muted">Não foi possível carregar os pedidos. Clique em Atualizar.</div>';
      }
    }

    async function assignCourier(orderId, courierIdVal) {
      await fetch(`/api/orders/${orderId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ courier_id: courierIdVal || null }),
      });
      loadStoreData();
    }

    function openOccurrence(orderId, orderCode) {
      currentOrderId = orderId;
      document.getElementById("occTitle").textContent = `Baixa / Ocorrência — ${orderCode}`;
      document.getElementById("occReason").value = "Retorno";
      document.getElementById("occAction").value = "Retornado à loja";
      document.getElementById("occNote").value = "";
      document.getElementById("occReleaseCourier").checked = true;
      document.getElementById("occurrenceModal").classList.add("open");
    }

    function closeOccurrence() {
      currentOrderId = null;
      document.getElementById("occurrenceModal").classList.remove("open");
    }

    document.getElementById("closeOccBtn").addEventListener("click", closeOccurrence);
    document.getElementById("cancelOccBtn").addEventListener("click", closeOccurrence);

    document.getElementById("occurrenceForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentOrderId) return;
      const reason = document.getElementById("occReason").value;
      const action = document.getElementById("occAction").value;
      const note = document.getElementById("occNote").value.trim();
      const release = document.getElementById("occReleaseCourier").checked;

      await fetch(`/api/orders/${currentOrderId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: action === "Pedido cancelado" ? "Cancelado" : "Retorno / Ocorrência",
          occurrence_reason: reason,
          occurrence_action: action,
          occurrence_note: note,
          release_courier: release,
        }),
      });
      closeOccurrence();
      loadStoreData();
    });

    async function fetchChatMessages(orderId) {
      const box = document.getElementById("chatMessages");
      const res = await fetch(`/api/orders/${orderId}/messages`);
      if (!res.ok) return;
      const msgs = await res.json();
      if (!msgs.length) {
        box.innerHTML = '<div class="muted">Nenhuma mensagem neste pedido ainda.</div>';
        return;
      }
      box.innerHTML = msgs
        .map(
          (m) => `
            <div class="chat-msg">
              <small>${escapeHtml(m.sender_name || m.sender_role || "Usuário")} • ${escapeHtml(m.created_at || "")}</small>
              <div>${escapeHtml(m.message || "")}</div>
            </div>
          `
        )
        .join("");
      box.scrollTop = box.scrollHeight;
    }

    function openChat(orderId, orderCode) {
      currentOrderId = orderId;
      document.getElementById("chatTitle").textContent = `Chat Loja ↔ Entregador — ${orderCode}`;
      document.getElementById("chatInput").value = "";
      document.getElementById("chatModal").classList.add("open");
      fetchChatMessages(orderId);
      clearInterval(chatPollTimer);
      chatPollTimer = setInterval(() => {
        if (currentOrderId) fetchChatMessages(currentOrderId);
      }, 4000);
    }

    function closeChat() {
      clearInterval(chatPollTimer);
      currentOrderId = null;
      document.getElementById("chatModal").classList.remove("open");
    }

    document.getElementById("closeChatBtn").addEventListener("click", closeChat);

    document.getElementById("chatForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentOrderId) return;
      const input = document.getElementById("chatInput");
      const text = input.value.trim();
      if (!text) return;
      const res = await fetch(`/api/orders/${currentOrderId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, sender_name: "Loja" }),
      });
      if (res.ok) {
        input.value = "";
        await fetchChatMessages(currentOrderId);
        loadStoreData();
      }
    });

    async function toggleProduct(id, nextActive) {
      await fetch(`/api/products/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: nextActive }),
      });
      loadStoreData();
    }

    async function deleteProduct(id) {
      await fetch(`/api/products/${id}`, { method: "DELETE" });
      loadStoreData();
    }

    async function advanceOrder(id, status) {
      await fetch(`/api/orders/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      loadStoreData();
    }

    document.getElementById("storeForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      await fetch("/api/establishments/me", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          store_name: document.getElementById("storeName").value.trim(),
          category: document.getElementById("storeCategory").value.trim(),
          estimated_time: document.getElementById("storeTime").value.trim(),
          default_delivery_fee: Number(document.getElementById("storeFee").value || 0),
        }),
      });
      loadStoreData();
    });

    document.getElementById("productForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const promoRaw = document.getElementById("prodPromo").value;
      const maxAddonsRaw = Number(document.getElementById("prodMaxAddons").value);
      const maxAddons = Number.isFinite(maxAddonsRaw) ? Math.max(0, Math.min(10, Math.round(maxAddonsRaw))) : 3;
      const addons = parseAddonsTextarea(document.getElementById("prodAddonsText").value);

      await fetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: document.getElementById("prodName").value.trim(),
          price: Number(document.getElementById("prodPrice").value || 0),
          promo_price: promoRaw === "" ? null : Number(promoRaw),
          image_url: document.getElementById("prodImage").value.trim(),
          description: document.getElementById("prodDesc").value.trim(),
          max_addons: maxAddons,
          addons,
        }),
      });
      e.target.reset();
      document.getElementById("prodMaxAddons").value = "3";
      loadStoreData();
    });

    document.getElementById("refreshBtn").addEventListener("click", loadStoreData);
    document.getElementById("logoutBtn").addEventListener("click", async () => {
      const res = await fetch("/api/logout", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      window.location.href = data.redirect || "/loja/entrar";
    });

    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("/sw.js").catch(() => {});
      });
    }

    loadStoreData();
    setInterval(loadStoreData, 8000);
  </script>
</body>
</html>
```[cite: 14]

### 3. `templates/app_cliente.html` (completo)

```html
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>RotaSabor — Pedidos</title>
  <link rel="icon" type="image/svg+xml" href="/static/icon.svg" />
  <link rel="manifest" href="/static/manifest-cliente.json" />
  <meta name="theme-color" content="#16a34a" />
  <style>
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body {
      margin: 0;
      min-height: 100vh;
      background: #f8fafc;
      color: #0f172a;
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      font-size: 15px;
    }
    header {
      position: sticky;
      top: 0;
      z-index: 20;
      background: #ffffff;
      border-bottom: 1px solid #e2e8f0;
      padding: 12px 14px;
    }
    .addr-btn {
      width: 100%;
      background: transparent;
      border: 0;
      padding: 2px 0 8px;
      text-align: left;
      font-size: 14px;
      font-weight: 800;
      color: #0f172a;
      cursor: pointer;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .search-input {
      width: 100%;
      padding: 11px 14px;
      border-radius: 999px;
      border: 1px solid #e2e8f0;
      background: #f1f5f9;
      color: #0f172a;
      font-size: 15px;
      outline: none;
    }
    .filter-chips {
      display: flex;
      gap: 8px;
      overflow-x: auto;
      padding-top: 10px;
      padding-bottom: 2px;
    }
    .chip {
      border: 1px solid #e2e8f0;
      background: #ffffff;
      color: #334155;
      border-radius: 999px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 800;
      cursor: pointer;
      white-space: nowrap;
    }
    .chip.on {
      background: #14532d;
      border-color: #14532d;
      color: #ffffff;
    }
    main {
      max-width: 960px;
      margin: 0 auto;
      padding: 14px 14px calc(136px + env(safe-area-inset-bottom, 22px));
    }
    .banner {
      background: linear-gradient(135deg, #14532d 0%, #16a34a 100%);
      color: #ffffff;
      border-radius: 18px;
      padding: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 14px;
    }
    .banner-tag {
      display: inline-block;
      background: #facc15;
      color: #111827;
      font-size: 11px;
      font-weight: 900;
      padding: 4px 9px;
      border-radius: 999px;
      margin-bottom: 8px;
    }
    .banner h1 { margin: 0 0 6px; font-size: 20px; line-height: 1.15; }
    .banner p { margin: 0; font-size: 13px; opacity: 0.95; max-width: 340px; }
    .banner-badge {
      background: #facc15;
      color: #111827;
      border-radius: 14px;
      padding: 10px 12px;
      text-align: center;
      font-weight: 900;
      flex-shrink: 0;
    }
    .banner-badge small { display: block; font-size: 10px; font-weight: 800; }
    .banner-badge strong { font-size: 16px; }
    .section-title { font-size: 17px; font-weight: 800; margin: 18px 0 10px; }
    .cats {
      display: flex;
      gap: 10px;
      overflow-x: auto;
      padding-bottom: 4px;
    }
    .cat-btn {
      flex: 0 0 90px;
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 14px;
      padding: 10px 8px;
      text-align: center;
      cursor: pointer;
      color: #0f172a;
      font-weight: 700;
      font-size: 13px;
    }
    .cat-btn.on { border-color: #16a34a; background: #f0fdf4; color: #15803d; }
    .cat-emoji { display: block; font-size: 22px; margin-bottom: 4px; }
    .store-card, .prod-card, .order-card, .box-card {
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 16px;
      padding: 14px;
      margin-bottom: 10px;
    }
    .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .muted { color: #64748b; font-size: 13px; }
    .price { font-weight: 900; color: #0f172a; font-size: 16px; }
    .strike { text-decoration: line-through; color: #94a3b8; font-size: 13px; margin-right: 6px; }
    .discount-pill {
      display: inline-block;
      background: #fef08a;
      color: #854d0e;
      font-size: 11px;
      font-weight: 900;
      padding: 2px 8px;
      border-radius: 999px;
      margin-left: 6px;
    }
    .btn {
      border: 1px solid #cbd5e1;
      background: #ffffff;
      color: #0f172a;
      padding: 10px 14px;
      border-radius: 12px;
      font-size: 14px;
      font-weight: 800;
      cursor: pointer;
    }
    .btn-yellow { background: #facc15; border-color: #facc15; color: #111827; }
    .btn-green { background: #16a34a; border-color: #16a34a; color: #ffffff; }
    .btn-sm { padding: 7px 12px; font-size: 13px; border-radius: 10px; }
    .prod-img {
      width: 72px;
      height: 72px;
      border-radius: 12px;
      object-fit: cover;
      background: #f1f5f9;
      flex-shrink: 0;
    }
    .hero-img {
      width: 100%;
      height: 190px;
      object-fit: cover;
      border-radius: 14px;
      background: #f1f5f9;
      margin-bottom: 12px;
    }
    .opt-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding: 10px 0;
      border-top: 1px solid #f1f5f9;
    }
    .opt-btn {
      width: 30px;
      height: 30px;
      border-radius: 999px;
      border: 1px solid #cbd5e1;
      background: #ffffff;
      font-size: 16px;
      font-weight: 900;
      cursor: pointer;
      flex-shrink: 0;
    }
    .opt-btn.on {
      background: #16a34a;
      border-color: #16a34a;
      color: #ffffff;
    }
    .cart-float {
      position: fixed;
      left: 12px;
      right: 12px;
      bottom: calc(74px + env(safe-area-inset-bottom, 22px));
      z-index: 25;
      max-width: 936px;
      margin: 0 auto;
      background: #ffffff;
      border: 1px solid #cbd5e1;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14);
      border-radius: 16px;
      padding: 10px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .modal {
      position: fixed;
      inset: 0;
      z-index: 40;
      background: rgba(15, 23, 42, 0.58);
      display: none;
      align-items: flex-end;
      justify-content: center;
    }
    .modal.open { display: flex; }
    .sheet {
      width: min(100%, 640px);
      max-height: 90vh;
      overflow-y: auto;
      background: #ffffff;
      border-radius: 22px 22px 0 0;
      padding: 18px 16px calc(24px + env(safe-area-inset-bottom, 18px));
    }
    label { display: block; font-size: 13px; font-weight: 700; color: #334155; margin: 10px 0 4px; }
    input, select {
      width: 100%;
      padding: 11px 12px;
      border-radius: 11px;
      border: 1px solid #cbd5e1;
      font-size: 15px;
      color: #0f172a;
      background: #ffffff;
    }
    .qty-box {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      background: #f1f5f9;
      border-radius: 12px;
      padding: 6px 10px;
      font-weight: 900;
    }
    .qty-btn {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      border: 1px solid #cbd5e1;
      background: #ffffff;
      font-weight: 900;
      cursor: pointer;
    }
    .tip-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 8px; }
    .tip-btn {
      padding: 8px 6px;
      border-radius: 10px;
      border: 1px solid #cbd5e1;
      background: #f8fafc;
      font-size: 13px;
      font-weight: 800;
      cursor: pointer;
    }
    .tip-btn.on { background: #fef08a; border-color: #eab308; color: #111827; }
    .summary-line { display: flex; justify-content: space-between; margin: 6px 0; font-size: 14px; }
    .summary-total {
      display: flex;
      justify-content: space-between;
      margin-top: 10px;
      padding-top: 10px;
      border-top: 1px dashed #cbd5e1;
      font-size: 18px;
      font-weight: 900;
    }
    .pix-code-box {
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      border-radius: 12px;
      padding: 12px;
      font-family: monospace;
      font-size: 12px;
      word-break: break-all;
      margin: 10px 0;
    }
    .bottom-nav {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      z-index: 30;
      background: #ffffff;
      border-top: 1px solid #e2e8f0;
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      padding: 8px 8px calc(14px + env(safe-area-inset-bottom, 22px));
    }
    .nav-btn {
      border: 0;
      background: transparent;
      color: #64748b;
      font-size: 12px;
      font-weight: 800;
      padding: 6px 4px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
    }
    .nav-btn.on { color: #15803d; }
    .nav-ico { font-size: 18px; line-height: 1; }
    .hidden { display: none !important; }
  </style>
</head>
<body>
  <header>
    <button class="addr-btn" type="button" id="addrBtn">📍 <span id="addrText">Definir endereço de entrega</span></button>
    <input class="search-input" id="searchInput" type="search" placeholder="Buscar lanches, marmitas, pizzas..." />
    <div class="filter-chips" id="quickChips">
      <button class="chip on" type="button" data-filter="all">Tudo</button>
      <button class="chip" type="button" data-filter="promo">Em oferta</button>
      <button class="chip" type="button" data-filter="fast">Entrega rápida</button>
    </div>
  </header>

  <main>
    <section id="view-home">
      <div class="banner">
        <div>
          <span class="banner-tag">OFERTAS DO DIA</span>
          <h1>Entrega rápida e descontos especiais</h1>
          <p>Escolha a loja, personalize seu item e acompanhe seu pedido.</p>
        </div>
        <div class="banner-badge">
          <small>ROTA</small>
          <strong>SABOR</strong>
        </div>
      </div>

      <div class="cats" id="catsBar">
        <button class="cat-btn on" type="button" data-cat=""><span class="cat-emoji">🍽️</span>Todos</button>
        <button class="cat-btn" type="button" data-cat="Marmita"><span class="cat-emoji">🍱</span>Marmita</button>
        <button class="cat-btn" type="button" data-cat="Lanche"><span class="cat-emoji">🍔</span>Lanche</button>
        <button class="cat-btn" type="button" data-cat="Pizza"><span class="cat-emoji">🍕</span>Pizza</button>
        <button class="cat-btn" type="button" data-cat="Bebida"><span class="cat-emoji">🥤</span>Bebida</button>
      </div>

      <div class="section-title">Estabelecimentos</div>
      <div id="storesList"></div>

      <div class="section-title">Itens disponíveis</div>
      <div id="productsList"></div>
    </section>

    <section id="view-orders" class="hidden">
      <div class="section-title">Meus pedidos</div>
      <div id="ordersList"></div>
    </section>

    <section id="view-account" class="hidden">
      <div class="section-title">Meu endereço e dados</div>
      <div class="box-card">
        <label for="accName">Seu nome</label>
        <input id="accName" type="text" placeholder="Ex: Maria Silva" />

        <label for="accPhone">Celular com DDD</label>
        <input id="accPhone" type="tel" placeholder="Ex: 17999999999" />

        <label for="accAddr">Endereço de entrega</label>
        <input id="accAddr" type="text" placeholder="Rua, número, bairro" />

        <button class="btn btn-green" style="width:100%;margin-top:14px;" type="button" id="saveAccBtn">Salvar dados</button>
        <div class="muted" id="accMsg" style="margin-top:8px;"></div>
      </div>
    </section>
  </main>

  <div class="cart-float hidden" id="cartBar">
    <div>
      <div style="font-weight:900;font-size:15px;"><span id="barCount">0</span> item(ns) • <span id="barTotal">R$ 0,00</span></div>
      <div class="muted" id="barSub">Inclui taxa de entrega quando aplicável</div>
    </div>
    <button class="btn btn-yellow" type="button" id="openCheckoutBtn">Continuar</button>
  </div>

  <!-- Modal detalhe do item e complementos -->
  <div class="modal" id="itemModal">
    <div class="sheet">
      <div class="row" style="margin-bottom:8px;">
        <strong id="itemModalStore" class="muted"></strong>
        <button class="btn btn-sm" type="button" id="closeItemBtn">✕</button>
      </div>
      <img id="itemModalImg" class="hero-img hidden" alt="" />
      <h2 id="itemModalTitle" style="margin:0 0 6px;font-size:20px;"></h2>
      <div class="muted" id="itemModalDesc"></div>

      <div class="box-card" style="margin-top:12px;">
        <div class="row">
          <strong>Preço base</strong>
          <div id="itemModalPriceBox"></div>
        </div>
      </div>

      <div class="box-card" id="addonsSection" style="margin-top:12px;">
        <div class="row">
          <strong id="addonsTitle">Complementos</strong>
          <span class="muted" id="addonsCounter">0 / 3 selecionados</span>
        </div>
        <div id="addonsList" style="margin-top:6px;"></div>
      </div>

      <label for="itemNoteInput">Observação do item (opcional)</label>
      <input id="itemNoteInput" type="text" maxlength="120" placeholder="Ex: sem cebola, bem passado..." />

      <div class="row" style="margin-top:16px;">
        <div class="qty-box">
          <button class="qty-btn" type="button" id="itemMinusBtn">−</button>
          <span id="itemQtyVal">1</span>
          <button class="qty-btn" type="button" id="itemPlusBtn">+</button>
        </div>
        <button class="btn btn-yellow" style="flex:1;" type="button" id="confirmAddItemBtn">
          Adicionar • <span id="itemAddTotal">R$ 0,00</span>
        </button>
      </div>
    </div>
  </div>

  <!-- Modal checkout -->
  <div class="modal" id="checkoutModal">
    <div class="sheet">
      <div class="row">
        <h2 style="margin:0;">Resumo do pedido</h2>
        <button class="btn btn-sm" type="button" id="closeCheckoutBtn">Fechar</button>
      </div>

      <div id="checkoutItems" style="margin-top:12px;"></div>

      <div class="box-card" style="margin-top:12px;">
        <div class="summary-line"><span>Subtotal</span><strong id="sumSubtotal">R$ 0,00</strong></div>
        <div class="summary-line"><span>Descontos em promoções</span><strong style="color:#15803d;" id="sumDiscount">R$ 0,00</strong></div>
        <div class="summary-line"><span>Taxa de entrega</span><strong id="sumDelivery">R$ 0,00</strong></div>
        <div class="summary-line"><span>Gorjeta para o entregador</span><strong id="sumTip">R$ 0,00</strong></div>
        <div class="summary-total"><span>Total</span><span id="sumTotal">R$ 0,00</span></div>
      </div>

      <div class="box-card" style="margin-top:12px;">
        <div style="font-weight:900;margin-bottom:4px;">Dados de entrega</div>
        <div class="muted">Ficam salvos neste aparelho para seus próximos pedidos.</div>

        <label for="chkName">Seu nome</label>
        <input id="chkName" type="text" placeholder="Ex: Maria Silva" />

        <label for="chkPhone">Celular com DDD</label>
        <input id="chkPhone" type="tel" placeholder="Ex: 17999999999" />

        <label for="chkAddr">Endereço de entrega</label>
        <input id="chkAddr" type="text" placeholder="Rua, número, bairro" />
      </div>

      <label for="payMethod">Forma de pagamento</label>
      <select id="payMethod">
        <option value="Pix">Pix</option>
        <option value="Dinheiro">Dinheiro</option>
        <option value="Cartão na entrega">Cartão na entrega</option>
      </select>

      <label for="unavailablePref">Se algum item faltar</label>
      <select id="unavailablePref">
        <option value="Entrar em contato">Entrar em contato comigo</option>
        <option value="Remover item em falta">Remover item em falta</option>
        <option value="Cancelar pedido">Cancelar o pedido</option>
      </select>

      <label>Gorjeta opcional para quem entrega</label>
      <div class="tip-row" id="tipRow">
        <button class="tip-btn on" type="button" data-tip="0">Sem</button>
        <button class="tip-btn" type="button" data-tip="2">R$ 2</button>
        <button class="tip-btn" type="button" data-tip="5">R$ 5</button>
        <button class="tip-btn" type="button" data-tip="7">R$ 7</button>
      </div>

      <label for="orderNote">Observação para a loja (opcional)</label>
      <input id="orderNote" type="text" maxlength="160" placeholder="Ex: troco para R$ 50, ponto de referência..." />

      <button class="btn btn-yellow" style="width:100%;margin-top:16px;" type="button" id="submitOrderBtn">
        Fazer pedido • <span id="submitOrderTotal">R$ 0,00</span>
      </button>
      <div class="muted" id="checkoutErr" style="margin-top:8px;color:#b91c1c;"></div>
    </div>
  </div>

  <!-- Modal pagamento Pix -->
  <div class="modal" id="pixModal">
    <div class="sheet">
      <div class="row">
        <h2 style="margin:0;">Aguardando pagamento</h2>
        <button class="btn btn-sm" type="button" id="closePixBtn">Ver pedidos</button>
      </div>
      <div class="muted" style="margin-top:6px;">Conclua o pagamento no aplicativo do seu banco para agilizar o preparo.</div>
      <div class="box-card" style="margin-top:12px;">
        <div class="row">
          <span class="muted">Valor do pedido</span>
          <strong class="price" id="pixAmount">R$ 0,00</strong>
        </div>
        <div class="row" style="margin-top:8px;">
          <span class="muted">Tempo restante</span>
          <strong style="color:#d97706;" id="pixTimer">10:00</strong>
        </div>
        <div class="pix-code-box" id="pixCodeBox"></div>
        <button class="btn btn-yellow" style="width:100%;" type="button" id="copyPixBtn">Copiar código Pix</button>
        <div class="muted" id="pixCopiedMsg" style="margin-top:6px;"></div>
      </div>
    </div>
  </div>

  <nav class="bottom-nav" aria-label="Navegação principal">
    <button class="nav-btn on" type="button" data-view="home"><span class="nav-ico">🏠</span><span>Início</span></button>
    <button class="nav-btn" type="button" data-view="orders"><span class="nav-ico">🧾</span><span>Pedidos (<span id="navOrdersCount">0</span>)</span></button>
    <button class="nav-btn" type="button" data-view="account"><span class="nav-ico">👤</span><span>Conta</span></button>
  </nav>

  <script>
    const J = { "Content-Type": "application/json" };

    let stores = [];
    let products = [];
    let selectedStoreId = null;
    let selectedCat = "";
    let quickFilter = "all";
    let searchQuery = "";
    let cart = [];
    let tipAmount = 0;
    let activeProduct = null;
    let activeItemQty = 1;
    let selectedAddons = new Set();
    let pixCountdown = null;

    function brl(n) {
      return Number(n || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
    }

    function el(tag, cls, text) {
      const node = document.createElement(tag);
      if (cls) node.className = cls;
      if (text !== undefined && text !== null) node.textContent = String(text);
      return node;
    }

    function hasPromo(p) {
      return p.promo_price != null && Number(p.promo_price) > 0 && Number(p.promo_price) < Number(p.price);
    }

    function baseUnitPrice(p) {
      return hasPromo(p) ? Number(p.promo_price) : Number(p.price || 0);
    }

    function discountPct(p) {
      if (!hasPromo(p)) return 0;
      return Math.max(1, Math.round((1 - Number(p.promo_price) / Number(p.price)) * 100));
    }

    function getProductAddons(prod) {
      if (!prod || !Array.isArray(prod.addons)) return [];
      return prod.addons
        .filter((a) => a && String(a.name || "").trim())
        .map((a, idx) => ({
          id: "ad_" + idx,
          name: String(a.name).trim(),
          extra: Math.max(0, Number(a.extra || 0))
        }));
    }

    function getProductMaxAddons(prod) {
      if (!prod) return 0;
      const raw = prod.max_addons != null ? Number(prod.max_addons) : 3;
      return Number.isFinite(raw) ? Math.max(0, Math.min(10, Math.round(raw))) : 3;
    }

    function loadProfile() {
      try {
        return JSON.parse(localStorage.getItem("rs_client_profile") || "{}");
      } catch (_) {
        return {};
      }
    }

    function saveProfile(p) {
      localStorage.setItem("rs_client_profile", JSON.stringify(p));
      document.getElementById("addrText").textContent = p.address || "Definir endereço de entrega";
    }

    function getTokens() {
      try {
        return JSON.parse(localStorage.getItem("rs_order_tokens") || "[]");
      } catch (_) {
        return [];
      }
    }

    function addToken(tok) {
      if (!tok) return;
      const list = getTokens();
      if (!list.includes(tok)) {
        list.unshift(tok);
        localStorage.setItem("rs_order_tokens", JSON.stringify(list.slice(0, 20)));
      }
    }

    function currentDeliveryFee() {
      const storeIds = new Set(cart.map((i) => i.establishment_id).filter(Boolean));
      if (storeIds.size === 1) {
        const st = stores.find((s) => Number(s.id) === Number(Array.from(storeIds)[0]));
        if (st) return Number(st.default_delivery_fee || 0);
      }
      if (selectedStoreId) {
        const st = stores.find((s) => Number(s.id) === Number(selectedStoreId));
        if (st) return Number(st.default_delivery_fee || 0);
      }
      return 0;
    }

    function calcTotals() {
      let currentSum = 0;
      let originalSum = 0;
      cart.forEach((item) => {
        const u = Number(item.unit_price || 0);
        const orig = Number(item.original_unit_price || u);
        currentSum += u * item.qty;
        originalSum += orig * item.qty;
      });
      const discount = Math.max(0, originalSum - currentSum);
      const delivery = cart.length ? currentDeliveryFee() : 0;
      const tip = cart.length ? Number(tipAmount || 0) : 0;
      const total = currentSum + delivery + tip;
      return { subtotal: currentSum, discount, delivery, tip, total };
    }

    function renderCartBar() {
      const bar = document.getElementById("cartBar");
      const count = cart.reduce((s, i) => s + i.qty, 0);
      if (!count) {
        bar.classList.add("hidden");
        return;
      }
      const t = calcTotals();
      document.getElementById("barCount").textContent = String(count);
      document.getElementById("barTotal").textContent = brl(t.total);
      document.getElementById("barSub").textContent =
        "Itens " + brl(t.subtotal) + (t.delivery > 0 ? (" + entrega " + brl(t.delivery)) : "");
      bar.classList.remove("hidden");
    }

    function addonsExtraTotal() {
      const list = getProductAddons(activeProduct);
      let sum = 0;
      selectedAddons.forEach((id) => {
        const found = list.find((a) => a.id === id);
        if (found) sum += Number(found.extra || 0);
      });
      return sum;
    }

    function renderAddons() {
      const sectionEl = document.getElementById("addonsSection");
      const listEl = document.getElementById("addonsList");
      const list = getProductAddons(activeProduct);
      const maxAdd = getProductMaxAddons(activeProduct);

      if (!list.length || maxAdd <= 0) {
        sectionEl.classList.add("hidden");
        listEl.innerHTML = "";
        return;
      }

      sectionEl.classList.remove("hidden");
      listEl.innerHTML = "";
      document.getElementById("addonsTitle").textContent = "Complementos (até " + maxAdd + ")";
      document.getElementById("addonsCounter").textContent = selectedAddons.size + " / " + maxAdd + " selecionados";

      list.forEach((ad) => {
        const picked = selectedAddons.has(ad.id);
        const row = el("div", "opt-item");
        const left = el("div");
        left.appendChild(el("strong", "", ad.name));
        left.appendChild(el("div", "muted", ad.extra > 0 ? ("+" + brl(ad.extra)) : "Grátis"));

        const btn = el("button", picked ? "opt-btn on" : "opt-btn", picked ? "✓" : "+");
        btn.type = "button";
        btn.addEventListener("click", () => {
          if (picked) {
            selectedAddons.delete(ad.id);
          } else {
            if (selectedAddons.size >= maxAdd) {
              alert("Você pode escolher até " + maxAdd + " complementos.");
              return;
            }
            selectedAddons.add(ad.id);
          }
          renderAddons();
          updateItemQtyUI();
        });

        row.appendChild(left);
        row.appendChild(btn);
        listEl.appendChild(row);
      });
    }

    function openItemDetail(prod) {
      activeProduct = prod;
      activeItemQty = 1;
      selectedAddons = new Set();

      const st = stores.find((s) => Number(s.id) === Number(prod.establishment_id));
      document.getElementById("itemModalStore").textContent = st ? st.store_name : "Estabelecimento";
      document.getElementById("itemModalTitle").textContent = prod.name || "";
      document.getElementById("itemModalDesc").textContent = prod.description || "";
      document.getElementById("itemNoteInput").value = "";

      const img = document.getElementById("itemModalImg");
      if (prod.image_url) {
        img.src = prod.image_url;
        img.alt = prod.name || "";
        img.classList.remove("hidden");
      } else {
        img.removeAttribute("src");
        img.classList.add("hidden");
      }

      const priceBox = document.getElementById("itemModalPriceBox");
      priceBox.innerHTML = "";
      if (hasPromo(prod)) {
        priceBox.appendChild(el("span", "strike", brl(prod.price)));
        priceBox.appendChild(el("strong", "price", brl(baseUnitPrice(prod))));
        priceBox.appendChild(el("span", "discount-pill", discountPct(prod) + "% OFF"));
      } else {
        priceBox.appendChild(el("strong", "price", brl(baseUnitPrice(prod))));
      }

      renderAddons();
      updateItemQtyUI();
      document.getElementById("itemModal").classList.add("open");
    }

    function updateItemQtyUI() {
      document.getElementById("itemQtyVal").textContent = String(activeItemQty);
      const u = activeProduct ? (baseUnitPrice(activeProduct) + addonsExtraTotal()) : 0;
      document.getElementById("itemAddTotal").textContent = brl(u * activeItemQty);
    }

    document.getElementById("itemMinusBtn").addEventListener("click", () => {
      if (activeItemQty > 1) {
        activeItemQty -= 1;
        updateItemQtyUI();
      }
    });
    document.getElementById("itemPlusBtn").addEventListener("click", () => {
      if (activeItemQty < 20) {
        activeItemQty += 1;
        updateItemQtyUI();
      }
    });
    document.getElementById("closeItemBtn").addEventListener("click", () => {
      document.getElementById("itemModal").classList.remove("open");
    });

    document.getElementById("confirmAddItemBtn").addEventListener("click", () => {
      if (!activeProduct) return;
      const note = document.getElementById("itemNoteInput").value.trim();
      const extra = addonsExtraTotal();
      const u = baseUnitPrice(activeProduct) + extra;
      const origUnit = Number(activeProduct.price || baseUnitPrice(activeProduct)) + extra;
      const prodAddons = getProductAddons(activeProduct);
      const addonNames = Array.from(selectedAddons)
        .map((id) => prodAddons.find((a) => a.id === id)?.name)
        .filter(Boolean);

      const details = [
        addonNames.length ? ("Complementos: " + addonNames.join(", ")) : "",
        note ? ("Obs: " + note) : ""
      ].filter(Boolean).join(" • ");

      const key = activeProduct.id + "|" + details;
      const existing = cart.find((i) => i.key === key);
      if (existing) {
        existing.qty = Math.min(20, existing.qty + activeItemQty);
      } else {
        cart.push({
          key,
          id: activeProduct.id,
          name: activeProduct.name,
          unit_price: u,
          original_unit_price: origUnit,
          establishment_id: activeProduct.establishment_id,
          addons: addonNames,
          details,
          qty: activeItemQty
        });
      }
      document.getElementById("itemModal").classList.remove("open");
      renderCartBar();
    });

    function openCheckout() {
      const prof = loadProfile();
      document.getElementById("chkName").value = (document.getElementById("accName").value || prof.name || "").trim();
      document.getElementById("chkPhone").value = (document.getElementById("accPhone").value || prof.phone || "").trim();
      document.getElementById("chkAddr").value = (document.getElementById("accAddr").value || prof.address || "").trim();

      const box = document.getElementById("checkoutItems");
      box.innerHTML = "";
      cart.forEach((item, idx) => {
        const card = el("div", "box-card");
        const top = el("div", "row");
        top.appendChild(el("strong", "", item.qty + "x " + item.name));
        top.appendChild(el("strong", "", brl(item.unit_price * item.qty)));
        card.appendChild(top);
        if (item.details) {
          card.appendChild(el("div", "muted", item.details));
        }
        const rm = el("button", "btn btn-sm", "Remover");
        rm.type = "button";
        rm.style.marginTop = "8px";
        rm.addEventListener("click", () => {
          cart.splice(idx, 1);
          renderCartBar();
          if (!cart.length) {
            document.getElementById("checkoutModal").classList.remove("open");
            return;
          }
          openCheckout();
        });
        card.appendChild(rm);
        box.appendChild(card);
      });

      const t = calcTotals();
      document.getElementById("sumSubtotal").textContent = brl(t.subtotal);
      document.getElementById("sumDiscount").textContent = t.discount > 0 ? ("-" + brl(t.discount)) : brl(0);
      document.getElementById("sumDelivery").textContent = brl(t.delivery);
      document.getElementById("sumTip").textContent = brl(t.tip);
      document.getElementById("sumTotal").textContent = brl(t.total);
      document.getElementById("submitOrderTotal").textContent = brl(t.total);
      document.getElementById("checkoutErr").textContent = "";
      document.getElementById("checkoutModal").classList.add("open");
    }

    document.getElementById("openCheckoutBtn").addEventListener("click", openCheckout);
    document.getElementById("closeCheckoutBtn").addEventListener("click", () => {
      document.getElementById("checkoutModal").classList.remove("open");
    });

    document.getElementById("tipRow").addEventListener("click", (e) => {
      const btn = e.target.closest("button.tip-btn");
      if (!btn) return;
      tipAmount = Number(btn.dataset.tip || 0);
      document.querySelectorAll(".tip-btn").forEach((b) => b.classList.toggle("on", b === btn));
      openCheckout();
    });

    function startPixModal(pixData, fallbackTotal) {
      if (pixCountdown) clearInterval(pixCountdown);
      let secs = 600;
      const code = (pixData && (pixData.qr_code || pixData.copy_paste || pixData.payload)) || "00020101021226910014br.gov.bcb.pix";
      const amount = (pixData && pixData.amount != null) ? pixData.amount : fallbackTotal;
      document.getElementById("pixAmount").textContent = brl(amount);
      document.getElementById("pixCodeBox").textContent = code;
      document.getElementById("pixCopiedMsg").textContent = "";

      function paintTimer() {
        const m = String(Math.floor(secs / 60)).padStart(2, "0");
        const s = String(secs % 60).padStart(2, "0");
        document.getElementById("pixTimer").textContent = m + ":" + s;
        if (secs > 0) secs -= 1;
      }
      paintTimer();
      pixCountdown = setInterval(paintTimer, 1000);
      document.getElementById("pixModal").classList.add("open");
    }

    document.getElementById("copyPixBtn").addEventListener("click", async () => {
      const txt = document.getElementById("pixCodeBox").textContent || "";
      try {
        await navigator.clipboard.writeText(txt);
        document.getElementById("pixCopiedMsg").textContent = "Código Pix copiado.";
      } catch (_) {
        document.getElementById("pixCopiedMsg").textContent = "Selecione e copie o código acima.";
      }
    });

    document.getElementById("closePixBtn").addEventListener("click", () => {
      if (pixCountdown) clearInterval(pixCountdown);
      document.getElementById("pixModal").classList.remove("open");
      document.querySelector('.nav-btn[data-view="orders"]').click();
    });

    function renderStores() {
      const box = document.getElementById("storesList");
      box.innerHTML = "";
      if (!stores.length) {
        box.appendChild(el("div", "muted", "Nenhum estabelecimento disponível no momento."));
        return;
      }
      stores.forEach((s) => {
        const active = Number(selectedStoreId) === Number(s.id);
        const card = el("div", "store-card");
        if (active) card.style.borderColor = "#16a34a";

        const top = el("div", "row");
        top.appendChild(el("strong", "", s.store_name || "Estabelecimento"));
        top.appendChild(el("span", "muted", "Entrega " + brl(s.default_delivery_fee)));
        card.appendChild(top);

        const bottom = el("div", "row");
        bottom.style.marginTop = "8px";
        bottom.appendChild(el("span", "muted", (s.category || "") + " • " + (s.estimated_time || "")));
        const btn = el("button", active ? "btn btn-sm btn-green" : "btn btn-sm", active ? "Filtrado" : "Ver itens");
        btn.type = "button";
        btn.addEventListener("click", () => {
          selectedStoreId = active ? null : s.id;
          renderStores();
          renderProducts();
          renderCartBar();
        });
        bottom.appendChild(btn);
        card.appendChild(bottom);
        box.appendChild(card);
      });
    }

    function renderProducts() {
      const box = document.getElementById("productsList");
      box.innerHTML = "";
      const q = searchQuery.trim().toLowerCase();

      const filtered = products.filter((p) => {
        if (selectedStoreId && Number(p.establishment_id) !== Number(selectedStoreId)) return false;
        const hay = ((p.name || "") + " " + (p.description || "")).toLowerCase();
        if (selectedCat && !hay.includes(selectedCat.toLowerCase())) return false;
        if (quickFilter === "promo" && !hasPromo(p)) return false;
        if (quickFilter === "fast") {
          const st = stores.find((s) => Number(s.id) === Number(p.establishment_id));
          if (!st || !String(st.estimated_time || "").includes("1")) return false;
        }
        if (q && !hay.includes(q)) return false;
        return true;
      });

      if (!filtered.length) {
        box.appendChild(el("div", "muted", "Nenhum item encontrado para este filtro."));
        return;
      }

      filtered.forEach((p) => {
        const card = el("div", "prod-card");
        const row = el("div", "row");
        row.style.alignItems = "flex-start";

        const left = el("div");
        left.style.display = "flex";
        left.style.gap = "12px";
        left.style.alignItems = "flex-start";
        left.style.cursor = "pointer";
        left.addEventListener("click", () => openItemDetail(p));

        if (p.image_url) {
          const img = el("img", "prod-img");
          img.src = p.image_url;
          img.alt = p.name || "";
          left.appendChild(img);
        }

        const info = el("div");
        info.appendChild(el("strong", "", p.name || ""));
        if (hasPromo(p)) {
          info.appendChild(el("span", "discount-pill", discountPct(p) + "% OFF"));
        }
        info.appendChild(el("div", "muted", p.description || ""));

        const priceLine = el("div");
        priceLine.style.marginTop = "6px";
        if (hasPromo(p)) {
          priceLine.appendChild(el("span", "strike", brl(p.price)));
        }
        priceLine.appendChild(el("span", "price", brl(baseUnitPrice(p))));
        info.appendChild(priceLine);
        left.appendChild(info);

        const addBtn = el("button", "btn btn-sm btn-yellow", "+");
        addBtn.type = "button";
        addBtn.addEventListener("click", () => openItemDetail(p));

        row.appendChild(left);
        row.appendChild(addBtn);
        card.appendChild(row);
        box.appendChild(card);
      });
    }

    async function loadOrders() {
      const tokens = getTokens();
      const box = document.getElementById("ordersList");
      box.innerHTML = "";
      if (!tokens.length) {
        document.getElementById("navOrdersCount").textContent = "0";
        box.appendChild(el("div", "muted", "Você ainda não realizou pedidos neste aparelho."));
        return;
      }
      try {
        const res = await fetch("/api/orders/track?tokens=" + encodeURIComponent(tokens.join(",")));
        if (!res.ok) return;
        const rows = await res.json();
        const list = Array.isArray(rows) ? rows : [];
        document.getElementById("navOrdersCount").textContent = String(list.length);
        if (!list.length) {
          box.appendChild(el("div", "muted", "Nenhum pedido encontrado."));
          return;
        }
        list.forEach((o) => {
          const card = el("div", "order-card");
          const top = el("div", "row");
          top.appendChild(el("strong", "", (o.order_code || "") + " • " + (o.store_name || "")));
          top.appendChild(el("span", "muted", o.status || ""));
          card.appendChild(top);

          const total = Number(o.items_total || 0) + Number(o.delivery_fee || 0);
          card.appendChild(el("div", "muted", "Total: " + brl(total) + " • " + (o.payment_method || "")));
          if (o.delivery_code && o.status !== "Entregue") {
            const codeInfo = el("div");
            codeInfo.style.marginTop = "6px";
            codeInfo.appendChild(el("strong", "", "Código de entrega: " + o.delivery_code));
            card.appendChild(codeInfo);
          }
          box.appendChild(card);
        });
      } catch (_) {}
    }

    document.getElementById("submitOrderBtn").addEventListener("click", async () => {
      const errBox = document.getElementById("checkoutErr");
      errBox.textContent = "";
      const name = document.getElementById("chkName").value.trim();
      const phone = document.getElementById("chkPhone").value.trim();
      const address = document.getElementById("chkAddr").value.trim();

      if (!cart.length) {
        errBox.textContent = "Adicione itens antes de confirmar.";
        return;
      }
      if (!name || !phone || !address) {
        errBox.textContent = "Preencha seu nome, celular com DDD e endereço de entrega acima.";
        return;
      }

      document.getElementById("accName").value = name;
      document.getElementById("accPhone").value = phone;
      document.getElementById("accAddr").value = address;
      saveProfile({ name, phone, address });

      const payMethod = document.getElementById("payMethod").value;
      const totalsSnapshot = calcTotals();
      const btn = document.getElementById("submitOrderBtn");
      btn.disabled = true;

      try {
        const res = await fetch("/api/orders", {
          method: "POST",
          headers: J,
          body: JSON.stringify({
            client_name: name,
            client_phone: phone,
            client_address: address,
            payment_method: payMethod,
            items: cart.map((i) => ({ id: i.id, qty: i.qty, addons: i.addons || [] }))
          })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          errBox.textContent = data.error || "Não foi possível enviar o pedido.";
          btn.disabled = false;
          return;
        }
        if (data.tracking_token) addToken(data.tracking_token);
        cart = [];
        tipAmount = 0;
        document.querySelectorAll(".tip-btn").forEach((b, idx) => b.classList.toggle("on", idx === 0));
        renderCartBar();
        document.getElementById("checkoutModal").classList.remove("open");
        loadOrders();

        if (payMethod === "Pix") {
          startPixModal(data.pix || null, totalsSnapshot.total);
        } else {
          document.querySelector('.nav-btn[data-view="orders"]').click();
        }
      } catch (_) {
        errBox.textContent = "Erro de conexão ao enviar o pedido.";
      } finally {
        btn.disabled = false;
      }
    });

    async function init() {
      const prof = loadProfile();
      if (prof.name) document.getElementById("accName").value = prof.name;
      if (prof.phone) document.getElementById("accPhone").value = prof.phone;
      if (prof.address) {
        document.getElementById("accAddr").value = prof.address;
        document.getElementById("addrText").textContent = prof.address;
      }

      try {
        const [eRes, pRes] = await Promise.all([fetch("/api/establishments"), fetch("/api/products")]);
        stores = eRes.ok ? await eRes.json() : [];
        products = pRes.ok ? await pRes.json() : [];
      } catch (_) {}

      renderStores();
      renderProducts();
      renderCartBar();
      loadOrders();
    }

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.dataset.view;
        document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("on", b === btn));
        document.getElementById("view-home").classList.toggle("hidden", v !== "home");
        document.getElementById("view-orders").classList.toggle("hidden", v !== "orders");
        document.getElementById("view-account").classList.toggle("hidden", v !== "account");
        if (v === "orders") loadOrders();
      });
    });

    document.getElementById("addrBtn").addEventListener("click", () => {
      document.querySelector('.nav-btn[data-view="account"]').click();
      document.getElementById("accAddr").focus();
    });

    document.getElementById("saveAccBtn").addEventListener("click", () => {
      const prof = {
        name: document.getElementById("accName").value.trim(),
        phone: document.getElementById("accPhone").value.trim(),
        address: document.getElementById("accAddr").value.trim()
      };
      saveProfile(prof);
      document.getElementById("accMsg").textContent = "Dados salvos neste aparelho.";
    });

    document.getElementById("searchInput").addEventListener("input", (e) => {
      searchQuery = e.target.value || "";
      renderProducts();
    });

    document.querySelectorAll(".cat-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedCat = btn.dataset.cat || "";
        document.querySelectorAll(".cat-btn").forEach((b) => b.classList.toggle("on", b === btn));
        renderProducts();
      });
    });

    document.querySelectorAll(".chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        quickFilter = btn.dataset.filter || "all";
        document.querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", b === btn));
        renderProducts();
      });
    });

    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("/sw.js").catch(() => {});
      });
    }

    init();
    setInterval(loadOrders, 8000);
  </script>
</body>
</html>
```[cite: 13]

Guarda os três ficheiros, faz *commit* e *push* para o GitHub, aguarda o *deploy* no Render ficar **Live** e testa cadastrar um item com foto e adicionais em `/loja` para conferir em `/cliente`[cite: 8, 13, 14].
