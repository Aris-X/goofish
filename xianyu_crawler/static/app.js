(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const els = {
    statusPill: $("statusPill"),
    statusText: $("statusText"),
    sessionTitle: $("sessionTitle"),
    sessionBadge: $("sessionBadge"),
    sessionMessage: $("sessionMessage"),
    userId: $("userId"),
    tokenValue: $("tokenValue"),
    sessionUpdated: $("sessionUpdated"),
    loginHint: $("loginHint"),
    loginHintText: $("loginHintText"),
    loginBtn: $("loginBtn"),
    loginBtnText: $("loginBtnText"),
    cancelLoginBtn: $("cancelLoginBtn"),
    logoutBtn: $("logoutBtn"),
    cookieDetails: $("cookieDetails"),
    cookieInput: $("cookieInput"),
    importBtn: $("importBtn"),
    searchForm: $("searchForm"),
    keyword: $("keyword"),
    sort: $("sort"),
    minPrice: $("minPrice"),
    maxPrice: $("maxPrice"),
    searchBtn: $("searchBtn"),
    searchBtnText: $("searchBtnText"),
    alertBox: $("alertBox"),
    alertTitle: $("alertTitle"),
    alertMessage: $("alertMessage"),
    alertActions: $("alertActions"),
    resultSummary: $("resultSummary"),
    resultsSection: $("resultsSection"),
    emptyState: $("emptyState"),
    loadingState: $("loadingState"),
    resultGrid: $("resultGrid"),
    pagination: $("pagination"),
    pageNumbers: $("pageNumbers"),
    pagePrev: $("pagePrev"),
    pageNext: $("pageNext"),
    pageJump: $("pageJump"),
    pageJumpBtn: $("pageJumpBtn"),
    exportJsonBtn: $("exportJsonBtn"),
    exportCsvBtn: $("exportCsvBtn"),
    detailDialog: $("detailDialog"),
    detailBody: $("detailBody"),
    detailCloseBtn: $("detailCloseBtn"),
    copyMcpBtn: $("copyMcpBtn"),
    mcpCommand: $("mcpCommand"),
    mcpHttpHint: $("mcpHttpHint"),
    footerVersion: $("footerVersion"),
    toast: $("toast"),
  };

  const state = {
    session: null,
    login: null,
    loginActive: false,
    results: null,
    lastQuery: null,
    meta: null,
    polling: false,
    searchBusy: false,
    loginBusy: false,
    detailItem: null,
    detailRequestId: 0,
    detailTrigger: null,
    detailError: null,
    detailVerifyActive: false,
    detailVerifyFinishing: false,
    detailVerifyToken: 0,
    detailVerifyTimer: null,
    detailVerifyUi: null,
    detailVerifyStatus: null,
    toastTimer: null,
    toastHideTimer: null,
  };

  const DEFAULT_EMPTY_TITLE = "登录后，从这里开始搜";
  const DEFAULT_EMPTY_TEXT = "输入关键词并选择筛选条件，结果会以卡片形式展示在这里。";
  const MAX_RESULT_PAGES = 50;

  // ------------------------------------------------------------------
  // 基础工具
  // ------------------------------------------------------------------
  async function requestJSON(url, options = {}) {
    const config = { ...options, headers: { Accept: "application/json", ...(options.headers || {}) } };
    if (options.body && !config.headers["Content-Type"]) {
      config.headers["Content-Type"] = "application/json";
    }
    let response;
    try {
      response = await fetch(url, config);
    } catch {
      const error = new Error("无法连接本地服务，请确认程序仍在运行。");
      error.code = "network_error";
      throw error;
    }
    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await response.json().catch(() => null);
    }
    if (!response.ok) {
      const detail = data && data.error ? data.error : null;
      const error = new Error(
        detail && detail.message ? detail.message : `请求失败（HTTP ${response.status}）`
      );
      error.code = detail && detail.code ? detail.code : `http_${response.status}`;
      error.status = response.status;
      throw error;
    }
    if (data === null) {
      throw new Error("服务返回了无法解析的内容。");
    }
    return data;
  }

  function formatDateTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const now = new Date();
    const options = { hour12: false, hour: "2-digit", minute: "2-digit" };
    if (date.getFullYear() !== now.getFullYear()) {
      options.year = "numeric";
    }
    options.month = "2-digit";
    options.day = "2-digit";
    return date.toLocaleString("zh-CN", options);
  }

  function formatNumber(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "";
    const number = Number(value);
    return Number.isInteger(number) ? String(number) : number.toFixed(2).replace(/\.?0+$/, "");
  }

  function safeHttpUrl(value, { image = false } = {}) {
    if (!value) return null;
    try {
      const url = new URL(String(value), window.location.origin);
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      if (image && url.protocol === "http:") url.protocol = "https:";
      return url.href;
    } catch {
      return null;
    }
  }

  function toast(message, duration = 2800) {
    window.clearTimeout(state.toastTimer);
    window.clearTimeout(state.toastHideTimer);
    els.toast.textContent = message;
    els.toast.hidden = false;
    window.requestAnimationFrame(() => els.toast.classList.add("is-visible"));
    state.toastTimer = window.setTimeout(() => {
      els.toast.classList.remove("is-visible");
      state.toastHideTimer = window.setTimeout(() => {
        els.toast.hidden = true;
      }, 240);
    }, duration);
  }

  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return;
      } catch {
        // 继续使用旧式复制方案
      }
    }
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const copied = document.execCommand("copy");
    textarea.remove();
    if (!copied) throw new Error("浏览器不支持自动复制，请手动选择文本");
  }

  // ------------------------------------------------------------------
  // 提示与空状态
  // ------------------------------------------------------------------
  function hideAlert() {
    els.alertBox.hidden = true;
    els.alertActions.replaceChildren();
  }

  function showAlert(title, message, actions = []) {
    els.alertTitle.textContent = title;
    els.alertMessage.textContent = message;
    els.alertActions.replaceChildren();
    actions.slice(0, 3).forEach((action, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = index === 0 ? "btn btn-small btn-dark" : "btn btn-small btn-quiet";
      button.textContent = action.label;
      button.addEventListener("click", action.onClick);
      els.alertActions.appendChild(button);
    });
    els.alertBox.hidden = false;
  }

  function showLoginRequired() {
    showAlert(
      "需要先登录闲鱼",
      state.loginActive
        ? "浏览器窗口中正在等待登录，请完成扫码后再搜索。"
        : "点击登录后在独立浏览器窗口中扫码，登录态会自动保存。遇到验证码时请由你本人完成。",
      state.loginActive
        ? []
        : [
            { label: "打开登录窗口", onClick: startLogin },
            {
              label: "导入 Cookie",
              onClick: () => {
                els.cookieDetails.open = true;
                els.cookieInput.focus();
                els.cookieDetails.scrollIntoView({ behavior: "smooth", block: "center" });
              },
            },
          ]
    );
  }

  function resetResults(message) {
    state.results = null;
    els.resultGrid.replaceChildren();
    els.resultGrid.hidden = true;
    els.loadingState.replaceChildren();
    els.loadingState.hidden = true;
    els.emptyState.hidden = false;
    els.emptyState.querySelector("h3").textContent = DEFAULT_EMPTY_TITLE;
    els.emptyState.querySelector("p").textContent = message || DEFAULT_EMPTY_TEXT;
    els.resultSummary.textContent = "还没有抓取结果";
    els.exportJsonBtn.disabled = true;
    els.exportCsvBtn.disabled = true;
    els.pagination.hidden = true;
    els.pageNumbers.replaceChildren();
    els.pagePrev.disabled = true;
    els.pageNext.disabled = true;
    els.pageJump.value = "";
    els.pageJump.placeholder = "";
    els.pageJump.max = "";
    els.pageJump.disabled = true;
    els.pageJumpBtn.disabled = true;
  }

  // ------------------------------------------------------------------
  // 登录状态
  // ------------------------------------------------------------------
  function applyStatusPayload(payload) {
    state.session = payload.session;
    state.login = payload.login;
    state.loginActive = Boolean(payload.login_active);
  }

  function setLoginHint(visible, text = "", variant = "") {
    els.loginHint.hidden = !visible;
    if (!visible) return;
    els.loginHint.classList.toggle("is-error", variant === "error");
    els.loginHint.classList.toggle("is-success", variant === "success");
    els.loginHintText.textContent = text;
  }

  function renderStatus() {
    const session = state.session || {
      authenticated: false,
      has_cookies: false,
      user_id: null,
      token_masked: null,
      updated_at: null,
    };
    const login = state.login || { state: "idle", message: "", browser_open: false };
    const running = state.loginActive || login.state === "launching" || login.state === "waiting";
    const authenticated = Boolean(session.authenticated);

    let pillClass = "is-out";
    let pillText = "未登录";
    if (running) {
      pillClass = "is-wait";
      pillText = login.state === "launching" ? "正在打开登录窗口…" : "等待扫码登录…";
    } else if (authenticated) {
      pillClass = "is-logged";
      pillText = "已登录闲鱼";
    } else if (login.state === "error") {
      pillClass = "is-error";
      pillText = "登录未完成";
    }
    els.statusPill.className = `status-pill ${pillClass}`;
    els.statusText.textContent = pillText;

    if (running) {
      els.sessionTitle.textContent = login.state === "launching" ? "正在打开登录窗口" : "等待扫码登录";
    } else if (authenticated) {
      els.sessionTitle.textContent = "已登录闲鱼";
    } else if (login.state === "error") {
      els.sessionTitle.textContent = "登录未完成";
    } else {
      els.sessionTitle.textContent = "尚未登录";
    }

    els.sessionBadge.className = "badge";
    if (running) {
      els.sessionBadge.textContent = "登录中";
      els.sessionBadge.classList.add("is-wait");
    } else if (authenticated) {
      els.sessionBadge.textContent = "会话有效";
      els.sessionBadge.classList.add("is-logged");
    } else if (login.state === "error") {
      els.sessionBadge.textContent = "登录失败";
      els.sessionBadge.classList.add("is-error");
    } else {
      els.sessionBadge.textContent = "需要登录";
    }

    if (running) {
      els.sessionMessage.textContent =
        "请在弹出的浏览器窗口中完成闲鱼登录。本页会自动检测结果，登录成功后无需刷新。";
    } else if (authenticated) {
      els.sessionMessage.textContent =
        "会话已保存在本机。搜索结果与 MCP 工具都会使用这份登录态，不会在页面或工具返回值中展示完整凭据。";
    } else if (login.state === "error") {
      els.sessionMessage.textContent =
        "这次登录没有完成。可以重新登录；如果当前设备无法弹出浏览器，请展开下方“导入 Cookie”。";
    } else if (session.has_cookies) {
      els.sessionMessage.textContent =
        "检测到访客 Cookie，但缺少登录凭据 unb。请重新登录，或导入已登录浏览器的完整 Cookie。";
    } else {
      els.sessionMessage.textContent =
        "点击“登录闲鱼”，在弹出的独立浏览器窗口中扫码。程序只保存登录后的 Cookie。";
    }

    els.userId.textContent = session.user_id || "—";
    els.tokenValue.textContent = session.token_masked || "—";
    els.tokenValue.title = session.token_masked ? "仅显示脱敏后的令牌" : "";
    els.sessionUpdated.textContent = formatDateTime(session.updated_at);

    els.loginBtn.hidden = running;
    els.cancelLoginBtn.hidden = !running;
    els.logoutBtn.hidden = running || !authenticated;
    els.loginBtnText.textContent = authenticated ? "重新登录" : "登录闲鱼";

    if (login.state === "waiting" && running) {
      setLoginHint(true, login.message || "请在弹出的浏览器窗口中扫码登录。");
    } else if (login.state === "launching" && running) {
      setLoginHint(true, "正在启动浏览器并打开闲鱼登录页…");
    } else if (login.state === "error") {
      setLoginHint(true, login.message || "登录没有完成，请重试。", "error");
    } else if (login.state === "success") {
      setLoginHint(true, login.message || "登录成功，会话已保存。", "success");
    } else {
      setLoginHint(false);
    }
  }

  async function refreshStatus({ initial = false } = {}) {
    if (state.polling) return;
    state.polling = true;
    try {
      const payload = await requestJSON("/api/status");
      const previous = state.login;
      applyStatusPayload(payload);
      renderStatus();
      if (!initial && previous) {
        if (previous.state !== state.login.state) {
          if (state.login.state === "success" && state.session && state.session.authenticated) {
            hideAlert();
            els.cookieDetails.open = false;
            toast("登录成功，会话已保存。");
          } else if (state.login.state === "error") {
            toast(state.login.message || "登录没有完成，请重试。", 4500);
          } else if (state.login.state === "waiting") {
            toast("浏览器窗口已打开，请扫码登录。", 3200);
          }
        }
      }
    } catch (error) {
      if (initial) {
        els.statusPill.className = "status-pill is-error";
        els.statusText.textContent = "本地服务未连接";
      }
    } finally {
      state.polling = false;
    }
  }

  async function startLogin() {
    if (state.loginBusy || state.loginActive) return;
    state.loginBusy = true;
    els.loginBtn.disabled = true;
    hideAlert();
    try {
      const payload = await requestJSON("/api/auth/login", { method: "POST" });
      state.login = payload.status;
      state.loginActive = true;
      renderStatus();
      toast("正在打开登录窗口…", 2400);
      await refreshStatus();
    } catch (error) {
      toast(error.message || "无法开始登录，请稍后重试。", 4000);
      showAlert("无法开始登录", error.message || "请稍后重试。", [
        { label: "重试", onClick: startLogin },
      ]);
    } finally {
      state.loginBusy = false;
      els.loginBtn.disabled = false;
    }
  }

  async function cancelLogin() {
    els.cancelLoginBtn.disabled = true;
    try {
      const payload = await requestJSON("/api/auth/cancel", { method: "POST" });
      applyStatusPayload(payload);
      renderStatus();
      toast("已取消登录。");
    } catch (error) {
      toast(error.message || "取消登录失败。", 3500);
    } finally {
      els.cancelLoginBtn.disabled = false;
    }
  }

  async function logout() {
    if (!window.confirm("将删除本机保存的闲鱼登录凭据，确定继续吗？")) return;
    els.logoutBtn.disabled = true;
    try {
      const payload = await requestJSON("/api/auth/logout", { method: "POST" });
      applyStatusPayload(payload);
      renderStatus();
      toast("本地登录会话已清除。");
    } catch (error) {
      toast(error.message || "清除会话失败。", 3500);
    } finally {
      els.logoutBtn.disabled = false;
    }
  }

  async function importCookie() {
    const text = els.cookieInput.value.trim();
    if (!text) {
      toast("请先粘贴 Cookie 内容。");
      els.cookieInput.focus();
      return;
    }
    els.importBtn.disabled = true;
    hideAlert();
    try {
      const payload = await requestJSON("/api/auth/import", {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      applyStatusPayload(payload);
      renderStatus();
      els.cookieInput.value = "";
      els.cookieDetails.open = false;
      toast("Cookie 已导入，可以开始搜索了。");
    } catch (error) {
      toast(error.message || "Cookie 导入失败。", 4000);
      showAlert("Cookie 导入失败", error.message || "请检查 Cookie 是否完整。");
    } finally {
      els.importBtn.disabled = false;
    }
  }

  // ------------------------------------------------------------------
  // 搜索与结果
  // ------------------------------------------------------------------
  function setSearchBusy(busy) {
    state.searchBusy = busy;
    els.searchBtn.disabled = busy;
    els.searchBtn.classList.toggle("is-loading", busy);
    els.searchBtnText.textContent = busy ? "抓取中…" : "开始抓取";
    els.keyword.disabled = busy;
    els.sort.disabled = busy;
    els.minPrice.disabled = busy;
    els.maxPrice.disabled = busy;
    document.querySelectorAll(".quick-tag").forEach((button) => {
      button.disabled = busy;
    });
  }

  function renderLoading() {
    els.loadingState.innerHTML = Array.from(
      { length: 8 },
      () => `
        <div class="skeleton-card" aria-hidden="true">
          <div class="skeleton skeleton-media"></div>
          <div class="skeleton-body">
            <div class="skeleton skeleton-line is-mid"></div>
            <div class="skeleton skeleton-line is-wide"></div>
            <div class="skeleton skeleton-line is-short"></div>
          </div>
        </div>`
    ).join("");
    els.loadingState.hidden = false;
    els.emptyState.hidden = true;
    els.resultGrid.hidden = true;
  }

  function parseOptionalPrice(raw, label) {
    const value = raw.trim();
    if (!value) return null;
    const number = Number(value);
    if (!Number.isFinite(number) || number < 0) {
      throw new Error(`${label}必须是非负数字。`);
    }
    return number;
  }

  function buildTag(tag) {
    const span = document.createElement("span");
    span.className = "tag";
    if (/包邮|验货宝|信用|全新|严选/.test(tag)) {
      span.classList.add("tag-highlight");
    }
    span.textContent = tag;
    return span;
  }

  function buildItemCard(item, index) {
    const card = document.createElement("article");
    card.className = "item-card";
    card.style.setProperty("--order", String(Math.min(index, 24)));

    const url = safeHttpUrl(item.url) || "https://www.goofish.com/";
    const media = document.createElement("a");
    media.className = "item-media";
    media.href = url;
    media.target = "_blank";
    media.rel = "noopener noreferrer";
    media.setAttribute("aria-label", `打开商品：${item.title || "未命名商品"}`);

    const fallback = document.createElement("span");
    fallback.className = "media-fallback";
    const fallbackMark = document.createElement("span");
    fallbackMark.className = "fallback-mark";
    fallbackMark.textContent = "闲";
    const fallbackText = document.createElement("span");
    fallbackText.textContent = "商品图片";
    fallback.append(fallbackMark, fallbackText);
    media.appendChild(fallback);

    const imageUrl = safeHttpUrl(item.image_url, { image: true });
    if (imageUrl) {
      const image = document.createElement("img");
      image.src = imageUrl;
      image.alt = "";
      image.loading = "lazy";
      image.decoding = "async";
      image.referrerPolicy = "no-referrer";
      image.addEventListener("error", () => image.remove());
      media.appendChild(image);
    }
    card.appendChild(media);

    const detailButton = document.createElement("button");
    detailButton.type = "button";
    detailButton.className = "item-detail-fab";
    detailButton.dataset.itemId = String(item.id || "");
    detailButton.textContent = "查看详情";
    detailButton.setAttribute("aria-label", `查看商品详情：${item.title || "未命名商品"}`);
    detailButton.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      openDetail(item);
    });
    card.appendChild(detailButton);

    const body = document.createElement("div");
    body.className = "item-body";

    const topline = document.createElement("div");
    topline.className = "item-topline";
    const price = document.createElement("span");
    price.className = "price";
    if (item.price_text) {
      price.textContent = item.price_text;
    } else if (item.price !== null && item.price !== undefined) {
      price.textContent = `¥${formatNumber(item.price)}`;
    } else {
      price.textContent = "价格未知";
      price.style.color = "#777365";
      price.style.fontSize = "18px";
    }
    const location = document.createElement("span");
    location.className = "location";
    location.textContent = item.location || "地区未知";
    topline.append(price, location);
    body.appendChild(topline);

    const title = document.createElement("h3");
    title.className = "item-title";
    const titleLink = document.createElement("a");
    titleLink.href = url;
    titleLink.target = "_blank";
    titleLink.rel = "noopener noreferrer";
    titleLink.textContent = item.title || "未命名商品";
    title.appendChild(titleLink);
    body.appendChild(title);

    const tags = Array.isArray(item.tags) ? item.tags.slice(0, 6) : [];
    const tagRow = document.createElement("div");
    tagRow.className = "item-tags";
    tags.forEach((tag) => tagRow.appendChild(buildTag(String(tag))));
    body.appendChild(tagRow);

    const footer = document.createElement("div");
    footer.className = "item-footer";
    const id = document.createElement("span");
    id.className = "item-id";
    id.textContent = `#${item.id}`;
    id.title = `商品 ID：${item.id}`;
    const link = document.createElement("a");
    link.className = "item-link";
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "查看商品 ↗";
    footer.append(id, link);
    body.appendChild(footer);

    card.appendChild(body);
    return card;
  }

  // ------------------------------------------------------------------
  // 商品详情弹层
  // ------------------------------------------------------------------
  function detailNode(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatShipping(value) {
    if (value === null || value === undefined || value === "") return null;
    const text = String(value).trim();
    if (/^0(?:\.0+)?$/.test(text)) return "包邮";
    const number = Number(text);
    if (Number.isFinite(number)) return `¥${formatNumber(number)}`;
    return text;
  }

  function formatSellerRemarks(seller) {
    const parts = [];
    if (seller.good_review_count !== null && seller.good_review_count !== undefined) {
      parts.push(`好评 ${seller.good_review_count}`);
    }
    if (seller.default_review_count !== null && seller.default_review_count !== undefined) {
      parts.push(`中评 ${seller.default_review_count}`);
    }
    if (seller.bad_review_count !== null && seller.bad_review_count !== undefined) {
      parts.push(`差评 ${seller.bad_review_count}`);
    }
    return parts.length ? parts.join(" · ") : null;
  }

  function appendDetailFacts(container, facts) {
    const list = detailNode("dl", "detail-facts");
    facts.forEach((fact) => {
      if (!fact) return;
      const value = fact.value;
      if (value === null || value === undefined || value === "") return;
      const row = detailNode("div", "detail-fact");
      row.append(detailNode("dt", "", fact.label), detailNode("dd", "", value));
      list.appendChild(row);
    });
    if (list.children.length > 0) container.appendChild(list);
  }

  function buildDetailBadge(badge) {
    if (!badge || typeof badge !== "object") return null;
    const text = badge.text ? String(badge.text) : "";
    const imageUrl = safeHttpUrl(badge.image_url, { image: true });
    const link = safeHttpUrl(badge.link);
    if (!text && !imageUrl) return null;

    const node = link ? document.createElement("a") : document.createElement("span");
    node.className = "detail-badge";
    if (link) {
      node.href = link;
      node.target = "_blank";
      node.rel = "noopener noreferrer";
    }
    if (imageUrl) {
      const image = document.createElement("img");
      image.src = imageUrl;
      image.alt = "";
      image.loading = "lazy";
      image.referrerPolicy = "no-referrer";
      image.addEventListener("error", () => {
        if (!text) node.remove();
        else image.remove();
      });
      node.appendChild(image);
    }
    if (text) node.appendChild(document.createTextNode(text));
    return node;
  }

  function buildDetailGallery(detail) {
    const gallery = detailNode("section", "detail-gallery");
    const images = Array.isArray(detail.images) ? detail.images : [];
    const usable = images
      .map((image) => ({
        url: image && safeHttpUrl(image.url, { image: true }),
      }))
      .filter((image) => image.url);

    const stage = detailNode("div", "detail-stage");
    const mediaBox = detailNode("div", "detail-stage-media");
    const count = detailNode("span", "detail-image-count");
    const fallback = detailNode("div", "detail-media-fallback", "暂无商品图片");
    stage.append(mediaBox, count);

    const thumbs = [];

    function setActive(index) {
      const current = usable[index];
      thumbs.forEach((button, buttonIndex) => {
        const active = buttonIndex === index;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-current", active ? "true" : "false");
      });
      if (!current) {
        mediaBox.replaceChildren(fallback.cloneNode(true));
        count.textContent = "";
        return;
      }
      const image = document.createElement("img");
      image.src = current.url;
      image.alt = `${detail.title || "商品"} 的第 ${index + 1} 张图片`;
      image.referrerPolicy = "no-referrer";
      image.decoding = "async";
      image.addEventListener("error", () => {
        if (mediaBox.firstChild !== image) return;
        mediaBox.replaceChildren(fallback.cloneNode(true));
      });
      mediaBox.replaceChildren(image);
      count.textContent = usable.length > 1 ? `${index + 1} / ${usable.length}` : "";
    }

    gallery.appendChild(stage);

    if (usable.length > 1) {
      const thumbRow = detailNode("div", "detail-thumbs");
      usable.forEach((imageInfo, index) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "detail-thumb";
        button.setAttribute("aria-label", `查看第 ${index + 1} 张图片`);
        const image = document.createElement("img");
        image.src = imageInfo.url;
        image.alt = "";
        image.loading = "lazy";
        image.referrerPolicy = "no-referrer";
        image.addEventListener("error", () => {
          button.hidden = true;
        });
        button.appendChild(image);
        button.addEventListener("click", () => setActive(index));
        thumbRow.appendChild(button);
        thumbs.push(button);
      });
      gallery.appendChild(thumbRow);
    }

    if (usable.length > 0) setActive(0);
    else mediaBox.appendChild(fallback.cloneNode(true));

    const videoUrl = safeHttpUrl(detail.video_url);
    if (videoUrl) {
      const link = detailNode("a", "detail-video-link", "查看商品视频 ↗");
      link.href = videoUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      gallery.appendChild(link);
    }
    return gallery;
  }

  function buildDetailInfo(detail) {
    const info = detailNode("section", "detail-info");
    const statusText = detail.status_text || detail.status || "";
    const topline = detailNode("div", "detail-topline");
    if (statusText) {
      const chip = detailNode("span", "detail-chip", statusText);
      chip.classList.add(/在售|在线/.test(statusText) ? "is-online" : "is-off");
      topline.appendChild(chip);
    }
    if (detail.condition) topline.appendChild(detailNode("span", "detail-chip", detail.condition));
    if (detail.location) topline.appendChild(detailNode("span", "detail-chip", detail.location));
    if (topline.children.length > 0) info.appendChild(topline);

    info.appendChild(detailNode("h3", "detail-title", detail.title || "未命名商品"));

    let priceText = detail.price_text;
    if (!priceText) {
      priceText = detail.price !== null && detail.price !== undefined
        ? `¥${formatNumber(detail.price)}`
        : "价格未知";
    }
    const priceRow = detailNode("div", "detail-price-row");
    priceRow.appendChild(detailNode("span", "detail-price", priceText));
    if (
      detail.original_price !== null
      && detail.original_price !== undefined
      && (
        detail.price === null
        || detail.price === undefined
        || Number(detail.original_price) > Number(detail.price)
      )
    ) {
      priceRow.appendChild(
        detailNode("span", "detail-original-price", `原价 ¥${formatNumber(detail.original_price)}`)
      );
    }
    info.appendChild(priceRow);

    const promoLabel = [detail.promotion_tag, detail.promotion_name].filter(Boolean).join(" · ");
    if (promoLabel) info.appendChild(detailNode("p", "detail-promo", promoLabel));
    if (detail.promotion_desc) info.appendChild(detailNode("p", "detail-promo-desc", detail.promotion_desc));

    const tags = Array.isArray(detail.tags) ? detail.tags.filter(Boolean) : [];
    if (tags.length > 0) {
      const tagRow = detailNode("div", "detail-tags");
      tags.forEach((tag) => tagRow.appendChild(buildTag(String(tag))));
      info.appendChild(tagRow);
    }

    appendDetailFacts(info, [
      { label: "运费", value: formatShipping(detail.shipping) },
      { label: "库存", value: detail.quantity },
      { label: "已售", value: detail.sold_count },
      { label: "浏览", value: detail.browse_count },
      { label: "想要", value: detail.want_count },
      { label: "收藏", value: detail.collect_count },
      { label: "发布时间", value: detail.created_at ? formatDateTime(detail.created_at) : null },
      { label: "分类 ID", value: detail.category_id || null },
      { label: "商品 ID", value: detail.id || null },
    ]);

    if (detail.appraisal_title || detail.appraisal_benefit || detail.appraisal_description) {
      const service = detailNode("div", "detail-service");
      if (detail.appraisal_title) {
        service.appendChild(detailNode("p", "detail-service-title", detail.appraisal_title));
      }
      if (detail.appraisal_benefit) {
        service.appendChild(detailNode("p", "detail-service-desc", detail.appraisal_benefit));
      }
      if (detail.appraisal_description) {
        service.appendChild(detailNode("p", "detail-service-desc", detail.appraisal_description));
      }
      info.appendChild(service);
    }

    if (detail.description) {
      const block = detailNode("section", "detail-block");
      block.append(
        detailNode("h4", "detail-block-title", "商品描述"),
        detailNode("p", "detail-description", detail.description)
      );
      info.appendChild(block);
    }

    const attributes = Array.isArray(detail.attributes)
      ? detail.attributes.filter((attribute) => attribute && attribute.name && attribute.value)
      : [];
    if (attributes.length > 0) {
      const block = detailNode("section", "detail-block");
      block.appendChild(detailNode("h4", "detail-block-title", "商品参数"));
      const list = detailNode("dl", "detail-attrs");
      attributes.forEach((attribute) => {
        const row = detailNode("div", "detail-attr");
        row.append(
          detailNode("dt", "", attribute.name),
          detailNode("dd", "", attribute.value)
        );
        list.appendChild(row);
      });
      block.appendChild(list);
      info.appendChild(block);
    }
    return info;
  }

  function buildDetailSeller(seller) {
    if (!seller || typeof seller !== "object") return null;
    const section = detailNode("section", "detail-seller");
    section.appendChild(detailNode("h4", "detail-block-title", "卖家信息"));

    const badges = [];
    if (seller.credit_badge) badges.push(seller.credit_badge);
    if (Array.isArray(seller.badges)) badges.push(...seller.badges);

    const facts = [
      { label: "所在城市", value: seller.publish_city || seller.city || null },
      {
        label: "注册天数",
        value: seller.registered_days !== null && seller.registered_days !== undefined
          ? `${seller.registered_days} 天`
          : null,
      },
      { label: "卖出件数", value: seller.sold_count },
      { label: "在售商品", value: seller.item_count },
      { label: "好评率", value: seller.good_rate },
      { label: "评价", value: formatSellerRemarks(seller) },
      { label: "24 小时回复率", value: seller.reply_rate },
      { label: "回复间隔", value: seller.reply_interval },
      { label: "最近活跃", value: seller.last_visit },
      {
        label: "芝麻信用",
        value: seller.zhima_level || (seller.zhima_auth ? "已认证" : null),
      },
      { label: "卖家 ID", value: seller.id },
    ];
    const hasContent = Boolean(
      seller.nick
      || seller.id
      || seller.avatar_url
      || seller.signature
      || seller.summary
      || badges.length
      || facts.some((fact) => fact.value !== null && fact.value !== undefined && fact.value !== "")
    );
    if (!hasContent) return null;

    const head = detailNode("div", "seller-head");
    const avatar = detailNode("div", "seller-avatar");
    const nick = seller.nick || "未提供昵称";
    const initial = Array.from(nick.trim())[0] || "卖";
    const avatarUrl = safeHttpUrl(seller.avatar_url, { image: true });
    if (avatarUrl) {
      const image = document.createElement("img");
      image.src = avatarUrl;
      image.alt = "";
      image.loading = "lazy";
      image.referrerPolicy = "no-referrer";
      image.addEventListener("error", () => {
        avatar.replaceChildren(document.createTextNode(initial));
      });
      avatar.appendChild(image);
    } else {
      avatar.textContent = initial;
    }
    const identity = detailNode("div", "seller-identity");
    identity.appendChild(detailNode("span", "seller-nick", nick));
    if (seller.id) identity.appendChild(detailNode("span", "seller-id", `卖家 ID ${seller.id}`));
    head.append(avatar, identity);
    section.appendChild(head);

    const badgeNodes = badges.map(buildDetailBadge).filter(Boolean);
    if (badgeNodes.length > 0) {
      const badgeRow = detailNode("div", "seller-badges");
      badgeNodes.forEach((badge) => badgeRow.appendChild(badge));
      section.appendChild(badgeRow);
    }
    appendDetailFacts(section, facts);
    if (seller.signature) {
      section.appendChild(detailNode("p", "seller-note", `签名：${seller.signature}`));
    }
    if (seller.summary) {
      section.appendChild(detailNode("p", "seller-note", `简介：${seller.summary}`));
    }
    return section;
  }

  function buildDetailActions(detail) {
    const actions = detailNode("div", "detail-actions");
    const url = safeHttpUrl(detail.url);
    if (url) {
      const link = detailNode("a", "btn btn-dark btn-small", "在闲鱼打开商品页 ↗");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      actions.appendChild(link);
      const copyButton = detailNode("button", "btn btn-quiet btn-small", "复制商品链接");
      copyButton.type = "button";
      copyButton.addEventListener("click", async () => {
        try {
          await copyText(url);
          toast("商品链接已复制。");
        } catch (error) {
          toast(error.message || "复制失败。", 3500);
        }
      });
      actions.appendChild(copyButton);
    }
    if (detail.fetched_at) {
      actions.appendChild(
        detailNode("span", "fine-print", `数据获取于 ${formatDateTime(detail.fetched_at)}`)
      );
    }
    return actions;
  }

  function buildDetailJson(detail) {
    const wrapper = detailNode("details", "detail-extra");
    const summary = detailNode("summary", "", "全部可获取字段（JSON）");
    const pre = detailNode("pre", "detail-json");
    wrapper.append(summary, pre);
    wrapper.addEventListener("toggle", () => {
      if (wrapper.open && !pre.textContent) {
        pre.textContent = JSON.stringify(detail, null, 2);
      }
    });
    return wrapper;
  }

  function renderDetailLoading(item) {
    els.detailBody.setAttribute("aria-busy", "true");
    state.detailError = null;
    state.detailVerifyUi = null;
    const wrapper = detailNode("div", "detail-loading");
    const title = item && item.title ? `正在获取“${item.title}”的详情…` : "正在获取商品详情…";
    const note = detailNode("p", "detail-loading-text", title);
    note.setAttribute("role", "status");

    const grid = detailNode("div", "detail-loading-grid");
    const media = detailNode("div", "skeleton detail-loading-media");
    media.setAttribute("aria-hidden", "true");
    const lines = detailNode("div", "detail-loading-lines");
    lines.setAttribute("aria-hidden", "true");
    ["is-hero", "is-wide", "is-mid", "is-short", "is-wide"].forEach((size) => {
      lines.appendChild(detailNode("div", `skeleton detail-skeleton-line ${size}`));
    });
    grid.append(media, lines);
    wrapper.append(note, grid);
    els.detailBody.replaceChildren(wrapper);
  }

  function renderDetail(detail) {
    els.detailBody.removeAttribute("aria-busy");
    state.detailError = null;
    state.detailVerifyUi = null;
    const view = detailNode("div", "detail-view");
    const main = detailNode("div", "detail-main");
    main.append(buildDetailGallery(detail), buildDetailInfo(detail));
    view.appendChild(main);

    const sellerSection = buildDetailSeller(detail.seller);
    if (sellerSection) view.appendChild(sellerSection);
    view.append(buildDetailJson(detail), buildDetailActions(detail));
    els.detailBody.replaceChildren(view);
  }

  function renderDetailError(item, error) {
    els.detailBody.removeAttribute("aria-busy");
    state.detailError = error;
    state.detailVerifyUi = null;
    const code = (error && error.code) || "";
    let title = "无法加载商品详情";
    if (code === "not_logged_in" || code === "session_expired") {
      title = "需要先登录闲鱼";
    } else if (code === "item_not_found") {
      title = "商品不可用";
    } else if (code === "risk_control") {
      title = "闲鱼要求安全校验";
    } else if (code === "risk_cooldown") {
      title = "详情请求已暂停";
    } else if (code === "network_error") {
      title = "网络请求失败";
    } else if (code === "http_404") {
      title = "本地服务版本较旧";
    } else if (code === "browser_busy") {
      title = "浏览器正在使用中";
    }
    const message = code === "http_404"
      ? "当前运行的 GUI 进程还没有加载商品详情接口，请重启程序后再试。"
      : (error && error.message) || "请稍后重试。";

    const box = detailNode("div", "detail-error");
    box.appendChild(detailNode("div", "detail-error-icon", "!"));
    box.appendChild(detailNode("h3", "detail-error-title", title));
    box.appendChild(detailNode("p", "detail-error-text", message));
    const actions = detailNode("div", "detail-error-actions");

    const addButton = (label, className, handler) => {
      const button = detailNode("button", `btn btn-small ${className}`, label);
      button.type = "button";
      button.addEventListener("click", handler);
      actions.appendChild(button);
    };

    const loginRequired = code === "not_logged_in" || code === "session_expired";
    const riskRequired = code === "risk_control" || code === "risk_cooldown";
    if (riskRequired) {
      addButton("在浏览器中验证", "btn-primary", () => startDetailVerification(item));
    } else if (loginRequired) {
      addButton("打开登录窗口", "btn-primary", () => {
        closeDetail();
        startLogin();
      });
      addButton("导入 Cookie", "btn-quiet", () => {
        closeDetail();
        window.setTimeout(() => {
          els.cookieDetails.open = true;
          els.cookieInput.focus();
          els.cookieDetails.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 80);
      });
    }
    if (!riskRequired) {
      addButton("重试", loginRequired ? "btn-quiet" : "btn-dark", () => openDetail(item));
    }

    const fallbackUrl = item && item.id
      ? `https://www.goofish.com/item?id=${encodeURIComponent(item.id)}`
      : "";
    const url = safeHttpUrl((item && item.url) || fallbackUrl);
    if (url) {
      const link = detailNode("a", "btn btn-small btn-quiet", "在闲鱼打开 ↗");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      actions.appendChild(link);
    }
    box.appendChild(actions);
    els.detailBody.replaceChildren(box);
  }

  async function openDetail(item) {
    if (!item || !item.id) return;
    if (!els.detailDialog.open) {
      state.detailTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      try {
        els.detailDialog.showModal();
      } catch {
        state.detailTrigger = null;
        return;
      }
      document.body.classList.add("detail-open");
    }

    const requestId = ++state.detailRequestId;
    state.detailItem = item;
    renderDetailLoading(item);
    try {
      const detail = await requestJSON(`/api/items/${encodeURIComponent(item.id)}`);
      if (requestId !== state.detailRequestId || !els.detailDialog.open) return;
      state.detailItem = detail;
      renderDetail(detail);
    } catch (error) {
      if (requestId !== state.detailRequestId || !els.detailDialog.open) return;
      renderDetailError(item, error);
    }
  }

  function closeDetail() {
    if (els.detailDialog.open) els.detailDialog.close();
  }

  function handleDetailClosed() {
    if (state.detailVerifyActive) {
      requestJSON("/api/verify/cancel", { method: "POST" }).catch(() => {});
    }
    endDetailVerification();
    state.detailRequestId += 1;
    state.detailError = null;
    state.detailItem = null;
    document.body.classList.remove("detail-open");
    els.detailBody.removeAttribute("aria-busy");
    els.detailBody.replaceChildren();
    const trigger = state.detailTrigger;
    state.detailTrigger = null;
    if (trigger && trigger.isConnected && typeof trigger.focus === "function") {
      trigger.focus({ preventScroll: true });
    }
  }

  function clearDetailVerifyTimer() {
    if (state.detailVerifyTimer !== null) {
      window.clearTimeout(state.detailVerifyTimer);
      state.detailVerifyTimer = null;
    }
  }

  function endDetailVerification() {
    clearDetailVerifyTimer();
    state.detailVerifyToken += 1;
    state.detailVerifyActive = false;
    state.detailVerifyFinishing = false;
    state.detailVerifyUi = null;
    state.detailVerifyStatus = null;
  }

  function renderDetailVerificationPending(status, item) {
    els.detailBody.removeAttribute("aria-busy");
    state.detailVerifyStatus = status;
    let ui = state.detailVerifyUi;
    if (!ui || !ui.box.isConnected) {
      const box = detailNode("div", "detail-verify");
      const icon = detailNode("div", "detail-verify-icon", "?");
      const title = detailNode("h3", "detail-verify-title");
      const message = detailNode("p", "detail-verify-text");
      const itemLine = detailNode("p", "detail-verify-item");
      const actions = detailNode("div", "detail-verify-actions");
      const finish = detailNode("button", "btn btn-small btn-primary", "我已完成验证");
      finish.type = "button";
      const cancel = detailNode("button", "btn btn-small btn-quiet", "取消验证");
      cancel.type = "button";
      const hint = detailNode(
        "p",
        "detail-verify-hint",
        "程序会先尝试自动处理滑块；失败时可在浏览器窗口中手动完成。"
      );
      actions.append(finish, cancel);
      box.append(icon, title, message, itemLine, actions, hint);
      finish.addEventListener("click", finishDetailVerification);
      cancel.addEventListener("click", cancelDetailVerification);
      els.detailBody.replaceChildren(box);
      ui = { box, title, message, itemLine, finish, cancel, hint };
      state.detailVerifyUi = ui;
    }
    const launching = Boolean(status && status.state === "launching");
    const waiting = Boolean(status && status.state === "waiting");
    const autoState = (status && status.auto_state) || "disabled";
    const autoActive = autoState === "watching" || autoState === "solving";
    const autoSolved = autoState === "solved";
    ui.title.textContent = launching
      ? "正在打开验证浏览器…"
      : autoSolved
        ? "自动验证已通过"
        : autoActive
          ? "正在自动完成人机验证"
          : "请在浏览器中完成人机验证";
    ui.message.textContent = (status && status.message) || (
      launching
        ? "正在启动浏览器窗口，请稍候。"
        : "请完成浏览器页面上的验证，然后回到这里点击“我已完成验证”。"
    );
    if (autoSolved) {
      ui.hint.textContent = "自动验证已通过，正在等待商品页面加载；如果长时间没有反应，可点击“我已完成验证”。";
    } else if (autoActive) {
      ui.hint.textContent = "程序正在尝试自动处理滑块；如果失败，你可以在浏览器窗口中手动完成，再点击“我已完成验证”。";
    } else if (status && status.auto_verify) {
      ui.hint.textContent = autoState === "unsupported"
        ? "检测到拼图/点选等需要手动完成的验证，请在浏览器窗口中处理后点击“我已完成验证”。"
        : "自动验证未成功，请在浏览器窗口中手动完成，再点击“我已完成验证”。";
    } else {
      ui.hint.textContent = "验证由你在浏览器窗口中手动完成；程序不会自动识别、求解或绕过验证码。";
    }
    const itemLabel = item && item.title ? `商品：${item.title}` : "";
    ui.itemLine.textContent = itemLabel;
    ui.itemLine.hidden = !itemLabel;
    ui.finish.disabled = !waiting || state.detailVerifyFinishing;
    ui.finish.textContent = state.detailVerifyFinishing ? "正在保存验证会话…" : "我已完成验证";
    ui.cancel.disabled = false;
  }

  function applyDetailVerificationStatus(status, token) {
    if (
      !state.detailVerifyActive
      || token !== state.detailVerifyToken
      || !els.detailDialog.open
    ) {
      return;
    }
    const stateName = status && status.state;
    if (stateName === "launching" || stateName === "waiting") {
      renderDetailVerificationPending(status, state.detailItem);
      clearDetailVerifyTimer();
      state.detailVerifyTimer = window.setTimeout(
        () => pollDetailVerification(token),
        1000
      );
      return;
    }
    const item = state.detailItem;
    endDetailVerification();
    if (stateName === "success") {
      if (item && item.id) openDetail(item);
      return;
    }
    if (!els.detailDialog.open || !item) return;
    renderDetailError(item, {
      code: "risk_cooldown",
      message: (status && status.message) || "人工验证未完成，请重试。",
    });
  }

  async function pollDetailVerification(token) {
    if (
      !state.detailVerifyActive
      || token !== state.detailVerifyToken
      || !els.detailDialog.open
    ) {
      return;
    }
    try {
      const status = await requestJSON("/api/verify/status");
      if (!state.detailVerifyActive || token !== state.detailVerifyToken) return;
      applyDetailVerificationStatus(status, token);
    } catch (error) {
      if (!state.detailVerifyActive || token !== state.detailVerifyToken) return;
      const item = state.detailItem;
      endDetailVerification();
      requestJSON("/api/verify/cancel", { method: "POST" }).catch(() => {});
      if (els.detailDialog.open && item) {
        renderDetailError(item, {
          code: "network_error",
          message: error.message || "无法获取浏览器验证状态。",
        });
      }
    }
  }

  async function finishDetailVerification() {
    if (!state.detailVerifyActive || state.detailVerifyFinishing) return;
    const token = state.detailVerifyToken;
    state.detailVerifyFinishing = true;
    renderDetailVerificationPending(
      state.detailVerifyStatus || { state: "waiting", message: "" },
      state.detailItem
    );
    try {
      const status = await requestJSON("/api/verify/finish", { method: "POST" });
      if (!state.detailVerifyActive || token !== state.detailVerifyToken) return;
      applyDetailVerificationStatus(status, token);
    } catch (error) {
      if (!state.detailVerifyActive || token !== state.detailVerifyToken) return;
      state.detailVerifyFinishing = false;
      renderDetailVerificationPending(
        state.detailVerifyStatus || { state: "waiting", message: "" },
        state.detailItem
      );
      toast(error.message || "保存验证会话失败。", 3500);
    }
  }

  async function cancelDetailVerification() {
    if (!state.detailVerifyActive) return;
    const item = state.detailItem;
    const previousError = state.detailError;
    endDetailVerification();
    try {
      await requestJSON("/api/verify/cancel", { method: "POST" });
    } catch (error) {
      toast(error.message || "取消浏览器验证失败。", 3500);
    }
    if (els.detailDialog.open && item) {
      renderDetailError(
        item,
        previousError || {
          code: "risk_cooldown",
          message: "已取消浏览器验证。请稍后再试，或重新打开商品详情。",
        }
      );
    }
  }

  async function startDetailVerification(item) {
    if (!item || !item.id || state.detailVerifyActive) return;
    clearDetailVerifyTimer();
    state.detailVerifyToken += 1;
    const token = state.detailVerifyToken;
    state.detailVerifyActive = true;
    state.detailVerifyFinishing = false;
    state.detailVerifyUi = null;
    state.detailVerifyStatus = null;
    renderDetailVerificationPending(
      { state: "launching", message: "正在打开浏览器窗口…" },
      item
    );
    try {
      const status = await requestJSON(
        `/api/items/${encodeURIComponent(item.id)}/verify`,
        { method: "POST" }
      );
      if (
        !state.detailVerifyActive
        || token !== state.detailVerifyToken
        || !els.detailDialog.open
      ) {
        return;
      }
      applyDetailVerificationStatus(status, token);
    } catch (error) {
      if (!state.detailVerifyActive || token !== state.detailVerifyToken) return;
      endDetailVerification();
      if (els.detailDialog.open) renderDetailError(item, error);
    }
  }

  function getTotalPageCount(result) {
    if (!result || result.total === null || result.total === undefined) return null;
    const total = Number(result.total);
    if (!Number.isFinite(total)) return null;
    if (total <= 0) return 1;
    const pageSize = Number(result.page_size) || 30;
    return Math.min(MAX_RESULT_PAGES, Math.max(1, Math.ceil(total / pageSize)));
  }

  function pageSequence(current, totalPages) {
    if (totalPages <= 14) {
      return Array.from({ length: totalPages }, (_, index) => index + 1);
    }
    const pages = new Set([1, totalPages]);
    let start;
    let end;
    if (current <= 6) {
      start = 1;
      end = 10;
    } else if (current >= totalPages - 5) {
      start = totalPages - 9;
      end = totalPages;
    } else {
      start = current - 4;
      end = current + 5;
    }
    for (let page = start; page <= end; page += 1) {
      if (page >= 1 && page <= totalPages) pages.add(page);
    }
    const sorted = Array.from(pages).sort((left, right) => left - right);
    const sequence = [];
    let previous = 0;
    for (const page of sorted) {
      if (previous > 0 && page - previous > 1) sequence.push("ellipsis");
      sequence.push(page);
      previous = page;
    }
    return sequence;
  }

  function renderPagination(result) {
    const current = Math.max(1, Number(result && result.page) || 1);
    const totalPages = getTotalPageCount(result);
    const hasNavigation = totalPages !== null
      ? totalPages > 1 || current > 1
      : current > 1 || Boolean(result && result.has_more);
    if (!result || !hasNavigation) {
      els.pagination.hidden = true;
      return;
    }

    els.pagePrev.disabled = current <= 1;
    els.pageNext.disabled = totalPages !== null ? current >= totalPages : !result.has_more;
    els.pageJump.disabled = totalPages === null;
    els.pageJumpBtn.disabled = totalPages === null;
    els.pageJump.max = totalPages === null ? "" : String(totalPages);
    els.pageJump.placeholder = totalPages === null ? "—" : String(totalPages);
    els.pageJump.value = "";

    const sequence = totalPages === null ? [current] : pageSequence(current, totalPages);
    const fragment = document.createDocumentFragment();
    for (const entry of sequence) {
      if (entry === "ellipsis") {
        const ellipsis = document.createElement("span");
        ellipsis.className = "page-ellipsis";
        ellipsis.textContent = "…";
        ellipsis.setAttribute("aria-hidden", "true");
        fragment.appendChild(ellipsis);
        continue;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "page-btn";
      button.textContent = String(entry);
      if (entry === current) {
        button.classList.add("is-current");
        button.setAttribute("aria-current", "page");
      } else {
        button.addEventListener("click", () => loadPage(entry));
      }
      fragment.appendChild(button);
    }
    els.pageNumbers.replaceChildren(fragment);
    els.pagination.hidden = false;
  }

  function renderResults(result, query) {
    const items = Array.isArray(result.items) ? result.items : [];
    const fragments = document.createDocumentFragment();
    items.forEach((item, index) => fragments.appendChild(buildItemCard(item, index)));
    els.resultGrid.replaceChildren(fragments);
    els.resultGrid.hidden = items.length === 0;
    els.emptyState.hidden = items.length > 0;
    els.loadingState.hidden = true;

    if (items.length === 0) {
      els.emptyState.querySelector("h3").textContent = "没有找到匹配的商品";
      els.emptyState.querySelector("p").textContent =
        "可以换一个更宽泛的关键词，或放宽价格区间、排序筛选后再试一次。";
      const currentPage = result.page || 1;
      els.resultSummary.textContent = `关键词“${query.keyword}” · 第 ${currentPage} 页 · 没有结果`;
      return;
    }

    const total = result.total === null || result.total === undefined
      ? "总数未知"
      : `共约 ${result.total} 件`;
    const totalPages = getTotalPageCount(result);
    const page = result.page
      ? `第 ${result.page}${totalPages !== null ? ` / ${totalPages}` : ""} 页`
      : "";
    const elapsed = result.elapsed_ms ? `耗时 ${(result.elapsed_ms / 1000).toFixed(1)} 秒` : "";
    els.resultSummary.textContent = [
      `关键词“${query.keyword}”`,
      total,
      `本页 ${items.length} 件`,
      page,
      elapsed,
    ]
      .filter(Boolean)
      .join(" · ");
  }

  function showSearchError(error) {
    const code = error.code || "";
    const retry = {
      label: "重试",
      onClick: retryLastSearch,
    };
    if (code === "not_logged_in" || code === "session_expired") {
      showAlert(
        code === "session_expired" ? "登录已失效" : "需要先登录闲鱼",
        error.message || "请先完成登录后再搜索。",
        state.loginActive
          ? []
          : [
              { label: "打开登录窗口", onClick: startLogin },
              {
                label: "导入 Cookie",
                onClick: () => {
                  els.cookieDetails.open = true;
                  els.cookieInput.focus();
                  els.cookieDetails.scrollIntoView({ behavior: "smooth", block: "center" });
                },
              },
            ]
      );
      refreshStatus();
    } else if (code === "risk_control") {
      showAlert("触发了闲鱼安全校验", error.message || "请重新登录并在浏览器中完成验证。", [
        { label: "重新登录", onClick: startLogin },
        retry,
      ]);
    } else if (code === "validation_error" || code === "invalid_argument") {
      showAlert("筛选条件需要调整", error.message || "请检查关键词与价格区间。", [
        { label: "我知道了", onClick: hideAlert },
      ]);
    } else if (code === "network_error") {
      showAlert("无法连接服务", error.message || "请确认程序仍在运行。", [retry]);
    } else {
      showAlert("搜索失败", error.message || "请稍后重试。", [retry]);
    }
  }

  function retryLastSearch() {
    if (state.lastQuery && state.lastQuery.page > 1) {
      loadPage(state.lastQuery.page);
      return;
    }
    els.searchForm.requestSubmit();
  }

  async function executeSearch(query, { scroll = false } = {}) {
    if (state.searchBusy) return;
    if (state.session && !state.session.authenticated) {
      showLoginRequired();
      return;
    }

    state.lastQuery = { ...query };
    hideAlert();
    setSearchBusy(true);
    resetResults();
    renderLoading();
    const pageLabel = query.page > 1 ? ` · 第 ${query.page} 页` : "";
    els.resultSummary.textContent = `正在抓取“${query.keyword}”${pageLabel}…`;

    try {
      const result = await requestJSON("/api/search", {
        method: "POST",
        body: JSON.stringify(query),
      });
      state.results = result;
      renderResults(result, query);
      renderPagination(result);
      els.exportJsonBtn.disabled = !result.items || result.items.length === 0;
      els.exportCsvBtn.disabled = !result.items || result.items.length === 0;
      if (!result.items || result.items.length === 0) {
        toast("没有找到匹配的商品，试试更换关键词或放宽筛选。", 3800);
      }
      if (scroll) {
        window.requestAnimationFrame(() => {
          els.resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    } catch (error) {
      resetResults("本次抓取没有完成，请查看上方的提示后重试。");
      els.resultSummary.textContent = `“${query.keyword}” · 抓取未完成`;
      showSearchError(error);
    } finally {
      setSearchBusy(false);
    }
  }

  async function loadPage(page, { scroll = true } = {}) {
    if (state.searchBusy || !state.lastQuery) return;
    const target = Number(page);
    if (!Number.isInteger(target) || target < 1) return;
    const totalPages = getTotalPageCount(state.results);
    if (target > MAX_RESULT_PAGES || (totalPages !== null && target > totalPages)) {
      toast(`只能查看第 1 到 ${totalPages || MAX_RESULT_PAGES} 页。`, 3000);
      return;
    }
    if (state.results && state.results.page === target) return;
    await executeSearch({ ...state.lastQuery, page: target }, { scroll });
  }

  function jumpToPage() {
    if (state.searchBusy || !state.results) return;
    const totalPages = getTotalPageCount(state.results);
    if (totalPages === null) {
      toast("当前结果没有返回总页数，请使用上一页/下一页。");
      return;
    }
    const raw = els.pageJump.value.trim();
    if (!/^\d+$/.test(raw)) {
      toast(`请输入 1 到 ${totalPages} 之间的页码。`, 3200);
      els.pageJump.focus();
      return;
    }
    const page = Number(raw);
    if (page < 1 || page > totalPages) {
      toast(`请输入 1 到 ${totalPages} 之间的页码。`, 3200);
      els.pageJump.focus();
      els.pageJump.select();
      return;
    }
    if (page === state.results.page) {
      els.pageJump.value = "";
      return;
    }
    loadPage(page);
  }

  async function performSearch(event) {
    if (event) event.preventDefault();
    if (state.searchBusy) return;

    const keyword = els.keyword.value.trim();
    if (!keyword) {
      showAlert("请输入关键词", "例如：iPhone 15 Pro、机械键盘或 Switch 游戏机。");
      els.keyword.focus();
      return;
    }

    let minPrice;
    let maxPrice;
    try {
      minPrice = parseOptionalPrice(els.minPrice.value, "最低价");
      maxPrice = parseOptionalPrice(els.maxPrice.value, "最高价");
      if (minPrice !== null && maxPrice !== null && maxPrice < minPrice) {
        throw new Error("最高价不能低于最低价。");
      }
    } catch (error) {
      showAlert("价格区间不正确", error.message);
      return;
    }

    if (state.session && !state.session.authenticated) {
      showLoginRequired();
      return;
    }

    const query = {
      keyword,
      page: 1,
      page_size: 30,
      sort: els.sort.value,
      min_price: minPrice,
      max_price: maxPrice,
    };

    await executeSearch(query, { scroll: false });
  }

  // ------------------------------------------------------------------
  // 导出
  // ------------------------------------------------------------------
  function sanitizeFilename(value) {
    return String(value || "result")
      .trim()
      .replace(/[\\/:*?"<>|\s]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 32) || "result";
  }

  function timestamp() {
    const date = new Date();
    const pad = (value) => String(value).padStart(2, "0");
    return [
      date.getFullYear(),
      pad(date.getMonth() + 1),
      pad(date.getDate()),
      "_",
      pad(date.getHours()),
      pad(date.getMinutes()),
      pad(date.getSeconds()),
    ].join("");
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function csvEscape(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  }

  function exportJSON() {
    if (!state.results) return;
    const payload = {
      ...state.results,
      query: state.lastQuery,
      exported_at: new Date().toISOString(),
    };
    const filename = `xianyu_${sanitizeFilename(state.results.keyword)}_${timestamp()}.json`;
    downloadBlob(
      new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" }),
      filename
    );
    toast(`已导出 JSON：${filename}`);
  }

  function exportCSV() {
    if (!state.results) return;
    const headers = ["id", "title", "price", "price_text", "location", "tags", "url", "image_url"];
    const rows = [headers];
    for (const item of state.results.items || []) {
      rows.push([
        item.id,
        item.title,
        item.price,
        item.price_text,
        item.location,
        Array.isArray(item.tags) ? item.tags.join("|") : "",
        item.url,
        item.image_url,
      ]);
    }
    const csv = `\uFEFF${rows.map((row) => row.map(csvEscape).join(",")).join("\r\n")}`;
    const filename = `xianyu_${sanitizeFilename(state.results.keyword)}_${timestamp()}.csv`;
    downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), filename);
    toast(`已导出 CSV：${filename}`);
  }

  // ------------------------------------------------------------------
  // MCP 信息
  // ------------------------------------------------------------------
  async function loadMeta() {
    try {
      const meta = await requestJSON("/api/meta");
      state.meta = meta;
      if (Array.isArray(meta.mcp_command) && meta.mcp_command.length) {
        els.mcpCommand.textContent = meta.mcp_command.join(" ");
      }
      if (meta.mcp_http_url) {
        els.mcpHttpHint.textContent = `HTTP 端点：${meta.mcp_http_url.replace(/^https?:\/\//, "")}`;
      }
      if (meta.version) {
        els.footerVersion.textContent = `v${meta.version}`;
      }
    } catch {
      // /api/meta 仅用于展示辅助信息，失败时保留默认文案即可。
    }
  }

  async function copyMcpConfig() {
    try {
      if (!state.meta) await loadMeta();
      const config = state.meta && state.meta.mcp_config
        ? state.meta.mcp_config
        : {
            mcpServers: {
              "xianyu-crawler": {
                command: "python",
                args: ["main.py", "mcp"],
              },
            },
          };
      await copyText(JSON.stringify(config, null, 2));
      toast("MCP 客户端配置已复制到剪贴板。");
    } catch (error) {
      toast(error.message || "复制失败。", 3500);
    }
  }

  // ------------------------------------------------------------------
  // 事件绑定与初始化
  // ------------------------------------------------------------------
  function bindEvents() {
    els.searchForm.addEventListener("submit", performSearch);
    els.loginBtn.addEventListener("click", startLogin);
    els.cancelLoginBtn.addEventListener("click", cancelLogin);
    els.logoutBtn.addEventListener("click", logout);
    els.importBtn.addEventListener("click", importCookie);
    els.exportJsonBtn.addEventListener("click", exportJSON);
    els.exportCsvBtn.addEventListener("click", exportCSV);
    els.copyMcpBtn.addEventListener("click", copyMcpConfig);
    els.detailCloseBtn.addEventListener("click", closeDetail);
    els.detailDialog.addEventListener("click", (event) => {
      if (event.target === els.detailDialog) closeDetail();
    });
    els.detailDialog.addEventListener("close", handleDetailClosed);
    els.pagePrev.addEventListener("click", () => {
      if (state.results) loadPage(state.results.page - 1);
    });
    els.pageNext.addEventListener("click", () => {
      if (state.results) loadPage(state.results.page + 1);
    });
    els.pageJumpBtn.addEventListener("click", jumpToPage);
    els.pageJump.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        jumpToPage();
      }
    });
    document.querySelectorAll(".quick-tag").forEach((button) => {
      button.addEventListener("click", () => {
        const keyword = button.dataset.keyword || "";
        if (!keyword || state.searchBusy) return;
        els.keyword.value = keyword;
        els.searchForm.requestSubmit();
      });
    });
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") refreshStatus();
    });
  }

  function init() {
    bindEvents();
    refreshStatus({ initial: true });
    loadMeta();
    window.setInterval(() => {
      if (document.visibilityState === "visible") refreshStatus();
    }, 2000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
