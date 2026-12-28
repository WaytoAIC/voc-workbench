// Served only by the local application. No remote scripts, no telemetry.
(() => {
  if (document.getElementById("voc-release-panel")) return;
  const el = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const style = el("style");
  style.textContent = [
    "#voc-release-panel{position:fixed;z-index:101;right:20px;top:66px;width:min(390px,calc(100vw - 32px));box-sizing:border-box;padding:22px;border:1px solid #d8e1f1;border-radius:17px;box-shadow:0 14px 42px #10275423;background:white;color:#172640;font:14px/1.6 system-ui,sans-serif;max-height:calc(100dvh - 96px);overflow:auto;overflow-wrap:anywhere;text-align:left}",
    "#voc-release-panel h2{font-size:19px;font-weight:680;letter-spacing:0;margin:7px 0 10px;color:#13233e}",
    "#voc-release-panel .vu-eyebrow{font:600 12px/1.4 system-ui;color:#2956c9;letter-spacing:.6px}",
    "#voc-release-panel p{font-size:13px;line-height:1.6;color:#53637b;margin:9px 0 0}",
    "#voc-release-panel details{margin:12px 0;color:#526583;font-size:12px}",
    "#voc-release-panel ul{list-style:disc;padding:0 0 0 18px;margin:10px 0}",
    "#voc-release-panel li{margin:5px 0}",
    "#voc-release-panel button,.voc-ver-bar button{border-radius:8px;background:#eef2fa;border:0;font:600 13px/20px system-ui;padding:8px 15px;color:#2c4167;cursor:pointer}",
    "#voc-release-panel .vu-primary,.voc-ver-bar button{background:#2257e5;color:#fff}",
    "#voc-release-panel button:hover,.voc-ver-bar button:hover{filter:brightness(.94)}",
    "#voc-release-panel .vu-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:17px}",
    ".voc-ver-bar{display:flex;align-items:center;gap:9px;background:var(--surface,#fff);border:1px solid var(--line,#dce3ef);border-radius:12px;margin-bottom:16px;padding:14px 17px;font-size:14px;color:var(--ink,#13233e)}",
    ".voc-ver-bar button{margin-left:auto;flex:none}.voc-ver-bar small{color:var(--muted,#61718b)}",
    ".voc-ver-info{display:flex;flex-wrap:wrap;gap:5px 11px;align-items:center;min-width:0}",
    ".voc-ver-info .vu-ready{color:#14643c}.voc-ver-info .vu-missing{color:#a3480a}",
    ".voc-ver-info .vu-receipt{flex-basis:100%;overflow-wrap:anywhere;user-select:text}",
    ".vu-receipt code{font:12px/1.4 ui-monospace,monospace;user-select:all;overflow-wrap:anywhere}",
    "#voc-release-panel .vu-warning{color:#a2391c;background:#fff2e9;border-radius:8px;padding:10px}",
    "@media(max-width:600px){#voc-release-panel{right:16px;top:auto;bottom:16px}.voc-ver-bar{flex-wrap:wrap}}"
  ].join("\n");
  document.head.append(style);
  const panel = el("aside");
  panel.id = "voc-release-panel";
  panel.hidden = true;
  panel.setAttribute("aria-live", "polite");
  panel.setAttribute("aria-label", "软件更新");
  document.body.append(panel);
  const settings = document.querySelector('[data-view="settings"]');
  const manual = el("button", "检查更新", settings ? "" : "pillbtn");
  manual.type = "button";
  const label = el("small");
  const readiness = el("small");
  const receipt = el("small", "", "vu-receipt");
  function backupText(id) {
    const row = el("span", "备份编号 ", "vu-receipt");
    row.append(el("code", id));
    return row;
  }
  function showStatus(s) {
    const names = {"voc-workbench":"VOC 工作台", "screenshot-to-skill":"看图复刻工具"};
    label.textContent = s.joint
      ? Object.entries(s.products).map(([k,v]) => (names[k] || k) + " v" + v).join("  ·  ")
      : "v" + s.version;
    readiness.className = s.verifier_ready ? "vu-ready" : "vu-missing";
    readiness.textContent = s.verifier_ready
      ? (s.project_venv ? "验签就绪 · 项目环境" : "验签就绪")
      : "缺少验签组件，请让 AI 在项目环境中安装 cryptography";
    receipt.hidden = !s.backup;
    receipt.replaceChildren();
    if (s.backup) receipt.append(backupText(s.backup));
  }
  if (settings) {
    const bar = el("div", "", "voc-ver-bar");
    const info = el("div", "", "voc-ver-info");
    info.append(el("b", "工作台版本"), label, readiness, receipt);
    bar.append(info, manual);
    settings.prepend(bar);
  } else {
    document.getElementById("agentBtn")?.before(manual);
  }
  const refresh = document.getElementById("refreshBtn");
  if (refresh) refresh.textContent = "更新数据";
  let session, checked = "", pending = false, installing = false;
  async function request(path, data) {
    const options = {cache:"no-store", headers:{"X-VOC-Client":"workbench"}};
    if (data) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.headers["X-VOC-Token"] = session.token;
      options.body = JSON.stringify(data);
    }
    const res = await fetch(new URL("/api/update/" + path, location.origin), options);
    const json = await res.json();
    if (!res.ok) throw Error(json.error || "请重新载入工作台");
    return json;
  }
  function show(title, text) {
    panel.replaceChildren(el("div", "VOC  /  软件更新", "vu-eyebrow"), el("h2", title));
    if (text) panel.append(el("p", text));
    panel.hidden = false;
  }
  function buttons(...items) {
    const row = el("div", "", "vu-actions");
    for (const [text, action, primary] of items) {
      const btn = el("button", text, primary ? "vu-primary" : "");
      btn.type = "button";
      btn.onclick = action;
      row.append(btn);
    }
    panel.append(row);
  }
  const close = () => { panel.hidden = true; };
  function message(title, text) {
    show(title, text);
    buttons(["知道了", close, true]);
  }
  async function install(offer) {
    if (installing) return;
    installing = true;
    show(offer.updates ? "正在统一升级" : "正在升级到 v" + offer.version, "正在核对签名、备份并重启工作台。请暂时不要编辑数据或关闭页面。");
    try {
      await request("apply", {approval:offer.approval});
      for (let i = 0; i < 240; i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        let s;
        try { s = await request("status"); } catch { continue; }
        if (s.session === session.session) continue;
        session = s;
        if (s.last?.result !== "updated" || s.version !== offer.version)
          throw Error(s.last?.message || "请重新检查已安装的版本");
        sessionStorage.setItem("vocUpdated", s.version);
        location.reload();
        return;
      }
      throw Error("服务尚未恢复。请检查本机工作台状态，暂时不要重复安装。");
    } catch (e) {
      installing = false;
      message("升级未确认完成", e.message);
    }
  }
  function offerUpdate(offer) {
    if (offer.updates) {
      show("有 " + offer.updates.length + " 项更新", "已接入的工具一起检查，确认后会先备份，再重启工作台。");
    } else show("可以升级到 v" + offer.version, "当前版本 v" + offer.installed);
    const list = el("ul");
    for (const n of offer.notes) list.append(el("li", n));
    panel.append(list);
    const details = el("details");
    details.append(el("summary", "查看详情 · " + offer.changed.length + " 个程序文件"));
    for (const f of offer.changed) details.append(el("div", (offer.removed.includes(f) ? "移除 " : "") + f));
    panel.append(details);
    panel.append(el("p", "请先保存编辑。升级会备份程序并重启工作台，保留品线、评论、行动卡和本机配置。"));
    const later = ["明天提醒", async () => {
      try { await request("later", {version:offer.version, approval:offer.approval}); close(); }
      catch (e) { message("未能保存提醒", e.message); }
    }];
    if (offer.conflicts.length) {
      panel.append(el("p", "这些文件有本地改动，已暂停升级。请先让 AI 核对差异：" + offer.conflicts.join("、"), "vu-warning"));
      buttons(later, ["关闭", close]);
    } else {
      buttons(later, [offer.updates ? "全部升级" : "立即升级", () => install(offer), true]);
    }
  }
  async function check(daily) {
    const day = new Date().toDateString();
    if (pending || installing || (daily && day === checked)) return;
    checked = day;
    pending = true;
    manual.disabled = true;
    if (!daily) show("正在检查正式版…");
    try {
      session = await request("status");
      showStatus(session);
      const updated = sessionStorage.getItem("vocUpdated");
      if (daily && updated === session.version) {
        sessionStorage.removeItem("vocUpdated");
        show(session.joint ? "统一升级完成" : "已升级到 v" + updated, "工作台已重新启动。原有品线已通过读取检查。");
        if (session.joint) for (const [id, v] of Object.entries(session.products))
          panel.append(el("p", id + "  v" + v));
        if (session.backup) panel.append(backupText(session.backup));
        buttons(["知道了", close, true]);
        return;
      }
      const result = await request("check", {daily});
      manual.title = "当前版本 v" + session.version;
      if (result.result === "upgrade" && !(daily && result.muted)) offerUpdate(result);
      else if (!daily) message("已是最新正式版", "当前版本 v" + session.version);
    } catch (e) {
      manual.title = e.message;
      if (!daily || /验签组件|恢复|整批暂停/.test(e.message)) message("暂时无法检查更新", e.message);
    } finally {
      manual.disabled = false;
      pending = false;
    }
  }
  manual.onclick = () => check(false);
  const wake = () => { if (!document.hidden) check(true); };
  document.addEventListener("visibilitychange", wake);
  window.addEventListener("focus", wake);
  window.addEventListener("pageshow", wake);
  document.addEventListener("pointerdown", wake, true);
  document.addEventListener("keydown", wake, true);
  check(true);
})();
