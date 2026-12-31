(function () {
  // ClipShift checkout (merchant side). Config comes from docs/sitegen/checkout/config.json at build
  // time (window.CS_CONFIG); without it the buttons explain that payments are not open yet.
  // RF: the email goes to the license relay, which signs a Robokassa payment link (card / СБП / QR).
  // World: the Paddle checkout collects the email and the payment itself.
  var CFG = window.CS_CONFIG || {};
  var RELAY = String(CFG.relay_base || "").replace(/\/+$/, "");
  var PADDLE = String(CFG.paddle_url || "");
  var PLACEHOLDER = /REPLACE-ME/i;

  var T = {
    ru: {
      title: "ClipShift Pro",
      sub: "Одна подписка — безлимитные клипы, 4K, GPU-рендер.",
      rf_head: "Для России",
      rf_badge: "Новогодняя скидка",
      rf_old: "1 200 ₽",
      rf_price: "499 ₽",
      rf_per: "/ месяц",
      rf_sale_note: "Новогодняя цена до 15 января. Обычная цена — 1 200 ₽ в месяц.",
      rf_ways: "СБП · карта · QR · SberPay",
      email_label: "Email для аккаунта",
      email_ph: "you@example.com",
      pay: "Оплатить",
      world_head: "Остальной мир",
      world_price: "$11",
      world_per: "/ месяц",
      world_ways: "Карты всего мира · Paddle",
      buy: "Купить через Paddle",
      note: "После оплаты Pro привяжется к этому email. В приложении: Настройки → Лицензия → войти по коду из письма. Ключ в письме остаётся запасным вариантом.",
      agree_pre: "Я принимаю условия",
      offer: "оферты",
      privacy: "политики конфиденциальности",
      agree_and: "и",
      terms: "пользовательского соглашения",
      need_agree: "Подтвердите согласие с условиями оферты и политикой конфиденциальности.",
      seller: "Продавец: Яковлев Алексей Михайлович, самозанятый (НПД), ИНН 781102320354, alexmijack@gmail.com",
      need_email: "Укажите email — к нему привяжется Pro.",
      not_open: "Приём платежей скоро откроется. Напишите нам — включим Pro вручную.",
      not_open_en: "Payments are opening soon. Message us — we will turn on Pro by hand.",
      lang: "Русский",
      back: "← На сайт",
      foot: "ClipShift — бесплатный клиппер с платным Pro. Оплата: Robokassa (РФ) / Paddle (мир).",
    },
    en: {
      title: "ClipShift Pro",
      sub: "One subscription — unlimited clips, 4K, GPU rendering.",
      rf_head: "For Russia",
      rf_badge: "New Year sale",
      rf_old: "1 200 ₽",
      rf_price: "499 ₽",
      rf_per: "/ month",
      rf_sale_note: "New Year price until 15 January. Regular price 1 200 ₽ per month.",
      rf_ways: "SBP · card · QR · SberPay",
      email_label: "Email for your account",
      email_ph: "you@example.com",
      pay: "Pay",
      world_head: "Rest of the world",
      world_price: "$11",
      world_per: "/ month",
      world_ways: "Worldwide cards · Paddle",
      buy: "Buy with Paddle",
      note: "After payment, Pro is linked to this email. In the app: Settings → License → sign in with the code from the email. The key in the email stays as a backup.",
      agree_pre: "I accept the",
      offer: "offer",
      privacy: "privacy policy",
      agree_and: "and",
      terms: "terms of use",
      need_agree: "Please accept the offer and the privacy policy to continue.",
      seller: "Seller: Yakovlev Aleksey Mikhailovich, self-employed (NPD), INN 781102320354, alexmijack@gmail.com",
      need_email: "Enter your email — Pro will be linked to it.",
      not_open: "Payments are opening soon. Message us — we will turn on Pro by hand.",
      not_open_en: "Payments are opening soon. Message us — we will turn on Pro by hand.",
      lang: "English",
      back: "← Back to site",
      foot: "ClipShift is a free clipper with a paid Pro. Payments: Robokassa (RU) / Paddle (world).",
    },
  };

  var lang = "en";
  try {
    var stored = localStorage.getItem("sc-lang");
    if (stored === "ru" || stored === "en") lang = stored;
    else if ((navigator.languages || [navigator.language || ""]).some(function (x) {
      return String(x).slice(0, 2).toLowerCase() === "ru";
    })) lang = "ru";
  } catch (e) {}

  function applyLang() {
    var d = T[lang];
    document.documentElement.lang = lang;
    document.title = d.title + " — ClipShift";
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var k = el.getAttribute("data-i18n");
      if (d[k] !== undefined) el.textContent = d[k];
    });
    document.querySelectorAll("[data-i18n-ph]").forEach(function (el) {
      var k = el.getAttribute("data-i18n-ph");
      if (d[k] !== undefined) el.setAttribute("placeholder", d[k]);
    });
    var t = document.getElementById("lang-toggle");
    if (t) t.textContent = d.lang;
    var back = document.getElementById("back");
    if (back) back.href = lang === "ru" ? "../ru/" : "../";
    var base = lang === "ru" ? "../ru/" : "../";
    ["offer", "privacy", "terms"].forEach(function (k) {
      var a = document.getElementById("lk-" + k);
      if (a) a.href = base + k + ".html";
    });
  }

  function agreed() {
    var c = document.getElementById("agree");
    return !!(c && c.checked);
  }

  function msg(text) {
    var el = document.getElementById("msg");
    if (!el) return;
    el.textContent = text;
    el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.hidden = true; }, 8000);
  }

  function goal(name) {
    try { if (typeof window.ym === "function") window.ym(115600645, "reachGoal", name); } catch (e) {}
  }

  function payRf() {
    var d = T[lang];
    var input = document.getElementById("email");
    var email = (input && input.value || "").trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { msg(d.need_email); if (input) input.focus(); return; }
    if (!agreed()) { msg(d.need_agree); return; }
    if (!RELAY || PLACEHOLDER.test(RELAY)) { msg(d.not_open); return; }
    goal("pay_click");
    window.location.href = RELAY + "/pay/rf?email=" + encodeURIComponent(email);
  }

  function buyWorld() {
    var d = T[lang];
    if (!agreed()) { msg(d.need_agree); return; }
    if (!PADDLE || PLACEHOLDER.test(PADDLE)) { msg(d.not_open_en); return; }
    goal("pay_click");
    window.location.href = PADDLE;
  }

  applyLang();
  var toggle = document.getElementById("lang-toggle");
  if (toggle) toggle.addEventListener("click", function () {
    lang = lang === "ru" ? "en" : "ru";
    try { localStorage.setItem("sc-lang", lang); } catch (e) {}
    applyLang();
  });
  var payBtn = document.getElementById("pay-rf");
  if (payBtn) payBtn.addEventListener("click", payRf);
  var buyBtn = document.getElementById("buy-world");
  if (buyBtn) buyBtn.addEventListener("click", buyWorld);
  var emailInput = document.getElementById("email");
  if (emailInput) emailInput.addEventListener("keydown", function (e) { if (e.key === "Enter") payRf(); });
})();
