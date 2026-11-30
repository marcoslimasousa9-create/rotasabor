import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
from datetime import datetime

from flask import jsonify, request

MP_ACCESS_TOKEN = os.environ.get("MP_ACCESS_TOKEN", "").strip()
MP_WEBHOOK_SECRET = os.environ.get("MP_WEBHOOK_SECRET", "").strip()
MP_NOTIFICATION_URL = os.environ.get("MP_NOTIFICATION_URL", "").strip()
MP_AUTO_APPROVE_SANDBOX = os.environ.get("MP_AUTO_APPROVE_SANDBOX", "").strip().lower() in ("1", "true", "yes")


def ensure_split_columns(app, db):
    """Garante colunas de split/pagamento na tabela orders sem quebrar bancos existentes."""
    with app.app_context():
        dialect = db.engine.dialect.name
        is_pg = dialect == "postgresql"
        stmts = [
            "ALTER TABLE orders ADD COLUMN payment_provider VARCHAR(40)",
            "ALTER TABLE orders ADD COLUMN external_payment_id VARCHAR(120)",
            "ALTER TABLE orders ADD COLUMN split_status VARCHAR(40)",
            "ALTER TABLE orders ADD COLUMN split_raw_json TEXT",
            "ALTER TABLE orders ADD COLUMN split_updated_at TIMESTAMP",
        ]
        if is_pg:
            stmts = [s.replace("ALTER TABLE ", "ALTER TABLE IF NOT EXISTS ") for s in stmts]
        with db.engine.begin() as conn:
            for sql in stmts:
                try:
                    conn.execute(db.text(sql))
                except Exception:
                    pass


def _mp_headers():
    return {
        "Authorization": f"Bearer {MP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": os.urandom(16).hex(),
    }


def _mp_request(method, path, payload=None):
    if not MP_ACCESS_TOKEN:
        raise RuntimeError("MP_ACCESS_TOKEN não configurado no ambiente.")
    url = f"https://api.mercadopago.com{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=_mp_headers(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Erro Mercado Pago ({exc.code}): {err_body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Falha de conexão com Mercado Pago: {exc.reason}") from exc


def build_split_breakdown(order, Establishment, Courier, get_platform_config):
    """Calcula os valores e destinos do split (plataforma, loja e entregador)."""
    cfg = get_platform_config()
    items_total = round(float(order.items_total or 0.0), 2)
    delivery_fee = round(float(order.delivery_fee or 0.0), 2)
    gross_total = round(items_total + delivery_fee, 2)

    store_fee_pct = float(cfg.store_fee_pct or 0.0)
    courier_fee_pct = float(cfg.courier_fee_pct or 0.0)

    platform_from_store = round(items_total * (store_fee_pct / 100.0), 2)
    platform_from_courier = round(delivery_fee * (courier_fee_pct / 100.0), 2)
    platform_fee = round(float(order.platform_fee or (platform_from_store + platform_from_courier)), 2)

    store_net = round(
        float(order.store_net_earning if order.store_net_earning is not None else max(0.0, items_total - platform_from_store)),
        2,
    )
    courier_net = round(
        float(order.courier_net_earning if order.courier_net_earning is not None else max(0.0, delivery_fee - platform_from_courier)),
        2,
    )

    store = db_get_establishment(Establishment, order.store_id)
    courier = db_get_courier(Courier, order.courier_id)

    return {
        "gross_total": gross_total,
        "items_total": items_total,
        "delivery_fee": delivery_fee,
        "platform_fee": platform_fee,
        "platform_payout_dest": cfg.payout_dest or "",
        "store_id": order.store_id,
        "store_name": order.store_name,
        "store_net_earning": store_net,
        "store_payout_info": (store.payout_info if store else "") or "",
        "courier_id": order.courier_id,
        "courier_name": (courier.full_name if courier else "") or "",
        "courier_net_earning": courier_net,
        "courier_payout_info": (courier.payout_info if courier else "") or "",
    }


def db_get_establishment(Establishment, store_id):
    if not store_id:
        return None
    try:
        return Establishment.query.get(store_id)
    except Exception:
        return None


def db_get_courier(Courier, courier_id):
    if not courier_id:
        return None
    try:
        return Courier.query.get(courier_id)
    except Exception:
        return None


def create_pix_charge_for_order(order, db, Establishment, Courier, get_platform_config):
    """Cria cobrança Pix no Mercado Pago e salva metadados de split no pedido."""
    breakdown = build_split_breakdown(order, Establishment, Courier, get_platform_config)
    amount = breakdown["gross_total"]
    if amount <= 0:
        raise ValueError("Valor total do pedido inválido para Pix.")

    digits = "".join(ch for ch in (order.client_phone or "") if ch.isdigit())
    area_code = digits[2:4] if len(digits) >= 12 and digits.startswith("55") else (digits[:2] if len(digits) >= 10 else "11")
    number = digits[-9:] if len(digits) >= 9 else "999999999"

    name_parts = (order.client_name or "Cliente RotaSabor").strip().split()
    first_name = name_parts[0]
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else "Cliente"

    payload = {
        "transaction_amount": amount,
        "description": f"Pedido {order.order_code} - {order.store_name}",
        "payment_method_id": "pix",
        "external_reference": str(order.id),
        "payer": {
            "email": f"pedido.{order.id}@rotasabor.com.br",
            "first_name": first_name,
            "last_name": last_name,
            "phone": {
                "area_code": area_code,
                "number": number,
            },
        },
        "metadata": {
            "order_id": order.id,
            "order_code": order.order_code,
            "split": breakdown,
        },
    }
    if MP_NOTIFICATION_URL:
        payload["notification_url"] = MP_NOTIFICATION_URL

    mp_resp = _mp_request("POST", "/v1/payments", payload)
    tx_data = ((mp_resp.get("point_of_interaction") or {}).get("transaction_data") or {})

    order.payment_method = "Pix"
    order.payment_provider = "mercadopago"
    order.external_payment_id = str(mp_resp.get("id") or "")
    mp_status = (mp_resp.get("status") or "pending").lower()

    if mp_status == "approved":
        order.payment_status = "Pago"
        order.split_status = "Aprovado (aguardando repasse)"
    else:
        order.payment_status = "Aguardando Pix"
        order.split_status = "Pix pendente"

    order.split_raw_json = json.dumps(
        {
            "mp_payment": mp_resp,
            "split_breakdown": breakdown,
        },
        ensure_ascii=False,
    )
    order.split_updated_at = datetime.utcnow()
    db.session.commit()

    return {
        "provider": "mercadopago",
        "payment_id": order.external_payment_id,
        "status": mp_status,
        "payment_status": order.payment_status,
        "amount": amount,
        "qr_code": tx_data.get("qr_code") or "",
        "qr_code_base64": tx_data.get("qr_code_base64") or "",
        "ticket_url": tx_data.get("ticket_url") or "",
        "split": breakdown,
    }


def _verify_webhook_signature(raw_body, headers):
    """Valida assinatura HMAC do webhook do Mercado Pago quando MP_WEBHOOK_SECRET está definido."""
    if not MP_WEBHOOK_SECRET:
        return True

    sig_header = headers.get("x-signature", "")
    request_id = headers.get("x-request-id", "")
    data_id = (request.args.get("data.id") or "").strip()

    parts = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts[k.strip()] = v.strip()

    ts = parts.get("ts", "")
    v1 = parts.get("v1", "")
    if not ts or not v1:
        return False

    manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
    expected = hmac.new(
        MP_WEBHOOK_SECRET.encode("utf-8"),
        manifest.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, v1)


def sync_payment_status_from_mp(payment_id, order, db, Establishment, Courier, get_platform_config):
    mp_resp = _mp_request("GET", f"/v1/payments/{payment_id}")
    mp_status = (mp_resp.get("status") or "").lower()
    breakdown = build_split_breakdown(order, Establishment, Courier, get_platform_config)

    order.payment_provider = "mercadopago"
    order.external_payment_id = str(mp_resp.get("id") or payment_id)

    if mp_status == "approved":
        order.payment_status = "Pago"
        if not order.split_status or "repasse" not in order.split_status.lower():
            order.split_status = "Aprovado (aguardando repasse)"
    elif mp_status in ("cancelled", "rejected", "refunded", "charged_back"):
        order.payment_status = "Cancelado/Estornado"
        order.split_status = f"Pagamento {mp_status}"
    else:
        order.payment_status = "Aguardando Pix"
        order.split_status = "Pix pendente"

    order.split_raw_json = json.dumps(
        {
            "mp_payment": mp_resp,
            "split_breakdown": breakdown,
        },
        ensure_ascii=False,
    )
    order.split_updated_at = datetime.utcnow()
    db.session.commit()

    return {
        "order_id": order.id,
        "order_code": order.order_code,
        "payment_id": order.external_payment_id,
        "mp_status": mp_status,
        "payment_status": order.payment_status,
        "split_status": order.split_status,
        "split": breakdown,
    }


def register_split_routes(app, db, Order, Establishment, Courier, get_platform_config):
    @app.post("/api/payments/pix/create")
    def api_create_pix():
        data = request.get_json(silent=True) or {}
        order_id = data.get("order_id")
        if not order_id:
            return jsonify({"error": "order_id é obrigatório."}), 400

        order = Order.query.get(order_id)
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404

        try:
            pix_data = create_pix_charge_for_order(order, db, Establishment, Courier, get_platform_config)
            return jsonify({"ok": True, "order_id": order.id, "order_code": order.order_code, "pix": pix_data})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/payments/pix/status/<int:order_id>")
    def api_pix_status(order_id):
        order = Order.query.get(order_id)
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404

        if order.external_payment_id and MP_ACCESS_TOKEN:
            try:
                info = sync_payment_status_from_mp(
                    order.external_payment_id, order, db, Establishment, Courier, get_platform_config
                )
                return jsonify({"ok": True, **info})
            except Exception as exc:
                return jsonify({"error": str(exc)}), 400

        breakdown = build_split_breakdown(order, Establishment, Courier, get_platform_config)
        return jsonify(
            {
                "ok": True,
                "order_id": order.id,
                "order_code": order.order_code,
                "payment_id": order.external_payment_id or "",
                "payment_status": order.payment_status,
                "split_status": order.split_status or "Pendente",
                "split": breakdown,
            }
        )

    @app.post("/api/payments/mercadopago/webhook")
    def api_mp_webhook():
        raw_body = request.get_data(cache=True) or b""
        if not _verify_webhook_signature(raw_body, request.headers):
            return jsonify({"error": "Assinatura inválida."}), 401

        body = request.get_json(silent=True) or {}
        topic = (body.get("type") or request.args.get("type") or request.args.get("topic") or "").lower()
        data_obj = body.get("data") or {}
        payment_id = str(data_obj.get("id") or request.args.get("data.id") or body.get("id") or "").strip()

        if topic and topic not in ("payment", "merchant_order"):
            return jsonify({"ok": True, "ignored": topic}), 200

        if not payment_id:
            return jsonify({"ok": True, "ignored": "missing_id"}), 200

        order = Order.query.filter_by(external_payment_id=payment_id).first()
        if not order:
            return jsonify({"ok": True, "ignored": "order_not_found"}), 200

        try:
            info = sync_payment_status_from_mp(
                payment_id, order, db, Establishment, Courier, get_platform_config
            )
            return jsonify({"ok": True, **info}), 200
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.post("/api/payments/split/mark-settled/<int:order_id>")
    def api_mark_split_settled(order_id):
        order = Order.query.get(order_id)
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404

        data = request.get_json(silent=True) or {}
        note = (data.get("note") or "").strip()
        breakdown = build_split_breakdown(order, Establishment, Courier, get_platform_config)

        order.payment_status = "Pago"
        order.split_status = "Repasses concluídos"
        order.split_updated_at = datetime.utcnow()
        order.split_raw_json = json.dumps(
            {
                "settled_manually": True,
                "note": note,
                "settled_at": datetime.utcnow().isoformat(),
                "split_breakdown": breakdown,
            },
            ensure_ascii=False,
        )
        db.session.commit()

        return jsonify(
            {
                "ok": True,
                "order_id": order.id,
                "order_code": order.order_code,
                "payment_status": order.payment_status,
                "split_status": order.split_status,
                "split": breakdown,
            }
        )
