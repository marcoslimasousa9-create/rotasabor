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
            stmts = [s.replace("ADD COLUMN ", "ADD COLUMN IF NOT EXISTS ") for s in stmts]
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
    }


def _mp_request(method, path, payload=None, idempotency_key=None):
    url = f"https://api.mercadopago.com{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = _mp_headers()
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else {"error": raw}
        except Exception:
            parsed = {"error": raw}
        return exc.code, parsed
    except Exception as exc:
        return 502, {"error": str(exc)}


def _to_cents(value):
    return int(round(max(0.0, float(value or 0.0)) * 100))


def _digits(value):
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _extract_pix_data(mp_resp):
    td = (mp_resp or {}).get("point_of_interaction", {}).get("transaction_data", {}) or {}
    return {
        "qr_code": td.get("qr_code") or "",
        "qr_code_base64": td.get("qr_code_base64") or "",
        "ticket_url": td.get("ticket_url") or "",
    }


def _apply_mp_status_to_order(order, mp_payment, db):
    status = str((mp_payment or {}).get("status") or "").lower()
    order.payment_provider = "mercadopago_pix"
    order.external_payment_id = str(mp_payment.get("id") or order.external_payment_id or "")
    order.split_raw_json = json.dumps(mp_payment, ensure_ascii=False)
    order.split_updated_at = datetime.utcnow()

    if status == "approved":
        order.payment_status = "Pago"
        order.split_status = "approved"
    elif status in ("cancelled", "rejected", "refunded", "charged_back"):
        order.payment_status = "Cancelado"
        order.split_status = status
    else:
        order.payment_status = "Aguardando Pix"
        order.split_status = status or "pending"

    db.session.commit()


def create_pix_charge_for_order(order, db, Establishment=None, Courier=None, get_platform_config=None):
    """Cria a cobrança Pix do pedido (via Mercado Pago quando configurado ou modo local/teste)."""
    total_amount = round(max(0.01, float(order.items_total or 0.0) + float(order.delivery_fee or 0.0)), 2)
    digits = _digits(order.client_phone)
    if len(digits) >= 10:
        area_code = digits[2:4] if digits.startswith("55") and len(digits) >= 12 else digits[:2]
        number = digits[4:] if digits.startswith("55") and len(digits) >= 12 else digits[2:]
    else:
        area_code, number = "17", "999999999"

    name_parts = [p for p in str(order.client_name or "Cliente").strip().split() if p]
    first_name = name_parts[0]
    last_name = " ".join(name_parts[1:]) or "RotaSabor"

    split_meta = {
        "items_total": round(float(order.items_total or 0.0), 2),
        "delivery_fee": round(float(order.delivery_fee or 0.0), 2),
        "platform_fee": round(float(order.platform_fee or 0.0), 2),
        "store_net_earning": round(float(order.store_net_earning or 0.0), 2),
        "courier_net_earning": round(float(order.courier_net_earning or 0.0), 2),
    }

    if get_platform_config:
        try:
            cfg = get_platform_config()
            split_meta["platform_payout_dest"] = cfg.payout_dest or ""
        except Exception:
            pass

    if Establishment and order.store_id:
        est = db.session.get(Establishment, order.store_id)
        if est:
            split_meta["store_payout_info"] = est.payout_info or ""

    if Courier and order.courier_id:
        cur = db.session.get(Courier, order.courier_id)
        if cur:
            split_meta["courier_payout_info"] = cur.payout_info or ""

    if MP_ACCESS_TOKEN:
        payload = {
            "transaction_amount": total_amount,
            "description": f"Pedido {order.order_code} - {order.store_name}",
            "payment_method_id": "pix",
            "external_reference": str(order.id),
            "metadata": {"order_id": order.id, "order_code": order.order_code, "split": split_meta},
            "payer": {
                "first_name": first_name,
                "last_name": last_name,
                "phone": {"area_code": area_code, "number": number},
            },
        }
        if MP_NOTIFICATION_URL:
            payload["notification_url"] = MP_NOTIFICATION_URL

        status_code, mp_resp = _mp_request(
            "POST",
            "/v1/payments",
            payload=payload,
            idempotency_key=f"rotasabor-pix-{order.id}",
        )
        if status_code not in (200, 201):
            return {
                "ok": False,
                "error": mp_resp.get("message") or mp_resp.get("error") or "Falha ao gerar Pix.",
                "details": mp_resp,
            }
        _apply_mp_status_to_order(order, mp_resp, db)
        pix_data = _extract_pix_data(mp_resp)
        return {
            "ok": True,
            "mode": "mercadopago",
            "payment_id": order.external_payment_id,
            "payment_status": order.payment_status,
            "split": split_meta,
            **pix_data,
        }

    # Modo sem token externo: registra cobrança local pendente para testes imediatos
    sim_id = f"pix_local_{order.id}"
    order.payment_provider = "local_pix"
    order.external_payment_id = sim_id
    order.payment_status = "Pago" if MP_AUTO_APPROVE_SANDBOX else "Aguardando Pix"
    order.split_status = "approved" if MP_AUTO_APPROVE_SANDBOX else "pending"
    order.split_raw_json = json.dumps(
        {
            "id": sim_id,
            "order_id": order.id,
            "order_code": order.order_code,
            "amount": total_amount,
            "split": split_meta,
        },
        ensure_ascii=False,
    )
    order.split_updated_at = datetime.utcnow()
    db.session.commit()

    return {
        "ok": True,
        "mode": "local_test",
        "payment_id": sim_id,
        "payment_status": order.payment_status,
        "split": split_meta,
        "qr_code": f"0002010102122668BR.GOV.BCB.PIX0146rotasabor-{order.order_code.lower()}@pix.local5204000053039865802BR5913ROTASABOR6009CATANDUVA62070503***6304",
        "qr_code_base64": "",
        "ticket_url": "",
    }


def _verify_webhook_signature(req):
    if not MP_WEBHOOK_SECRET:
        return True
    sig_header = req.headers.get("x-signature", "")
    req_id = req.headers.get("x-request-id", "")
    data_id = (req.args.get("data.id") or req.args.get("id") or "").strip()
    parts = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts[k.strip()] = v.strip()
    ts = parts.get("ts", "")
    v1 = parts.get("v1", "")
    if not ts or not v1 or not data_id:
        return False
    manifest = f"id:{data_id};request-id:{req_id};ts:{ts};"
    digest = hmac.new(MP_WEBHOOK_SECRET.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, v1)


def register_split_routes(app, db, Order, Establishment, Courier, get_platform_config):
    @app.post("/api/payments/pix/create")
    def api_create_pix():
        d = request.get_json(silent=True) or {}
        order_id = d.get("order_id")
        token = str(d.get("tracking_token") or "").strip()
        order = db.session.get(Order, order_id) if order_id else None
        if not order and token:
            order = Order.query.filter_by(tracking_token=token).first()
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404
        if token and order.tracking_token and not hmac.compare_digest(token, order.tracking_token):
            if session_role() != "admin":
                return jsonify({"error": "Token inválido para este pedido."}), 403

        result = create_pix_charge_for_order(order, db, Establishment, Courier, get_platform_config)
        if not result.get("ok"):
            return jsonify({"error": result.get("error") or "Erro ao gerar Pix.", "details": result.get("details")}), 400
        return jsonify(result), 201

    @app.post("/api/payments/pix/confirm")
    def api_confirm_pix_test():
        """Confirma pagamento Pix em ambiente de testes locais (sem MP_ACCESS_TOKEN)."""
        if MP_ACCESS_TOKEN:
            return jsonify({"error": "Confirmação manual desativada quando MP_ACCESS_TOKEN está ativo."}), 400
        d = request.get_json(silent=True) or {}
        order_id = d.get("order_id")
        token = str(d.get("tracking_token") or "").strip()
        order = db.session.get(Order, order_id) if order_id else None
        if not order and token:
            order = Order.query.filter_by(tracking_token=token).first()
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404

        order.payment_status = "Pago"
        order.split_status = "approved"
        order.split_updated_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"ok": True, "order_id": order.id, "payment_status": order.payment_status})

    @app.get("/api/admin/split/summary")
    def api_split_summary():
        if session_role() != "admin":
            return jsonify({"error": "Acesso restrito ao administrador."}), 403
        cfg = get_platform_config()
        orders = Order.query.filter(Order.status != "Cancelado").all()
        items_sum = round(sum(float(o.items_total or 0.0) for o in orders), 2)
        fee_sum = round(sum(float(o.delivery_fee or 0.0) for o in orders), 2)
        platform_sum = round(sum(float(o.platform_fee or 0.0) for o in orders), 2)
        store_sum = round(sum(float(o.store_net_earning or 0.0) for o in orders), 2)
        courier_sum = round(sum(float(o.courier_net_earning or 0.0) for o in orders), 2)

        return jsonify({
            "config": {
                "store_fee_pct": cfg.store_fee_pct,
                "courier_fee_pct": cfg.courier_fee_pct,
                "payout_dest": cfg.payout_dest or "",
            },
            "totals": {
                "orders_count": len(orders),
                "items_total": items_sum,
                "delivery_fee_total": fee_sum,
                "platform_fee_total": platform_sum,
                "store_net_total": store_sum,
                "courier_net_total": courier_sum,
                "gross_total": round(items_sum + fee_sum, 2),
                "gross_cents": _to_cents(items_sum + fee_sum),
            },
        })

    @app.post("/api/payments/webhook")
    def api_payment_webhook():
        if not _verify_webhook_signature(request):
            return jsonify({"error": "Assinatura inválida."}), 401
        payload = request.get_json(silent=True) or {}
        payment_id = str(
            (payload.get("data") or {}).get("id")
            or request.args.get("data.id")
            or request.args.get("id")
            or ""
        ).strip()
        if not payment_id:
            return jsonify({"ok": True, "ignored": "missing_payment_id"})

        order = Order.query.filter_by(external_payment_id=payment_id).first()
        if MP_ACCESS_TOKEN:
            status_code, mp_payment = _mp_request("GET", f"/v1/payments/{payment_id}")
            if status_code == 200 and isinstance(mp_payment, dict):
                if not order and mp_payment.get("external_reference"):
                    try:
                        order = db.session.get(Order, int(mp_payment["external_reference"]))
                    except Exception:
                        order = None
                if order:
                    _apply_mp_status_to_order(order, mp_payment, db)
                    return jsonify({"ok": True, "order_id": order.id, "payment_status": order.payment_status})

        return jsonify({"ok": True, "payment_id": payment_id})


def session_role():
    from flask import session
    return session.get("role")
```[cite: 2, 3]

---

### Como ligar no `create_order()` do `app-v2.py`

Logo após `db.session.commit()` (e antes de montar o `out` de retorno) dentro de `create_order()` em `app-v2.py`, adicione este bloco[cite: 2]:

```python
    pix_info = None
    if pay == "Pix":
        from payment_split import create_pix_charge_for_order
        pix_info = create_pix_charge_for_order(order, db, Establishment, Courier, get_platform_config)
