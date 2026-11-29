import os
from datetime import datetime
import requests
from flask import jsonify, request
from sqlalchemy import inspect, text

# ---------------------------------------------------------------------------
# CONFIGURAÇÃO DO GATEWAY DE SPLIT AUTOMÁTICO (EXEMPLO: MERCADO PAGO / ASAAS)
# Defina no ambiente do Render (ou .env):
#   SPLIT_GATEWAY_PROVIDER = "mercadopago" | "asaas" | "webhook"
#   MP_ACCESS_TOKEN = "APP_USR-..."
#   ASAAS_API_KEY = "$aact_..."
#   SPLIT_WEBHOOK_URL = "https://..."
#   SPLIT_WEBHOOK_TOKEN = "..."
# ---------------------------------------------------------------------------
SPLIT_GATEWAY_PROVIDER = os.environ.get("SPLIT_GATEWAY_PROVIDER", "mercadopago").strip().lower()
MP_ACCESS_TOKEN = os.environ.get("MP_ACCESS_TOKEN", "").strip()
ASAAS_API_KEY = os.environ.get("ASAAS_API_KEY", "").strip()
SPLIT_WEBHOOK_URL = os.environ.get("SPLIT_WEBHOOK_URL", "").strip()
SPLIT_WEBHOOK_TOKEN = os.environ.get("SPLIT_WEBHOOK_TOKEN", "").strip()


def ensure_split_columns(app, db):
    """Garante colunas de split no modelo Order caso já exista tabela orders."""
    with app.app_context():
        insp = inspect(db.engine)
        pg = db.engine.dialect.name == "postgresql"
        extra_cols = [
            ("payment_provider", "VARCHAR(40)"),
            ("external_payment_id", "VARCHAR(120)"),
            ("split_status", "VARCHAR(40)"),
            ("split_raw_json", "TEXT"),
            ("split_updated_at", "TIMESTAMP"),
        ]
        if not insp.has_table("orders"):
            return
        have = {c["name"] for c in insp.get_columns("orders")}
        with db.engine.begin() as conn:
            for col_name, ddl in extra_cols:
                if col_name not in have:
                    conn.execute(
                        text(
                            f"ALTER TABLE orders ADD COLUMN {'IF NOT EXISTS ' if pg else ''}{col_name} {ddl}"
                        )
                    )


def build_split_breakdown(order, store_est=None, courier_obj=None, platform_dest=""):
    """
    Calcula os valores exatos que devem cair para:
      1) Loja (valor líquido dos produtos)
      2) Motoboy (valor líquido da entrega)
      3) Plataforma / Admin (soma das comissões/taxas)
    """
    gross_amount = round(float(order.items_total or 0.0) + float(order.delivery_fee or 0.0), 2)
    store_net = round(float(order.store_net_earning or 0.0), 2)
    courier_net = round(float(order.courier_net_earning or 0.0), 2)
    platform_fee = round(float(order.platform_fee or 0.0), 2)

    # Ajuste de centavos para garantir soma exata igual ao total pago pelo cliente
    diff = round(gross_amount - (store_net + courier_net + platform_fee), 2)
    if abs(diff) <= 0.05:
        platform_fee = round(max(0.0, platform_fee + diff), 2)

    return {
        "order_id": order.id,
        "order_code": order.order_code,
        "gross_amount": gross_amount,
        "currency": "BRL",
        "platform": {
            "amount": platform_fee,
            "destination": platform_dest or "",
        },
        "store": {
            "id": store_est.id if store_est else order.store_id,
            "name": store_est.store_name if store_est else order.store_name,
            "amount": store_net,
            "destination": (store_est.payout_info or "") if store_est else "",
        },
        "courier": {
            "id": courier_obj.id if courier_obj else order.courier_id,
            "name": courier_obj.full_name if courier_obj else "",
            "amount": courier_net,
            "destination": (courier_obj.payout_info or "") if courier_obj else "",
        },
    }


def _create_mercadopago_split_payment(order, breakdown, payer_email=""):
    """
    Exemplo de criação de pagamento Pix via Mercado Pago com marketplace_fee (comissão da plataforma).
    Para split multi-recebedor direto em subcontas/parceiros, utilize o split/transferência do seu gateway.
    """
    if not MP_ACCESS_TOKEN:
        return {"ok": False, "error": "MP_ACCESS_TOKEN não configurado."}

    url = "https://api.mercadopago.com/v1/payments"
    headers = {
        "Authorization": f"Bearer {MP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": f"rotasabor-order-{order.id}-{order.order_code}",
    }
    payload = {
        "transaction_amount": breakdown["gross_amount"],
        "description": f"Pedido {order.order_code} - {order.store_name}",
        "payment_method_id": "pix",
        "payer": {
            "email": payer_email or "cliente@rotasabor.com.br",
            "first_name": (order.client_name or "Cliente").split(" ")[0],
        },
        "marketplace_fee": breakdown["platform"]["amount"],
        "metadata": {
            "order_id": order.id,
            "order_code": order.order_code,
            "store_amount": breakdown["store"]["amount"],
            "store_dest": breakdown["store"]["destination"],
            "courier_amount": breakdown["courier"]["amount"],
            "courier_dest": breakdown["courier"]["destination"],
            "platform_dest": breakdown["platform"]["destination"],
        },
    }
    resp = requests.post(url, json=payload, headers=headers, timeout=20)
    data = resp.json() if resp.content else {}
    if resp.status_code not in (200, 201):
        return {"ok": False, "error": data.get("message") or "Erro no Mercado Pago.", "raw": data}

    tx = (data.get("point_of_interaction") or {}).get("transaction_data") or {}
    return {
        "ok": True,
        "provider": "mercadopago",
        "external_payment_id": str(data.get("id") or ""),
        "status": data.get("status") or "pending",
        "qr_code": tx.get("qr_code"),
        "qr_code_base64": tx.get("qr_code_base64"),
        "ticket_url": tx.get("ticket_url"),
        "raw": data,
    }


def _create_asaas_split_payment(order, breakdown, customer_id="", due_date=""):
    """
    Exemplo de criação de cobrança Pix no Asaas com split automático para loja, motoboy e plataforma.
    Em produção, use os IDs de carteira/walletId (ex.: wal_...) configurados no Asaas.
    """
    if not ASAAS_API_KEY:
        return {"ok": False, "error": "ASAAS_API_KEY não configurada."}

    base_url = os.environ.get("ASAAS_BASE_URL", "https://api.asaas.com/v3").rstrip("/")
    headers = {
        "access_token": ASAAS_API_KEY,
        "Content-Type": "application/json",
    }

    splits = []
    if breakdown["store"]["destination"] and breakdown["store"]["amount"] > 0:
        splits.append({
            "walletId": breakdown["store"]["destination"],
            "fixedValue": breakdown["store"]["amount"],
        })
    if breakdown["courier"]["destination"] and breakdown["courier"]["amount"] > 0:
        splits.append({
            "walletId": breakdown["courier"]["destination"],
            "fixedValue": breakdown["courier"]["amount"],
        })

    payload = {
        "customer": customer_id or os.environ.get("ASAAS_DEFAULT_CUSTOMER_ID", ""),
        "billingType": "PIX",
        "value": breakdown["gross_amount"],
        "dueDate": due_date or datetime.utcnow().strftime("%Y-%m-%d"),
        "description": f"Pedido {order.order_code} - {order.store_name}",
        "externalReference": str(order.id),
        "split": splits,
    }
    resp = requests.post(f"{base_url}/payments", json=payload, headers=headers, timeout=20)
    data = resp.json() if resp.content else {}
    if resp.status_code not in (200, 201):
        return {"ok": False, "error": "Erro ao criar cobrança no Asaas.", "raw": data}

    return {
        "ok": True,
        "provider": "asaas",
        "external_payment_id": str(data.get("id") or ""),
        "status": data.get("status") or "PENDING",
        "invoice_url": data.get("invoiceUrl"),
        "raw": data,
    }


def _dispatch_custom_webhook_split(order, breakdown):
    """Envia a divisão pronta para um serviço externo/orquestrador de pagamento."""
    if not SPLIT_WEBHOOK_URL:
        return {"ok": False, "error": "SPLIT_WEBHOOK_URL não configurada."}

    headers = {"Content-Type": "application/json"}
    if SPLIT_WEBHOOK_TOKEN:
        headers["Authorization"] = f"Bearer {SPLIT_WEBHOOK_TOKEN}"

    resp = requests.post(SPLIT_WEBHOOK_URL, json=breakdown, headers=headers, timeout=20)
    data = resp.json() if resp.content else {}
    if resp.status_code not in (200, 201, 202):
        return {"ok": False, "error": "Falha no webhook de split.", "raw": data}

    return {
        "ok": True,
        "provider": "webhook",
        "external_payment_id": str(data.get("id") or data.get("payment_id") or ""),
        "status": data.get("status") or "split_sent",
        "raw": data,
    }


def execute_order_split(db, order, store_est=None, courier_obj=None, platform_dest="", extra=None):
    """Executa o split no gateway escolhido e grava o resultado no pedido."""
    extra = extra or {}
    breakdown = build_split_breakdown(
        order,
        store_est=store_est,
        courier_obj=courier_obj,
        platform_dest=platform_dest,
    )

    provider = (extra.get("provider") or SPLIT_GATEWAY_PROVIDER).strip().lower()
    if provider == "mercadopago":
        result = _create_mercadopago_split_payment(
            order, breakdown, payer_email=extra.get("payer_email", "")
        )
    elif provider == "asaas":
        result = _create_asaas_split_payment(
            order,
            breakdown,
            customer_id=extra.get("customer_id", ""),
            due_date=extra.get("due_date", ""),
        )
    elif provider == "webhook":
        result = _dispatch_custom_webhook_split(order, breakdown)
    else:
        result = {"ok": False, "error": f"Provedor de split desconhecido: {provider}"}

    order.payment_provider = provider
    order.external_payment_id = result.get("external_payment_id") or order.external_payment_id
    order.split_status = "SPLIT_OK" if result.get("ok") else "SPLIT_ERROR"
    order.split_updated_at = datetime.utcnow()
    db.session.commit()

    return {"breakdown": breakdown, "gateway": result}


def register_split_routes(app, db, Order, Establishment, Courier, get_platform_config):
    """Registra rotas de disparo e webhook do split de pagamento no Flask."""

    @app.post("/api/orders/<int:order_id>/split")
    def api_order_split(order_id):
        order = db.get_or_404(Order, order_id)
        store_est = db.session.get(Establishment, order.store_id) if order.store_id else None
        courier_obj = db.session.get(Courier, order.courier_id) if order.courier_id else None
        cfg = get_platform_config()
        payload = request.get_json(silent=True) or {}
        outcome = execute_order_split(
            db,
            order,
            store_est=store_est,
            courier_obj=courier_obj,
            platform_dest=(cfg.payout_dest or ""),
            extra=payload,
        )
        status_code = 200 if outcome["gateway"].get("ok") else 400
        return jsonify(outcome), status_code

    @app.post("/api/webhooks/payment-split")
    def api_payment_split_webhook():
        if SPLIT_WEBHOOK_TOKEN:
            auth = request.headers.get("Authorization", "")
            token = auth.replace("Bearer ", "").strip()
            if token != SPLIT_WEBHOOK_TOKEN:
                return jsonify({"error": "Token inválido."}), 401

        d = request.get_json(silent=True) or {}
        order_id = d.get("order_id") or d.get("external_reference")
        order = db.session.get(Order, int(order_id)) if str(order_id or "").isdigit() else None
        if not order:
            return jsonify({"error": "Pedido não encontrado."}), 404

        paid_statuses = {"approved", "paid", "received", "confirmed", "settled", "split_done"}
        raw_status = str(d.get("status") or "").strip().lower()
        if raw_status in paid_statuses:
            order.payment_status = "Pago"
            order.split_status = "PAGO_E_DIVIDIDO"
        elif raw_status:
            order.split_status = raw_status.upper()[:40]
        order.split_updated_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"ok": True, "order_id": order.id, "payment_status": order.payment_status})

