import hmac
import json
import math
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, jsonify, redirect, render_template, request, session
from flask_sqlalchemy import SQLAlchemy
from jinja2 import TemplateNotFound
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash

from payment_split import create_pix_charge_for_order, ensure_split_columns, register_split_routes

app = Flask(__name__)

# ---------------------------------------------------------------- configuração
database_url = os.environ.get("DATABASE_URL", "sqlite:///rotasabor.db")
for _prefix in ("postgres://", "postgresql://"):
    if database_url.startswith(_prefix):  # driver psycopg (v3) do requirements.txt
        database_url = "postgresql+psycopg://" + database_url[len(_prefix):]
        break

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

# Regras de comissão/taxa da plataforma e destino automático do recebedor admin
PLATFORM_STORE_FEE_PCT = float(os.environ.get("PLATFORM_STORE_FEE_PCT", "10.0"))
PLATFORM_COURIER_FEE_PCT = float(os.environ.get("PLATFORM_COURIER_FEE_PCT", "15.0"))
PLATFORM_PAYOUT_DEST = os.environ.get("PLATFORM_PAYOUT_DEST", "")

app.config.update(
    SQLALCHEMY_DATABASE_URI=database_url,
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14,
    MAX_CONTENT_LENGTH=64 * 1024,
)

db = SQLAlchemy(app)

PAYMENTS = {"Dinheiro", "Cartão na entrega", "Pix"}
STATUSES = {
    "Aguardando loja",
    "Em preparo",
    "Aguardando entregador",
    "Aceito pelo entregador",
    "Em rota",
    "Entregue",
    "Cancelado",
}


# --------------------------------------------------------------------- modelos
class PlatformConfig(db.Model):
    __tablename__ = "platform_config"
    id = db.Column(db.Integer, primary_key=True)
    store_fee_pct = db.Column(db.Float, default=PLATFORM_STORE_FEE_PCT)
    courier_fee_pct = db.Column(db.Float, default=PLATFORM_COURIER_FEE_PCT)
    payout_dest = db.Column(db.String(255), default=PLATFORM_PAYOUT_DEST)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "store_fee_pct": round(float(self.store_fee_pct or 0.0), 2),
            "courier_fee_pct": round(float(self.courier_fee_pct or 0.0), 2),
            "payout_dest": self.payout_dest or "",
            "updated_at": self.updated_at.isoformat() if hasattr(self.updated_at, "isoformat") else (str(self.updated_at) if self.updated_at else None),
        }


class Establishment(db.Model):
    __tablename__ = "establishments"
    id = db.Column(db.Integer, primary_key=True)
    store_name = db.Column(db.String(140), nullable=False)
    category = db.Column(db.String(80), default="Lanches & Refeições")
    default_delivery_fee = db.Column(db.Float, default=8.0)
    estimated_time = db.Column(db.String(40), default="25-35 min")
    email = db.Column(db.String(120), nullable=True)
    payout_info = db.Column(db.String(255), nullable=True)
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self, include_private=False):
        data = {
            "id": self.id,
            "store_name": self.store_name,
            "category": self.category,
            "default_delivery_fee": self.default_delivery_fee,
            "estimated_time": self.estimated_time,
        }
        if include_private:
            data["email"] = self.email
            data["payout_info"] = self.payout_info or ""
            data["lat"] = self.lat
            data["lng"] = self.lng
            data["active"] = self.active is not False
        return data


class Product(db.Model):
    __tablename__ = "products"
    id = db.Column(db.Integer, primary_key=True)
    establishment_id = db.Column(db.Integer, db.ForeignKey("establishments.id"), nullable=True)
    name = db.Column(db.String(140), nullable=False)
    description = db.Column(db.String(255), default="")
    price = db.Column(db.Float, nullable=False, default=0.0)
    featured = db.Column(db.Boolean, default=False)

    def to_dict(self):
        return {
            "id": self.id,
            "establishment_id": self.establishment_id,
            "name": self.name,
            "description": self.description,
            "price": self.price,
            "featured": self.featured,
        }


class Courier(db.Model):
    __tablename__ = "couriers"
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(140), nullable=False)
    phone = db.Column(db.String(40), nullable=False)
    cpf = db.Column(db.String(20), nullable=True)
    vehicle = db.Column(db.String(80), default="Moto")
    plate = db.Column(db.String(20), default="")
    payout_info = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(40), default="Offline")
    lat = db.Column(db.Float, nullable=True)
    lng = db.Column(db.Float, nullable=True)
    last_seen = db.Column(db.DateTime, nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self, include_private=False):
        cpf = self.cpf or ""
        data = {
            "id": self.id,
            "full_name": self.full_name,
            "phone": self.phone,
            "cpf": f"***{cpf[-2:]}" if cpf else None,
            "vehicle": self.vehicle,
            "plate": self.plate,
            "status": "Online" if _is_online(self) else "Offline",
            "lat": self.lat,
            "lng": self.lng,
            "active": self.active is not False,
        }
        if include_private:
            data["payout_info"] = self.payout_info or ""
        return data


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    order_code = db.Column(db.String(30), nullable=False)
    store_id = db.Column(db.Integer, nullable=True)
    store_name = db.Column(db.String(140), default="Estabelecimento")
    client_name = db.Column(db.String(140), nullable=False)
    client_phone = db.Column(db.String(40), nullable=False)
    client_address = db.Column(db.String(255), nullable=False)
    items_total = db.Column(db.Float, default=0.0)
    delivery_fee = db.Column(db.Float, default=0.0)
    platform_fee = db.Column(db.Float, default=0.0)
    store_net_earning = db.Column(db.Float, default=0.0)
    courier_net_earning = db.Column(db.Float, default=0.0)
    store_payout_paid = db.Column(db.Boolean, default=False)
    store_payout_at = db.Column(db.DateTime, nullable=True)
    courier_payout_paid = db.Column(db.Boolean, default=False)
    courier_payout_at = db.Column(db.DateTime, nullable=True)
    courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"), nullable=True)
    courier_accepted = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(60), default="Aguardando entregador")
    payment_method = db.Column(db.String(40), default="Dinheiro")
    payment_status = db.Column(db.String(30), default="Pendente")
    items_json = db.Column(db.Text, default="[]")
    tracking_token = db.Column(db.String(64), nullable=True)
    delivery_code = db.Column(db.String(4), nullable=True)
    delivery_attempts = db.Column(db.Integer, default=0)
    delivered_at = db.Column(db.DateTime, nullable=True)
    offered_to = db.Column(db.Integer, nullable=True)
    offer_expires_at = db.Column(db.DateTime, nullable=True)
    offer_note = db.Column(db.String(80), nullable=True)
    payment_provider = db.Column(db.String(40), nullable=True)
    external_payment_id = db.Column(db.String(120), nullable=True)
    split_status = db.Column(db.String(40), nullable=True)
    split_raw_json = db.Column(db.Text, nullable=True)
    split_updated_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


def order_dict(o, view):
    """Cada perfil enxerga só o que precisa (view: admin | courier_open | courier_mine | customer | store)."""
    d = {
        k: getattr(o, k)
        for k in (
            "id",
            "order_code",
            "store_id",
            "store_name",
            "client_address",
            "items_total",
            "delivery_fee",
            "courier_net_earning",
            "courier_id",
            "courier_accepted",
            "status",
        )
    }
    if not o.created_at:
        d["created_at"] = None
    elif hasattr(o.created_at, "isoformat"):
        d["created_at"] = o.created_at.isoformat()
    else:
        d["created_at"] = str(o.created_at)

    if view in ("admin", "courier_mine", "customer", "store"):
        d["client_name"] = o.client_name
        d["payment_method"] = o.payment_method
        d["payment_status"] = o.payment_status
        d["items"] = json.loads(o.items_json or "[]")
    if view == "store":
        d["store_net_earning"] = o.store_net_earning
    if view in ("admin", "courier_mine"):
        d["client_phone"] = o.client_phone
    if view in ("admin", "customer"):
        d["delivery_code"] = o.delivery_code  # o entregador NUNCA recebe o código
    if view == "admin":
        d["platform_fee"] = o.platform_fee
        d["store_net_earning"] = o.store_net_earning
        d["store_payout_paid"] = bool(o.store_payout_paid)
        d["courier_payout_paid"] = bool(o.courier_payout_paid)
        d["split_status"] = o.split_status
        d["external_payment_id"] = o.external_payment_id
    if view == "courier_open" and o.offer_expires_at:
        exp = o.offer_expires_at if hasattr(o.offer_expires_at, "total_seconds") or hasattr(o.offer_expires_at, "timestamp") else None
        if exp is not None:
            d["offer_seconds_left"] = max(0, int((o.offer_expires_at - datetime.utcnow()).total_seconds()))
            d["offer_key"] = o.offer_expires_at.isoformat()
    return d


# --------------------------------------------------------------------- helpers
def _digits(value):
    return re.sub(r"\D", "", str(value or ""))


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _num(v, default=0.0):
    try:
        return round(float(str(v).replace(",", ".")), 2)
    except (TypeError, ValueError):
        return default


def clean(value, n=140):
    """Texto vindo de usuário: remove caracteres que permitem injetar HTML/JS nas telas."""
    s = str(value or "").strip()[:n]
    s = re.sub(r"[<>]", "", s)
    s = re.sub(r"\s*&\s*", " e ", s)
    s = s.replace("'", "’").replace('"', "”").replace("`", "’").replace("\\", "/")
    return s.strip()


def _same(a, b):
    return hmac.compare_digest(str(a).encode(), str(b).encode())


_hits = {}


def too_many(key, limit, window):
    now = time.time()
    if len(_hits) > 5000:
        _hits.clear()
    hits = [t for t in _hits.get(key, []) if now - t < window] + [now]
    _hits[key] = hits
    return len(hits) > limit


def client_ip():
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()


def get_platform_config():
    cfg = PlatformConfig.query.first()
    if not cfg:
        cfg = PlatformConfig(
            store_fee_pct=PLATFORM_STORE_FEE_PCT,
            courier_fee_pct=PLATFORM_COURIER_FEE_PCT,
            payout_dest=PLATFORM_PAYOUT_DEST,
        )
        db.session.add(cfg)
        db.session.commit()
    return cfg


def calculate_split_amounts(items_total, delivery_fee, cfg=None):
    cfg = cfg or get_platform_config()
    items_val = round(max(0.0, float(items_total or 0.0)), 2)
    fee_val = round(max(0.0, float(delivery_fee or 0.0)), 2)
    store_pct = max(0.0, min(100.0, float(cfg.store_fee_pct or 0.0)))
    courier_pct = max(0.0, min(100.0, float(cfg.courier_fee_pct or 0.0)))

    store_cut = round(items_val * (store_pct / 100.0), 2)
    courier_cut = round(fee_val * (courier_pct / 100.0), 2)
    platform_fee = round(store_cut + courier_cut, 2)
    store_net = round(max(0.0, items_val - store_cut), 2)
    courier_net = round(max(0.0, fee_val - courier_cut), 2)
    return {
        "platform_fee": platform_fee,
        "store_net_earning": store_net,
        "courier_net_earning": courier_net,
    }


def role_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **k):
            if session.get("role") not in roles:
                return jsonify({"error": "Acesso não autorizado."}), 401
            return f(*a, **k)
        return wrapper
    return deco


def current_courier():
    if session.get("role") != "courier":
        return None
    c = db.session.get(Courier, session.get("uid"))
    return c if c and c.active is not False else None


OFFER_SECONDS = 60
BROADCAST_SECONDS = 180


def _is_online(c):
    return bool(
        c.status == "Online"
        and c.last_seen
        and hasattr(c.last_seen, "total_seconds") is False
        and (datetime.utcnow() - c.last_seen).total_seconds() < 90
    )


def _km(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    p = math.pi / 180
    a = (
        math.sin((lat2 - lat1) * p / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2
    )
    return round(12742 * math.asin(math.sqrt(a)), 1)


def _coords(d):
    try:
        lat, lng = float(d.get("lat")), float(d.get("lng"))
    except (TypeError, ValueError):
        return None
    return (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def _offer(o, to_id, seconds):
    o.offered_to = to_id
    o.offer_expires_at = datetime.utcnow() + timedelta(seconds=seconds)
    o.offer_note = None
    o.status = "Aguardando entregador"


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def current_store():
    if session.get("role") != "store":
        return None
    e = db.session.get(Establishment, session.get("uid"))
    return e if e and e.active is not False else None


def _set_store_access(est, email, pwd):
    email = clean(email, 120).lower()
    pwd = str(pwd or "") or f"{secrets.randbelow(10**6):06d}"
    if not EMAIL_RE.match(email):
        return None, "Informe um e-mail válido."
    if len(pwd) < 6:
        return None, "A senha precisa ter ao menos 6 caracteres."
    if Establishment.query.filter(
        db.func.lower(Establishment.email) == email,
        Establishment.id != (est.id or 0),
    ).first():
        return None, "Este e-mail já está em uso."
    est.email = email
    est.password_hash = generate_password_hash(pwd)
    return pwd, None


def _new_product(est, d):
    name = clean(d.get("name"))
    price = _num(d.get("price"), -1)
    if not name:
        return None, "Informe o nome do produto."
    if not 0.5 <= price <= 5000:
        return None, "Preço inválido."
    prod = Product(
        establishment_id=est.id,
        name=name,
        description=clean(d.get("description"), 255),
        price=price,
        featured=False,
    )
    db.session.add(prod)
    db.session.commit()
    return prod, None


@app.before_request
def _csrf_guard():
    if (
        request.method in ("POST", "PATCH", "PUT", "DELETE")
        and request.path.startswith("/api/")
        and request.path != "/api/logout"
        and not request.is_json
    ):
        return jsonify({"error": "Requisição inválida."}), 415


@app.after_request
def _headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------- schema
def _ensure_schema():
    """Cria tabelas e adiciona colunas que faltam em tabelas antigas."""
    db.create_all()
    insp = inspect(db.engine)
    pg = db.engine.dialect.name == "postgresql"
    legacy = {("couriers", "full_name"): "name", ("establishments", "store_name"): "name"}
    with db.engine.begin() as conn:
        for table in db.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"]: c for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = col.type.compile(dialect=db.engine.dialect)
                conn.execute(
                    text(
                        f"ALTER TABLE {table.name} ADD COLUMN {'IF NOT EXISTS ' if pg else ''}{col.name} {ddl}"
                    )
                )
                old = legacy.get((table.name, col.name))
                if old and old in have:
                    conn.execute(
                        text(f"UPDATE {table.name} SET {col.name} = {old} WHERE {col.name} IS NULL")
                    )
            if pg:
                for name, info in have.items():
                    if name not in table.columns and not info["nullable"] and info.get("default") is None:
                        conn.execute(text(f'ALTER TABLE {table.name} ALTER COLUMN "{name}" DROP NOT NULL'))


def _render_safe(template_name):
    try:
        return render_template(template_name)
    except TemplateNotFound:
        return f"Template '{template_name}' não encontrado.", 404


with app.app_context():
    _ensure_schema()
    get_platform_config()

ensure_split_columns(app, db)
register_split_routes(app, db, Order, Establishment, Courier, get_platform_config)

if not ADMIN_PASSWORD:
    print("[AVISO] ADMIN_PASSWORD não definida: o painel de administração fica bloqueado.")
if not os.environ.get("SECRET_KEY"):
    print("[AVISO] SECRET_KEY não definida: defina no Render, senão os logins caem a cada reinício.")


# ----------------------------------------------------------------------- páginas
@app.get("/")
def home():
    return redirect("/cliente")


@app.get("/login")
def login_page():
    return _render_safe("login.html")


@app.get("/loja/cadastro")
@app.get("/cadastro-loja")
def loja_cadastro_page():
    return _render_safe("loja_cadastro.html")


@app.get("/motoboy/cadastro")
@app.get("/cadastro-motoboy")
def motoboy_cadastro_page():
    return _render_safe("motoboy_cadastro.html")


@app.get("/painel")
@app.get("/painel_gestao.html")
def painel():
    if session.get("role") != "admin":
        return redirect("/login")
    return _render_safe("painel_gestao.html")


@app.get("/loja")
@app.get("/loja.html")
def loja_page():
    if session.get("role") != "store":
        return redirect("/login")
    return _render_safe("loja.html")


@app.get("/cliente")
@app.get("/app_cliente")
@app.get("/app_cliente.html")
@app.get("/cliente.html")
def app_cliente():
    return _render_safe("app_cliente.html")


@app.get("/motoboy")
@app.get("/app_motoboy")
@app.get("/app_motoboy.html")
@app.get("/entregador")
def app_motoboy():
    if session.get("role") != "courier":
        return redirect("/login")
    return _render_safe("app_motoboy.html")


# -------------------------------------------------------------------------- auth
@app.post("/api/login")
def login():
    if too_many(f"login:{client_ip()}", 10, 900):
        return jsonify({"error": "Muitas tentativas. Aguarde alguns minutos."}), 429

    d = request.get_json(silent=True) or {}
    ident = str(d.get("user") or "").strip()
    pwd = str(d.get("password") or "")

    if ADMIN_PASSWORD and _same(ident.lower(), ADMIN_USER.lower()) and _same(pwd, ADMIN_PASSWORD):
        session.clear()
        session.update(role="admin", uid=0, name="Admin")
        session.permanent = True
        return jsonify({"role": "admin", "redirect": "/painel"})

    phone = _digits(ident)
    if len(phone) >= 8:
        for c in Courier.query.all():
            if (
                _digits(c.phone) == phone
                and c.password_hash
                and c.active is not False
                and check_password_hash(c.password_hash, pwd)
            ):
                session.clear()
                session.update(role="courier", uid=c.id, name=c.full_name)
                session.permanent = True
                return jsonify({"role": "courier", "redirect": "/motoboy"})

    if "@" in ident:
        e = Establishment.query.filter(db.func.lower(Establishment.email) == ident.lower()).first()
        if e and e.password_hash and e.active is not False and check_password_hash(e.password_hash, pwd):
            session.clear()
            session.update(role="store", uid=e.id, name=e.store_name)
            session.permanent = True
            return jsonify({"role": "store", "redirect": "/loja"})

    return jsonify({"error": "Usuário ou senha incorretos."}), 401


@app.post("/api/register/store")
def register_store():
    if too_many(f"reg_store:{client_ip()}", 10, 900):
        return jsonify({"error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    d = request.get_json(silent=True) or {}
    store_name = clean(d.get("store_name") or d.get("name"))
    fee = _num(d.get("default_delivery_fee") or d.get("delivery_fee"), 8.0)
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)
    coords = _coords(d)

    if not store_name:
        return jsonify({"error": "Informe o nome da loja."}), 400
    if not 0 <= fee <= 100:
        return jsonify({"error": "Taxa de entrega inválida."}), 400

    est = Establishment(
        store_name=store_name,
        category=clean(d.get("category"), 80) or "Lanches & Refeições",
        default_delivery_fee=fee,
        estimated_time=clean(d.get("estimated_time"), 40) or "25-35 min",
        payout_info=payout or None,
        lat=coords[0] if coords else None,
        lng=coords[1] if coords else None,
        active=True,
    )
    _, err = _set_store_access(est, d.get("email"), d.get("password"))
    if err:
        return jsonify({"error": err}), 400

    db.session.add(est)
    db.session.commit()

    session.clear()
    session.update(role="store", uid=est.id, name=est.store_name)
    session.permanent = True
    return jsonify({"role": "store", "redirect": "/loja", "store": est.to_dict(include_private=True)}), 201


@app.post("/api/register/courier")
def register_courier():
    if too_many(f"reg_courier:{client_ip()}", 10, 900):
        return jsonify({"error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    d = request.get_json(silent=True) or {}
    full_name = clean(d.get("full_name") or d.get("name"))
    phone = _digits(d.get("phone") or d.get("whatsapp"))
    cpf = _digits(d.get("cpf"))
    pwd = str(d.get("password") or "")
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)

    if not full_name:
        return jsonify({"error": "Informe seu nome completo."}), 400
    if not 10 <= len(phone) <= 13:
        return jsonify({"error": "Informe seu telefone com DDD."}), 400
    if cpf and len(cpf) != 11:
        return jsonify({"error": "CPF inválido."}), 400
    if len(pwd) < 6:
        return jsonify({"error": "A senha precisa ter ao menos 6 caracteres."}), 400
    if any(_digits(c.phone) == phone for c in Courier.query.all()):
        return jsonify({"error": "Já existe entregador com este telefone."}), 409

    c = Courier(
        full_name=full_name,
        phone=phone,
        cpf=cpf or None,
        vehicle=clean(d.get("vehicle"), 80) or "Moto",
        plate=clean(d.get("plate"), 20).upper(),
        payout_info=payout or None,
        status="Offline",
        password_hash=generate_password_hash(pwd),
        active=True,
    )
    db.session.add(c)
    db.session.commit()

    session.clear()
    session.update(role="courier", uid=c.id, name=c.full_name)
    session.permanent = True
    return jsonify({"role": "courier", "redirect": "/motoboy", "courier": c.to_dict(include_private=True)}), 201


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
def me():
    return jsonify({"role": session.get("role"), "name": session.get("name")})


# --------------------------------------------------- configuração / financeiro admin
@app.get("/api/admin/config")
@role_required("admin")
def admin_get_config():
    cfg = get_platform_config()
    return jsonify(cfg.to_dict())


@app.patch("/api/admin/config")
@role_required("admin")
def admin_update_config():
    cfg = get_platform_config()
    d = request.get_json(silent=True) or {}
    if "store_fee_pct" in d:
        pct = _num(d.get("store_fee_pct"), -1)
        if not 0 <= pct <= 100:
            return jsonify({"error": "Percentual da loja inválido (0 a 100)."}), 400
        cfg.store_fee_pct = pct
    if "courier_fee_pct" in d:
        pct = _num(d.get("courier_fee_pct"), -1)
        if not 0 <= pct <= 100:
            return jsonify({"error": "Percentual do entregador inválido (0 a 100)."}), 400
        cfg.courier_fee_pct = pct
    if "payout_dest" in d:
        cfg.payout_dest = clean(d.get("payout_dest"), 255)
    cfg.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify(cfg.to_dict())


@app.get("/api/admin/finance")
@role_required("admin")
def admin_finance():
    cfg = get_platform_config()
    valid_orders = Order.query.filter(Order.status != "Cancelado").all()
    gross_sales = round(sum(float(o.items_total or 0.0) for o in valid_orders), 2)
    gross_delivery_fees = round(sum(float(o.delivery_fee or 0.0) for o in valid_orders), 2)
    platform_total = round(sum(float(o.platform_fee or 0.0) for o in valid_orders), 2)

    stores_total = round(sum(float(o.store_net_earning or 0.0) for o in valid_orders), 2)
    stores_pending = round(
        sum(float(o.store_net_earning or 0.0) for o in valid_orders if not o.store_payout_paid), 2
    )
    stores_paid = round(stores_total - stores_pending, 2)

    couriers_total = round(sum(float(o.courier_net_earning or 0.0) for o in valid_orders), 2)
    couriers_pending = round(
        sum(float(o.courier_net_earning or 0.0) for o in valid_orders if not o.courier_payout_paid), 2
    )
    couriers_paid = round(couriers_total - couriers_pending, 2)

    stores_map = {
        e.id: {"id": e.id, "store_name": e.store_name, "email": e.email, "payout_info": e.payout_info or ""}
        for e in Establishment.query.order_by(Establishment.id.desc()).all()
    }
    couriers_map = {
        c.id: {"id": c.id, "full_name": c.full_name, "phone": c.phone, "payout_info": c.payout_info or ""}
        for c in Courier.query.order_by(Courier.id.desc()).all()
    }

    recent_orders = []
    for o in Order.query.order_by(Order.id.desc()).limit(100).all():
        st = stores_map.get(o.store_id, {})
        cr = couriers_map.get(o.courier_id, {})
        recent_orders.append({
            "id": o.id,
            "order_code": o.order_code,
            "store_id": o.store_id,
            "store_name": o.store_name,
            "store_payout_info": st.get("payout_info", ""),
            "courier_id": o.courier_id,
            "courier_name": cr.get("full_name", "-"),
            "courier_payout_info": cr.get("payout_info", ""),
            "items_total": o.items_total,
            "delivery_fee": o.delivery_fee,
            "platform_fee": o.platform_fee,
            "store_net_earning": o.store_net_earning,
            "courier_net_earning": o.courier_net_earning,
            "payment_method": o.payment_method,
            "payment_status": o.payment_status,
            "status": o.status,
            "store_payout_paid": bool(o.store_payout_paid),
            "courier_payout_paid": bool(o.courier_payout_paid),
        })

    return jsonify({
        "config": cfg.to_dict(),
        "totals": {
            "orders_count": len(valid_orders),
            "gross_sales": gross_sales,
            "gross_delivery_fees": gross_delivery_fees,
            "platform_earnings": platform_total,
            "stores_net_earnings": stores_total,
            "stores_pending": stores_pending,
            "stores_paid": stores_paid,
            "couriers_net_earnings": couriers_total,
            "couriers_pending": couriers_pending,
            "couriers_paid": couriers_paid,
        },
        "stores": list(stores_map.values()),
        "couriers": list(couriers_map.values()),
        "orders": recent_orders,
    })


@app.post("/api/admin/orders/<int:order_id>/payout")
@role_required("admin")
def admin_toggle_payout(order_id):
    o = db.get_or_404(Order, order_id)
    d = request.get_json(silent=True) or {}
    target = d.get("target")
    paid = bool(d.get("paid"))
    now = datetime.utcnow()

    if target == "store":
        o.store_payout_paid = paid
        o.store_payout_at = now if paid else None
    elif target == "courier":
        o.courier_payout_paid = paid
        o.courier_payout_at = now if paid else None
    else:
        return jsonify({"error": "Alvo de repasse inválido."}), 400

    db.session.commit()
    return jsonify({
        "ok": True,
        "id": o.id,
        "store_payout_paid": bool(o.store_payout_paid),
        "courier_payout_paid": bool(o.courier_payout_paid),
    })


# ---------------------------------------------------------- estabelecimentos/produtos
@app.get("/api/establishments")
def list_establishments():
    rows = (
        Establishment.query.filter(Establishment.active.is_not(False))
        .order_by(Establishment.id.desc())
        .all()
    )
    include_priv = session.get("role") == "admin"
    return jsonify([r.to_dict(include_private=include_priv) for r in rows])


@app.post("/api/establishments")
@role_required("admin")
def create_establishment():
    d = request.get_json(silent=True) or {}
    store_name = clean(d.get("store_name") or d.get("name"))
    fee = _num(d.get("default_delivery_fee") or d.get("delivery_fee"), 8.0)
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)
    if not store_name:
        return jsonify({"error": "Informe o nome da estabelecimento."}), 400
    if not 0 <= fee <= 100:
        return jsonify({"error": "Taxa de entrega inválida."}), 400
    est = Establishment(
        store_name=store_name,
        category=clean(d.get("category"), 80) or "Lanches & Refeições",
        default_delivery_fee=fee,
        estimated_time=clean(d.get("estimated_time"), 40) or "25-35 min",
        payout_info=payout or None,
        active=True,
    )
    pwd = None
    if d.get("email"):
        pwd, err = _set_store_access(est, d.get("email"), d.get("password"))
        if err:
            return jsonify({"error": err}), 400
    db.session.add(est)
    db.session.commit()
    out = est.to_dict(include_private=True)
    out["initial_password"] = pwd
    return jsonify(out), 201


@app.post("/api/establishments/<int:eid>/access")
@role_required("admin")
def store_access(eid):
    est = db.get_or_404(Establishment, eid)
    d = request.get_json(silent=True) or {}
    if "payout_info" in d or "pix_key" in d:
        est.payout_info = clean(d.get("payout_info") or d.get("pix_key"), 255) or None
    pwd, err = _set_store_access(est, d.get("email") or est.email, d.get("password"))
    if err:
        return jsonify({"error": err}), 400
    db.session.commit()
    return jsonify({"initial_password": pwd, "email": est.email, "payout_info": est.payout_info or ""})


@app.delete("/api/establishments/<int:eid>")
@role_required("admin")
def delete_establishment(eid):
    est = db.get_or_404(Establishment, eid)
    Product.query.filter_by(establishment_id=est.id).delete()
    db.session.delete(est)
    db.session.commit()
    return jsonify({"ok": True})


@app.get("/api/products")
def list_products():
    rows = Product.query.order_by(Product.id.desc()).all()
    return jsonify([r.to_dict() for r in rows])


@app.post("/api/products")
@role_required("admin")
def create_product():
    d = request.get_json(silent=True) or {}
    est = db.session.get(Establishment, _int(d.get("establishment_id")))
    if not est:
        return jsonify({"error": "Escolha o estabelecimento."}), 400
    prod, err = _new_product(est, d)
    if err:
        return jsonify({"error": err}), 400
    return jsonify(prod.to_dict()), 201


@app.delete("/api/products/<int:pid>")
@role_required("admin")
def delete_product(pid):
    prod = db.get_or_404(Product, pid)
    db.session.delete(prod)
    db.session.commit()
    return jsonify({"ok": True})


# ------------------------------------------------------------------- entregadores
@app.get("/api/couriers")
@role_required("admin", "courier")
def list_couriers():
    if session["role"] == "courier":
        c = current_courier()
        return jsonify([c.to_dict(include_private=True)] if c else [])
    return jsonify([c.to_dict(include_private=True) for c in Courier.query.order_by(Courier.id.desc()).all()])


@app.post("/api/couriers")
@role_required("admin")
def create_courier():
    d = request.get_json(silent=True) or {}
    full_name = clean(d.get("full_name") or d.get("name"))
    phone = _digits(d.get("phone") or d.get("whatsapp"))
    cpf = _digits(d.get("cpf"))
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)
    pwd = str(d.get("password") or "") or f"{secrets.randbelow(10**6):06d}"
    if not full_name:
        return jsonify({"error": "Informe o nome do entregador."}), 400
    if len(phone) < 10:
        return jsonify({"error": "Informe o telefone com DDD."}), 400
    if cpf and len(cpf) != 11:
        return jsonify({"error": "CPF inválido."}), 400
    if len(pwd) < 6:
        return jsonify({"error": "A senha precisa ter ao menos 6 caracteres."}), 400
    if any(_digits(c.phone) == phone for c in Courier.query.all()):
        return jsonify({"error": "Já existe entregador com este telefone."}), 409
    c = Courier(
        full_name=full_name,
        phone=phone,
        cpf=cpf or None,
        vehicle=clean(d.get("vehicle"), 80) or "Moto",
        plate=clean(d.get("plate"), 20).upper(),
        payout_info=payout or None,
        status=clean(d.get("status"), 40) or "Offline",
        password_hash=generate_password_hash(pwd),
        active=True,
    )
    db.session.add(c)
    db.session.commit()
    out = c.to_dict(include_private=True)
    out["initial_password"] = pwd
    return jsonify(out), 201


@app.post("/api/couriers/<int:cid>/reset-password")
@role_required("admin")
def reset_courier_password(cid):
    c = db.get_or_404(Courier, cid)
    pwd = f"{secrets.randbelow(10**6):06d}"
    c.password_hash = generate_password_hash(pwd)
    db.session.commit()
    return jsonify({"initial_password": pwd})


@app.delete("/api/couriers/<int:cid>")
@role_required("admin")
def delete_courier(cid):
    c = db.get_or_404(Courier, cid)
    Order.query.filter(Order.courier_id == c.id).update({"courier_id": None, "courier_accepted": False})
    Order.query.filter(Order.offered_to == c.id).update({"offered_to": None, "offer_expires_at": None})
    db.session.delete(c)
    db.session.commit()
    return jsonify({"ok": True})


@app.patch("/api/couriers/me/payout")
@role_required("courier")
def courier_update_payout():
    c = current_courier()
    if not c:
        return jsonify({"error": "Acesso não autorizado."}), 401
    d = request.get_json(silent=True) or {}
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)
    if not payout:
        return jsonify({"error": "Informe os dados bancários ou chave Pix."}), 400
    c.payout_info = payout
    db.session.commit()
    return jsonify({"ok": True, "payout_info": c.payout_info})


# --------------------------------------------------------------------- pedidos
@app.get("/api/orders")
@role_required("admin", "courier")
def list_orders():
    if session["role"] == "admin":
        rows = Order.query.order_by(Order.id.desc()).limit(500).all()
        return jsonify([order_dict(o, "admin") for o in rows])
    c = current_courier()
    if not c:
        return jsonify({"error": "Acesso não autorizado."}), 401
    mine = (
        Order.query.filter(Order.courier_id == c.id, Order.status != "Cancelado")
        .order_by(Order.id.desc())
        .limit(200)
        .all()
    )
    open_ = (
        Order.query.filter(
            Order.courier_id.is_(None),
            Order.status == "Aguardando entregador",
            Order.offer_expires_at > datetime.utcnow(),
            db.or_(Order.offered_to == c.id, Order.offered_to == 0),
        )
        .order_by(Order.id.desc())
        .limit(50)
        .all()
    )
    return jsonify(
        [order_dict(o, "courier_mine") for o in mine] + [order_dict(o, "courier_open") for o in open_]
    )


@app.post("/api/orders")
def create_order():
    if too_many(f"order:{client_ip()}", 20, 60):
        return jsonify({"error": "Muitos pedidos seguidos. Tente novamente em 1 minuto."}), 429
    d = request.get_json(silent=True) or {}
    name = clean(d.get("client_name"))
    phone = _digits(d.get("client_phone"))
    addr = clean(d.get("client_address"), 255)
    pay = d.get("payment_method")
    if not name or not 10 <= len(phone) <= 13 or len(addr) < 8:
        return jsonify({"error": "Preencha nome, celular com DDD e endereço completo."}), 400
    if pay not in PAYMENTS:
        return jsonify({"error": "Forma de pagamento indisponível."}), 400

    raw = d.get("items")
    if not isinstance(raw, list) or not raw or len(raw) > 30:
        return jsonify({"error": "Sacola vazia."}), 400
    qty = {}
    for it in raw:
        if isinstance(it, dict):
            pid, q = _int(it.get("id")), _int(it.get("qty"))
            if pid and 1 <= q <= 20:
                qty[pid] = qty.get(pid, 0) + q
    prods = Product.query.filter(Product.id.in_(list(qty))).all() if qty else []
    stores = {p.establishment_id for p in prods}
    est = (
        db.session.get(Establishment, next(iter(stores)))
        if len(stores) == 1 and None not in stores
        else None
    )
    if not qty or len(prods) != len(qty) or not est or est.active is False:
        return jsonify({"error": "Itens inválidos. Atualize a página e monte a sacola de novo."}), 400

    lines = [{"id": p.id, "name": p.name, "price": p.price, "qty": qty[p.id]} for p in prods]
    items_total = round(sum(l["price"] * l["qty"] for l in lines), 2)
    delivery_fee = round(est.default_delivery_fee or 0, 2)
    splits = calculate_split_amounts(items_total, delivery_fee)
    delivery_code = phone[-4:] if len(phone) >= 4 else f"{secrets.randbelow(10000):04d}"

    order = Order(
        order_code="tmp",
        store_id=est.id,
        store_name=est.store_name,
        client_name=name,
        client_phone=phone,
        client_address=addr,
        items_total=items_total,
        delivery_fee=delivery_fee,
        platform_fee=splits["platform_fee"],
        store_net_earning=splits["store_net_earning"],
        courier_net_earning=splits["courier_net_earning"],
        status="Aguardando loja",
        payment_method=pay,
        payment_status="Pendente",
        items_json=json.dumps(lines, ensure_ascii=False),
        tracking_token=secrets.token_urlsafe(24),
        delivery_code=delivery_code,
    )
    db.session.add(order)
    db.session.flush()
    order.order_code = f"RS-{order.id:03d}"
    db.session.commit()

    pix_info = None
    pix_error = None
    if pay == "Pix":
        try:
            pix_info = create_pix_charge_for_order(order, db, Establishment, Courier, get_platform_config)
        except Exception as exc:
            pix_error = str(exc)

    out = order_dict(order, "customer")
    out["tracking_token"] = order.tracking_token
    out["store_payout_info"] = est.payout_info or ""
    if pix_info:
        out["pix"] = pix_info
    if pix_error:
        out["pix_error"] = pix_error
    return jsonify(out), 201


@app.get("/api/orders/track")
def track_orders():
    tokens = [t for t in request.args.get("tokens", "").split(",") if t][:20]
    rows = (
        Order.query.filter(Order.tracking_token.in_(tokens)).order_by(Order.id.desc()).all()
        if tokens
        else []
    )
    return jsonify([order_dict(o, "customer") for o in rows])


@app.patch("/api/orders/<int:order_id>")
@role_required("admin", "courier")
def update_order(order_id):
    order = db.get_or_404(Order, order_id)
    d = request.get_json(silent=True) or {}
    status = clean(d.get("status"), 60)

    if session["role"] == "admin":
        if "courier_id" in d:
            order.courier_id = _int(d["courier_id"]) or None
        if "courier_accepted" in d:
            order.courier_accepted = bool(d["courier_accepted"])
        if "payment_status" in d:
            order.payment_status = clean(d["payment_status"], 30) or order.payment_status
        if status:
            if status not in STATUSES:
                return jsonify({"error": "Status inválido."}), 400
            order.status = status
            if status == "Entregue":
                order.delivered_at = datetime.utcnow()
        db.session.commit()
        return jsonify(order_dict(order, "admin"))

    c = current_courier()
    if not c:
        return jsonify({"error": "Acesso não autorizado."}), 401

    if d.get("decline") is True:
        if order.courier_id is None and order.offered_to == c.id:
            order.offered_to = None
            order.offer_expires_at = None
            order.offer_note = f"{c.full_name} recusou"
            db.session.commit()
        return jsonify({"ok": True})

    if d.get("courier_accepted") is True:
        if order.courier_id == c.id:
            return jsonify(order_dict(order, "courier_mine"))
        n = (
            Order.query.filter(
                Order.id == order_id,
                Order.courier_id.is_(None),
                Order.status == "Aguardando entregador",
                Order.offer_expires_at > datetime.utcnow(),
                db.or_(Order.offered_to == c.id, Order.offered_to == 0),
            )
            .update(
                {
                    "courier_id": c.id,
                    "courier_accepted": True,
                    "status": "Aceito pelo entregador",
                    "offered_to": None,
                    "offer_expires_at": None,
                    "offer_note": None,
                }
            )
        )
        db.session.commit()
        if not n:
            return jsonify({"error": "Esta corrida não está mais disponível para você."}), 409
        db.session.refresh(order)
        return jsonify(order_dict(order, "courier_mine"))

    if order.courier_id != c.id:
        return jsonify({"error": "Este pedido não é seu."}), 403

    if status == "Em rota" and order.status in ("Aceito pelo entregador", "Em rota"):
        order.status = "Em rota"
    elif status == "Entregue":
        if order.status != "Entregue":
            if (order.delivery_attempts or 0) >= 5:
                return jsonify({"error": "Código bloqueado por tentativas. Fale com o suporte."}), 429
            if not (order.delivery_code and _same(_digits(d.get("delivery_code")), order.delivery_code)):
                order.delivery_attempts = (order.delivery_attempts or 0) + 1
                db.session.commit()
                return jsonify({"error": "Código incorreto."}), 400
            order.status = "Entregue"
            order.delivered_at = datetime.utcnow()
    else:
        return jsonify({"error": "Ação não permitida."}), 400
    db.session.commit()
    return jsonify(order_dict(order, "courier_mine"))


@app.delete("/api/orders/<int:order_id>")
@role_required("admin")
def delete_order(order_id):
    order = db.get_or_404(Order, order_id)
    db.session.delete(order)
    db.session.commit()
    return jsonify({"ok": True})


# ------------------------------------------------------------------------ loja
@app.get("/api/store/profile")
@role_required("store")
def store_profile():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    return jsonify(e.to_dict(include_private=True))


@app.patch("/api/store/profile")
@role_required("store")
def store_update_profile():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    d = request.get_json(silent=True) or {}
    if "store_name" in d or "name" in d:
        name = clean(d.get("store_name") or d.get("name"))
        if not name:
            return jsonify({"error": "Informe o nome da loja."}), 400
        e.store_name = name
    if "category" in d:
        e.category = clean(d.get("category"), 80) or "Lanches & Refeições"
    if "estimated_time" in d:
        e.estimated_time = clean(d.get("estimated_time"), 40) or "25-35 min"
    if "default_delivery_fee" in d or "delivery_fee" in d:
        fee = _num(
            d.get("default_delivery_fee") if "default_delivery_fee" in d else d.get("delivery_fee"),
            -1,
        )
        if not 0 <= fee <= 100:
            return jsonify({"error": "Taxa de entrega inválida."}), 400
        e.default_delivery_fee = fee
    if "payout_info" in d or "pix_key" in d:
        e.payout_info = clean(d.get("payout_info") or d.get("pix_key"), 255) or None
    pos = _coords(d)
    if pos:
        e.lat, e.lng = pos
    db.session.commit()
    return jsonify(e.to_dict(include_private=True))


@app.patch("/api/store/payout")
@role_required("store")
def store_update_payout():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    d = request.get_json(silent=True) or {}
    payout = clean(d.get("payout_info") or d.get("pix_key"), 255)
    if not payout:
        return jsonify({"error": "Informe os dados bancários ou chave Pix."}), 400
    e.payout_info = payout
    db.session.commit()
    return jsonify({"ok": True, "payout_info": e.payout_info})


@app.get("/api/store/orders")
@role_required("store")
def store_orders():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    rows = (
        Order.query.filter(Order.store_id == e.id, Order.status != "Cancelado")
        .order_by(Order.id.desc())
        .limit(100)
        .all()
    )
    ids = {i for o in rows for i in (o.courier_id, o.offered_to) if i}
    names = {c.id: c.full_name for c in Courier.query.filter(Courier.id.in_(ids)).all()} if ids else {}
    out = []
    for o in rows:
        d = order_dict(o, "store")
        d["courier_name"] = names.get(o.courier_id)
        d["offer_note"] = o.offer_note
        if o.offered_to is not None and o.status == "Aguardando entregador" and o.courier_id is None:
            left = int((o.offer_expires_at - datetime.utcnow()).total_seconds()) if hasattr(o.offer_expires_at, "timestamp") else 0
            d["offer"] = {
                "to": "todos os motoboys" if o.offered_to == 0 else names.get(o.offered_to, "motoboy"),
                "seconds_left": max(0, left),
            }
        out.append(d)
    net_total = round(sum(float(o.store_net_earning or 0.0) for o in rows), 2)
    return jsonify({
        "store": e.store_name,
        "payout_info": e.payout_info or "",
        "store_net_total": net_total,
        "orders": out,
    })


@app.patch("/api/store/orders/<int:order_id>")
@role_required("store")
def store_update_order(order_id):
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    o = db.get_or_404(Order, order_id)
    if o.store_id != e.id:
        return jsonify({"error": "Este pedido não é da sua loja."}), 403
    d = request.get_json(silent=True) or {}
    action = clean(d.get("action"), 20)
    waiting = o.status in ("Aguardando loja", "Em preparo", "Aguardando entregador") and o.courier_id is None
    if action == "preparing" and o.status == "Aguardando loja":
        o.status = "Em preparo"
    elif action == "dispatch" and waiting:
        c = db.session.get(Courier, _int(d.get("courier_id")))
        if not c or c.active is False or not _is_online(c):
            return jsonify({"error": "Este motoboy não está online agora."}), 400
        _offer(o, c.id, OFFER_SECONDS)
    elif action == "broadcast" and waiting:
        _offer(o, 0, BROADCAST_SECONDS)
    elif action == "cancel" and waiting:
        o.status = "Cancelado"
    else:
        return jsonify({"error": "Ação não permitida para este pedido."}), 400
    db.session.commit()
    return jsonify(order_dict(o, "store"))


@app.get("/api/store/products")
@role_required("store")
def store_products():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    rows = Product.query.filter_by(establishment_id=e.id).order_by(Product.id.desc()).all()
    return jsonify([p.to_dict() for p in rows])


@app.post("/api/store/products")
@role_required("store")
def store_create_product():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    prod, err = _new_product(e, request.get_json(silent=True) or {})
    if err:
        return jsonify({"error": err}), 400
    return jsonify(prod.to_dict()), 201


@app.delete("/api/store/products/<int:pid>")
@role_required("store")
def store_delete_product(pid):
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    p = db.get_or_404(Product, pid)
    if p.establishment_id != e.id:
        return jsonify({"error": "Este produto não é da sua loja."}), 403
    db.session.delete(p)
    db.session.commit()
    return jsonify({"ok": True})


@app.get("/api/store/couriers")
@role_required("store")
def store_couriers():
    e = current_store()
    if not e:
        return jsonify({"error": "Acesso não autorizado."}), 401
    busy = dict(
        db.session.query(Order.courier_id, db.func.count(Order.id))
        .filter(Order.status.in_(("Aceito pelo entregador", "Em rota")))
        .group_by(Order.courier_id)
        .all()
    )
    out = []
    for c in Courier.query.filter(Courier.status == "Online").all():
        if c.active is False or not _is_online(c):
            continue
        out.append({
            "id": c.id,
            "name": c.full_name,
            "vehicle": c.vehicle,
            "lat": round(c.lat, 3) if c.lat is not None else None,
            "lng": round(c.lng, 3) if c.lng is not None else None,
            "distance_km": _km(e.lat, e.lng, c.lat, c.lng),
            "busy": busy.get(c.id, 0),
        })
    out.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] or 0))
    return jsonify({"store": {"name": e.store_name, "lat": e.lat, "lng": e.lng}, "couriers": out})


@app.post("/api/store/location")
@role_required("store")
def store_location():
    e = current_store()
    pos = _coords(request.get_json(silent=True) or {})
    if not e or not pos:
        return jsonify({"error": "Localização inválida."}), 400
    e.lat, e.lng = pos
    db.session.commit()
    return jsonify({"ok": True})


@app.post("/api/couriers/me/location")
@role_required("courier")
def courier_presence():
    c = current_courier()
    if not c:
        return jsonify({"error": "Acesso não autorizado."}), 401
    d = request.get_json(silent=True) or {}
    if d.get("status") in ("Online", "Offline"):
        c.status = d["status"]
    pos = _coords(d)
    if pos:
        c.lat, c.lng = pos
    c.last_seen = datetime.utcnow()
    db.session.commit()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
```[cite: 11]

---

### 2. `painel_gestao.html` completo

```html
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>RotaSabor — Gestão e Monitoramento</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0b1120;
      color: #f8fafc;
      padding: 20px;
    }
    .wrap { max-width: 1180px; margin: 0 auto; }
    .header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 20px;
    }
    .header h1 { margin: 0; font-size: 24px; }
    .nav-links { display: flex; gap: 10px; flex-wrap: wrap; }
    .btn {
      border: 1px solid #334155;
      background: #1e293b;
      color: #f8fafc;
      padding: 10px 16px;
      border-radius: 10px;
      font-size: 15px;
      font-weight: 700;
      cursor: pointer;
      text-decoration: none;
    }
    .btn-sm {
      padding: 6px 10px;
      font-size: 13px;
    }
    .btn-danger {
      background: #7f1d1d;
      border-color: #dc2626;
      color: #fef2f2;
    }
    .btn-danger:hover {
      background: #991b1b;
    }
    .btn-primary { background: #2563eb; border-color: #2563eb; }
    .btn-success { background: #16a34a; border-color: #16a34a; width: 100%; padding: 13px; font-size: 16px; }
    .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 18px; }
    .tab-btn {
      border: 1px solid #334155;
      background: #111827;
      color: #cbd5e1;
      padding: 10px 16px;
      border-radius: 10px;
      font-weight: 700;
      cursor: pointer;
    }
    .tab-btn.active { background: #2563eb; color: #ffffff; border-color: #2563eb; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }
    .card {
      background: #111827;
      border: 1px solid #1f2937;
      border-radius: 14px;
      padding: 18px;
    }
    .card h2 { margin: 0 0 6px; font-size: 20px; }
    .muted { color: #94a3b8; font-size: 14px; margin-bottom: 14px; }
    label { display: block; font-size: 14px; font-weight: 600; color: #cbd5e1; margin-top: 12px; margin-bottom: 5px; }
    input, select {
      width: 100%;
      padding: 11px 12px;
      border-radius: 10px;
      border: 1px solid #334155;
      background: #1e293b;
      color: #f8fafc;
      font-size: 15px;
    }
    .submit-wrap { margin-top: 16px; }
    .item-row {
      border: 1px solid #1f2937;
      background: #0f172a;
      border-radius: 10px;
      padding: 12px;
      margin-bottom: 10px;
    }
    .row-actions {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-top: 8px;
    }
    .badge {
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 800;
      background: #1e293b;
      color: #38bdf8;
    }
    .hidden { display: none !important; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <h1>RotaSabor — Gestão</h1>
      <div class="nav-links">
        <a class="btn" href="/cliente" target="_blank">App Cliente</a>
        <a class="btn" href="/motoboy" target="_blank">App Motoboy</a>
        <button class="btn" type="button" onclick="fetch('/api/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(() => { location.href = '/login'; })">Sair</button>
        <button class="btn btn-primary" type="button" id="refreshAllBtn">Atualizar Tudo</button>
      </div>
    </div>

    <div class="tabs">
      <button class="tab-btn" data-section="sec-clients" type="button">1. Clientes</button>
      <button class="tab-btn" data-section="sec-stores" type="button">2. Estabelecimentos</button>
      <button class="tab-btn active" data-section="sec-couriers" type="button">3. Entregadores</button>
      <button class="tab-btn" data-section="sec-orders" type="button">4. Entregas</button>
      <button class="tab-btn" data-section="sec-products" type="button">5. Produtos</button>
      <button class="tab-btn" data-section="sec-finance" type="button">6. Financeiro</button>
    </div>

    <section id="sec-clients" class="card hidden">
      <h2>Clientes e Pedidos</h2>
      <div class="muted">Acompanhe os clientes que realizaram pedidos no sistema.</div>
      <div id="clientsList">Carregando...</div>
    </section>

    <section id="sec-stores" class="grid-2 hidden">
      <div class="card">
        <h2>Cadastrar Estabelecimento</h2>
        <div class="muted">Adicione restaurantes, lanchonetes e lojas.</div>
        <form id="storeForm">
          <label for="storeName">Nome do estabelecimento</label>
          <input type="text" id="storeName" placeholder="Ex: Pizzaria Central" required />
          <label for="storeCategory">Categoria</label>
          <input type="text" id="storeCategory" value="Lanches & Refeições" />
          <label for="storeEmail">E-mail de acesso da loja (login)</label>
          <input type="email" id="storeEmail" placeholder="loja@email.com" />
          <label for="storeFee">Taxa de entrega padrão (R$)</label>
          <input type="number" step="0.01" id="storeFee" value="8.00" />
          <div class="submit-wrap">
            <button class="btn btn-success" type="submit">Salvar Estabelecimento</button>
          </div>
        </form>
      </div>
      <div class="card">
        <h2>Estabelecimentos Cadastrados</h2>
        <div class="muted">Lojas ativas na plataforma.</div>
        <div id="storesList">Carregando...</div>
      </div>
    </section>

    <section id="sec-couriers" class="grid-2">
      <div class="card">
        <h2>Cadastrar Entregador</h2>
        <div class="muted">Cadastre motoboys e acompanhe status e localização GPS.</div>
        <form id="courierForm">
          <label for="courierName">Nome do entregador</label>
          <input type="text" id="courierName" placeholder="Nome completo" required />

          <label for="courierPhone">Telefone / WhatsApp</label>
          <input type="text" id="courierPhone" placeholder="17999999999" required />

          <label for="courierCpf">CPF (opcional)</label>
          <input type="text" id="courierCpf" placeholder="000.000.000-00" />

          <label for="courierVehicle">Veículo</label>
          <input type="text" id="courierVehicle" value="Moto 125cc" />

          <label for="courierPlate">Placa</label>
          <input type="text" id="courierPlate" placeholder="ABC1D23" />

          <label for="courierStatus">Status inicial</label>
          <select id="courierStatus">
            <option value="Online">Online</option>
            <option value="Offline">Offline</option>
          </select>

          <div class="submit-wrap">
            <button class="btn btn-success" type="submit">Salvar Entregador</button>
          </div>
        </form>
      </div>

      <div class="card">
        <h2>Entregadores Cadastrados</h2>
        <div class="muted">Equipe cadastrada e última posição GPS enviada pelo app do entregador.</div>
        <div id="couriersList">Carregando...</div>
      </div>
    </section>

    <section id="sec-products" class="grid-2 hidden">
      <div class="card">
        <h2>Cadastrar Produto</h2>
        <div class="muted">Itens que aparecem no app do cliente.</div>
        <form id="productForm">
          <label for="prodStore">Estabelecimento</label>
          <select id="prodStore" required></select>
          <label for="prodName">Nome do produto</label>
          <input type="text" id="prodName" required />
          <label for="prodPrice">Preço (R$)</label>
          <input type="number" step="0.01" min="0.5" id="prodPrice" required />
          <label for="prodDesc">Descrição</label>
          <input type="text" id="prodDesc" />
          <div class="submit-wrap">
            <button class="btn btn-success" type="submit">Salvar Produto</button>
          </div>
        </form>
      </div>
      <div class="card">
        <h2>Produtos Cadastrados</h2>
        <div class="muted">Só estes itens podem ser pedidos pelos clientes.</div>
        <div id="productsList">Carregando...</div>
      </div>
    </section>

    <section id="sec-orders" class="card hidden">
      <h2>Entregas em Tempo Real</h2>
      <div class="muted">Acompanhe o andamento das solicitações e entregas.</div>
      <div id="ordersList">Carregando...</div>
    </section>

    <section id="sec-finance" class="hidden">
      <div class="grid-2" style="margin-bottom:18px;">
        <div class="card">
          <h2>Taxas e Destino da Central</h2>
          <div class="muted">Defina quanto a central cobra da loja e do entregador.</div>
          <form id="financeConfigForm">
            <label for="storeFeePct">Comissão da central sobre produtos da loja (%)</label>
            <input type="number" step="0.1" min="0" max="100" id="storeFeePct" required />

            <label for="courierFeePct">Taxa da central sobre a entrega (%)</label>
            <input type="number" step="0.1" min="0" max="100" id="courierFeePct" required />

            <label for="payoutDest">Chave Pix / conta de destino da central</label>
            <input type="text" id="payoutDest" placeholder="Ex: pix@rotasabor.com ou chave" />

            <div class="submit-wrap">
              <button class="btn btn-success" type="submit">Salvar Taxas</button>
            </div>
          </form>
        </div>

        <div class="card">
          <h2>Resumo Financeiro e Repasses</h2>
          <div class="muted">Valores calculados nos pedidos ativos (exclui cancelados).</div>
          <div id="financeSummary">Carregando...</div>
        </div>
      </div>

      <div class="card">
        <h2>Acerto de Contas por Pedido (Lojas e Entregadores)</h2>
        <div class="muted">Confira o que cada parte recebe e marque quando o repasse for feito.</div>
        <div id="financeOrdersList">Carregando...</div>
      </div>
    </section>
  </div>

  <script>
    const fmtBRL = (v) => Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const target = btn.dataset.section;
        ["sec-clients", "sec-stores", "sec-couriers", "sec-products", "sec-orders", "sec-finance"].forEach((id) => {
          document.getElementById(id).classList.toggle("hidden", id !== target);
        });
      });
    });

    async function deleteItem(url, confirmMsg, onSuccess) {
      if (!confirm(confirmMsg)) return;
      try {
        const res = await fetch(url, {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({})
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          alert(data.error || "Não foi possível excluir.");
          return;
        }
        if (typeof onSuccess === "function") {
          await onSuccess();
        }
      } catch (err) {
        alert("Erro de conexão: " + (err.message || err));
      }
    }

    async function loadCouriers() {
      const box = document.getElementById("couriersList");
      try {
        const res = await fetch("/api/couriers");
        const list = res.ok ? await res.json() : [];
        if (!Array.isArray(list) || !list.length) {
          box.innerHTML = `<div class="muted">Nenhum entregador cadastrado ainda.</div>`;
          return;
        }
        box.innerHTML = list.map((c) => `
          <div class="item-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong>${c.full_name}</strong>
              <span class="badge">${c.status || "Offline"}</span>
            </div>
            <div class="muted" style="margin:6px 0 0;">
              Tel: ${c.phone || "-"} • Veículo: ${c.vehicle || "-"} ${c.plate ? "• Placa: " + c.plate : ""}
            </div>
            <div class="row-actions">
              <button class="btn btn-sm btn-danger" type="button" onclick="deleteItem('/api/couriers/${c.id}', 'Excluir entregador ${c.full_name}?', loadCouriers)">Excluir</button>
            </div>
          </div>
        `).join("");
      } catch (_) {
        box.innerHTML = `<div class="muted">Erro ao carregar entregadores.</div>`;
      }
    }

    document.getElementById("courierForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        full_name: document.getElementById("courierName").value.trim(),
        phone: document.getElementById("courierPhone").value.trim(),
        cpf: document.getElementById("courierCpf").value.trim(),
        vehicle: document.getElementById("courierVehicle").value.trim(),
        plate: document.getElementById("courierPlate").value.trim().toUpperCase(),
        status: document.getElementById("courierStatus").value
      };

      try {
        const res = await fetch("/api/couriers", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          alert(data.error || "Não foi possível salvar o entregador.");
          return;
        }
        document.getElementById("courierForm").reset();
        document.getElementById("courierVehicle").value = "Moto 125cc";
        await loadCouriers();
        alert("Entregador salvo! Login: o telefone dele. Senha de acesso (anote, aparece só agora): " + data.initial_password);
      } catch (err) {
        alert("Erro de conexão: " + (err.message || err));
      }
    });

    async function storeAccess(id) {
      const email = prompt("E-mail de acesso da loja:");
      if (!email) return;
      const res = await fetch(`/api/establishments/${id}/access`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
      const d = await res.json().catch(() => ({}));
      alert(res.ok ? "Senha da loja (anote, aparece só agora): " + d.initial_password : (d.error || "Erro ao salvar."));
    }

    async function loadStores() {
      const box = document.getElementById("storesList");
      try {
        const res = await fetch("/api/establishments");
        const list = res.ok ? await res.json() : [];
        if (!Array.isArray(list) || !list.length) {
          box.innerHTML = `<div class="muted">Nenhum estabelecimento cadastrado ainda.</div>`;
          return;
        }
        box.innerHTML = list.map((s) => `
          <div class="item-row">
            <strong>${s.store_name}</strong>
            <div class="muted" style="margin:4px 0 0;">${s.category} • Entrega: ${fmtBRL(s.default_delivery_fee)}</div>
            <div class="row-actions">
              <button class="btn btn-sm" type="button" onclick="storeAccess(${s.id})">Definir acesso (e-mail e senha)</button>
              <button class="btn btn-sm btn-danger" type="button" onclick="deleteItem('/api/establishments/${s.id}', 'Excluir estabelecimento ${s.store_name} e seus produtos?', async () => { await loadStores(); await loadProducts(); })">Excluir</button>
            </div>
          </div>
        `).join("");
      } catch (_) {}
    }

    document.getElementById("storeForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        store_name: document.getElementById("storeName").value.trim(),
        category: document.getElementById("storeCategory").value.trim(),
        default_delivery_fee: parseFloat(document.getElementById("storeFee").value || "0"),
        email: document.getElementById("storeEmail").value.trim()
      };
      const res = await fetch("/api/establishments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        alert(data.error || "Erro ao salvar estabelecimento.");
        return;
      }
      if (data.initial_password) alert("Loja salva! Senha de acesso (anote, aparece só agora): " + data.initial_password);
      document.getElementById("storeForm").reset();
      await loadStores();
      await loadProducts();
    });

    async function loadOrders() {
      const ordersBox = document.getElementById("ordersList");
      const clientsBox = document.getElementById("clientsList");
      try {
        const res = await fetch("/api/orders");
        const list = res.ok ? await res.json() : [];
        if (!Array.isArray(list) || !list.length) {
          ordersBox.innerHTML = `<div class="muted">Nenhuma entrega registrada.</div>`;
          clientsBox.innerHTML = `<div class="muted">Nenhum cliente registrado.</div>`;
          return;
        }
        ordersBox.innerHTML = list.map((o) => `
          <div class="item-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong>${o.order_code} • ${o.store_name}</strong>
              <span class="badge">${o.status}</span>
            </div>
            <div class="muted" style="margin:4px 0 0;">Cliente: ${o.client_name} • Destino: ${o.client_address} • Taxa: ${fmtBRL(o.delivery_fee)}</div>
            <div class="row-actions">
              <button class="btn btn-sm btn-danger" type="button" onclick="deleteItem('/api/orders/${o.id}', 'Excluir pedido ${o.order_code}?', loadOrders)">Excluir</button>
            </div>
          </div>
        `).join("");
        clientsBox.innerHTML = list.map((o) => `
          <div class="item-row">
            <strong>${o.client_name}</strong>
            <div class="muted" style="margin:4px 0 0;">Tel: ${o.client_phone} • Endereço: ${o.client_address}</div>
            <div class="row-actions">
              <button class="btn btn-sm btn-danger" type="button" onclick="deleteItem('/api/orders/${o.id}', 'Excluir registro do pedido ${o.order_code} de ${o.client_name}?', loadOrders)">Excluir</button>
            </div>
          </div>
        `).join("");
      } catch (_) {}
    }

    async function loadProducts() {
      const [pr, sr] = await Promise.all([fetch("/api/products"), fetch("/api/establishments")]);
      const prods = pr.ok ? await pr.json() : [];
      const stores = sr.ok ? await sr.json() : [];
      document.getElementById("prodStore").innerHTML = stores.map((s) => `<option value="${s.id}">${s.store_name}</option>`).join("");
      const names = Object.fromEntries(stores.map((s) => [s.id, s.store_name]));
      document.getElementById("productsList").innerHTML = prods.map((p) => `
        <div class="item-row">
          <strong>${p.name}</strong> • ${fmtBRL(p.price)}
          <div class="muted" style="margin:4px 0 0;">${names[p.establishment_id] || "Sem loja"}${p.description ? " • " + p.description : ""}</div>
          <div class="row-actions">
            <button class="btn btn-sm btn-danger" type="button" onclick="deleteItem('/api/products/${p.id}', 'Excluir produto ${p.name}?', loadProducts)">Excluir</button>
          </div>
        </div>
      `).join("") || `<div class="muted">Nenhum produto cadastrado ainda.</div>`;
    }

    document.getElementById("productForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          establishment_id: Number(document.getElementById("prodStore").value),
          name: document.getElementById("prodName").value.trim(),
          price: document.getElementById("prodPrice").value,
          description: document.getElementById("prodDesc").value.trim()
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) { alert(data.error || "Erro ao salvar produto."); return; }
      e.target.reset();
      loadProducts();
    });

    async function loadFinance() {
      const sumBox = document.getElementById("financeSummary");
      const listBox = document.getElementById("financeOrdersList");
      try {
        const res = await fetch("/api/admin/finance");
        if (!res.ok) return;
        const data = await res.json();
        const cfg = data.config || {};
        const t = data.totals || {};

        document.getElementById("storeFeePct").value = cfg.store_fee_pct ?? 10;
        document.getElementById("courierFeePct").value = cfg.courier_fee_pct ?? 15;
        document.getElementById("payoutDest").value = cfg.payout_dest || "";

        sumBox.innerHTML = `
          <div class="item-row">
            <div><strong>Produtos (bruto):</strong> ${fmtBRL(t.gross_sales)} • <strong>Entregas (bruto):</strong> ${fmtBRL(t.gross_delivery_fees)}</div>
            <div class="muted" style="margin:4px 0 0;"><strong>Lucro / taxas da central:</strong> ${fmtBRL(t.platform_earnings)}</div>
          </div>
          <div class="item-row">
            <div><strong>A repassar às lojas (pendente):</strong> ${fmtBRL(t.stores_pending)}</div>
            <div class="muted" style="margin:4px 0 0;">Já pago às lojas: ${fmtBRL(t.stores_paid)} (Total líquido lojas: ${fmtBRL(t.stores_net_earnings)})</div>
          </div>
          <div class="item-row">
            <div><strong>A repassar aos entregadores (pendente):</strong> ${fmtBRL(t.couriers_pending)}</div>
            <div class="muted" style="margin:4px 0 0;">Já pago aos entregadores: ${fmtBRL(t.couriers_paid)} (Total líquido entregadores: ${fmtBRL(t.couriers_net_earnings)})</div>
          </div>
        `;

        const orders = data.orders || [];
        if (!orders.length) {
          listBox.innerHTML = `<div class="muted">Nenhum pedido financeiro registrado.</div>`;
          return;
        }

        listBox.innerHTML = orders.map((o) => `
          <div class="item-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong>${o.order_code} • ${o.store_name}</strong>
              <span class="badge">Pgto: ${o.payment_method} (${o.payment_status}) • ${o.status}</span>
            </div>
            <div class="muted" style="margin:6px 0 0;">
              Produtos: ${fmtBRL(o.items_total)} • Entrega: ${fmtBRL(o.delivery_fee)} • <strong>Central: ${fmtBRL(o.platform_fee)}</strong>
            </div>
            <div class="muted" style="margin:4px 0 0;">
              <strong>Loja (${o.store_payout_info || "sem Pix/conta"}):</strong> ${fmtBRL(o.store_net_earning)} —
              <span class="badge">${o.store_payout_paid ? "Repasse Loja: PAGO" : "Repasse Loja: PENDENTE"}</span>
            </div>
            <div class="muted" style="margin:4px 0 0;">
              <strong>Entregador ${o.courier_name || "-"} (${o.courier_payout_info || "sem Pix/conta"}):</strong> ${fmtBRL(o.courier_net_earning)} —
              <span class="badge">${o.courier_payout_paid ? "Repasse Entregador: PAGO" : "Repasse Entregador: PENDENTE"}</span>
            </div>
            <div class="row-actions">
              <button class="btn btn-sm" type="button" onclick="togglePayout(${o.id}, 'store', ${!o.store_payout_paid})">
                ${o.store_payout_paid ? "Marcar Loja Pendente" : "Marcar Loja Paga"}
              </button>
              <button class="btn btn-sm" type="button" onclick="togglePayout(${o.id}, 'courier', ${!o.courier_payout_paid})">
                ${o.courier_payout_paid ? "Marcar Entregador Pendente" : "Marcar Entregador Pago"}
              </button>
            </div>
          </div>
        `).join("");
      } catch (_) {}
    }

    async function togglePayout(orderId, target, paid) {
      const res = await fetch(`/api/admin/orders/${orderId}/payout`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target, paid })
      });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) {
        alert(d.error || "Erro ao atualizar repasse.");
        return;
      }
      await loadFinance();
    }

    document.getElementById("financeConfigForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        store_fee_pct: parseFloat(document.getElementById("storeFeePct").value || "0"),
        courier_fee_pct: parseFloat(document.getElementById("courierFeePct").value || "0"),
        payout_dest: document.getElementById("payoutDest").value.trim()
      };
      const res = await fetch("/api/admin/config", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) {
        alert(d.error || "Erro ao salvar taxas.");
        return;
      }
      alert("Taxas e destino da central salvos!");
      await loadFinance();
    });

    function refreshAll() {
      loadProducts();
      loadCouriers();
      loadStores();
      loadOrders();
      loadFinance();
    }

    document.getElementById("refreshAllBtn").addEventListener("click", refreshAll);
    refreshAll();
  </script>
</body>
</html>
```[cite: 12]

Basta substituir os dois ficheiros no teu projeto, enviar para o repositório/Render e aguardar o *deploy* para usares a aba **6. Financeiro**[cite: 11, 12]. Se surgir algum erro ou quiseres mexer em mais alguma parte, avisa.
