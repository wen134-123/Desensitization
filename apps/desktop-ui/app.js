/* 标书脱敏工作台 · 前端交互 v2 */
(function () {
  "use strict";

  var state = {
    file: null,
    analysis: null,
    jobId: null,
    preview: null,
    previewTimer: null,
    previewSeq: 0,
    previewController: null,
    previewPage: 0,
    step: 1,
    result: null,
    analyzing: false,
    redacting: false,
    restoring: false,
    selectedExportIds: {},
    feedbackUploadSelection: {},
    categoryNavIndex: {}
  };

  var CATEGORY_ORDER = [
    "COMPANY", "PERSON", "PHONE", "IDCARD", "BANK",
    "EMAIL", "ADDRESS", "AMOUNT", "CONTRACT", "RATIO_DERIVED", "RATIO_COST",
    "FINANCE_METRIC", "REG_CAPITAL", "GOV_UNIT", "PUBLIC_PLACE", "CODE", "CREDITCODE",
    "AMOUNT_DEPOSIT", "MATERIAL_SPEC",
    "IDENTITY", "CONTACT", "ORGCODE", "DOCNO", "FINANCE", "CERT", "PROJECTNAME",
    "VEHICLE", "DATE", "BRAND"
  ];

  var ALL_CATEGORIES = [
    { key: "COMPANY", cn: "公司/单位" },
    { key: "PERSON", cn: "人名" },
    { key: "PHONE", cn: "电话" },
    { key: "IDCARD", cn: "身份证" },
    { key: "BANK", cn: "银行卡/账号" },
    { key: "EMAIL", cn: "邮箱" },
    { key: "ADDRESS", cn: "地址" },
    { key: "AMOUNT", cn: "报价/金额" },
    { key: "CONTRACT", cn: "合同额" },
    { key: "RATIO_DERIVED", cn: "报价派生比例" },
    { key: "RATIO_COST", cn: "构成占比" },
    { key: "FINANCE_METRIC", cn: "财务指标" },
    { key: "REG_CAPITAL", cn: "注册资本" },
    { key: "AMOUNT_DEPOSIT", cn: "保证金" },
    { key: "MATERIAL_SPEC", cn: "材料规格" },
    { key: "GOV_UNIT", cn: "机关单位" },
    { key: "PUBLIC_PLACE", cn: "路口/公共地名" },
    { key: "CODE", cn: "项目代号" },
    { key: "CREDITCODE", cn: "信用代码" },
    { key: "IDENTITY", cn: "护照/年龄" },
    { key: "CONTACT", cn: "邮编/网址/社交" },
    { key: "ORGCODE", cn: "机构编码" },
    { key: "DOCNO", cn: "文书/业务编号" },
    { key: "FINANCE", cn: "证券/票据" },
    { key: "CERT", cn: "证照编号" },
    { key: "PROJECTNAME", cn: "项目名称" },
    { key: "VEHICLE", cn: "车辆标识" },
    { key: "DATE", cn: "日期" },
    { key: "BRAND", cn: "产品/品牌" }
  ];

  var CATEGORY_GROUPS = [
    { id: "personal", label: "个人隐私", collapsed: false,
      keys: ["PERSON", "PHONE", "IDCARD", "BANK", "EMAIL", "ADDRESS", "IDENTITY"] },
    { id: "org", label: "机构实体", collapsed: false,
      keys: ["COMPANY", "BANK_BRANCH", "GOV_UNIT", "CREDITCODE"] },
    { id: "finance", label: "财务报价", collapsed: false,
      keys: ["AMOUNT", "CONTRACT", "AMOUNT_DEPOSIT", "RATIO_DERIVED", "RATIO_COST", "FINANCE_METRIC", "REG_CAPITAL"] },
    { id: "project", label: "项目信息", collapsed: false,
      keys: ["PROJECTNAME", "CODE", "DOCNO"] },
    { id: "advanced", label: "高级扩展", collapsed: true,
      keys: ["MATERIAL_SPEC", "CONTACT", "ORGCODE", "CERT", "FINANCE", "VEHICLE", "BRAND"] },
    { id: "public", label: "公开信息", collapsed: true,
      keys: ["PUBLIC_PLACE", "DATE"] }
  ];

  var STRATEGY_OPTIONS = [
    { value: "none", label: "不需脱敏" },
    { value: "star", label: "星号遮盖（不可还原）" },
    { value: "fake", label: "假名替换（可还原）" },
    { value: "mask", label: "涂色遮罩（不可还原）" },
    { value: "delete", label: "严格删除（不可还原）" }
  ];

  var DOC_EXT = [".doc", ".docx", ".txt", ".md", ".markdown"];
  var RESTORE_DOC_EXT = [".docx", ".txt", ".md", ".markdown"];
  var MAX_SIZE = 800 * 1024 * 1024;
  var FEEDBACK_HIGH_RISK_DOMAINS = {
    legal: true,
    finance_audit: true,
    trade_cross_border: true,
    medical_health: true
  };
  var FEEDBACK_SHORT_CONTEXT_RADIUS = 60;

  function currentPageSize() {
    var sel = $("previewPageSize");
    return sel ? parseInt(sel.value, 10) || 100 : 100;
  }

  function $(id) { return document.getElementById(id); }
  function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function show(el) { if (el) el.classList.remove("hidden"); }
  function hide(el) { if (el) el.classList.add("hidden"); }

  function formatSize(bytes) {
    if (!bytes && bytes !== 0) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / 1024 / 1024).toFixed(2) + " MB";
  }

  function extOf(name) {
    var idx = (name || "").lastIndexOf(".");
    return idx < 0 ? "" : name.slice(idx).toLowerCase();
  }

  var toastTimer = null;
  function toast(message, isError) {
    var el = $("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.toggle("error", !!isError);
    show(el);
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { hide(el); }, 3200);
  }

  function setAlert(el, text, kind) {
    if (!el) return;
    el.classList.remove("error", "success", "warning");
    if (!text) { hide(el); el.textContent = ""; return; }
    el.classList.add(kind || "error");
    el.textContent = text;
    show(el);
  }

  // 悬停提示：单例气泡挂到 body，fixed 定位并做视口边界翻转，避免被列表容器裁剪
  var hoverTipEl = null;
  function ensureHoverTip() {
    if (hoverTipEl && document.body.contains(hoverTipEl)) return hoverTipEl;
    hoverTipEl = document.createElement("div");
    hoverTipEl.className = "hover-tip";
    hoverTipEl.hidden = true;
    document.body.appendChild(hoverTipEl);
    window.addEventListener("scroll", hideHoverTip, true);
    window.addEventListener("resize", hideHoverTip);
    return hoverTipEl;
  }

  function showHoverTip(anchor, text) {
    var tip = ensureHoverTip();
    if (!text) { tip.hidden = true; return; }
    tip.textContent = text;
    tip.style.left = "0px";
    tip.style.top = "0px";
    tip.hidden = false;
    var rect = anchor.getBoundingClientRect();
    var box = tip.getBoundingClientRect();
    var pad = 10;
    var top = rect.bottom + 6;
    if (top + box.height > window.innerHeight - pad) {
      top = rect.top - box.height - 6;
      if (top < pad) top = Math.max(pad, window.innerHeight - box.height - pad);
    }
    var left = Math.min(Math.max(pad, rect.left), Math.max(pad, window.innerWidth - box.width - pad));
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }

  function hideHoverTip() {
    if (hoverTipEl) hoverTipEl.hidden = true;
  }

  function simpleHash(text) {
    var value = String(text || "");
    var hash = 0x811c9dc5;
    for (var i = 0; i < value.length; i += 1) {
      hash ^= value.charCodeAt(i);
      hash = Math.imul(hash, 0x01000193);
    }
    return (hash >>> 0).toString(16).padStart(8, "0");
  }

  function feedbackRecordKey(record, index) {
    return record.occurrence_id || (record.category + ":" + simpleHash(record.entity + "\0" + record.context) + ":" + index);
  }

  function feedbackContextMode() {
    var checked = qsa('input[name="feedbackUploadMode"]').filter(function (input) { return input.checked; })[0];
    return checked ? checked.value : "short";
  }

  function setFeedbackMode(mode) {
    qsa('input[name="feedbackUploadMode"]').forEach(function (input) {
      input.checked = input.value === mode;
    });
  }

  function applyFeedbackModeConstraints(domain) {
    var highRisk = !!FEEDBACK_HIGH_RISK_DOMAINS[domain];
    qsa('input[name="feedbackUploadMode"]').forEach(function (input) {
      input.disabled = highRisk && input.value !== "hash";
    });
    if (highRisk) setFeedbackMode("hash");
  }

  function shortFeedbackContext(record) {
    var context = String(record.context || "");
    var entity = String(record.entity || "");
    var plainContext = context.replace(/[⟦⟧]/g, "");
    var start = plainContext.indexOf(entity);
    if (start < 0) return "";
    var end = start + entity.length;
    return plainContext.slice(
      Math.max(0, start - FEEDBACK_SHORT_CONTEXT_RADIUS),
      Math.min(plainContext.length, end + FEEDBACK_SHORT_CONTEXT_RADIUS)
    );
  }

  function prepareFeedbackUploadRecords(records, mode) {
    return records.filter(function (record, index) {
      var key = feedbackRecordKey(record, index);
      return state.feedbackUploadSelection[key] !== false;
    }).map(function (record) {
      if (mode === "hash") {
        return {
          category: record.category,
          decision: record.decision,
          occurrence_id: record.occurrence_id,
          entity: "hash:" + simpleHash(record.category + "\0" + record.entity + "\0" + record.occurrence_id),
          context: ""
        };
      }
      if (mode === "result") {
        return {
          category: record.category,
          entity: record.entity,
          decision: record.decision,
          occurrence_id: record.occurrence_id,
          context: ""
        };
      }
      var context = mode === "short" ? shortFeedbackContext(record) : String(record.context || "");
      if (!context || context.indexOf(record.entity) < 0) return null;
      return {
        category: record.category,
        entity: record.entity,
        decision: record.decision,
        occurrence_id: record.occurrence_id,
        context: context
      };
    }).filter(Boolean);
  }

  function setLoading(btn, loading) {
    if (!btn) return;
    btn.classList.toggle("loading", !!loading);
    btn.disabled = !!loading;
  }

  function switchView(name) {
    document.body.dataset.view = name;
    qsa(".tab").forEach(function (tab) {
      tab.classList.toggle("active", tab.dataset.view === name);
    });
    qsa(".view").forEach(function (view) {
      view.classList.toggle("active", view.id === "view-" + name);
    });
    if (name === "exports") loadExports();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function setStep(step) {
    state.step = step;
    qsa(".steps .step-btn").forEach(function (btn, i) {
      btn.classList.toggle("active", i === step - 1);
      btn.disabled = false;  // 全程可点击
    });
  }

  function showStep(step) {
    if (!state.jobId && step > 1) step = 1;  // 无数据时只能在 Step 1
    setStep(step);

    show($("uploadCard"));
    show($("reviewCard"));
    show($("previewCard"));

    if (step !== 1) hide($("uploadCard"));
    if (step !== 2) hide($("reviewCard"));
    if (step !== 3) hide($("previewCard"));
    if (step === 3) syncCompareDivider();

    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // ---------------------------------------------------------------
  // 授权状态
  // ---------------------------------------------------------------
  var PLAN_NAMES = { pro: "专业版", team: "团队版", trial: "试用版" };

  function applyLicense(status) {
    if (!status) return;
    syncActivateButton();
    var badge = $("licenseBadge");
    var overlay = $("licenseOverlay");
    var server = $("licenseServer");
    if (server && status.server_url && !server.value) server.value = status.server_url;
    if (status.valid) {
      hide(overlay);
      hide($("licenseClose"));
      document.body.classList.remove("locked");
      if (badge) {
        var text;
        var planName = PLAN_NAMES[status.plan] || status.plan || "已授权";
        if (status.dev) text = "开发模式";
        else if (status.in_grace) text = "宽限期剩余 " + status.grace_days_left + " 天";
        else if (status.plan === "试用版") text = "试用中 · 剩余 " + status.days_left + " 天";
        else text = "已激活 · 剩余 " + status.days_left + " 天";
        badge.className = "badge" + (status.in_grace || (!status.dev && status.plan === "试用版") ? " badge-warn" : (status.valid ? " badge-green" : ""));
        badge.textContent = text;
        badge.title = (status.customer ? planName + " · 授权给：" + status.customer : planName) + (status.message ? "\n" + status.message : "");
        show(badge);
      }
      applyExpiryReminder(status);
      return;
    }
    show(overlay);
    hide($("licenseExpiryBar"));
    hide($("licenseClose"));
    document.body.classList.add("locked");
    if (badge) {
      badge.className = "badge badge-warn";
      badge.textContent = "未激活";
      show(badge);
    }
    if (status.message) setAlert($("licenseMsg"), status.message, "error");
  }

  var EXPIRY_MUTE_KEY = "bidredact.expiryReminderMuted";
  var expiryDismissed = false;
  var expiryKey = "";

  function readExpiryMuted() {
    try { return window.localStorage.getItem(EXPIRY_MUTE_KEY) || ""; } catch (e) { return ""; }
  }

  function writeExpiryMuted(value) {
    try {
      if (value) window.localStorage.setItem(EXPIRY_MUTE_KEY, value);
      else window.localStorage.removeItem(EXPIRY_MUTE_KEY);
    } catch (e) {}
  }

  function applyExpiryReminder(status) {
    var bar = $("licenseExpiryBar");
    var text = $("licenseExpiryText");
    if (!bar || !text) return;
    var days = Number(status.days_left || 0);
    var shouldShow = status.valid && !status.dev && !status.in_grace && days <= 7;
    expiryKey = String(status.expires_at || "");
    // 本次运行已手动关闭，或本订阅周期已选择不再提醒
    if (!shouldShow || expiryDismissed || (expiryKey && readExpiryMuted() === expiryKey)) { hide(bar); return; }
    var expires = status.expires_at ? String(status.expires_at).slice(0, 10).replace(/-/g, "/") : "";
    if (days <= 0) {
      text.textContent = "授权今天到期，到期后软件将停止使用，请尽快续费。";
    } else {
      text.textContent = "授权将在 " + days + " 天后到期" + (expires ? "（" + expires + "）" : "") + "，到期后软件将停止使用，请及时续费。";
    }
    show(bar);
  }

  function checkLicense() {
    fetch("/api/license/status", { headers: { Accept: "application/json" } })
      .then(function (res) { return res.json(); })
      .then(function (status) {
        applyLicense(status);
        fetch("/api/license/sync", { method: "POST", headers: { Accept: "application/json" } })
          .then(function (res) { return res.ok ? res.json() : null; })
          .then(function (fresh) { if (fresh) applyLicense(fresh); })
          .catch(function () {});
      })
      .catch(function () {
        show($("licenseOverlay"));
        document.body.classList.add("locked");
        setAlert($("licenseMsg"), "无法连接本地服务，请重新启动软件", "error");
      });
  }

  function doActivate() {
    var code = ($("licenseCode").value || "").trim();
    var serverEl = $("licenseServer");
    var server = serverEl ? (serverEl.value || "").trim() : "";
    if (!code) { setAlert($("licenseMsg"), "请输入激活码", "error"); return; }
    var btn = $("activateBtn");
    setLoading(btn, true);
    setAlert($("licenseMsg"), "");
    fetch("/api/license/activate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code, server_url: server })
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "激活失败");
        return data;
      });
    }).then(function (status) {
      applyLicense(status);
      toast(status.activation_message || "激活成功，已绑定本机");
      checkHealth();
    }).catch(function (err) {
      setAlert($("licenseMsg"), err.message || "激活失败", "error");
    }).finally(function () { setLoading(btn, false); });
  }

  function syncActivateButton() {
    var btn = $("activateBtn");
    var input = $("licenseCode");
    if (!btn || !input) return;
    var blocked = !(input.value || "").trim();
    btn.classList.toggle("is-disabled", blocked);
    btn.setAttribute("aria-disabled", blocked ? "true" : "false");
  }

  function openLicensePanel() {
    var overlay = $("licenseOverlay");
    if (!overlay) return;
    show(overlay);
    show($("licenseClose"));
    document.body.classList.remove("locked");
    setAlert($("licenseMsg"), "");
    var input = $("licenseCode");
    if (input) { input.value = ""; input.focus(); }
    syncActivateButton();
  }

  function closeLicensePanel() {
    if (document.body.classList.contains("locked")) return;
    hide($("licenseOverlay"));
    setAlert($("licenseMsg"), "");
  }

  function confirmActivate() {
    var code = ($("licenseCode").value || "").trim();
    if (!code) { toast("请先输入激活码", true); return; }
    var ok = window.confirm("激活后授权将绑定本机设备，激活即视为已使用，不支持退款。\n\n确认继续激活吗？");
    if (!ok) return;
    doActivate();
  }

  function bindLicense() {
    $("activateBtn").addEventListener("click", confirmActivate);
    $("licenseCode").addEventListener("input", syncActivateButton);
    $("licenseCode").addEventListener("keydown", function (e) { if (e.key === "Enter") confirmActivate(); });
    var openBtn = $("licenseOpenBtn");
    if (openBtn) openBtn.addEventListener("click", openLicensePanel);
    var renewBtn = $("licenseExpiryRenew");
    if (renewBtn) renewBtn.addEventListener("click", function () {
      fetch("/api/app/open-url?url=" + encodeURIComponent("https://sxwork.top/buy"), { headers: { Accept: "application/json" } })
        .catch(function () {});
    });
    var muteBtn = $("licenseExpiryMute");
    if (muteBtn) muteBtn.addEventListener("click", function () {
      if (expiryKey) writeExpiryMuted(expiryKey);
      hide($("licenseExpiryBar"));
      toast("本订阅周期内不再提醒，续费或授权到期后会重新提示");
    });
    var expiryCloseBtn = $("licenseExpiryClose");
    if (expiryCloseBtn) expiryCloseBtn.addEventListener("click", function () {
      expiryDismissed = true;
      hide($("licenseExpiryBar"));
    });
    var closeBtn = $("licenseClose");
    if (closeBtn) closeBtn.addEventListener("click", closeLicensePanel);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeLicensePanel();
    });
    syncActivateButton();
  }

  function checkHealth() {
    fetch("/api/health", { headers: { Accept: "application/json" } })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        var badge = $("smartBadge");
        var smartOk = !!data.smart;
        var backendName = (data.ner && data.ner.active) === "onnx" ? "ONNX 模型"
          : ((data.ner && data.ner.active) === "jieba" ? "jieba 词性" : "");
        if (badge) {
          badge.textContent = smartOk
            ? "本地智能识别已就绪" + (backendName ? "（" + backendName + "）" : "")
            : "本地智能识别不可用";
        }
        var toggle = $("smartToggle");
        var hint = $("smartHint");
        if (toggle) {
          toggle.disabled = !smartOk;
          if (!smartOk) toggle.checked = false;
        }
        if (hint) hint.textContent = smartOk ? "补充词库外的人名/公司" : "未检测到 NER 后端，仅使用规则与词库";
      })
      .catch(function () {
        var badge = $("smartBadge");
        if (badge) badge.textContent = "服务未连接";
      });
  }

  // ---------------------------------------------------------------
  // 上传 + 识别
  // ---------------------------------------------------------------
  function selectFile(file) {
    setAlert($("uploadError"), "");
    setAlert($("uploadZoneError"), "");
    if (!file) return;
    if (DOC_EXT.indexOf(extOf(file.name)) < 0) {
      setAlert($("uploadZoneError"), "只支持 .doc / .docx / .txt / .md 文件，当前为：" + (extOf(file.name) || "未知格式"));
      return;
    }
    if (file.size > MAX_SIZE) {
      setAlert($("uploadZoneError"), "文件超过 " + (MAX_SIZE / 1024 / 1024) + "MB 限制");
      return;
    }
    if (file.size === 0) { setAlert($("uploadZoneError"), "文件为空，请重新选择"); return; }
    state.file = file;
    var meta = $("fileMeta");
    meta.innerHTML = "";
    var name = document.createElement("span"); name.textContent = file.name;
    var size = document.createElement("span"); size.className = "size"; size.textContent = formatSize(file.size);
    meta.appendChild(name); meta.appendChild(size);
    if (extOf(file.name) === ".doc") {
      var legacy = document.createElement("span"); legacy.className = "size";
      legacy.textContent = "旧版 .doc · 识别与导出按 .docx 处理";
      meta.appendChild(legacy);
    }
    show(meta);
    $("analyzeBtn").disabled = false;
  }

  function bindUpload() {
    var zone = $("dropzone");
    var input = $("fileInput");
    zone.addEventListener("click", function () { input.click(); });
    zone.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); }
    });
    input.addEventListener("change", function () { selectFile(input.files && input.files[0]); });
    ["dragenter", "dragover"].forEach(function (evt) {
      zone.addEventListener(evt, function (e) { e.preventDefault(); zone.classList.add("dragover"); });
    });
    ["dragleave", "drop"].forEach(function (evt) {
      zone.addEventListener(evt, function (e) { e.preventDefault(); zone.classList.remove("dragover"); });
    });
    zone.addEventListener("drop", function (e) {
      var files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length) { input.value = ""; selectFile(files[0]); }
    });
    window.addEventListener("dragover", function (e) { e.preventDefault(); });
    window.addEventListener("drop", function (e) { e.preventDefault(); });
  }

  function analyze() {
    if (!state.file || state.analyzing) return;
    state.analyzing = true;
    setAlert($("uploadError"), "");
    var btn = $("analyzeBtn");
    setLoading(btn, true);
    var form = new FormData();
    form.append("file", state.file, state.file.name);
    form.append("use_smart", $("smartToggle").checked ? "true" : "false");
    form.append("custom_words", $("customWords").value || "");

    fetch("/api/analyze", { method: "POST", body: form })
      .then(function (res) {
        return res.json().then(function (data) {
          if (!res.ok) throw new Error(data.detail || "识别失败");
          return data;
        });
      })
      .then(function (data) {
        state.analysis = data;
        state.jobId = data.job_id;
        renderReview(data);
        showStep(2);
        toast("识别完成：共 " + data.entities + " 个实体、" + data.occurrences + " 处出现");
      })
      .catch(function (err) {
        setAlert($("uploadError"), err.message || "识别失败，请重试");
      })
      .finally(function () {
        state.analyzing = false;
        btn.querySelector(".btn-progress-bar").style.width = "100%";
        setTimeout(function () {
          btn.querySelector(".btn-progress-bar").style.width = "0%";
          setLoading(btn, false);
        }, 300);
      });
  }

  // ---------------------------------------------------------------
  // 重新识别
  // ---------------------------------------------------------------
  function doReanalyze() {
    if (!state.jobId || state.analyzing) return;
    state.analyzing = true;
    var btn = $("addManualTermBtn");
    setLoading(btn, true);
    setAlert($("redactError"), "");

    fetch("/api/reanalyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        job_id: state.jobId,
        use_smart: $("smartToggle").checked,
        custom_words: $("customWords").value || ""
      })
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "重新识别失败");
        return data;
      });
    }).then(function (data) {
      state.analysis = data;
      state.jobId = data.job_id;
      renderReview(data);
      toast("重新识别完成：共 " + data.entities + " 个实体、" + data.occurrences + " 处出现");
    }).catch(function (err) {
      setAlert($("redactError"), err.message || "重新识别失败，请重试");
    }).finally(function () { state.analyzing = false; setLoading(btn, false); });
  }

  function addManualTerm() {
    var word = ($("manualWord") && $("manualWord").value || "").trim();
    if (!word) { toast("请先在输入框填入要补的词", true); $("manualWord").focus(); return; }
    if (word.length > 80) { toast("词太长（上限 80 字符）", true); return; }
    var category = $("manualCategory").value;
    var categoryNames = {
      COMPANY: "公司", PERSON: "人名", PHONE: "电话", IDCARD: "身份证",
      BANK: "银行卡", EMAIL: "邮箱", ADDRESS: "地址", AMOUNT: "报价", CONTRACT: "合同额",
      RATIO_DERIVED: "报价派生比例", RATIO_COST: "构成占比", FINANCE_METRIC: "财务指标",
      REG_CAPITAL: "注册资本", GOV_UNIT: "机关单位", PUBLIC_PLACE: "路口",
      CODE: "代号", CREDITCODE: "信用代码", IDENTITY: "护照",
      CONTACT: "邮编", ORGCODE: "机构代码", DOCNO: "案号", FINANCE: "证券",
      CERT: "证照编号", PROJECTNAME: "项目名称",
      VEHICLE: "车牌", DATE: "日期", BRAND: "品牌", WHITELIST: "白名单"
    };
    var spec = (categoryNames[category] || "公司") + "|" + word;
    var textarea = $("customWords");
    var lines = textarea.value.split("\n").map(function (l) { return l.trim(); }).filter(Boolean);
    if (lines.indexOf(spec) < 0) { lines.push(spec); textarea.value = lines.join("\n"); }
    sel.removeAllRanges();
    doReanalyze();
  }

  // ---------------------------------------------------------------
  // 预览
  // ---------------------------------------------------------------
  function collectOptions() {
    var strengthSel = $("maskingStrength");
    var strength = strengthSel ? strengthSel.value : "balanced";
    var extRel = $("externalRelease");
    if (extRel && extRel.checked) strength = "strict";
    var externalRelease = !!(extRel && extRel.checked);
    var strategies = {};
    qsa("#strategiesList select").forEach(function (select) {
      strategies[select.dataset.category] = select.value;
    });
    var excluded = [];
    qsa("#findingsList .finding").forEach(function (row) {
      var entityBox = row.querySelector(".finding-entity-check");
      var occurrenceBoxes = qsa(".finding-occurrence-check", row);
      if (entityBox && !entityBox.checked) { excluded.push(entityBox.dataset.key); return; }
      occurrenceBoxes.forEach(function (box) { if (!box.checked) excluded.push(box.dataset.key); });
    });
    var modeInput = document.querySelector("input[name=mode]:checked");
    return { mode: modeInput ? modeInput.value : "placeholder", strategies: strategies, excluded: excluded, strength: strength, external_release: externalRelease };
  }

  function schedulePreview() {
    if (!state.jobId) return;
    if (state.previewTimer) clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(loadPreview, 400);
  }

  function loadPreview() {
    if (!state.jobId) return;
    var seq = ++state.previewSeq;
    if (state.previewController) state.previewController.abort();
    state.previewController = new AbortController();
    var options = collectOptions();
    $("previewSubtitle").textContent = "正在生成对比预览…";
    var progress = $("previewProgress");
    if (progress) { show(progress); progress.classList.add("active"); }

    fetch("/api/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: state.jobId, mode: options.mode, strategies: options.strategies, excluded: options.excluded, strength: options.strength, external_release: options.external_release }),
      signal: state.previewController.signal
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "预览生成失败");
        return data;
      });
    }).then(function (data) {
      if (seq !== state.previewSeq) return;
      if (!data || !Array.isArray(data.blocks)) throw new Error("预览数据格式异常");
      state.preview = data;
      renderPreview(data);
      if (progress) { progress.classList.remove("active"); hide(progress); }
    }).catch(function (err) {
      if (seq !== state.previewSeq) return;
      if (err && err.name === "AbortError") return;
      if (progress) { progress.classList.remove("active"); hide(progress); }
      $("previewSubtitle").textContent = err.message || "预览生成失败";
      var body = $("compareBody"); body.innerHTML = "";
      var empty = document.createElement("div"); empty.className = "compare-empty";
      empty.textContent = "暂时无法生成预览，请稍后重试。";
      body.appendChild(empty);
    });
  }

  function renderPreview(data) {
    var all = (data && data.blocks) || [];
    var blocks = $("onlyChanged").checked ? all.filter(function (b) { return b.changed; }) : all;
    var ps = currentPageSize();
    var totalPages = Math.max(1, Math.ceil(blocks.length / ps));
    if (state.previewPage >= totalPages) state.previewPage = totalPages - 1;
    if (state.previewPage < 0) state.previewPage = 0;
    var startIndex = state.previewPage * ps;
    var visible = blocks.slice(startIndex, startIndex + ps);

    var body = $("compareBody"); body.innerHTML = "";
    if (!blocks.length) {
      var empty = document.createElement("div"); empty.className = "compare-empty";
      empty.textContent = $("onlyChanged").checked
        ? "当前没有发生替换的内容块。"
        : "文档中没有可预览的文字内容。";
      body.appendChild(empty);
    } else {
      visible.forEach(function (block) {
        var row = document.createElement("div");
        row.className = "compare-row" + (block.changed ? " changed" : "");
        // 单个内容块渲染异常不能把整页变成空白：捕获后降级成纯文本/提示
        try {
          if (block.type === "image") {
            row.appendChild(buildImageSide(block));
            row.appendChild(buildImageSide(block));
          } else if (block.type === "table") {
            row.appendChild(buildTableSide(block, "original"));
            row.appendChild(buildTableSide(block, "redacted"));
          } else {
            row.appendChild(buildTextSide(block, "original"));
            row.appendChild(buildTextSide(block, "redacted"));
          }
        } catch (err) {
          console.error("预览内容块渲染失败", err, block);
          row.className = "compare-row compare-row-error";
          var failNote = document.createElement("div");
          failNote.className = "compare-cell";
          failNote.textContent = "此内容块渲染失败：" + ((err && err.message) || err) +
            "；原文：" + (block.original || "");
          row.appendChild(failNote);
        }
        body.appendChild(row);
      });
    }
    syncCompareDivider();

    var subtitle =
      ($("onlyChanged").checked ? "有变化内容块 " + blocks.length + " 个；" : "") +
      "全文共 " + data.blocks.length + " 个内容块，" + data.changed_blocks +
      " 个有变化；替换 " + data.entities + " 个实体、" + data.occurrences + " 处。";
    if (data.images) {
      subtitle += " 注意：文档含 " + data.images + " 张图片（扫描件/截图），图片中的文字不会被识别或脱敏，请人工核对。";
    }
    $("previewSubtitle").textContent = subtitle;

    var pager = $("previewPager");
    if (pager) {
      pager.classList.toggle("hidden", blocks.length <= currentPageSize());
      $("previewPageInfo").textContent =
        "第 " + (state.previewPage + 1) + " / " + totalPages +
        " 页，当前显示 " + visible.length + " 个内容块";
      $("previewPrevBtn").disabled = state.previewPage === 0;
      $("previewNextBtn").disabled = state.previewPage >= totalPages - 1;
    }
  }

  function buildTextSide(block, side) {
    var cell = document.createElement("div");
    cell.className = "compare-cell doc-cell";
    var parts = block[side + "_parts"];
    var hlClass = side === "original" ? "hl-original" : "hl-redacted";
    if (block.label) {
      var label = document.createElement("span");
      label.className = "doc-label"; label.textContent = block.label;
      cell.appendChild(label);
    }
    var paragraph = document.createElement(block.type === "heading" ? "div" : "p");
    if (block.type === "heading") {
      var level = Math.min(Math.max(block.level || 1, 1), 6);
      paragraph.className = "doc-heading doc-h" + level;
    } else { paragraph.className = "doc-p"; }
    applyStyle(paragraph, block.style);
    // 片段数据缺失时退化为整段文字，避免整块空白
    if ((!parts || !parts.length) && block[side]) {
      paragraph.textContent = block[side];
    } else {
      fillParts(paragraph, parts, hlClass, side);
    }
    cell.appendChild(paragraph);
    return cell;
  }

  function syncCompareDivider() {
    var compare = document.querySelector("#previewCard .compare");
    var body = $("compareBody");
    if (!compare || !body) return;
    compare.style.setProperty("--compare-scrollbar-width", Math.max(0, body.offsetWidth - body.clientWidth) + "px");
  }

  function buildImageSide(block) {
    var cell = document.createElement("div");
    cell.className = "compare-cell doc-cell doc-image";
    var label = document.createElement("span");
    label.className = "doc-label";
    label.textContent = "图片 · 图片内文字不参与脱敏";
    cell.appendChild(label);
    if (block.media && state.jobId) {
      var img = document.createElement("img");
      img.loading = "lazy";
      img.decoding = "async";
      img.alt = "文档图片（未脱敏）";
      // 尺寸交给 CSS 的 max-width/max-height 等比缩放，写死 px 会把整页扫描图撑破版面
      // 图片读不出来时给出说明，不能留一块空白让用户以为预览丢了内容
      img.onerror = function () {
        var hint = document.createElement("span");
        hint.className = "doc-image-hint";
        hint.textContent = "图片加载失败，无法预览（不影响导出，导出文档仍保留原图）";
        if (img.parentNode) img.parentNode.replaceChild(hint, img);
      };
      img.src = "/api/jobs/" + state.jobId + "/media/" + block.media;
      cell.appendChild(img);
    } else {
      var note = document.createElement("span");
      note.className = "doc-image-hint";
      note.textContent = block.note || "该图片格式不支持预览（导出文档仍保留原图）";
      cell.appendChild(note);
    }
    return cell;
  }

  function buildTableSide(block, side) {
    var cell = document.createElement("div");
    cell.className = "compare-cell doc-cell doc-cell-table";
    var hlClass = side === "original" ? "hl-original" : "hl-redacted";
    var table = document.createElement("table"); table.className = "doc-table";
    if (block.col_widths && block.col_widths.length) {
      var colgroup = document.createElement("colgroup");
      block.col_widths.forEach(function (width) {
        var col = document.createElement("col"); col.style.width = width;
        colgroup.appendChild(col);
      });
      table.appendChild(colgroup);
      table.style.tableLayout = "fixed";
    }
    (block.rows || []).forEach(function (row) {
      var tr = document.createElement("tr");
      row.forEach(function (cellData) {
        var td = document.createElement("td");
        applyStyle(td, cellData.style);
        var cellParts = cellData[side + "_parts"];
        if (!cellParts || !cellParts.length) {
          td.textContent = cellData[side] || "";
        } else {
          fillParts(td, cellParts, hlClass, side);
        }
        tr.appendChild(td);
      });
      table.appendChild(tr);
    });
    cell.appendChild(table);
    return cell;
  }

  function fillParts(container, parts, hlClass, side) {
    (parts || []).forEach(function (part) {
      if (part.changed) {
        // 遮蔽效果只用于「脱敏后」一侧；「脱敏前」必须保留可读原文，否则用户无法核对
        var isMask = side === "redacted" && part.strategy === "mask";
        var mark = document.createElement("mark");
        mark.className = hlClass + (isMask ? " hl-mask" : "");
        mark.textContent = part.text;
        mark.dataset.cat = part.category_cn || "";
        mark.title = part.category_cn ? part.category_cn + "：" + (part.text || "已删除") : "";
        applyStyle(mark, part.style);
        if (isMask) {
          mark.style.color = "#e5e7eb";
          mark.style.background = "#e5e7eb";
          mark.style.borderBottom = "2px solid #d1d5db";
        }
        container.appendChild(mark);
      } else {
        var text = part.text || "";
        var styleKeys = Object.keys(part.style || {});
        if (!styleKeys.length) { container.appendChild(document.createTextNode(text)); }
        else {
          var span = document.createElement("span");
          span.textContent = text;
          applyStyle(span, part.style);
          container.appendChild(span);
        }
      }
    });
  }

  function applyStyle(el, styles) {
    Object.keys(styles || {}).forEach(function (key) {
      var value = styles[key];
      if (value === null || value === undefined || value === "") return;
      // 防御：异常行距/字号会把单个段落撑成几十万像素高，整页看起来就是空白
      if (key === "line-height" || key === "font-size") {
        var num = parseFloat(value);
        var isPt = String(value).indexOf("pt") >= 0;
        if (!isNaN(num) && num > (isPt ? 200 : 6)) return;
      }
      el.style[key] = value;
    });
  }

  // ---------------------------------------------------------------
  // 复核渲染
  // ---------------------------------------------------------------
  function isCategoryDisabled(category) {
    var select = $("strategy-" + category);
    return !!select && select.value === "none";
  }

  function activeAnalysis() {
    var analysis = state.analysis;
    if (!analysis) return null;
    var visible = (analysis.findings || []).filter(function (finding) {
      return !isCategoryDisabled(finding.category);
    });
    return {
      entities: visible.length,
      occurrences: visible.reduce(function (sum, finding) { return sum + finding.count; }, 0),
      highOccurrences: visible.filter(function (finding) { return finding.confidence === "high"; })
        .reduce(function (sum, finding) { return sum + finding.count; }, 0),
      mediumOccurrences: visible.filter(function (finding) { return finding.confidence !== "high"; })
        .reduce(function (sum, finding) { return sum + finding.count; }, 0)
    };
  }

  function categoryOrderForFindings() {
    var categories = (state.analysis && state.analysis.categories) || [];
    var order = {};
    categories.forEach(function (cat, index) {
      order[cat.key] = index;
    });
    CATEGORY_ORDER.forEach(function (key, index) {
      if (order[key] === undefined) order[key] = categories.length + index;
    });
    return order;
  }

  function renderReviewSummary() {
    var analysis = state.analysis;
    if (!analysis) return;
    var counts = activeAnalysis() || { entities: 0, occurrences: 0 };
    $("reviewSubtitle").textContent =
      analysis.file.name + " · " + formatSize(analysis.file.size) + " · 需复核 " +
      counts.entities + " 个实体、" + counts.occurrences + " 处出现（高置信 " +
      (counts.highOccurrences || 0) + " 处，中置信 " + (counts.mediumOccurrences || 0) +
      " 处）。请取消勾选误标项，右侧可实时预览脱敏效果。";

    var chips = $("summaryChips");
    chips.innerHTML = "";
    (analysis.categories || []).filter(function (cat) {
      return !isCategoryDisabled(cat.key);
    }).forEach(function (cat) {
      var chip = document.createElement("span");
      chip.className = "chip cat-" + cat.key;
      chip.dataset.category = cat.key;
      chip.tabIndex = 0;
      chip.setAttribute("role", "button");
      chip.title = "点击定位到该类别，再次点击定位到下一处";
      var mediumText = cat.medium_confidence ? " · 中置信 " + cat.medium_confidence + " 处" : "";
      chip.innerHTML = "<span>" + cat.cn + "</span><b>" + cat.entities + "</b><span>个 · " + cat.occurrences +
        " 处 · 高置信 " + (cat.high_confidence || 0) + " 处" + mediumText + "</span>";
      chips.appendChild(chip);
    });
  }

  function renderReview(data) {
    state.analysis = data;
    state.categoryNavIndex = {};
    $("searchBox").value = "";
    renderReviewSummary();
    renderFindings();
    $("findingsList").scrollTop = 0;
    $("findingsList").dataset.lastScrollTop = "0";
    $("reviewCard").classList.remove("scrolled");
    if (!$("strategiesList").children.length) renderStrategies(ALL_CATEGORIES);
    updateSelectionInfo();
    setAlert($("redactError"), "");
    $("selectAll").checked = true;
    $("onlyChanged").checked = false;
    state.previewPage = 0;
    updateReviewHint();
    state.result = null;
    showStep(2);
    // Step 2 也要加载预览（虽然 Step 2 模板里暂时没有 compare 区，但 Step 3 有）
    loadPreview();
  }

  function renderFindings() {
    var list = $("findingsList"); list.innerHTML = "";
    var findings = (state.analysis && state.analysis.findings) || [];
    findings = findings.filter(function (finding) {
      return !isCategoryDisabled(finding.category);
    });
    var categoryOrder = categoryOrderForFindings();
    findings = findings.slice().sort(function (left, right) {
      var leftOrder = categoryOrder[left.category] || 0;
      var rightOrder = categoryOrder[right.category] || 0;
      if (leftOrder !== rightOrder) return leftOrder - rightOrder;
      return (right.count || 0) - (left.count || 0);
    });
    if (!findings.length) {
      var empty = document.createElement("div"); empty.className = "empty";
      empty.textContent = (state.analysis && (state.analysis.findings || []).length)
        ? "已选择“不需脱敏”的类别不会出现在复核列表。"
        : "未识别到敏感信息。可在「智能识别与补充词」中按 类别|词 手动添加后重新识别。";
      list.appendChild(empty); return;
    }
    function createFindingRow(finding) {
      var row = document.createElement("div");
      row.className = "finding " + (finding.confidence === "high" ? "confidence-high" : "confidence-medium");
      row.dataset.key = finding.key;
      row.dataset.category = finding.category;
      row.dataset.confidence = finding.confidence === "high" ? "high" : "medium";
      // 搜索只匹配敏感词本身，不匹配类别名与上下文，避免出现无法解释的命中
      row.dataset.search = String(finding.text || "").toLowerCase();

      var box = document.createElement("input");
      box.type = "checkbox"; box.checked = true; box.className = "finding-entity-check"; box.dataset.key = finding.key;

      var badge = document.createElement("span");
      badge.className = "cat-badge cat-" + finding.category;
      badge.textContent = finding.category_cn;

      var main = document.createElement("span"); main.className = "finding-main";
      var text = document.createElement("span"); text.className = "finding-text"; text.textContent = finding.text;
      main.appendChild(text);
      var count = document.createElement("span"); count.className = "count"; count.textContent = finding.count + " 处";

      row.appendChild(box); row.appendChild(badge); row.appendChild(main); row.appendChild(count);
      var occurrences = finding.occurrences || [];
      if (!occurrences.length && finding.contexts && finding.contexts.length) {
        occurrences = finding.contexts.map(function (context, index) { return { id: finding.key + ":" + index, context: context }; });
      }
      var occurrenceWrap = document.createElement("div"); occurrenceWrap.className = "occurrence-list";
      occurrences.forEach(function (occurrence, index) {
        var occurrenceLabel = document.createElement("label"); occurrenceLabel.className = "occurrence-item";
        var occurrenceBox = document.createElement("input");
        occurrenceBox.type = "checkbox"; occurrenceBox.checked = true;
        occurrenceBox.className = "finding-occurrence-check"; occurrenceBox.dataset.key = occurrence.id;
        var occurrenceText = document.createElement("span"); occurrenceText.className = "occurrence-text";
        occurrenceText.textContent = "第 " + (index + 1) + " 处：";
        var contextParts = String(occurrence.context || "").split(/(⟦.*?⟧)/);
        var leftTruncated = occurrence.context_left_truncated === true;
        var rightTruncated = occurrence.context_right_truncated === true;
        if (leftTruncated) {
          occurrenceText.appendChild(document.createTextNode("……"));
        }
        contextParts.forEach(function (part, partIndex) {
          if (!part) return;
          if (part.length > 2 && part.startsWith("⟦") && part.endsWith("⟧")) {
            var hit = document.createElement("mark");
            hit.className = "context-hit";
            hit.textContent = part.slice(1, -1);
            occurrenceText.appendChild(hit);
          } else {
            occurrenceText.appendChild(document.createTextNode(part));
          }
        });
        if (rightTruncated) {
          occurrenceText.appendChild(document.createTextNode("……"));
        }
        var rawFullContext = occurrence.full_context ? String(occurrence.full_context) : "";
        var fullContext = String(rawFullContext || occurrence.context || "")
          .replace(/[⟦⟧]/g, "").trim();
        var tooltipContext = fullContext || "该命中片段附近没有其他文字";
        if (!rawFullContext) {
          tooltipContext += "\n\n（当前识别结果未包含完整原文，重启客户端后重新识别该文档即可查看）";
        }
        occurrenceText.setAttribute("aria-label", "第 " + (index + 1) + " 处：" + tooltipContext);
        occurrenceText.addEventListener("mouseenter", function () {
          showHoverTip(occurrenceText, tooltipContext);
        });
        occurrenceText.addEventListener("mouseleave", hideHoverTip);
        occurrenceLabel.appendChild(occurrenceBox); occurrenceLabel.appendChild(occurrenceText);
        occurrenceWrap.appendChild(occurrenceLabel);
      });
      row.appendChild(occurrenceWrap);
      return row;
    }

    function createSectionHead(title, count, confidence) {
      var head = document.createElement("div");
      head.className = "finding-section-head " + confidence;
      head.dataset.confidence = confidence;
      var label = document.createElement("span");
      label.textContent = title;
      var badge = document.createElement("b");
      badge.textContent = count + " 处";
      head.appendChild(label); head.appendChild(badge);
      return head;
    }

    var highFindings = findings.filter(function (finding) { return finding.confidence === "high"; });
    var mediumFindings = findings.filter(function (finding) { return finding.confidence !== "high"; });
    var highCount = highFindings.reduce(function (sum, finding) { return sum + finding.count; }, 0);
    var mediumCount = mediumFindings.reduce(function (sum, finding) { return sum + finding.count; }, 0);

    if (highFindings.length) {
      list.appendChild(createSectionHead("高置信命中", highCount, "high"));
      highFindings.forEach(function (finding) { list.appendChild(createFindingRow(finding)); });
    }
    if (mediumFindings.length) {
      list.appendChild(createSectionHead("中置信命中 · 建议复核", mediumCount, "medium"));
      mediumFindings.forEach(function (finding) { list.appendChild(createFindingRow(finding)); });
    }
    applyFindingSearch($("searchBox") ? $("searchBox").value : "");
  }

  function applyFindingSearch(rawQuery) {
    var list = $("findingsList");
    if (!list) return;
    var q = String(rawQuery || "").trim().toLowerCase();
    qsa(".finding", list).forEach(function (row) {
      row.style.display = !q || (row.dataset.search || "").indexOf(q) >= 0 ? "" : "none";
    });
    // 搜索结果为空的类别分组，连标题一起隐藏，避免出现「类别标题+空白」的错觉
    qsa(".finding-section-head", list).forEach(function (head) {
      var visible = 0;
      var node = head.nextElementSibling;
      while (node && !node.classList.contains("finding-section-head")) {
        if (node.classList.contains("finding") && node.style.display !== "none") visible += 1;
        node = node.nextElementSibling;
      }
      head.style.display = visible ? "" : "none";
    });
    var tip = list.querySelector(".finding-search-empty");
    var hasVisible = qsa(".finding", list).some(function (row) { return row.style.display !== "none"; });
    if (q && !hasVisible) {
      if (!tip) {
        tip = document.createElement("div");
        tip.className = "empty finding-search-empty";
        list.appendChild(tip);
      }
      tip.textContent = "没有匹配「" + String(rawQuery).trim() + "」的敏感词。";
      tip.style.display = "";
    } else if (tip) {
      tip.style.display = "none";
    }
  }

  // 解析「补充敏感词 / 白名单」并提示重复项：白名单优先级最高，重复时按不脱敏处理
  function updateCustomWordsStatus() {
    var status = $("customWordsStatus");
    var textarea = $("customWords");
    if (!status || !textarea) return;
    var sensitive = [];
    var whitelist = [];
    String(textarea.value || "").split("\n").forEach(function (raw) {
      var line = raw.trim();
      if (!line || line.charAt(0) === "#") return;
      var separator = line.indexOf("|") >= 0 ? "|" : (line.indexOf("｜") >= 0 ? "｜" : "");
      var category = "";
      var word = line;
      if (separator) {
        var at = line.indexOf(separator);
        category = line.slice(0, at).trim();
        word = line.slice(at + 1).trim();
      }
      if (!word) return;
      if (category === "白名单" || category.toUpperCase() === "WHITELIST") whitelist.push(word);
      else sensitive.push(word);
    });
    var conflicts = sensitive.filter(function (word, index) {
      return whitelist.indexOf(word) >= 0 && sensitive.indexOf(word) === index;
    });
    if (!sensitive.length && !whitelist.length) {
      status.textContent = "";
      status.classList.remove("warn");
      status.classList.add("hidden");
      return;
    }
    status.classList.remove("hidden");
    var parts = ["已解析 " + (sensitive.length + whitelist.length) + " 条：敏感词 " +
      sensitive.length + " 条、白名单 " + whitelist.length + " 条。"];
    if (conflicts.length) {
      parts.push("「" + conflicts.slice(0, 3).join("、") +
        (conflicts.length > 3 ? " 等 " + conflicts.length + " 个词" : "") +
        "」同时出现在白名单和敏感词中，将按白名单处理（不脱敏）；如需脱敏，请删除对应的白名单行。");
      status.classList.add("warn");
    } else {
      status.classList.remove("warn");
    }
    status.textContent = parts.join(" ");
  }

  function renderStrategies(categories) {
    var wrap = $("strategiesList"); wrap.innerHTML = "";
    var catMap = {};
    (categories || []).forEach(function (cat) { catMap[cat.key] = cat; });
    CATEGORY_GROUPS.forEach(function (group) {
      var section = document.createElement("div");
      section.className = "strategy-group" + (group.collapsed ? " collapsed" : "");
      section.dataset.group = group.id;
      var head = document.createElement("button");
      head.type = "button"; head.className = "strategy-group-head";
      head.textContent = group.label;
      head.addEventListener("click", function () {
        section.classList.toggle("collapsed");
      });
      var body = document.createElement("div");
      body.className = "strategy-group-body";
      // 固定渲染分组内全部类别：即使本次没识别到，也要能配置策略，
      // 否则该类别会绕过用户设置、落回默认的占位符替换
      var groupCats = group.keys.map(function (key) {
        return catMap[key] || { key: key, cn: categoryName(key) };
      });
      groupCats.forEach(function (cat) {
        var row = document.createElement("div"); row.className = "strategy-row";
        var label = document.createElement("label");
        label.textContent = cat.cn; label.setAttribute("for", "strategy-" + cat.key);
        var select = document.createElement("select");
        select.id = "strategy-" + cat.key; select.dataset.category = cat.key;
        STRATEGY_OPTIONS.forEach(function (opt) {
          var option = document.createElement("option");
          option.value = opt.value; option.textContent = opt.label;
          select.appendChild(option);
        });
        select.value = (cat.key === "PUBLIC_PLACE" || cat.key === "DATE" || cat.key === "BANK_BRANCH") ? "none" : "star";
        if (cat.key === "COMPANY") {
          select.dataset.lowSensitivity = "bank_branch";
        }
        select.addEventListener("change", function () {
          var quick = $("quickStrategy");
          if (quick) quick.value = "";
          updateReviewHint();
          updateModeInfo();
          updateStrategyNotice();
          if (state.analysis) {
            renderReviewSummary();
            renderFindings();
            updateSelectionInfo();
          }
          schedulePreview();
        });
        row.appendChild(label); row.appendChild(select); body.appendChild(row);
      });
      section.appendChild(head); section.appendChild(body); wrap.appendChild(section);
    });
    var quick = $("quickStrategy");
    if (quick) quick.value = "";
    updateModeInfo();
    updateStrategyNotice();
  }

  function bindStrategyQuick() {
    var select = $("quickStrategy");
    if (!select) return;
    select.addEventListener("change", function () {
      if (!select.value) return;
      qsa("#strategiesList select").forEach(function (item) {
        item.value = select.value;
      });
      updateReviewHint();
      updateModeInfo();
      updateStrategyNotice();
      schedulePreview();
    });
  }

  var EXTRA_CATEGORY_CN = { "BANK_BRANCH": "开户行/网点" };

  var lastNonStrictStrength = "balanced";

  function updateStrategyNotice() {
    var notice = $("strategyNotice");
    var extRel = $("externalRelease");
    if (!notice || !extRel) return;
    if (!extRel.checked) { hide(notice); return; }
    var noneCats = qsa("#strategiesList select").filter(function (select) {
      return select.value === "none";
    }).map(function (select) { return categoryName(select.dataset.category); });
    if (!noneCats.length) {
      notice.textContent = "外发模式已开启：星号遮盖已按整段遮蔽执行，当前没有类别使用「不需脱敏」，其余策略保持你的设置。";
    } else {
      var preview = noneCats.slice(0, 8).join("、");
      notice.textContent = "外发模式已开启：星号遮盖已按整段遮蔽执行；这 " + noneCats.length
        + " 个「不需脱敏」的类别导出时会按星号遮盖兜底：" + preview
        + (noneCats.length > 8 ? " 等" : "");
    }
    show(notice);
  }

  function syncExternalRelease() {
    var extRel = $("externalRelease");
    var strengthSel = $("maskingStrength");
    if (!extRel || !strengthSel) return;
    if (extRel.checked) {
      if (strengthSel.value !== "strict") lastNonStrictStrength = strengthSel.value;
      strengthSel.value = "strict";
      strengthSel.disabled = true;
    } else {
      strengthSel.disabled = false;
      strengthSel.value = lastNonStrictStrength || "balanced";
    }
    updateStrategyNotice();
    schedulePreview();
  }

  function bindStrengthControls() {
    if ($("externalRelease")) {
      $("externalRelease").addEventListener("change", syncExternalRelease);
    }
    if ($("maskingStrength")) {
      $("maskingStrength").addEventListener("change", function () {
        if (!this.disabled) lastNonStrictStrength = this.value;
        updateStrategyNotice();
        schedulePreview();
      });
    }
  }

  function categoryName(key) {
    if (EXTRA_CATEGORY_CN[key]) return EXTRA_CATEGORY_CN[key];
    var found = ALL_CATEGORIES.filter(function (cat) { return cat.key === key; })[0];
    return found ? found.cn : key;
  }

  function updateModeInfo() {
    var example = $("modeExample");
    var effect = $("modeEffect");
    if (!example || !effect) return;
    var modeInput = document.querySelector("input[name=mode]:checked");
    var realistic = modeInput && modeInput.value === "realistic";
    example.textContent = realistic
      ? "示例：原文「某某建设集团有限公司、13812345678」→ 脱敏后「启元建设工程有限公司、19900001234」"
      : "示例：原文「某某建设集团有限公司、13812345678」→ 脱敏后「【公司/单位A】、【电话A】」";
    var fakeCats = qsa("#strategiesList select").filter(function (select) {
      return select.value === "fake";
    }).map(function (select) { return categoryName(select.dataset.category); });
    if (!fakeCats.length) {
      effect.textContent = "当前没有任何类别使用「假名替换」，这里选的样式暂时不生效；把需要还原的类别改为「假名替换」即可启用。";
      effect.classList.add("mode-warning");
      return;
    }
    effect.classList.remove("mode-warning");
    var preview = fakeCats.slice(0, 6).join("、");
    effect.textContent = "将对 " + fakeCats.length + " 个使用「假名替换」的类别生效："
      + preview + (fakeCats.length > 6 ? " 等" : "") + "。";
  }

  function updateSelectionInfo() {
    var entityBoxes = qsa("#findingsList .finding-entity-check");
    var occurrenceBoxes = qsa("#findingsList .finding-occurrence-check");
    var selectedOccurrences = 0;
    qsa("#findingsList .finding").forEach(function (row) {
      var entityBox = row.querySelector(".finding-entity-check");
      if (entityBox && !entityBox.checked) return;
      var rowOccurrences = qsa(".finding-occurrence-check", row);
      selectedOccurrences += rowOccurrences.length
        ? rowOccurrences.filter(function (b) { return b.checked; }).length : 1;
    });
    $("selectionInfo").textContent = "已选 " + selectedOccurrences + " 处（" + entityBoxes.length + " 个实体）";
    $("selectAll").checked = entityBoxes.length > 0 &&
      entityBoxes.every(function (b) { return b.checked; }) &&
      occurrenceBoxes.every(function (b) { return b.checked; });
  }

  function findFinding(key) {
    var findings = (state.analysis && state.analysis.findings) || [];
    for (var i = 0; i < findings.length; i++) { if (findings[i].key === key) return findings[i]; }
    return null;
  }

  function updateReviewHint() {
    var hint = $("reviewHint");
    if (!hint) return;
    var selectedOccurrences = [];
    qsa("#findingsList .finding").forEach(function (row) {
      var entityBox = row.querySelector(".finding-entity-check");
      if (entityBox && !entityBox.checked) return;
      var rowOccurrences = qsa(".finding-occurrence-check", row);
      if (rowOccurrences.length) {
        rowOccurrences.forEach(function (box) {
          if (box.checked) {
            var f = findFinding(row.dataset.key);
            if (f) selectedOccurrences.push(f.category);
          }
        });
      } else {
        var f = findFinding(row.dataset.key);
        if (f) selectedOccurrences.push(f.category);
      }
    });
    if (!selectedOccurrences.length) {
      hint.textContent = "未选择任何实体，无法生成脱敏文档";
      return;
    }
    var irreversible = 0;
    qsa("#strategiesList select").forEach(function (select) {
      if (select.value !== "fake" && select.value !== "none") {
        var catCount = selectedOccurrences.filter(function (cat) { return cat === select.dataset.category; }).length;
        if (catCount) irreversible += catCount;
      }
    });
    hint.textContent = "将处理 " + selectedOccurrences.length + " 处出现" +
      (irreversible ? "（" + irreversible + " 处不可还原）" : "，全部可还原");
  }

  function collectNerFeedbackRecords() {
    if (!state.analysis || !state.analysis.findings) {
      throw new Error("请先完成识别");
    }
    var rowMap = {};
    qsa("#findingsList .finding").forEach(function (row) {
      rowMap[row.dataset.key] = row;
    });
    var records = [];
    (state.analysis.findings || []).forEach(function (finding) {
      var row = rowMap[finding.key];
      if (!row) return;
      var occurrences = (finding.occurrences || []).length
        ? finding.occurrences
        : (finding.contexts || []).map(function (context, index) {
            return { id: finding.key + ":" + index, context: context };
          });
      var occurrenceBoxes = qsa(".finding-occurrence-check", row);
      occurrences.forEach(function (occurrence) {
        var box = null;
        for (var i = 0; i < occurrenceBoxes.length; i++) {
          if (occurrenceBoxes[i].dataset.key === occurrence.id) {
            box = occurrenceBoxes[i];
            break;
          }
        }
        var entityBox = row.querySelector(".finding-entity-check");
        var checked = box ? box.checked : !!entityBox && entityBox.checked;
        records.push({
          category: finding.category,
          entity: finding.text,
          decision: checked ? "accept" : "reject",
          context: occurrence.context || "",
          occurrence_id: occurrence.id || ""
        });
      });
    });
    return records;
  }

  function renderFeedbackPreview(records) {
    var categoryNames = { COMPANY: "公司/单位", PERSON: "人名", ADDRESS: "地址" };
    var list = $("feedbackPreviewList");
    list.innerHTML = "";
    var uploadChecked = $("feedbackUpload").checked;
    var mode = feedbackContextMode();
    for (var i = 0; i < records.length; i++) {
      var record = records[i];
      var recordKey = feedbackRecordKey(record, i);
      var item = document.createElement("div");
      item.className = "feedback-preview-item feedback-preview-selectable";
      var box = document.createElement("input");
      box.type = "checkbox";
      box.dataset.key = recordKey;
      box.checked = state.feedbackUploadSelection[recordKey] !== false;
      box.addEventListener("change", function () {
        state.feedbackUploadSelection[this.dataset.key] = this.checked;
      });
      var badge = document.createElement("span");
      badge.className = "cat-badge cat-" + record.category;
      badge.textContent = categoryNames[record.category] || record.category;
      var decision = document.createElement("b");
      decision.textContent = record.decision === "accept" ? "真实" : "误报";
      var text = document.createElement("span");
      text.textContent = (record.context || record.entity || "").replace(/[⟦⟧]/g, "");
      item.appendChild(box); item.appendChild(badge); item.appendChild(decision); item.appendChild(text);
      var cloud = document.createElement("small");
      cloud.className = "feedback-cloud-preview";
      if (!uploadChecked) {
        cloud.textContent = "云端：不上传";
      } else if (mode === "hash") {
        cloud.textContent = "云端：实体哈希 + 判定，不上传原文/上下文";
      } else if (mode === "result") {
        cloud.textContent = "云端：实体 + 判定，不上传上下文";
      } else {
        var previewContext = mode === "short" ? shortFeedbackContext(record) : String(record.context || "");
        cloud.textContent = "云端：" + ((previewContext || "无有效上下文").replace(/[⟦⟧]/g, ""));
      }
      item.appendChild(cloud);
      list.appendChild(item);
    }
  }

  function checkFeedbackUploadConfig() {
    var checkbox = $("feedbackUpload");
    var status = $("feedbackUploadStatus");
    checkbox.checked = false;
    checkbox.disabled = true;
    status.textContent = "正在检查反馈服务…";
    fetch("/api/ner/feedback/config").then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "检查失败");
        return data;
      });
    }).then(function (data) {
      if (data.configured) {
        checkbox.disabled = false;
        status.textContent = "云端上传通道已开启（" + (data.endpoint_host || "已配置") + "）；默认不上传，只有你勾选后才会上传逐条确认的片段。";
      } else {
        status.textContent = (data.reason || "云端上传通道未开启") + "；反馈仍会保存到本机数据集。";
      }
    }).catch(function () {
      status.textContent = "云端上传状态检查失败；反馈仍可保存到本机。";
    });
  }

  function openFeedbackModal() {
    if (!state.jobId) return;
    var records;
    try {
      records = collectNerFeedbackRecords();
    } catch (err) {
      setAlert($("feedbackError"), err.message, "error");
      show($("feedbackModal"));
      return;
    }
    var accepted = records.filter(function (record) { return record.decision === "accept"; }).length;
    var rejected = records.filter(function (record) { return record.decision === "reject"; }).length;
    $("feedbackSummary").innerHTML =
      "<span><b>" + accepted + "</b> 条真实敏感样本</span>" +
      "<span><b>" + rejected + "</b> 条误识别样本</span>" +
      "<span><b>" + records.length + "</b> 条待保存</span>";
    $("feedbackConsent").checked = false;
    $("feedbackUpload").checked = false;
    state.feedbackUploadSelection = {};
    applyFeedbackModeConstraints($("nerFeedbackDomain").value);
    $("feedbackConfirm").disabled = true;
    $("feedbackConfirm").textContent = "保存到本机";
    if ($("feedbackCancel")) $("feedbackCancel").textContent = "取消";
    showFeedbackViewBtn();
    renderFeedbackPreview(records);
    checkFeedbackUploadConfig();
    setAlert($("feedbackError"), "", "error");
    if (!records.length) {
      setAlert($("feedbackError"), "当前没有可保存的反馈数据。", "warning");
    }
    show($("feedbackModal"));
  }

  function closeFeedbackModal() {
    hide($("feedbackModal"));
  }

  function exportNerFeedback() {
    if (!state.jobId) return;
    var records;
    try {
      records = collectNerFeedbackRecords();
    } catch (err) {
      toast(err.message, true);
      return;
    }
    if (!records.length) {
      setAlert($("feedbackError"), "当前没有可保存的反馈数据。", "warning");
      return;
    }
    var btn = $("nerFeedbackBtn");
    var confirmBtn = $("feedbackConfirm");
    var cancelBtn = $("feedbackCancel");
    var consentBox = $("feedbackConsent");
    var uploadChecked = $("feedbackUpload").checked;
    var uploadRecords = uploadChecked ? prepareFeedbackUploadRecords(records, feedbackContextMode()) : [];
    if (uploadChecked && !uploadRecords.length) {
      setAlert($("feedbackError"), "没有可上传的有效片段；请检查上下文粒度或先取消上传。", "warning");
      return;
    }
    var savedPath = "";
    btn.disabled = true;
    confirmBtn.disabled = true;
    confirmBtn.textContent = "保存中…";
    setAlert($("feedbackError"), "", "error");
    fetch("/api/ner/feedback/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        job_id: state.jobId,
        domain: $("nerFeedbackDomain").value,
        records: records
      })
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "导出失败");
        return data;
      });
    }).then(function (data) {
      savedPath = data.path || "";
      showFeedbackViewBtn();
      var message = "✓ 已保存 " + data.written + " 条反馈到本机数据集：\n" + (savedPath || "(路径未返回)");
      if (!uploadChecked) {
        setAlert($("feedbackError"), message, "success");
        toast("✓ 已保存 " + data.written + " 条反馈到本机数据集");
        return data;
      }
      return fetch("/api/ner/feedback/upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          domain: $("nerFeedbackDomain").value,
          records: uploadRecords,
          consent: true,
          context_mode: feedbackContextMode()
        })
      }).then(function (uploadRes) {
        return uploadRes.json().then(function (uploadData) {
          if (!uploadRes.ok) throw new Error(uploadData.detail || "上传失败");
          return uploadData;
        });
      }).then(function (uploadData) {
        var done = message + "\n✓ 已上传 " + uploadData.uploaded + " 条片段到云端（" + (uploadData.endpoint_host || "已配置") + "）";
        setAlert($("feedbackError"), done, "success");
        toast("✓ 已保存 " + data.written + " 条，并上传 " + uploadData.uploaded + " 条片段");
        return uploadData;
      });
    }).catch(function (err) {
      var message = savedPath
        ? "已保存到本机：\n" + savedPath + "\n但云端上传失败：" + err.message
        : "保存失败：" + err.message;
      setAlert($("feedbackError"), message, "error");
      toast(err.message, true);
    }).finally(function () {
      btn.disabled = false;
      btn.textContent = "识别质量反馈";
      if (savedPath) {
        confirmBtn.disabled = true;
        confirmBtn.textContent = "已保存";
        if (cancelBtn) cancelBtn.textContent = "完成";
      } else {
        confirmBtn.disabled = !(consentBox && consentBox.checked);
        confirmBtn.textContent = uploadChecked ? "保存并上传选中片段" : "保存到本机";
      }
    });
  }

  function showFeedbackViewBtn() {
    var btn = $("feedbackViewBtn");
    if (btn) show(btn);
  }

  function setUpdateDot(visible) {
    var dot = $("updateDot");
    if (!dot) return;
    if (visible) show(dot); else hide(dot);
  }

  function checkUpdateHint() {
    fetch("/api/app/update/check").then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      if (data && data.update_available) setUpdateDot(true);
    }).catch(function () {});
  }

  var updateDownloadTaskId = null;
  var updateDownloadTimer = null;
  var UPDATE_DOWNLOAD_POLL_MS = 700;

  function clearUpdateDownloadTimer() {
    if (updateDownloadTimer) {
      clearTimeout(updateDownloadTimer);
      updateDownloadTimer = null;
    }
  }

  function scheduleUpdateDownloadPoll() {
    clearUpdateDownloadTimer();
    updateDownloadTimer = setTimeout(function () {
      updateDownloadTimer = null;
      refreshUpdateDownload();
    }, UPDATE_DOWNLOAD_POLL_MS);
  }

  function isUpdateDownloadTerminal(status) {
    return status === "completed" || status === "cancelled" || status === "error";
  }

  function startUpdateDownload() {
    closeUpdateModal();
    var card = $("updateProgress");
    if (!card) return;
    clearUpdateDownloadTimer();
    updateDownloadTaskId = null;
    show(card);
    $("updateProgressName").textContent = "新版本";
    $("updateProgressState").textContent = "正在准备下载…";
    $("updateProgressFill").style.width = "0%";
    $("updateProgressBar").setAttribute("aria-valuenow", "0");
    $("updateProgressPercent").textContent = "0%";
    $("updateProgressSize").textContent = "—";
    $("updateProgressSpeed").textContent = "";
    $("updateProgressPause").textContent = "暂停";
    hide($("updateProgressPause"));
    hide($("updateProgressCancel"));
    hide($("updateProgressRetry"));
    hide($("updateProgressClose"));
    hide($("updateProgressInstall"));
    hide($("updateProgressReveal"));
    fetch("/api/app/update/download", { method: "POST" }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "下载任务创建失败");
        return data;
      });
    }).then(function (task) {
      updateDownloadTaskId = task.task_id;
      renderUpdateDownload(task);
      if (!isUpdateDownloadTerminal(task.status)) scheduleUpdateDownloadPoll();
    }).catch(function (err) {
      $("updateProgressState").textContent = err.message || "下载任务创建失败，请重试";
      hide($("updateProgressPause"));
      hide($("updateProgressCancel"));
      show($("updateProgressRetry"));
      show($("updateProgressClose"));
    });
  }

  function refreshUpdateDownload() {
    var taskId = updateDownloadTaskId;
    if (!taskId) return;
    fetch("/api/app/update/download/" + encodeURIComponent(taskId)).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "下载状态获取失败");
        return data;
      });
    }).then(function (task) {
      if (updateDownloadTaskId !== taskId) return;
      renderUpdateDownload(task);
      if (!isUpdateDownloadTerminal(task.status)) scheduleUpdateDownloadPoll();
    }).catch(function (err) {
      if (updateDownloadTaskId !== taskId) return;
      clearUpdateDownloadTimer();
      $("updateProgressState").textContent = err.message || "下载状态获取失败，请重试";
      hide($("updateProgressPause"));
      hide($("updateProgressCancel"));
      show($("updateProgressRetry"));
      show($("updateProgressClose"));
    });
  }

  function renderUpdateDownload(task) {
    if (!task) return;
    var status = task.status;
    var percent = typeof task.percent === "number" ? task.percent : 0;
    if (!(percent > 0)) percent = 0;
    if (percent > 100) percent = 100;

    if (task.filename) $("updateProgressName").textContent = task.filename;
    else if (task.version) $("updateProgressName").textContent = "新版本 " + task.version;

    var stateText = "正在下载…";
    if (status === "paused") stateText = "已暂停";
    else if (status === "completed") {
      stateText = task.auto_installed ? "下载完成，已自动打开安装包" : "下载完成，已保存到 " + (task.path || "");
      if (task.install_error) stateText += "（自动打开失败，请点击安装）";
    }
    else if (status === "cancelled") stateText = "已取消";
    else if (status === "error") stateText = task.error || "下载失败";
    $("updateProgressState").textContent = stateText;

    $("updateProgressFill").style.width = percent + "%";
    $("updateProgressBar").setAttribute("aria-valuenow", String(Math.round(percent)));
    $("updateProgressPercent").textContent = Math.round(percent) + "%";

    var total = task.total_bytes || 0;
    var downloaded = task.downloaded_bytes || 0;
    if (total > 0) $("updateProgressSize").textContent = formatSize(downloaded) + " / " + formatSize(total);
    else $("updateProgressSize").textContent = downloaded > 0 ? formatSize(downloaded) : "—";

    if (status === "downloading" && task.speed_bps > 0) {
      $("updateProgressSpeed").textContent = formatSize(task.speed_bps) + "/s";
    } else {
      $("updateProgressSpeed").textContent = "";
    }

    if (status === "downloading" || status === "paused") {
      show($("updateProgressPause"));
      show($("updateProgressCancel"));
      $("updateProgressPause").textContent = status === "downloading" ? "暂停" : "继续";
    } else {
      hide($("updateProgressPause"));
      hide($("updateProgressCancel"));
    }
    if (status === "error") show($("updateProgressRetry")); else hide($("updateProgressRetry"));
    if (status === "completed") {
      show($("updateProgressInstall"));
      show($("updateProgressReveal"));
    } else {
      hide($("updateProgressInstall"));
      hide($("updateProgressReveal"));
    }
    if (isUpdateDownloadTerminal(status)) show($("updateProgressClose")); else hide($("updateProgressClose"));
  }

  function toggleUpdateDownloadPause() {
    var taskId = updateDownloadTaskId;
    if (!taskId) return;
    var action = $("updateProgressPause").textContent === "继续" ? "resume" : "pause";
    $("updateProgressPause").disabled = true;
    fetch("/api/app/update/download/" + encodeURIComponent(taskId) + "/" + action, { method: "POST" }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "操作失败");
        return data;
      });
    }).then(function (task) {
      if (updateDownloadTaskId !== taskId) return;
      renderUpdateDownload(task);
      refreshUpdateDownload();
    }).catch(function (err) {
      toast(err.message, true);
    }).finally(function () {
      $("updateProgressPause").disabled = false;
    });
  }

  function cancelUpdateDownload() {
    var taskId = updateDownloadTaskId;
    if (!taskId) { hide($("updateProgress")); return; }
    fetch("/api/app/update/download/" + encodeURIComponent(taskId) + "/cancel", { method: "POST" }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "取消失败");
        return data;
      });
    }).then(function () {
      if (updateDownloadTaskId === taskId) refreshUpdateDownload();
    }).catch(function (err) {
      toast(err.message, true);
    });
  }

  function retryUpdateDownload() {
    hide($("updateProgress"));
    startUpdateDownload();
  }

  function installUpdatePackage() {
    var taskId = updateDownloadTaskId;
    if (!taskId) return;
    fetch("/api/app/update/download/" + encodeURIComponent(taskId) + "/install", { method: "POST" }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "打开安装包失败");
        return data;
      });
    }).then(function () {
      toast("已打开安装包");
    }).catch(function (err) {
      toast(err.message, true);
    });
  }

  function revealUpdateFolder() {
    var taskId = updateDownloadTaskId;
    if (!taskId) return;
    fetch("/api/app/update/download/" + encodeURIComponent(taskId) + "/reveal", { method: "POST" }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "打开文件夹失败");
        return data;
      });
    }).catch(function (err) {
      toast(err.message, true);
    });
  }

  function closeUpdateProgress() {
    clearUpdateDownloadTimer();
    hide($("updateProgress"));
    updateDownloadTaskId = null;
  }

  function openUpdateModal() {
    show($("updateModal"));
    setAlert($("updateError"), "", "error");
    $("updateDetails").classList.add("hidden");
    hide($("updateDownload"));
    $("updateStatus").textContent = "正在检查更新…";
    fetch("/api/app/update/check").then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "检查失败");
        return data;
      });
    }).then(function (data) {
      if (data.update_available) {
        setUpdateDot(true);
        $("updateStatus").textContent = "发现新版本 " + data.latest_version;
        $("updateDetails").innerHTML =
          "<h4>版本 " + data.latest_version + "</h4>" +
          (data.notes ? "<p>" + data.notes + "</p>" : "") +
          (data.published_at ? "<small>发布时间：" + data.published_at + "</small>" : "");
        $("updateDetails").classList.remove("hidden");
        show($("updateDownload"));
      } else {
        setUpdateDot(false);
        $("updateStatus").textContent = "当前已是最新版本 " + data.current_version;
      }
    }).catch(function (err) {
      $("updateStatus").textContent = "更新检查未完成。";
      setAlert($("updateError"), err.message, "error");
    });
  }

  function closeUpdateModal() { hide($("updateModal")); }

  // ---------------------------------------------------------------
  // 脱敏 + 导出
  // ---------------------------------------------------------------
  function openExportModal() {
    if (!state.jobId) return;
    if (!state.file) return;
    var filename = state.file.name.replace(/\.[^.]+$/, "") + "_脱敏.docx";
    $("exportFilename").textContent = filename;
    $("modalPassword").value = "";
    $("modalPassword").type = "password";
    $("modalTogglePwd").textContent = "显示";
    $("modalWarning").classList.add("hidden");
    show($("exportModal"));
    $("modalPassword").focus();
  }

  function closeExportModal() { hide($("exportModal")); }

  function updateModalWarning() {
    var pwd = $("modalPassword").value;
    $("modalWarning").classList.toggle("hidden", !!pwd);
  }

  function doRedact() {
    if (!state.jobId || state.redacting) return;
    state.redacting = true;
    closeExportModal();
    setAlert($("redactError"), "");
    var btn = $("exportBtn");
    setLoading(btn, true);

    var options = collectOptions();
    var payload = {
      job_id: state.jobId, mode: options.mode,
      strategies: options.strategies, excluded: options.excluded,
      password: $("modalPassword").value || "",
      strength: options.strength,
      external_release: options.external_release
    };

    fetch("/api/redact", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok) throw new Error(data.detail || "脱敏失败");
        return data;
      });
    }).then(function (data) {
      state.result = data;
      toast("脱敏完成：共 " + data.occurrences + " 处替换");
      showResultModal(data);
    }).catch(function (err) {
      toast("脱敏失败：" + (err.message || "未知错误"), true);
    }).finally(function () {
      state.redacting = false;
      btn.querySelector(".btn-progress-bar").style.width = "100%";
      setTimeout(function () {
        btn.querySelector(".btn-progress-bar").style.width = "0%";
        setLoading(btn, false);
      }, 300);
    });
  }

  function showResultModal(data) {
    var subtitle = "共 " + data.entities + " 个实体、" + data.occurrences + " 处替换";
    if (data.irreversible_entities) subtitle += "；其中 " + data.irreversible_entities + " 个实体使用不可还原策略";
    subtitle += "。耗时 " + data.elapsed + " 秒。";
    if (data.images) {
      subtitle += " 注意：文档含 " + data.images + " 张图片（扫描件/截图），图片中的文字不会被识别或脱敏，请人工核对。";
    }
    $("resultSubtitle").textContent = subtitle;

    var hasRestore = (data.reversible_entities || 0) > 0;
    var resultWarning = $("resultWarning");
    resultWarning.textContent = "本次全部使用星号遮盖或严格删除，映射为空，无法还原。如需还原，请在复核页把相关类别改为“假名替换”后重新导出。";
    resultWarning.classList.toggle("hidden", hasRestore);

    var stats = $("resultStats"); stats.innerHTML = "";
    Object.keys(data.stats || {}).forEach(function (key) {
      var chip = document.createElement("span"); chip.className = "chip";
      chip.innerHTML = "<span>" + key + "</span><b>" + data.stats[key] + "</b><span>处</span>";
      stats.appendChild(chip);
    });

    var hasPwd = data.mapping_encrypted;
    var downloads = $("resultDownloads"); downloads.innerHTML = "";
    (data.files || []).forEach(function (file) {
      // 映射文件只在加密（设了口令）时显示；处理报告不显示（脱敏痕迹已归档到本机任务目录，无需暴露给用户）
      if (file.kind === "mapping" && (!hasPwd || !hasRestore)) return;
      if (file.kind === "report") return;
      var card = document.createElement("button");
      card.type = "button"; card.className = "download-card";
      var icon = document.createElement("span"); icon.className = "dl-icon";
      icon.textContent = file.kind === "redacted" ? "DOC" : "MAP";
      var main = document.createElement("span"); main.className = "dl-main";
      var title = document.createElement("b");
      title.textContent = file.kind === "redacted" ? "脱敏后的文档" : "映射文件（还原必需）";
      var small = document.createElement("small");
      small.textContent = file.name + " · " + formatSize(file.size);
      main.appendChild(title); main.appendChild(small);
      card.appendChild(icon); card.appendChild(main);
      card.addEventListener("click", function () { downloadFile(file); });
      downloads.appendChild(card);
    });

    $("nextBtn").onclick = function () { hide($("resultModal")); resetWork(); };
    show($("resultModal"));
  }

  function downloadFile(file) {
    if (!file || !file.url) { toast("导出文件未就绪", true); return; }
    var absUrl = file.url.startsWith("http") ? file.url : window.location.origin + file.url;
    var a = document.createElement("a");
    a.href = absUrl;
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    toast("已触发下载：" + file.name);
  }

  function resetWork() {
    state.file = null; state.analysis = null; state.jobId = null;
    $("fileInput").value = ""; hide($("fileMeta")); $("fileMeta").innerHTML = "";
    $("analyzeBtn").disabled = true;
    state.preview = null; state.previewPage = 0; state.previewSeq += 1;
    if (state.previewTimer) clearTimeout(state.previewTimer);
    state.result = null;
    showStep(1);
    setAlert($("uploadError"), ""); setAlert($("redactError"), "");
  }

  // ---------------------------------------------------------------
  // 还原
  // ---------------------------------------------------------------
  function bindRestore() {
    [["restoreDoc", "restoreDocName", "选择 .docx / .txt / .md"],
     ["restoreMap", "restoreMapName", "选择 .enc / .json"]].forEach(function (spec) {
      var input = $(spec[0]);
      var label = input.closest(".file-slot");
      ["dragenter", "dragover"].forEach(function (evt) {
        label.addEventListener(evt, function (e) {
          e.preventDefault(); e.stopPropagation(); label.classList.add("dragover");
        });
      });
      ["dragleave", "drop"].forEach(function (evt) {
        label.addEventListener(evt, function (e) {
          e.preventDefault(); e.stopPropagation(); label.classList.remove("dragover");
        });
      });
      label.addEventListener("drop", function (e) {
        var files = e.dataTransfer && e.dataTransfer.files;
        if (files && files.length) {
          try { input.files = files; } catch (err) { return; }
          input.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
    });

    $("restoreDoc").addEventListener("change", function () {
      var f = this.files && this.files[0];
      $("restoreDocName").textContent = f ? f.name + " · " + formatSize(f.size) : "选择 .docx / .txt / .md";
    });
    $("restoreMap").addEventListener("change", function () {
      var f = this.files && this.files[0];
      $("restoreMapName").textContent = f ? f.name + " · " + formatSize(f.size) : "选择 .enc / .json";
    });
    $("restoreBtn").addEventListener("click", doRestore);
  }

  function doRestore() {
    if (state.restoring) return;
    var doc = $("restoreDoc").files && $("restoreDoc").files[0];
    var map = $("restoreMap").files && $("restoreMap").files[0];
    var msg = $("restoreMsg"); msg.innerHTML = ""; hide($("restoreResult"));
    if (!doc || !map) { setAlert(msg, "请同时选择脱敏后的文档和映射文件", "error"); return; }
    if (RESTORE_DOC_EXT.indexOf(extOf(doc.name)) < 0) { setAlert(msg, "文档格式不支持", "error"); return; }
    if ([".enc", ".json", ".maskmap"].indexOf(extOf(map.name)) < 0) { setAlert(msg, "映射文件格式不支持", "error"); return; }

    state.restoring = true;
    var btn = $("restoreBtn"); setLoading(btn, true);
    var form = new FormData();
    form.append("redacted", doc, doc.name);
    form.append("mapping", map, map.name);
    form.append("password", $("restorePwd").value || "");

    fetch("/api/restore", { method: "POST", body: form }).then(function (res) {
      return res.json().then(function (data) { if (!res.ok) throw new Error(data.detail || "还原失败"); return data; });
    }).then(function (data) {
      setAlert(msg, "还原完成：共替换 " + data.replaced + " 处敏感信息。", "success");
      var grid = $("restoreResult"); grid.innerHTML = "";
      var card = document.createElement("button");
      card.type = "button"; card.className = "download-card";
      var icon = document.createElement("span"); icon.className = "dl-icon"; icon.textContent = "DOC";
      var main = document.createElement("span"); main.className = "dl-main";
      var title = document.createElement("b"); title.textContent = "还原后的文档";
      var small = document.createElement("small"); small.textContent = data.file.name + " · " + formatSize(data.file.size);
      main.appendChild(title); main.appendChild(small);
      card.appendChild(icon); card.appendChild(main);
      card.addEventListener("click", function () { downloadFile(data.file); });
      grid.appendChild(card); show(grid);
      toast("还原完成");
    }).catch(function (err) {
      setAlert(msg, err.message || "还原失败，请检查口令与文件是否匹配", "error");
    }).finally(function () { state.restoring = false; setLoading(btn, false); });
  }

  // ---------------------------------------------------------------
  // 导出历史
  // ---------------------------------------------------------------
  function loadExports() {
    var list = $("exportsList"); list.innerHTML = "";
    $("exportsSelectAll").checked = false;
    $("deleteSelectedExports").disabled = true;
    state.selectedExportIds = {};
    fetch("/api/exports").then(function (res) {
      return res.json().then(function (d) { if (!res.ok) throw new Error(d.detail || "加载失败"); return d; });
    }).then(function (data) {
      var exports = data.exports || [];
      if (!exports.length) {
        var empty = document.createElement("div"); empty.className = "empty";
        empty.textContent = "暂无导出记录。完成脱敏导出后会自动在此显示。";
        list.appendChild(empty); return;
      }
      exports.forEach(function (item) {
        var card = document.createElement("div"); card.className = "export-item";
        var head = document.createElement("div"); head.className = "export-item-head";
        head.setAttribute("data-jobid", item.job_id);
        var check = document.createElement("input");
        check.type = "checkbox"; check.className = "export-check";
        check.addEventListener("change", function () {
          if (check.checked) state.selectedExportIds[item.job_id] = true;
          else delete state.selectedExportIds[item.job_id];
          var n = Object.keys(state.selectedExportIds).length;
          $("deleteSelectedExports").disabled = n === 0;
        });
        head.appendChild(check);
        var titleWrap = document.createElement("div");
        titleWrap.style.flex = "1";
        titleWrap.style.minWidth = "0";
        titleWrap.innerHTML = "<b>" + item.filename + "</b>" +
          "<span class='hint'>导出于 " + item.exported_at + " · " + item.entities + " 个实体 / " +
          item.occurrences + " 处替换" + (item.mapping_encrypted ? " · 映射已加密" : "") + "</span>";
        head.appendChild(titleWrap);
        var del = document.createElement("button");
        del.className = "link-danger";
        del.textContent = "删除";
        del.addEventListener("click", function () { deleteExport(item.job_id); });
        head.appendChild(del);
        card.appendChild(head);
        var fileRow = document.createElement("div"); fileRow.className = "export-files";
        var hasRestore = (item.reversible_entities || 0) > 0;
        (item.files || []).forEach(function (f) {
          // 导出历史也遵循脱敏完成弹窗的规则：未加密时不显示 mapping；处理报告不显示
          if (f.kind === "mapping" && (!item.mapping_encrypted || !hasRestore)) return;
          if (f.kind === "report") return;
          var label = f.kind === "redacted" ? "脱敏文档" : "映射文件（还原必需）";
          var btnWrap = document.createElement("div"); btnWrap.className = "export-file-row";
          var info = document.createElement("span");
          info.innerHTML = "<b>" + label + "</b><small>" + f.name + (f.size ? " · " + formatSize(f.size) : "") + "</small>";
          btnWrap.appendChild(info);
          if (f.exists && f.url) {
            var dl = document.createElement("button"); dl.className = "btn ghost small"; dl.textContent = "下载";
            dl.addEventListener("click", function () { downloadFile({ name: f.name, size: f.size, url: f.url }); });
            btnWrap.appendChild(dl);
          } else {
            var gone = document.createElement("span"); gone.className = "hint"; gone.textContent = "源文件已过期";
            btnWrap.appendChild(gone);
          }
          fileRow.appendChild(btnWrap);
        });
        card.appendChild(fileRow);
        list.appendChild(card);
      });
    }).catch(function (err) {
      var empty = document.createElement("div"); empty.className = "empty";
      empty.textContent = "加载导出历史失败：" + err.message;
      list.appendChild(empty);
    });
  }

  function deleteExport(jobId) {
    if (!confirm("确定删除这条导出记录吗？本机任务目录的源文件也会一并清理。")) return;
    fetch("/api/exports/" + jobId, { method: "DELETE" }).then(function (res) {
      if (!res.ok) throw new Error("删除失败");
      toast("✓ 已删除");
      loadExports();
    }).catch(function (err) { toast(err.message, true); });
  }

  function deleteSelectedExports() {
    var ids = Object.keys(state.selectedExportIds || {});
    if (!ids.length) return;
    if (!confirm("确定删除选中的 " + ids.length + " 条记录吗？")) return;
    toast("正在删除 " + ids.length + " 条…");
    var done = 0;
    ids.forEach(function (id) {
      fetch("/api/exports/" + id, { method: "DELETE" }).finally(function () {
        done++;
        if (done === ids.length) { toast("✓ 已删除 " + ids.length + " 条"); loadExports(); }
      });
      updateReviewHint();
      schedulePreview();
    });
  }

  // ---------------------------------------------------------------
  // 事件绑定
  // ---------------------------------------------------------------
  function bindReview() {
    $("nerFeedbackBtn").addEventListener("click", openFeedbackModal);
    $("feedbackCancel").addEventListener("click", closeFeedbackModal);
    $("feedbackConsent").addEventListener("change", function () {
      $("feedbackConfirm").disabled = !this.checked;
    });
    $("feedbackUpload").addEventListener("change", function () {
      $("feedbackConfirm").textContent = this.checked ? "保存并上传选中片段" : "保存到本机";
      if (this.checked) {
        $("feedbackUploadStatus").textContent = "已开启云端上传：点击下方「保存并上传选中片段」后才会发送逐条确认的片段。";
      }
      try {
        renderFeedbackPreview(collectNerFeedbackRecords());
      } catch (_) {}
    });
    qsa('input[name="feedbackUploadMode"]').forEach(function (input) {
      input.addEventListener("change", function () {
        try {
          renderFeedbackPreview(collectNerFeedbackRecords());
        } catch (_) {}
      });
    });
    $("nerFeedbackDomain").addEventListener("change", function () {
      applyFeedbackModeConstraints(this.value);
      try {
        renderFeedbackPreview(collectNerFeedbackRecords());
      } catch (_) {}
    });
    $("feedbackConfirm").addEventListener("click", exportNerFeedback);
    $("feedbackViewBtn").addEventListener("click", function () {
      fetch("/api/ner/feedback/open-folder", { method: "POST" })
        .then(function (res) {
          if (!res.ok) return res.json().then(function (d) { throw new Error(d.detail || "打开失败"); });
        })
        .catch(function (err) { toast(err.message, true); });
    });
    $("updateCheckBtn").addEventListener("click", openUpdateModal);
    $("updateClose").addEventListener("click", closeUpdateModal);
    $("updateDownload").addEventListener("click", startUpdateDownload);
    $("updateProgressPause").addEventListener("click", toggleUpdateDownloadPause);
    $("updateProgressCancel").addEventListener("click", cancelUpdateDownload);
    $("updateProgressRetry").addEventListener("click", retryUpdateDownload);
    $("updateProgressInstall").addEventListener("click", installUpdatePackage);
    $("updateProgressReveal").addEventListener("click", revealUpdateFolder);
    $("updateProgressClose").addEventListener("click", closeUpdateProgress);
    $("searchBox").addEventListener("input", function () {
      applyFindingSearch(this.value);
    });
    if ($("customWords")) {
      $("customWords").addEventListener("input", updateCustomWordsStatus);
      updateCustomWordsStatus();
    }
    $("selectAll").addEventListener("change", function () {
      var checked = this.checked;
      qsa("#findingsList input[type=checkbox]").forEach(function (box) {
        box.checked = checked;
        box.closest(".finding").classList.toggle("excluded", !checked);
      });
      updateSelectionInfo(); updateReviewHint(); schedulePreview();
    });
    // 在 compareBody 上监听鼠标事件以便用户选中原文后补词
    $("compareBody").addEventListener("mouseup", function () {
      // 选中文本后自动开启手动补词入口
    });
    $("findingsList").addEventListener("change", function (e) {
      var target = e.target;
      if (!target || target.type !== "checkbox") return;
      if (target.classList.contains("finding-occurrence-check")) {
        target.closest(".occurrence-item").classList.toggle("excluded", !target.checked);
        var row = target.closest(".finding");
        var entityBox = row.querySelector(".finding-entity-check");
        if (target.checked && entityBox) entityBox.checked = true;
      } else {
        target.closest(".finding").classList.toggle("excluded", !target.checked);
        var occBoxes = qsa(".finding-occurrence-check", target.closest(".finding"));
        occBoxes.forEach(function (box) {
          box.checked = target.checked;
          box.closest(".occurrence-item").classList.toggle("excluded", !target.checked);
        });
      }
      updateSelectionInfo(); updateReviewHint(); schedulePreview();
    });
    $("findingsList").addEventListener("scroll", function () {
      if (state.chipNavigation) {
        this.dataset.lastScrollTop = String(this.scrollTop);
        return;
      }
      var card = $("reviewCard");
      var previous = parseFloat(this.dataset.lastScrollTop || "0");
      if (this.scrollTop <= 4 || this.scrollTop < previous - 2) {
        card.classList.remove("scrolled");
      } else if (this.scrollTop > previous + 2) {
        card.classList.add("scrolled");
      }
      this.dataset.lastScrollTop = String(this.scrollTop);
    }, { passive: true });
    $("summaryChips").addEventListener("click", function (event) {
      var chip = event.target.closest(".chip");
      if (!chip || !chip.dataset.category) return;
      var highRow = document.querySelector('.finding[data-category="' + chip.dataset.category + '"].confidence-high');
      var mediumRow = document.querySelector('.finding[data-category="' + chip.dataset.category + '"].confidence-medium');
      var rows = [];
      if (highRow) rows.push(highRow);
      if (mediumRow) rows.push(mediumRow);
      if (!rows.length) return;
      var list = $("findingsList");
      var card = $("reviewCard");
      var previousIndex = state.categoryNavIndex[chip.dataset.category];
      var index = (typeof previousIndex === "number" ? (previousIndex + 1) % rows.length : 0);
      state.categoryNavIndex[chip.dataset.category] = index;
      var row = rows[index];
      var target = row.querySelector(".cat-badge") || row;
      var offset = target.getBoundingClientRect().top - list.getBoundingClientRect().top - 44;
      state.chipNavigation = true;
      card.classList.remove("scrolled");
      list.dataset.lastScrollTop = String(list.scrollTop);
      list.scrollTo({ top: Math.max(0, list.scrollTop + offset), behavior: "smooth" });
      var finishNavigation = function () {
        if (!state.chipNavigation) return;
        state.chipNavigation = false;
        list.dataset.lastScrollTop = String(list.scrollTop);
        card.classList.remove("scrolled");
      };
      list.addEventListener("scrollend", finishNavigation, { once: true });
      setTimeout(finishNavigation, 900);
    });
    $("onlyChanged").addEventListener("change", function () { state.previewPage = 0; if (state.preview) renderPreview(state.preview); });
    qsa("input[name=mode]").forEach(function (radio) {
      radio.addEventListener("change", function () {
        updateModeInfo();
        schedulePreview();
      });
    });

    $("rechooseBtn").addEventListener("click", resetWork);

    // 预览分页
    $("previewPrevBtn").addEventListener("click", function () {
      if (state.previewPage > 0) { state.previewPage -= 1; if (state.preview) renderPreview(state.preview); }
    });
    $("previewNextBtn").addEventListener("click", function () {
      state.previewPage += 1; if (state.preview) renderPreview(state.preview);
    });
    $("previewJumpBtn").addEventListener("click", function () {
      var input = $("previewJump");
      if (!input || !state.preview) return;
      var totalPages = Math.max(1, Math.ceil(state.preview.blocks.length / currentPageSize()));
      var target = parseInt(input.value, 10);
      if (isNaN(target) || target < 1) target = 1;
      if (target > totalPages) target = totalPages;
      state.previewPage = target - 1;
      input.value = target;
      renderPreview(state.preview);
    });
    $("previewPageSize").addEventListener("change", function () {
      state.previewPage = 0;
      if (state.preview) renderPreview(state.preview);
    });

    // Step 切换（顶部步骤条，全程可点击）
    $("stepBtn1").addEventListener("click", function () { showStep(1); });
    $("stepBtn2").addEventListener("click", function () { showStep(2); });
    $("stepBtn3").addEventListener("click", function () { showStep(3); schedulePreview(); });
    $("goPreviewBtn").addEventListener("click", function () { showStep(3); schedulePreview(); });

    // 导出历史
    $("exportsSelectAll") && $("exportsSelectAll").addEventListener("change", function () {
      state.selectedExportIds = {};
      var checked = this.checked;
      qsa(".export-check").forEach(function (cb) {
        cb.checked = checked;
        var card = cb.closest(".export-item");
        var jobId = card && card.querySelector(".job-id-hidden");
        var id = jobId ? jobId.value : "";
        // 从 loadExports 逻辑：我们不存 hidden job_id，改用 data-* 属性
        var parentCard = cb.closest(".export-item");
        var head = parentCard && parentCard.querySelector(".export-item-head");
        if (!head) return;
        // 从 head 拿 data-jobid
        var jid = head.getAttribute("data-jobid");
        if (jid) {
          if (checked) state.selectedExportIds[jid] = true;
          else delete state.selectedExportIds[jid];
        }
      });
      $("deleteSelectedExports").disabled = !checked;
    });
    $("deleteSelectedExports") && $("deleteSelectedExports").addEventListener("click", deleteSelectedExports);
    $("refreshExports").addEventListener("click", loadExports);

    // 导出按钮
    $("exportBtn").addEventListener("click", openExportModal);
    $("modalCancel").addEventListener("click", closeExportModal);
    $("modalConfirm").addEventListener("click", doRedact);
    $("modalTogglePwd").addEventListener("click", function () {
      var input = $("modalPassword");
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      this.textContent = show ? "隐藏" : "显示";
    });
    $("modalPassword").addEventListener("input", updateModalWarning);

    // 结果弹窗
    $("resultClose").addEventListener("click", function () { hide($("resultModal")); });
  }

  function bindSteps() {
    // 只有识别完成后才允许切换 step 2/3
  }

  // ---------------------------------------------------------------
  // 客户端公告：顶部横幅，关闭后不再重复展示同一条
  // ---------------------------------------------------------------
  var ANNOUNCEMENT_SEEN_KEY = "bidredact_announcement_seen";
  var currentAnnouncementId = "";
  var currentAnnouncement = null;

  function announcementSeenIds() {
    try {
      var raw = localStorage.getItem(ANNOUNCEMENT_SEEN_KEY);
      var list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list.map(String) : [];
    } catch (e) {
      return [];
    }
  }

  function markAnnouncementSeen(id) {
    if (!id) return;
    try {
      var ids = announcementSeenIds();
      if (ids.indexOf(String(id)) < 0) ids.push(String(id));
      localStorage.setItem(ANNOUNCEMENT_SEEN_KEY, JSON.stringify(ids.slice(-100)));
    } catch (e) {}
  }

  function announcementSafeStyle(style) {
    var size = "";
    var weight = "";
    String(style || "").split(";").forEach(function (declaration) {
      var separator = declaration.indexOf(":");
      if (separator < 0) return;
      var name = declaration.slice(0, separator).trim().toLowerCase();
      var value = declaration.slice(separator + 1).trim().toLowerCase();
      if (name === "font-size") {
        var match = /^(\d{1,2})(?:px)?$/.exec(value);
        if (match && [12, 14, 16, 18, 20, 24, 28, 32].indexOf(Number(match[1])) >= 0) size = Number(match[1]) + "px";
      } else if (name === "font-weight") {
        var normalized = value === "normal" ? "400" : value === "bold" ? "700" : value;
        if (["400", "500", "600", "700", "800"].indexOf(normalized) >= 0) weight = normalized;
      }
    });
    return (size ? "font-size:" + size : "") + (size && weight ? ";" : "") + (weight ? "font-weight:" + weight : "");
  }

  function sanitizeAnnouncementHtml(value) {
    var documentNode = new DOMParser().parseFromString(String(value || ""), "text/html");
    qsa("script,style,iframe,object,embed,link,meta", documentNode.body).forEach(function (element) { element.remove(); });
    qsa("*", documentNode.body).forEach(function (element) {
      var tag = element.tagName.toUpperCase();
      if (["P", "DIV", "BR", "STRONG", "B", "SPAN"].indexOf(tag) < 0) {
        element.replaceWith.apply(element, Array.prototype.slice.call(element.childNodes));
        return;
      }
      var safeStyle = tag === "SPAN" ? announcementSafeStyle(element.getAttribute("style")) : "";
      Array.prototype.slice.call(element.attributes).forEach(function (attribute) { element.removeAttribute(attribute.name); });
      if (safeStyle) element.setAttribute("style", safeStyle);
    });
    return documentNode.body.innerHTML;
  }

  function showAnnouncement(item) {
    var bar = $("announcementBar");
    if (!bar) return;
    var level = item.level === "warning" || item.level === "important" ? " " + item.level : "";
    bar.className = "announce-bar" + level;
    $("announcementTitle").textContent = item.title || "公告";
    var bodyHtml = sanitizeAnnouncementHtml(item.body);
    var fullText = document.createElement("div");
    fullText.innerHTML = bodyHtml;
    var summary = (fullText.textContent || "").replace(/\s+/g, " ").trim();
    var text = $("announcementText");
    text.textContent = summary;
    text.title = summary;
    if (summary) show($("announcementMore")); else hide($("announcementMore"));
    currentAnnouncement = item;
    currentAnnouncementId = item.id ? String(item.id) : "";
    show(bar);
  }

  function openAnnouncementModal() {
    if (!currentAnnouncement) return;
    $("announcementModalTitle").textContent = currentAnnouncement.title || "公告";
    $("announcementFullBody").innerHTML = sanitizeAnnouncementHtml(currentAnnouncement.body) || "暂无正文";
    show($("announcementModal"));
  }

  function closeAnnouncementModal() {
    hide($("announcementModal"));
  }

  function loadAnnouncement() {
    var bar = $("announcementBar");
    if (!bar) return;
    var close = $("announcementClose");
    if (close) {
      close.addEventListener("click", function () {
        hide(bar);
        markAnnouncementSeen(currentAnnouncementId);
      });
    }
    $("announcementMore").addEventListener("click", openAnnouncementModal);
    $("announcementModalClose").addEventListener("click", closeAnnouncementModal);
    $("announcementModal").addEventListener("click", function (event) {
      if (event.target === this) closeAnnouncementModal();
    });
    fetch("/api/app/announcements").then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      var items = data && Array.isArray(data.announcements) ? data.announcements : [];
      var seen = announcementSeenIds();
      for (var i = 0; i < items.length; i++) {
        if (seen.indexOf(String(items[i].id)) < 0) {
          showAnnouncement(items[i]);
          return;
        }
      }
    }).catch(function () {});
  }

  // ---------------------------------------------------------------
  // 初始化
  // ---------------------------------------------------------------
  function init() {
    qsa(".tab").forEach(function (tab) {
      tab.addEventListener("click", function () { switchView(tab.dataset.view); });
    });
    bindUpload(); bindReview(); bindRestore(); bindLicense(); bindStrategyQuick();
    bindStrengthControls();
    renderStrategies(ALL_CATEGORIES);
    $("analyzeBtn").addEventListener("click", analyze);
    $("smartToggle").addEventListener("change", function () {
      $("smartHint").textContent = this.checked ? "补充词库外的人名/公司" : "仅使用规则与词库";
    });
    checkHealth(); checkLicense();
    setTimeout(checkUpdateHint, 1500);
    setTimeout(loadAnnouncement, 800);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
