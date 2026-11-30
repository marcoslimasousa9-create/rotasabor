<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes" />
  <title>RotaSabor — Pedidos Online</title>
  <meta name="theme-color" content="#ffffff" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="mobile-web-app-capable" content="yes" />
  <link rel="manifest" href="/static/manifest-cliente.json" />
  <link rel="icon" type="image/svg+xml" href="/static/icon.svg" />
  <style>
    :root {
      --bg: #ffffff;
      --surface: #ffffff;
      --surface-soft: #f3f4f6;
      --surface-mint: #ecfdf5;
      --surface-warm: #fefce8;
      --border: #e5e7eb;
      --text: #111827;
      --muted: #4b5563;
      --green: #16a34a;
      --yellow: #facc15;
      --yellow-soft: #fef08a;
    }

    * {
      box-sizing: border-box;
      -webkit-tap-highlight-color: transparent;
      -webkit-text-size-adjust: 100%;
      text-size-adjust: 100%;
    }

    html, body {
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 18px;
      background: var(--bg);
      color: var(--text);
      padding-bottom: 136px;
    }

    .topbar {
      position: sticky;
      top: 0;
      z-index: 30;
      background: rgba(255, 255, 255, 0.98);
      border-bottom: 1.5px solid var(--border);
      padding: 12px 14px;
    }

    .topbar-inner { max-width: 1160px; margin: 0 auto; }

    .addr-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 10px;
    }

    .addr-btn {
      background: transparent;
      border: none;
      padding: 4px 0;
      color: var(--text);
      font-size: 18px;
      font-weight: 900;
      display: flex;
      align-items: center;
      gap: 8px;
      cursor: pointer;
      max-width: 74%;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .addr-btn span:first-child { font-size: 26px; }

    .cart-top-btn {
      background: var(--surface-soft);
      border: 1.5px solid var(--border);
      color: var(--text);
      border-radius: 999px;
      padding: 8px 16px;
      font-size: 18px;
      font-weight: 900;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }

    .cart-top-btn span:first-child { font-size: 24px; }

    .search-input-wrap {
      display: flex;
      align-items: center;
      gap: 10px;
      background: var(--surface-soft);
      border-radius: 14px;
      padding: 12px 14px;
    }

    .search-input-wrap span { font-size: 24px; }

    .search-input-wrap input {
      width: 100%;
      border: none;
      background: transparent;
      color: var(--text);
      font-size: 18px;
      font-weight: 600;
      outline: none;
      padding: 0;
    }

    .container { max-width: 1160px; margin: 0 auto; padding: 14px 14px; }

    .hero-promo {
      background: linear-gradient(120deg, #052e23 0%, #0d5c42 60%, #15803d 100%);
      color: #ffffff;
      border-radius: 16px;
      padding: 18px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      margin-bottom: 14px;
    }

    .hero-tag {
      display: inline-block;
      background: var(--yellow);
      color: #111827;
      font-size: 13px;
      font-weight: 900;
      padding: 4px 10px;
      border-radius: 6px;
      margin-bottom: 8px;
      text-transform: uppercase;
    }

    .hero-title { margin: 0; font-size: 24px; font-weight: 900; line-height: 1.15; }
    .hero-sub { margin-top: 6px; font-size: 16px; opacity: 0.95; }

    .hero-badge-box {
      background: var(--yellow);
      color: #111827;
      border-radius: 14px;
      padding: 12px 16px;
      text-align: center;
      font-weight: 900;
      flex-shrink: 0;
      line-height: 1.1;
    }

    .cat-row {
      display: flex;
      gap: 14px;
      overflow-x: auto;
      padding-bottom: 8px;
      margin-bottom: 12px;
      scrollbar-width: none;
    }
    .cat-row::-webkit-scrollbar { display: none; }

    .cat-pill-card {
      background: transparent;
      border: none;
      color: var(--text);
      min-width: 98px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      cursor: pointer;
      padding: 6px;
      border-radius: 16px;
      flex-shrink: 0;
      font-size: 18px;
      font-weight: 800;
    }

    .cat-pill-card.active {
      background: var(--surface-mint);
      color: var(--green);
      font-weight: 900;
    }

    .cat-thumb {
      width: 84px;
      height: 84px;
      border-radius: 20px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 46px;
      border: 1.5px solid var(--border);
    }

    .benefits-strip {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 15px;
      font-weight: 800;
      margin-bottom: 12px;
    }

    .benefits-strip span { color: var(--green); font-weight: 900; font-size: 18px; }

    .coupon-cards-row {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin-bottom: 12px;
    }

    .coupon-box {
      background: var(--surface-mint);
      border: 1.5px solid #bbf7d0;
      border-radius: 14px;
      padding: 12px 8px;
      text-align: center;
      cursor: pointer;
    }

    .coupon-off { font-size: 21px; font-weight: 900; color: #15803d; }
    .coupon-sub { font-size: 14px; color: var(--muted); font-weight: 800; margin-top: 3px; }

    .filter-pills {
      display: flex;
      gap: 10px;
      overflow-x: auto;
      padding-bottom: 8px;
      margin-bottom: 12px;
      scrollbar-width: none;
    }
    .filter-pills::-webkit-scrollbar { display: none; }

    .f-pill {
      background: var(--surface-soft);
      border: none;
      color: var(--text);
      border-radius: 999px;
      padding: 10px 18px;
      font-size: 16px;
      font-weight: 800;
      white-space: nowrap;
      cursor: pointer;
      flex-shrink: 0;
    }

    .f-pill.active { background: #111827; color: #ffffff; }

    .stores-grid-wrap { display: grid; grid-template-columns: 1fr; gap: 16px; }
    @media (min-width: 860px) {
      .stores-grid-wrap { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
    }

    .store-block {
      background: var(--surface);
      border: 1.5px solid var(--border);
      border-radius: 18px;
      padding: 14px;
      min-width: 0;
    }

    .store-header-row {
      display: flex;
      gap: 14px;
      align-items: flex-start;
      cursor: pointer;
      margin-bottom: 12px;
    }

    .store-avatar {
      width: 82px;
      height: 82px;
      border-radius: 20px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 44px;
      font-weight: 900;
      color: #ffffff;
      border: 1.5px solid var(--border);
      flex-shrink: 0;
    }

    .store-title { margin: 0; font-size: 22px; font-weight: 900; color: var(--text); line-height: 1.2; }
    .store-rating-line {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      font-size: 16px;
      margin-top: 4px;
      font-weight: 800;
    }

    .star-txt { color: #eab308; font-weight: 900; font-size: 19px; }
    .muted-txt { color: var(--muted); font-weight: 700; font-size: 16px; }
    .strike-price { text-decoration: line-through; color: var(--muted); font-weight: 700; }

    .promo-tags-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }

    .tag-yellow {
      background: var(--yellow-soft);
      color: #111827;
      font-size: 14px;
      font-weight: 900;
      padding: 4px 10px;
      border-radius: 7px;
    }

    .prod-carousel {
      display: flex;
      gap: 12px;
      overflow-x: auto;
      padding-bottom: 4px;
      scrollbar-width: none;
    }
    .prod-carousel::-webkit-scrollbar { display: none; }

    .mini-prod-card { width: 164px; flex-shrink: 0; }

    .mini-img-wrap {
      position: relative;
      width: 164px;
      height: 144px;
      border-radius: 16px;
      overflow: hidden;
      border: 1.5px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 58px;
    }

    .off-badge {
      position: absolute;
      top: 8px;
      left: 8px;
      background: var(--yellow);
      color: #111827;
      font-size: 13px;
      font-weight: 900;
      padding: 4px 9px;
      border-radius: 7px;
    }

    .plus-circle {
      position: absolute;
      right: 8px;
      bottom: 8px;
      width: 42px;
      height: 42px;
      border-radius: 999px;
      border: 1.5px solid #d1d5db;
      background: #ffffff;
      color: #111827;
      font-size: 26px;
      font-weight: 900;
      line-height: 1;
      cursor: pointer;
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.22);
    }

    .mini-price { font-size: 21px; font-weight: 900; color: var(--green); margin-top: 8px; }
    .mini-old { font-size: 15px; color: var(--muted); text-decoration: line-through; font-weight: 700; }
    .mini-name {
      font-size: 17px;
      font-weight: 800;
      color: var(--text);
      margin-top: 3px;
      line-height: 1.25;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }

    .store-detail-banner {
      width: 100%;
      height: 196px;
      border-radius: 18px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 84px;
      color: #ffffff;
      position: relative;
      margin-bottom: 12px;
    }

    .detail-top-overlay {
      position: absolute;
      top: 12px;
      left: 12px;
      right: 12px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    .circle-icon-btn {
      width: 48px;
      height: 48px;
      border-radius: 999px;
      border: 1.5px solid var(--border);
      background: rgba(255, 255, 255, 0.96);
      color: #111827;
      font-size: 24px;
      font-weight: 900;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.16);
    }

    .detail-store-card {
      background: #ffffff;
      border: 1.5px solid var(--border);
      border-radius: 18px;
      padding: 14px;
    }

    .detail-metrics-box {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      background: var(--surface-soft);
      border-radius: 14px;
      padding: 12px;
      margin-top: 12px;
      text-align: center;
    }

    .metric-val { font-size: 18px; font-weight: 900; color: var(--text); }
    .metric-lbl { font-size: 14px; color: var(--muted); font-weight: 800; margin-top: 2px; }

    .detail-tabs {
      display: flex;
      gap: 18px;
      border-bottom: 1.5px solid var(--border);
      margin: 14px 0 8px;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .detail-tabs::-webkit-scrollbar { display: none; }

    .d-tab-btn {
      background: transparent;
      border: none;
      border-bottom: 3.5px solid transparent;
      padding: 10px 2px;
      font-size: 18px;
      font-weight: 900;
      color: var(--muted);
      white-space: nowrap;
      cursor: pointer;
    }

    .d-tab-btn.active { color: var(--text); border-bottom-color: #111827; }

    .menu-row-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 14px 0;
      border-bottom: 1.5px solid var(--border);
    }

    .menu-row-thumb-wrap { position: relative; width: 124px; height: 124px; flex-shrink: 0; }

    .menu-row-thumb {
      width: 124px;
      height: 124px;
      border-radius: 16px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 54px;
      border: 1.5px solid var(--border);
    }

    .card-box {
      background: #ffffff;
      border: 1.5px solid var(--border);
      border-radius: 18px;
      padding: 16px;
      margin-bottom: 14px;
    }

    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }

    label { display: block; font-size: 16px; font-weight: 800; color: var(--muted); margin-bottom: 5px; }

    input, select {
      width: 100%;
      background: var(--surface-soft);
      border: 1.5px solid var(--border);
      color: var(--text);
      border-radius: 12px;
      padding: 12px 14px;
      font-size: 18px;
      font-weight: 600;
    }

    .pix-info-box {
      margin-top: 10px;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--surface-mint);
      border: 1.5px solid #bbf7d0;
      color: var(--text);
      font-size: 16px;
      font-weight: 700;
      line-height: 1.35;
    }

    .btn-primary-green {
      width: 100%;
      border: none;
      border-radius: 14px;
      background: var(--green);
      color: #ffffff;
      font-size: 20px;
      font-weight: 900;
      padding: 15px 18px;
      cursor: pointer;
      margin-top: 14px;
    }

    .floating-promo-bar {
      position: fixed;
      left: 12px;
      right: 12px;
      bottom: 88px;
      max-width: 1140px;
      margin: 0 auto;
      z-index: 25;
      background: var(--surface-warm);
      border: 1.5px solid var(--yellow);
      border-radius: 14px;
      padding: 10px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12);
      font-size: 16px;
      font-weight: 900;
    }

    .bottom-bar {
      position: fixed;
      bottom: 0;
      left: 0;
      right: 0;
      z-index: 30;
      background: #ffffff;
      border-top: 1.5px solid var(--border);
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      padding: 8px 6px;
    }

    .b-nav-btn {
      background: transparent;
      border: none;
      color: var(--muted);
      font-size: 16px;
      font-weight: 800;
      padding: 4px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
    }

    .b-nav-btn span:first-child { font-size: 32px; }
    .b-nav-btn.active { color: #111827; font-weight: 900; }

    .toast {
      position: fixed;
      top: 118px;
      left: 50%;
      transform: translateX(-50%);
      background: #111827;
      color: #ffffff;
      padding: 12px 18px;
      border-radius: 12px;
      font-size: 17px;
      font-weight: 900;
      z-index: 60;
      display: none;
      max-width: 92vw;
      text-align: center;
    }

    .hidden { display: none !important; }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="addr-bar">
        <button class="addr-btn" type="button" id="topAddressBtn">
          <span>📍</span>
          <span id="topAddressLabel">235 Rua Camanducaia, Catanduva - SP</span>
          <span>▾</span>
        </button>
        <button class="cart-top-btn" type="button" id="topCartBtn">
          <span>🛒</span>
          <span id="topCartBadge">0</span>
        </button>
      </div>
      <div class="search-input-wrap">
        <span>🔍</span>
        <input type="search" id="searchInput" placeholder="Buscar lanches, marmitas, pizzas..." />
      </div>
    </div>
  </header>

  <div class="toast" id="toastBox"></div>

  <main class="container">
    <section id="tab-home">
      <div id="homeFeedView">
        <div class="hero-promo">
          <div>
            <span class="hero-tag">OFERTAS DO DIA</span>
            <h1 class="hero-title">Entrega rápida e descontos especiais</h1>
            <div class="hero-sub">Escolha seu restaurante, aproveite cupons e peça em segundos.</div>
          </div>
          <div class="hero-badge-box">
            <div style="font-size:13px;">ATÉ</div>
            <div style="font-size:24px;">R$ 9,90</div>
          </div>
        </div>

        <div class="cat-row" id="categoryStrip"></div>

        <div class="benefits-strip">
          <div><span>✓</span> Entrega grátis</div>
          <div><span>✓</span> Pedido rastreável</div>
          <div><span>✓</span> Horário Garantido ›</div>
        </div>

        <div class="coupon-cards-row">
          <div class="coupon-box" onclick="applyQuickFilter('offers')">
            <div class="coupon-off">60% OFF</div>
            <div class="coupon-sub">Em ofertas hoje</div>
          </div>
          <div class="coupon-box" onclick="applyQuickFilter('free')">
            <div class="coupon-off">Grátis</div>
            <div class="coupon-sub">Entrega selecionada</div>
          </div>
          <div class="coupon-box" onclick="applyQuickFilter('top')">
            <div class="coupon-off">TOP 5.0</div>
            <div class="coupon-sub">Mais avaliados</div>
          </div>
        </div>

        <div class="filter-pills" id="filterPillsRow">
          <button class="f-pill active" data-filter="all" type="button">Ordenar ▾</button>
          <button class="f-pill" data-filter="free" type="button">Entrega grátis</button>
          <button class="f-pill" data-filter="offers" type="button">Ofertas</button>
          <button class="f-pill" data-filter="top" type="button">TOP avaliados</button>
        </div>

        <div class="stores-grid-wrap" id="storesFeedContainer"></div>
      </div>

      <div id="storeDetailView" class="hidden"></div>
    </section>

    <section id="tab-orders" class="hidden">
      <div class="card-box">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <h3 style="margin:0;font-size:22px;font-weight:900;">Sua sacola</h3>
          <button class="f-pill" type="button" onclick="switchMainTab('tab-home')">+ Itens</button>
        </div>
        <div id="cartBox"></div>
        <div style="margin-top:12px;padding-top:10px;border-top:1.5px solid var(--border);">
          <div class="muted-txt" id="subTotalText">Itens: R$ 0,00</div>
          <div class="muted-txt" id="deliveryFeeText">Taxa de entrega: R$ 0,00</div>
          <div style="font-size:22px;font-weight:900;margin-top:6px;" id="totalOrderText">Total: R$ 0,00</div>
        </div>
      </div>

      <div class="card-box">
        <h3 style="margin:0 0 10px;font-size:22px;font-weight:900;">Dados para entrega</h3>
        <div class="grid-2">
          <div>
            <label for="cliName">Seu nome</label>
            <input type="text" id="cliName" placeholder="Seu nome completo" />
          </div>
          <div>
            <label for="cliPhone">Celular / WhatsApp (com DDD)</label>
            <input type="tel" id="cliPhone" placeholder="(17) 99999-1234" />
          </div>
        </div>
        <div class="grid-2" style="margin-top:10px;">
          <div>
            <label for="cliPayment">Pagamento</label>
            <select id="cliPayment">
              <option value="Cartão na entrega">Cartão na entrega</option>
              <option value="Dinheiro">Dinheiro</option>
              <option value="Pix">Pix</option>
            </select>
          </div>
          <div>
            <label for="cliAddress">Endereço de entrega</label>
            <input type="text" id="cliAddress" placeholder="Rua, número, bairro — Catanduva/SP" />
          </div>
        </div>
        <div class="pix-info-box hidden" id="pixPaymentBox">
          <strong>Pagamento via Pix:</strong> Ao finalizar, o pedido fica registrado com status de pagamento pendente até a confirmação Pix.
        </div>
        <button class="btn-primary-green" type="button" id="sendOrderBtn">Finalizar pedido</button>
      </div>

      <div style="display:flex;justify-content:space-between;align-items:center;margin:12px 0 8px;">
        <h3 style="margin:0;font-size:22px;font-weight:900;">Meus pedidos</h3>
        <button class="f-pill" type="button" id="refreshOrdersBtn">Atualizar</button>
      </div>
      <div id="myOrdersList"></div>
    </section>

    <section id="tab-account" class="hidden">
      <div class="card-box">
        <h3 style="margin:0 0 10px;font-size:22px;font-weight:900;">Minha conta e endereço</h3>
        <div class="grid-2">
          <div>
            <label for="accName">Nome</label>
            <input type="text" id="accName" placeholder="Seu nome" />
          </div>
          <div>
            <label for="accPhone">Telefone / WhatsApp</label>
            <input type="tel" id="accPhone" placeholder="(17) 99999-0000" />
          </div>
        </div>
        <div style="margin-top:10px;">
          <label for="accAddress">Endereço padrão</label>
          <input type="text" id="accAddress" placeholder="Rua, número, bairro — Catanduva/SP" />
        </div>
        <button class="btn-primary-green" type="button" id="saveAccountBtn">Salvar dados</button>
      </div>
    </section>
  </main>

  <div class="floating-promo-bar" id="floatingPromoBar">
    <span>🎁 R$ 7,99 OFF na entrega acima de R$ 20</span>
    <button class="f-pill active" style="padding:7px 16px;font-size:15px;background:var(--yellow);color:#111827;" type="button" onclick="applyQuickFilter('free')">Ver</button>
  </div>

  <nav class="bottom-bar">
    <button class="b-nav-btn active" data-tab="tab-home" type="button">
      <span>🏠</span>
      <span>Início</span>
    </button>
    <button class="b-nav-btn" data-tab="tab-orders" type="button">
      <span>🧾</span>
      <span>Pedidos (<span id="bottomCartCount">0</span>)</span>
    </button>
    <button class="b-nav-btn" data-tab="tab-account" type="button">
      <span>👤</span>
      <span>Conta</span>
    </button>
  </nav>

  <script>
    const CATEGORIES = [
      { id: "marmita", name: "Marmita", emoji: "🍱", bg: "#dcfce7" },
      { id: "lanches", name: "Lanches", emoji: "🍔", bg: "#ffedd5" },
      { id: "pastel", name: "Pastel", emoji: "🥟", bg: "#fef9c3" },
      { id: "pizza", name: "Pizza", emoji: "🍕", bg: "#fee2e2" },
      { id: "doces", name: "Doces", emoji: "🍰", bg: "#f3e8ff" },
      { id: "japonesa", name: "Japonesa", emoji: "🍣", bg: "#e0f2fe" }
    ];

    const SEED_STORES = [
      {
        id: 1,
        name: "Restaurante Original - marmitaria",
        category: "Brasileira, Marmitas",
        rating: "4.8",
        reviews: "sem avaliações",
        delivery_fee: 6.00,
        old_fee: 13.99,
        prep_time: "17-32 min",
        distance: "4,5 km",
        tags: ["Itens até 50% OFF", "Entrega grátis à vontade"],
        logoBg: "#111827",
        logoEmoji: "🍽️",
        bannerBg: "#14532d",
        items: [
          { id: "m1", sec: "Ofertas do dia", tag: "60% OFF", name: "Marmita P - Peito de Frango", desc: "Acompanha arroz branco, feijão carioca, farofa e salada.", price: 9.90, oldPrice: 24.98, emoji: "🍗", bg: "#dcfce7" },
          { id: "m2", sec: "Ofertas do dia", tag: "70% OFF", name: "Marmita M - Contrafilé", desc: "Arroz, feijão, batata frita, contrafilé grelhado e salada.", price: 9.00, oldPrice: 30.00, emoji: "🥩", bg: "#fef3c7" },
          { id: "m3", sec: "Mais vendidos", tag: "40% OFF", name: "Marmita G - Linguiça Costela", desc: "Acompanha arroz branco, feijão carioca, farofa e mandioca.", price: 30.00, oldPrice: 50.00, emoji: "🍖", bg: "#fee2e2" }
        ]
      },
      {
        id: 2,
        name: "Luizão Lanches",
        category: "Lanches, Hambúrguer",
        rating: "5.0",
        reviews: "sem avaliações",
        delivery_fee: 0.00,
        old_fee: 9.99,
        prep_time: "13-28 min",
        distance: "2,2 km",
        tags: ["TOP", "Itens até 60% OFF"],
        logoBg: "#d97706",
        logoEmoji: "🍔",
        bannerBg: "#7c2d12",
        items: [
          { id: "l1", sec: "Ofertas do dia", tag: "50% OFF", name: "X-Tudinho", desc: "Pão, hambúrguer, presunto, queijo, bacon, milho, alface e tomate.", price: 21.00, oldPrice: 41.99, emoji: "🍔", bg: "#ffedd5" },
          { id: "l2", sec: "Ofertas do dia", tag: "44% OFF", name: "X-Tudo", desc: "Duplo hambúrguer, bacon crocante, calabresa, presunto, queijo e ovos.", price: 31.99, oldPrice: 56.99, emoji: "🥪", bg: "#fef9c3" },
          { id: "l3", sec: "Mais vendidos", tag: "60% OFF", name: "Hot Dog Simples", desc: "Salsicha, molho especial da casa, batata palha, milho e maionese.", price: 9.90, oldPrice: 24.99, emoji: "🌭", bg: "#e0f2fe" }
        ]
      }
    ];

    let storesData = [];
    let activeCat = "";
    let activeFilter = "all";
    let openedStore = null;
    let openedTab = "Ofertas do dia";
    let cart = JSON.parse(localStorage.getItem("rotasabor_cart") || "[]");

    const brl = (n) => Number(n || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

    function toast(msg) {
      const el = document.getElementById("toastBox");
      el.textContent = msg;
      el.style.display = "block";
      clearTimeout(window._t);
      window._t = setTimeout(() => { el.style.display = "none"; }, 2200);
    }

    function fetchWithTimeout(url, opts = {}, ms = 3500) {
      const ctrl = new AbortController();
      const id = setTimeout(() => ctrl.abort(), ms);
      return fetch(url, { ...opts, signal: ctrl.signal }).finally(() => clearTimeout(id));
    }

    function togglePixBox() {
      const sel = document.getElementById("cliPayment");
      const box = document.getElementById("pixPaymentBox");
      if (!sel || !box) return;
      box.classList.toggle("hidden", sel.value !== "Pix");
    }

    document.getElementById("cliPayment").addEventListener("change", togglePixBox);
    togglePixBox();

    function switchMainTab(tabId) {
      ["tab-home", "tab-orders", "tab-account"].forEach((id) => {
        document.getElementById(id).classList.toggle("hidden", id !== tabId);
      });
      document.querySelectorAll(".b-nav-btn").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.tab === tabId);
      });
      document.getElementById("floatingPromoBar").classList.toggle("hidden", tabId !== "tab-home");
      if (tabId === "tab-orders") {
        renderCart();
        togglePixBox();
        loadMyOrders();
      }
    }

    document.querySelectorAll(".b-nav-btn").forEach((b) => {
      b.addEventListener("click", () => switchMainTab(b.dataset.tab));
    });
    document.getElementById("topCartBtn").addEventListener("click", () => switchMainTab("tab-orders"));

    function syncClientProfile() {
      const addr = localStorage.getItem("rotasabor_client_addr") || "235 Rua Camanducaia, Catanduva - SP";
      const name = localStorage.getItem("rotasabor_client_name") || "";
      const phone = localStorage.getItem("rotasabor_client_phone") || "";
      document.getElementById("topAddressLabel").textContent = addr;
      if (!document.getElementById("cliAddress").value) document.getElementById("cliAddress").value = addr;
      if (!document.getElementById("accAddress").value) document.getElementById("accAddress").value = addr;
      if (!document.getElementById("cliName").value && name) document.getElementById("cliName").value = name;
      if (!document.getElementById("accName").value && name) document.getElementById("accName").value = name;
      if (!document.getElementById("cliPhone").value && phone) document.getElementById("cliPhone").value = phone;
      if (!document.getElementById("accPhone").value && phone) document.getElementById("accPhone").value = phone;
    }

    document.getElementById("topAddressBtn").addEventListener("click", () => {
      const cur = localStorage.getItem("rotasabor_client_addr") || "235 Rua Camanducaia, Catanduva - SP";
      const next = prompt("Informe seu endereço de entrega:", cur);
      if (next && next.trim()) {
        localStorage.setItem("rotasabor_client_addr", next.trim());
        document.getElementById("cliAddress").value = next.trim();
        document.getElementById("accAddress").value = next.trim();
        syncClientProfile();
      }
    });

    document.getElementById("saveAccountBtn").addEventListener("click", () => {
      const name = document.getElementById("accName").value.trim();
      const phone = document.getElementById("accPhone").value.trim();
      const addr = document.getElementById("accAddress").value.trim();
      if (name) localStorage.setItem("rotasabor_client_name", name);
      if (phone) localStorage.setItem("rotasabor_client_phone", phone);
      if (addr) localStorage.setItem("rotasabor_client_addr", addr);
      syncClientProfile();
      toast("Dados salvos");
    });

    function saveCart() {
      localStorage.setItem("rotasabor_cart", JSON.stringify(cart));
      const qty = cart.reduce((s, x) => s + Number(x.qty || 1), 0);
      document.getElementById("topCartBadge").textContent = String(qty);
      document.getElementById("bottomCartCount").textContent = String(qty);
    }

    function addItem(ev, item, storeObj) {
      if (ev) ev.stopPropagation();
      const st = storeObj || openedStore || storesData[0];
      if (cart.length && String(cart[0].store_id) !== String(st.id)) {
        const ok = confirm(`A sacola tem itens de "${cart[0].store_name}". Trocar para "${st.name}"?`);
        if (!ok) return;
        cart = [];
      }
      const found = cart.find((x) => String(x.id) === String(item.id));
      if (found) {
        found.qty += 1;
      } else {
        cart.push({
          id: item.id,
          name: item.name,
          price: Number(item.price || 0),
          qty: 1,
          store_id: st.id,
          store_name: st.name,
          delivery_fee: Number(st.delivery_fee || 0)
        });
      }
      saveCart();
      toast(`${item.name} adicionado (+)`);
    }

    function renderCategories() {
      const el = document.getElementById("categoryStrip");
      el.innerHTML = CATEGORIES.map((c) => `
        <button class="cat-pill-card ${activeCat === c.id ? "active" : ""}" type="button" onclick="toggleCat('${c.id}')">
          <div class="cat-thumb" style="background:${c.bg};">${c.emoji}</div>
          <span>${c.name}</span>
        </button>
      `).join("");
    }

    function toggleCat(catId) {
      activeCat = activeCat === catId ? "" : catId;
      renderCategories();
      renderStoresFeed();
    }

    function applyQuickFilter(flt) {
      activeFilter = activeFilter === flt && flt !== "all" ? "all" : flt;
      document.querySelectorAll("#filterPillsRow .f-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.filter === activeFilter);
      });
      renderStoresFeed();
    }

    document.querySelectorAll("#filterPillsRow .f-pill").forEach((btn) => {
      btn.addEventListener("click", () => applyQuickFilter(btn.dataset.filter));
    });

    document.getElementById("searchInput").addEventListener("input", () => {
      if (openedStore) renderStoreDetail();
      else renderStoresFeed();
    });

    function openStoreDetail(storeId) {
      openedStore = storesData.find((s) => String(s.id) === String(storeId)) || null;
      openedTab = "Ofertas do dia";
      document.getElementById("homeFeedView").classList.add("hidden");
      document.getElementById("storeDetailView").classList.remove("hidden");
      renderStoreDetail();
      window.scrollTo({ top: 0, behavior: "smooth" });
    }

    function closeStoreDetail() {
      openedStore = null;
      document.getElementById("storeDetailView").classList.add("hidden");
      document.getElementById("homeFeedView").classList.remove("hidden");
    }

    function renderStoreDetail() {
      const box = document.getElementById("storeDetailView");
      if (!openedStore) return;
      const st = openedStore;
      const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();
      const fee = Number(st.delivery_fee || 0);
      const tabs = ["Ofertas do dia", "Mais vendidos", "Escolhido a dedo"];

      const filteredItems = (st.items || []).filter((it) => {
        if (q && !`${it.name} ${it.desc || ""}`.toLowerCase().includes(q)) return false;
        if (openedTab === "Ofertas do dia") return true;
        return it.sec === openedTab || !it.sec;
      });

      box.innerHTML = `
        <div class="store-detail-banner" style="background:${st.bannerBg || "#14532d"};">
          <span>${st.logoEmoji || "🍽️"}</span>
          <div class="detail-top-overlay">
            <button class="circle-icon-btn" type="button" onclick="closeStoreDetail()">‹</button>
            <button class="circle-icon-btn" type="button" onclick="switchMainTab('tab-orders')">🛒</button>
          </div>
        </div>

        <div class="detail-store-card">
          <div style="display:flex;gap:14px;align-items:center;">
            <div class="store-avatar" style="background:${st.logoBg || "#111827"};">${st.logoEmoji || "🍽️"}</div>
            <div style="flex:1;min-width:0;">
              <h2 class="store-title">${st.name} ›</h2>
              <div class="store-rating-line">
                <span>${st.category || "Restaurante"}</span>
                <span>•</span>
                <span class="star-txt">★ ${st.rating || "4.9"}</span>
                <span class="muted-txt">(${st.reviews || "100+"})</span>
              </div>
            </div>
          </div>

          <div class="detail-metrics-box">
            <div>
              <div class="metric-val">${fee === 0 ? "Grátis" : brl(fee)}</div>
              <div class="metric-lbl">Entrega</div>
            </div>
            <div>
              <div class="metric-val">${st.prep_time || "20-35 min"}</div>
              <div class="metric-lbl">Tempo</div>
            </div>
            <div>
              <div class="metric-val">${st.distance || "3,0 km"}</div>
              <div class="metric-lbl">Distância</div>
            </div>
          </div>
        </div>

        <div class="detail-tabs">
          ${tabs.map((t) => `
            <button class="d-tab-btn ${openedTab === t ? "active" : ""}" type="button" onclick="selectDetailTab('${t}')">${t}</button>
          `).join("")}
        </div>

        <div>
          ${filteredItems.map((it) => `
            <div class="menu-row-item">
              <div style="flex:1;min-width:0;">
                <div style="font-size:19px;font-weight:900;">${it.name}</div>
                <div class="muted-txt" style="margin-top:3px;">${it.desc || ""}</div>
                <div style="margin-top:8px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <span class="mini-price" style="margin:0;">${brl(it.price)}</span>
                  ${it.oldPrice ? `<span class="mini-old">${brl(it.oldPrice)}</span>` : ""}
                  ${it.tag ? `<span class="tag-yellow">${it.tag}</span>` : ""}
                </div>
              </div>
              <div class="menu-row-thumb-wrap">
                <div class="menu-row-thumb" style="background:${it.bg || "#f3f4f6"};">${it.emoji || "🍽️"}</div>
                <button class="plus-circle" type="button" onclick='addItem(event, ${JSON.stringify(it)}, ${JSON.stringify(st)})'>+</button>
              </div>
            </div>
          `).join("") || `<div class="muted-txt" style="padding:12px 0;">Nenhum item encontrado.</div>`}
        </div>
      `;
    }

    function selectDetailTab(tabName) {
      openedTab = tabName;
      renderStoreDetail();
    }

    function renderStoresFeed() {
      const box = document.getElementById("storesFeedContainer");
      const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();

      const list = storesData.filter((st) => {
        const hay = `${st.name} ${st.category} ${(st.items || []).map((i) => i.name).join(" ")}`.toLowerCase();
        if (q && !hay.includes(q)) return false;
        if (activeCat && !hay.includes(activeCat)) return false;
        if (activeFilter === "free" && Number(st.delivery_fee || 0) > 0) return false;
        if (activeFilter === "top" && Number(st.rating || 0) < 4.9) return false;
        if (activeFilter === "offers" && !(st.items || []).some((i) => i.tag || i.oldPrice)) return false;
        return true;
      });

      box.innerHTML = list.map((st) => {
        const fee = Number(st.delivery_fee || 0);
        const itemsHtml = (st.items || []).map((it) => `
          <div class="mini-prod-card" onclick="openStoreDetail(${st.id})" style="cursor:pointer;">
            <div class="mini-img-wrap" style="background:${it.bg || "#f3f4f6"};">
              <span>${it.emoji || "🍽️"}</span>
              ${it.tag ? `<span class="off-badge">${it.tag}</span>` : ""}
              <button class="plus-circle" type="button" onclick='addItem(event, ${JSON.stringify(it)}, ${JSON.stringify(st)})'>+</button>
            </div>
            <div class="mini-price">${brl(it.price)}</div>
            ${it.oldPrice ? `<div class="mini-old">${brl(it.oldPrice)}</div>` : ""}
            <div class="mini-name">${it.name}</div>
          </div>
        `).join("");

        return `
          <div class="store-block">
            <div class="store-header-row" onclick="openStoreDetail(${st.id})">
              <div class="store-avatar" style="background:${st.logoBg || "#111827"};">${st.logoEmoji || "🍽️"}</div>
              <div style="flex:1;min-width:0;">
                <h3 class="store-title">${st.name} ›</h3>
                <div class="store-rating-line">
                  <span class="star-txt">★ ${st.rating || "4.9"}</span>
                  <span class="muted-txt">(${st.reviews || "100+"})</span>
                  <span>•</span>
                  <span>${fee === 0 ? "Entrega grátis" : `Entrega ${brl(fee)}`}</span>
                  ${st.old_fee ? `<span class="strike-price">${brl(st.old_fee)}</span>` : ""}
                </div>
                <div class="store-rating-line" style="margin-top:2px;">
                  <span class="muted-txt">${st.prep_time || "20-35 min"}</span>
                  <span class="muted-txt">• ${st.distance || "3,0 km"}</span>
                </div>
                <div class="promo-tags-row">
                  ${(st.tags || []).map((tg) => `<span class="tag-yellow">${tg}</span>`).join("")}
                </div>
              </div>
            </div>
            <div class="prod-carousel">${itemsHtml}</div>
          </div>
        `;
      }).join("") || `<div class="card-box muted-txt">Nenhum estabelecimento encontrado para o filtro atual.</div>`;
    }

    function changeQty(idx, delta) {
      if (!cart[idx]) return;
      cart[idx].qty = Number(cart[idx].qty || 1) + delta;
      if (cart[idx].qty <= 0) cart.splice(idx, 1);
      saveCart();
      renderCart();
    }

    function renderCart() {
      const box = document.getElementById("cartBox");
      if (!cart.length) {
        box.innerHTML = `<div class="muted-txt">Sua sacola está vazia.</div>`;
        document.getElementById("subTotalText").textContent = "Itens: R$ 0,00";
        document.getElementById("deliveryFeeText").textContent = "Taxa de entrega: R$ 0,00";
        document.getElementById("totalOrderText").textContent = "Total: R$ 0,00";
        return;
      }

      box.innerHTML = cart.map((it, i) => `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-bottom:1.5px solid var(--border);">
          <div>
            <div style="font-size:19px;font-weight:900;">${it.name}</div>
            <div class="muted-txt">${brl(it.price)} cada</div>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            <button class="f-pill" type="button" onclick="changeQty(${i}, -1)">-</button>
            <strong style="font-size:19px;">${it.qty}</strong>
            <button class="f-pill" type="button" onclick="changeQty(${i}, 1)">+</button>
          </div>
        </div>
      `).join("");

      const subtotal = cart.reduce((s, x) => s + Number(x.price || 0) * Number(x.qty || 1), 0);
      const fee = subtotal > 0 ? Number(cart[0].delivery_fee || 0) : 0;
      document.getElementById("subTotalText").textContent = `Itens: ${brl(subtotal)}`;
      document.getElementById("deliveryFeeText").textContent = `Taxa de entrega: ${brl(fee)}`;
      document.getElementById("totalOrderText").textContent = `Total: ${brl(subtotal + fee)}`;
    }

    async function loadMyOrders() {
      const box = document.getElementById("myOrdersList");
      try {
        const tokens = JSON.parse(localStorage.getItem("rotasabor_tokens") || "[]");
        if (!tokens.length) { box.innerHTML = `<div class="muted-txt">Nenhum pedido recente.</div>`; return; }
        const res = await fetchWithTimeout("/api/orders/track?tokens=" + encodeURIComponent(tokens.join(",")));
        if (!res.ok) return;
        const rows = await res.json();
        box.innerHTML = rows.map((o) => `
          <div class="card-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:19px;">${o.order_code || "#" + o.id} • ${o.store_name || "Estabelecimento"}</strong>
              <span class="tag-yellow">${o.status || "Em andamento"}</span>
            </div>
            <div class="muted-txt" style="margin-top:5px;">${o.client_address || ""}</div>
            ${o.payment_method ? `<div class="muted-txt" style="margin-top:4px;">Pagamento: ${o.payment_method}${o.payment_status ? ` (${o.payment_status})` : ""}</div>` : ""}
            ${o.status !== "Entregue" && o.delivery_code ? `<div style="font-size:19px;font-weight:900;margin-top:6px;">Código de entrega: ${o.delivery_code}</div>` : ""}
            <div style="font-size:19px;font-weight:900;margin-top:8px;">Total: ${brl(Number(o.items_total || 0) + Number(o.delivery_fee || 0))}</div>
          </div>
        `).join("") || `<div class="muted-txt">Nenhum pedido recente.</div>`;
      } catch (_) {}
    }

    document.getElementById("refreshOrdersBtn").addEventListener("click", loadMyOrders);

    document.getElementById("sendOrderBtn").addEventListener("click", async () => {
      if (!cart.length) {
        toast("Adicione itens à sacola primeiro");
        return;
      }
      const clientName = document.getElementById("cliName").value.trim();
      const clientPhone = document.getElementById("cliPhone").value.trim();
      const clientAddress = document.getElementById("cliAddress").value.trim();
      if (!clientName || clientPhone.replace(/\D/g, "").length < 8 || !clientAddress) {
        toast("Preencha nome, celular e endereço");
        return;
      }

      const deliveryFee = Number(cart[0].delivery_fee || 0);

      try {
        const res = await fetchWithTimeout("/api/orders", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            store_id: cart[0].store_id,
            store_name: cart[0].store_name,
            client_name: clientName,
            client_phone: clientPhone,
            client_address: clientAddress,
            payment_method: document.getElementById("cliPayment").value,
            items: cart.map((x) => ({ id: x.id, qty: x.qty })),
            delivery_fee: deliveryFee
          })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          toast(data.error || "Não foi possível enviar o pedido");
          return;
        }
        cart = [];
        saveCart();
        renderCart();
        try {
          const tk = JSON.parse(localStorage.getItem("rotasabor_tokens") || "[]");
          tk.unshift(data.tracking_token);
          localStorage.setItem("rotasabor_tokens", JSON.stringify(tk.slice(0, 20)));
        } catch (_) {}
        toast(`Pedido ${data.order_code || ""} enviado! Código de entrega: ${data.delivery_code}`);
        await loadMyOrders();
      } catch (_) {
        toast("Erro de conexão ao enviar pedido");
      }
    });

    async function syncRemoteCatalog() {
      try {
        const [estRes, prodRes] = await Promise.all([
          fetchWithTimeout("/api/establishments"),
          fetchWithTimeout("/api/products")
        ]);
        if (!estRes.ok || !prodRes.ok) return;
        const ests = await estRes.json();
        const prods = await prodRes.json();
        if (!Array.isArray(ests) || !ests.length) return;

        const mapped = ests.map((e, idx) => {
          const storeProds = (prods || []).filter((p) => Number(p.establishment_id) === Number(e.id));
          const seedFallback = SEED_STORES[idx] || SEED_STORES[0];
          const items = storeProds.length
            ? storeProds.map((p) => ({
                id: p.id,
                sec: "Ofertas do dia",
                tag: p.featured ? "OFERTA" : "",
                name: p.name,
                desc: p.description || "",
                price: Number(p.price || 0),
                emoji: seedFallback.logoEmoji || "🍽️",
                bg: "#f3f4f6"
              }))
            : [];

          return {
            id: e.id,
            name: e.store_name,
            category: e.category || "Restaurante",
            rating: "Novo",
            reviews: "sem avaliações",
            delivery_fee: Number(e.default_delivery_fee ?? 8),
            prep_time: e.estimated_time || "25-35 min",
            distance: "2,5 km",
            tags: ["RotaSabor"],
            logoBg: seedFallback.logoBg || "#111827",
            logoEmoji: seedFallback.logoEmoji || "🍽️",
            bannerBg: seedFallback.bannerBg || "#14532d",
            items
          };
        });

        storesData = mapped;
        renderStoresFeed();
        if (openedStore) {
          openedStore = storesData.find((s) => String(s.id) === String(openedStore.id)) || null;
          renderStoreDetail();
        }
      } catch (_) {}
    }

    syncClientProfile();
    saveCart();
    renderCategories();
    renderStoresFeed();
    syncRemoteCatalog();
  </script>
</body>
</html>
