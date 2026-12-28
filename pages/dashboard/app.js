(() => {
  const PLUGIN_PREFIX = "/api/astrbot_plugin_alice_blog";
  const contentEl = document.getElementById("ab-content");
  const connBadge = document.getElementById("ab-conn-badge");
  const visitLink = document.getElementById("ab-visit-link");
  const unreadDot = document.getElementById("ab-unread-dot");
  const toastEl = document.getElementById("ab-toast");

  const modalEl = document.getElementById("ab-modal");
  const modalTitle = document.getElementById("ab-modal-title");
  const modalBody = document.getElementById("ab-modal-body");
  const modalFoot = document.getElementById("ab-modal-foot");
  const modalClose = document.getElementById("ab-modal-close");

  let activeTab = "overview";
  let blogUrl = "https://blog.aliceteaparty.top";
  let categories = [], defaultCategory = '日常日记';
  let settings = {}, tabGeneration=0, dirty=false, saving=false;
  let editToken=0;
  const changedForms = new Set();
  function formKey(el) {
    if(el.closest(".carousel-editor")) return "";
    if(activeTab==='growth')return el.id.startsWith('g-p')?'page':el.id.startsWith('g-w')?'widget':'friend';
    if(activeTab==='settings'||activeTab==='overview')return activeTab;
    if(activeTab==='memes') {
      if (el.id==='m-pool-json') return 'meme-json';
      if (el.id.startsWith('mn-')) return 'meme-add';
      if (el.id==='m-mode'||el.id==='m-folder') return 'meme-settings';
    }
    return '';
  }
  contentEl.addEventListener('input',event=>{
    const key=formKey(event.target);
    if(key){changedForms.add(key);dirty=true;}
  });
  function saved(key) {changedForms.delete(key);dirty=changedForms.size>0;}
  function setCategories(d) {
    defaultCategory = d.default_category || defaultCategory;
    settings = d.push_config || settings;
    categories = Array.from(new Set([defaultCategory, ...(d.categories || []), ...(d.stats?.categories || []).map(c => c.name)].filter(Boolean)));
  }
  function summarize(r) {
    if (!r) return '';
    if (r.skipped) return r.skipped;
    return `平台已接收 ${r.sent?.length || 0} 个，失败 ${r.failed?.length || 0} 个，防重跳过 ${r.unchanged?.length || 0} 个。` + (r.target_note || '');
  }
  function report(e) { if(e?.name==='AbortError')return; toast(e?.message || '操作失败，请检查连接后重试。', true); }
  function magpieStatus(status) {
    if (!status.magpie_available) return '未检测到';
    return status.magpie_local_search ? '本地检索' : '兼容检索';
  }
  async function mayLeave() {
    if (saving) { toast('正在保存，请稍候。'); return false; }
    if (!dirty) return true;
    const discard = await openConfirm('修改尚未保存','离开将丢失本次修改。确定放弃修改吗？');
    if (discard) {dirty=false;changedForms.clear();}
    return discard;
  }
  window.addEventListener('beforeunload', event => { if (dirty) {event.preventDefault(); event.returnValue='';} });
  window.addEventListener('unhandledrejection', event => { if(event.reason?.name==='AbortError'){event.preventDefault();return;} report(event.reason); });

  // --- 沙盒 iframe 安全封装（AstrBot 插件页在无 allow-same-origin 的 sandbox iframe 中运行，直调 localStorage 会抛 SecurityError） ---
  function safeGetStorage(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  }
  function safeSetStorage(key, val) {
    try { window.localStorage.setItem(key, val); } catch {}
  }
  async function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch {}
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { return document.execCommand("copy"); }
      finally { ta.remove(); }
    } catch {
      return false;
    }
  }

  // AstrBot injects the bridge after the page scripts.
  function getBridge() {
    return window.AstrBotPluginView || window.AstrBotPluginPage || null;
  }
  async function waitForBridge(timeoutMs = 1200) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const b = getBridge();
      if (b && typeof b.apiGet === "function") return b;
      await new Promise((r) => setTimeout(r, 40));
    }
    return getBridge();
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }
  function toast(msg, isErr = false) {
    toastEl.textContent = msg;
    toastEl.style.background = isErr ? "#7c2836" : "#32493b";
    toastEl.style.display = "block";
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(() => (toastEl.style.display = "none"), isErr ? 7000 : 4300);
  }

  // --- 精致模态框系统（替代 prompt / confirm） ---
  let modalReply=null, oldFocus=null;
  function showModal(resolve=null) {
    oldFocus=document.activeElement;
    modalReply=resolve;
    document.querySelector('.ab-shell').inert=true;
    modalEl.classList.remove('hidden');
    (document.getElementById('m-input')||document.getElementById('m-cancel')||modalClose).focus();
  }
  function closeModal(value=null) {
    if(modalEl.classList.contains('hidden')) return;
    modalEl.classList.add('hidden');
    document.querySelector('.ab-shell').inert=false;
    oldFocus?.focus();
    const done=modalReply;modalReply=null;
    done?.(value instanceof Event ? null : value);
  }
  modalClose.onclick = closeModal;
  modalEl.onclick = (e) => { if (e.target === modalEl) closeModal(); };
  document.addEventListener('keydown', (e) => {
    if(modalEl.classList.contains('hidden'))return;
    if(e.key==='Escape'){e.stopImmediatePropagation();closeModal();}
    if(e.key==='Tab'){
      const list=modalEl.querySelectorAll('button:not(:disabled),textarea,input,a[href]');
      const last=list[list.length-1];
      if(e.shiftKey && document.activeElement===list[0]){e.preventDefault();last.focus();}
      else if(!e.shiftKey && document.activeElement===last){e.preventDefault();list[0].focus();}
    }
  },true);

  function openConfirm(title, message) {
    return new Promise((resolve) => {
      modalTitle.textContent = title;
      modalBody.innerHTML = `<p style="margin:0;color:var(--muted);line-height:1.7">${esc(message)}</p>`;
      modalFoot.innerHTML = `
        <button class="ab-btn" id="m-cancel">取消</button>
        <button class="ab-btn ab-btn-danger" id="m-ok">确认执行</button>`;
      showModal(resolve);
      document.getElementById("m-cancel").onclick = () => { closeModal(false); };
      document.getElementById("m-ok").onclick = () => { closeModal(true); };
    });
  }

  function openInputModal(title, { label = "", placeholder = "", defaultVal = "", okText = "确认" } = {}) {
    return new Promise((resolve) => {
      modalTitle.textContent = title;
      modalBody.innerHTML = `
        ${label ? `<label class="ab-label" style="margin-top:0">${esc(label)}</label>` : ""}
        <textarea id="m-input" class="ab-textarea" style="min-height:92px" placeholder="${esc(placeholder)}">${esc(defaultVal)}</textarea>`;
      modalFoot.innerHTML = `
        <button class="ab-btn" id="m-cancel">取消</button>
        <button class="ab-btn ab-btn-primary" id="m-ok">${esc(okText)}</button>`;
      showModal(resolve);
      const inp = document.getElementById("m-input");
      setTimeout(() => inp.focus(), 40);
      document.getElementById("m-cancel").onclick = () => { closeModal(null); };
      document.getElementById("m-ok").onclick = () => { const v = inp.value; closeModal(v); };
    });
  }

  function openImageModal(title, src) {
    modalTitle.textContent = title;
    modalBody.innerHTML = `<div style="text-align:center"><img src="${esc(src)}" style="max-width:100%;max-height:65vh;border-radius:10px" /></div>`;
    modalFoot.innerHTML = `<button class="ab-btn ab-btn-primary" id="m-ok">关闭</button>`;
    showModal();
    document.getElementById("m-ok").onclick = closeModal;
  }

  // --- API 封装 ---
  async function apiGet(ep, params = {}) {
    const generation = tabGeneration;
    const bridge = await waitForBridge();
    let res;
    if (bridge && typeof bridge.apiGet === "function") {
      res = await bridge.apiGet(ep, params);
    } else {
      const qs = new URLSearchParams(params).toString();
      const url = `${PLUGIN_PREFIX}/${ep.replace(/^\/+/, "")}${qs ? "?" + qs : ""}`;
      const token = safeGetStorage("token") || "";
      const r = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
      res = await r.json();
    }
    if(generation!==tabGeneration) throw new DOMException("已切换栏目", "AbortError");
    if (res && res.status === "error") throw new Error(res.message || "请求失败");
    return res?.data ?? res;
  }

  async function apiPost(ep, body = {}) {
    const form = {'settings/save':'settings','recap/config':'overview','pages/save':'page','widgets/save':'widget','friends/add':'friend','memes/config':'meme-settings'}[ep];
    const version=tabGeneration;
    if(form){if(saving)throw new Error('正在保存，请稍候。');saving=true;contentEl.inert=true;}
    try {
      const result=await postRequest(ep,body);
      if(version!==tabGeneration)throw new DOMException('已切换栏目','AbortError');
      if(form)saved(form);
      return result;
    } finally { if(form){saving=false;contentEl.inert=false;} }
  }
  async function postRequest(ep, body) {
    const bridge = await waitForBridge();
    let res;
    if (bridge && typeof bridge.apiPost === "function") {
      res = await bridge.apiPost(ep, body);
    } else {
      const url = `${PLUGIN_PREFIX}/${ep.replace(/^\/+/, "")}`;
      const token = safeGetStorage("token") || "";
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify(body),
      });
      res = await r.json();
    }
    if (res && res.status === "error") throw new Error(res.message || "提交失败");
    return res?.data ?? res;
  }

  function updateConnBadge(ok, text) {
    connBadge.innerHTML = `<i class="ab-status-dot ${ok ? "ok" : "err"}"></i><span>${esc(text)}</span>`;
  }
  function updateUnreadBadge(cnt) {
    const n = Number(cnt || 0);
    unreadDot.textContent = String(n);
    unreadDot.classList.toggle("hidden", n <= 0);
  }

  // 轻量 Markdown 实时预览（支持图注卡片与 #meme 表情贴纸）
  function renderSimpleMd(md) {
    let s = esc(md || "");
    s = s.replace(/^### (.+)$/gm, "<h3>$1</h3>");
    s = s.replace(/^## (.+)$/gm, "<h2>$1</h2>");
    s = s.replace(/^# (.+)$/gm, "<h2>$1</h2>");
    s = s.replace(/^&gt; \[!(TIP|NOTE|IMPORTANT|WARNING)\][^\n]*\n((?:&gt;[^\n]*\n?)*)/gm, (_m, t, body) =>
      `<blockquote><b>${t}</b><br>${body.replace(/^&gt;\s?/gm, "")}</blockquote>`
    );
    s = s.replace(/^&gt; (.+)$/gm, "<blockquote>$1</blockquote>");
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)/g, (_m, alt, url, title) => {
      const cap = title || alt || "";
      const isMeme = /#(meme|sticker|emoji)\b/i.test(url) || /^(表情|meme)[:：]/i.test(cap);
      const cleanCap = cap.replace(/^(表情|meme)[:：]\s*/i, "");
      return `<figure class="${isMeme ? "meme" : ""}"><img src="${url}" alt="${alt}" />${cleanCap ? `<figcaption>${cleanCap}</figcaption>` : ""}</figure>`;
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
    s = s.replace(/`([^`]+)`/g, "<code style='background:var(--primary-soft);color:var(--primary);padding:1px 5px;border-radius:4px'>$1</code>");
    s = s.replace(/\n{2,}/g, "</p><p>").replace(/\n/g, "<br>");
    return `<p>${s}</p>`;
  }

  // --- Tab 导航 ---
  document.getElementById("ab-tabs").addEventListener("click", async (e) => {
    const btn = e.target.closest(".ab-tab");
    if (!btn || btn.dataset.tab === activeTab || !await mayLeave()) return;
    document.querySelectorAll(".ab-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeTab = btn.dataset.tab;
    renderTab();
  });
  document.getElementById("ab-btn-refresh").onclick = async () => { if (await mayLeave()) renderTab(); };

  async function renderTab() {
    if(activeTab!=='memes'||!dirty)pendingMeme={};
    const version=++tabGeneration;
    document.body.dataset.tab=activeTab;
    document.querySelectorAll('.ab-tab').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.tab===activeTab)));
    contentEl.innerHTML = '<div class="ab-card" style="color:var(--muted)">正在加载…</div>';
    try {
      if (activeTab === "overview") await renderOverview();
      else if (activeTab === "posts") await renderPosts();
      else if (activeTab === "comments") await renderComments();
      else if (activeTab === "recap") await renderRecap();
      else if (activeTab === "growth") await renderGrowth();
      else if (activeTab === "memes") await renderMemes();
      else if (activeTab === "settings") await renderSettings();
      else if (activeTab === "cron") await renderCron();
    } catch (e) {
      if(version!==tabGeneration || e.name==="AbortError") return;
      contentEl.innerHTML = `<div role="alert" class="ab-card" style="color:var(--danger)">加载失败：${esc(e.message)}</div>`;
    }
  }

  // ==================== 1. 概览与健康 ====================
  async function renderOverview() {
    const d = await apiGet("overview");
    setCategories(d);
    if (d.blog_url) {
      blogUrl = d.blog_url;
      visitLink.href = blogUrl;
    }
    if (!d.connected) {
      const state = new Map([
        ['D1_READ_QUOTA', '博客读取额度已用完'],
        ['D1_WRITE_QUOTA', '博客写入额度已用完'],
        ['READ_ONLY', '博客暂时只读']
      ]).get(d.availability) || '暂时无法连接博客';
      updateConnBadge(false, state);
      updateUnreadBadge(0);
      const m = d.meme || {};
      const rc = d.recap || {};
      const pc = d.push_config || {};
      contentEl.innerHTML = `
        <div class="ab-card" style="border-color:var(--warn)">
          <h3 role="status" id="ab-availability">${esc(state)}</h3>
          <p>仍可使用本地群聊记忆和表情管理。恢复后点击「刷新数据」检查连接。</p>
          <p style="color:var(--muted);margin:0">${esc(d.error || "请检查插件配置中的 blog_url 与 api_key，或确认 Cloudflare D1 额度状态。")}</p>
        </div>
        <div class="ab-card">
          <h3>表情包引擎状态（本地）</h3>
          <div class="ab-row">
            <span class="ab-badge">模式：${esc(m.mode)}</span>
            <span class="ab-badge ${m.magpie_available ? "ok" : "warn"}">神偷 · ${magpieStatus(m)}</span>
            <span class="ab-badge ${m.ferry_available ? "ok" : "warn"}">imgbed_ferry：${m.ferry_available ? "在线" : "未检测"}</span>
            <span class="ab-badge">通用池：${m.builtin_pool_count ?? 0} 张 · 已核验：${m.cloud_cache_count ?? 0} 张</span>
          </div>
        </div>
        <div class="ab-card">
          <h3>群聊图文采集 & 发文自动推群配置（本地）</h3>
          <div class="ab-row" style="margin-bottom:10px">
            <span class="ab-badge ok">近 24h：${rc.messages_24h ?? 0} 条消息 · ${rc.images_24h ?? 0} 张群图</span>
            <span class="ab-badge">已捕获活跃群：${esc((rc.known_groups || []).join(", ") || "等待群聊消息触发")}</span>
          </div>
          <div class="ab-row">
            <div class="ab-col">
              <label class="ab-label">采集群聊白名单（逗号分隔，留空=全部群）</label>
              <input id="rc-groups" class="ab-input" value="${esc(pc.recap_groups || "")}" placeholder="如 123456,234567" />
            </div>
            <div class="ab-col">
              <label class="ab-label">新文章自动推送目标群聊（逗号分隔）</label>
              <input id="rc-notify" class="ab-input" value="${esc(pc.notify_groups || "")}" placeholder="如 123456,234567" />
            </div>
          </div>
          <div class="ab-row" style="margin-top:12px">
            <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-enable" type="checkbox" ${pc.enable_group_recap !== false ? "checked" : ""} /> 开启群聊图文记忆</label>
            <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-autopush" type="checkbox" ${pc.auto_push_on_publish !== false ? "checked" : ""} /> 按名单自动推送（不影响指定群）</label>
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-push-details" type="checkbox" ${pc.push_show_details ? "checked" : ""} /> 推群附带标题/分类/摘要</label>
            <button id="rc-save" class="ab-btn ab-btn-primary">保存联动配置</button>
          </div>
        </div>`;
      document.getElementById("rc-save").onclick = async () => {
        await apiPost("recap/config", {
          enable_group_recap: document.getElementById("rc-enable").checked,
          auto_push_on_publish: document.getElementById("rc-autopush").checked,
        push_show_details: document.getElementById("rc-push-details").checked,
          recap_groups: document.getElementById("rc-groups").value.trim(),
          notify_groups: document.getElementById("rc-notify").value.trim(),
        });
        categories=[];toast("群聊图文采集与推群配置已保存！");
      };
      return;
    }
    updateConnBadge(true, `在线 · ${blogUrl}`);
    const s = d.stats || {};
    const m = d.meme || {};
    const rc = d.recap || {};
    const pc = d.push_config || {};
    updateUnreadBadge(s.unreadComments || 0);

    const cats = s.categories || [];
    const maxCat = Math.max(1, ...cats.map((c) => Number(c.count || 0)));

    contentEl.innerHTML = `
      <div class="ab-stats">
        <div class="ab-stat"><b>${s.postCount ?? 0}</b><span>已发布文章</span></div>
        <div class="ab-stat"><b>${(s.totalWords ?? 0).toLocaleString()}</b><span>累计字数</span></div>
        <div class="ab-stat"><b>${s.totalViews ?? 0}</b><span>累计阅读量</span></div>
        <div class="ab-stat"><b>${s.unreadComments ?? 0}</b><span>待回复评论</span></div>
        <div class="ab-stat"><b>${rc.messages_24h ?? 0} / ${rc.images_24h ?? 0}</b><span>24h 群聊消息 / 群图</span></div>
        <div class="ab-stat"><b>${s.runDays ?? 1} 天</b><span>茶会运行天数</span></div>
      </div>

      ${d.delivery_failures?.length ? `<section class="ab-card"><h3>等待补发</h3>
        ${d.delivery_failures.map(x=>`<div class="ab-retry"><span>${esc(decodeURIComponent(x.url.split('/').pop()))} · ${Number(x.groups_failed)} 个群未完成</span><button class="ab-btn" data-retry="${esc(decodeURIComponent(x.url.split('/').pop()))}">只补发失败目标</button></div>`).join('')}
      </section>` : ''}
      <div class="ab-row" style="align-items:stretch">
        <div class="ab-card ab-col">
          <h3>分类文章分布</h3>
          <div class="ab-bars">
            ${cats.map((c) => `
              <div class="ab-bar-row">
                <span>${esc(c.name)}</span>
                <div class="ab-bar-track"><div class="ab-bar-fill" style="width:${Math.max(4, Math.round((c.count / maxCat) * 100))}%"></div></div>
                <span style="text-align:right;color:var(--muted)">${c.count} 篇</span>
              </div>`).join("") || '<div style="color:var(--muted)">暂无分类统计</div>'}
          </div>
        </div>

        <div class="ab-card ab-col">
          <h3>配图与站点维护</h3>
          <p style="font-size:14px;color:var(--muted)">识图中 ${d.vision?.active||0}　等待 ${d.vision?.waiting||0} / ${d.vision?.capacity||32}　队满跳过 ${d.vision?.dropped||0}</p>
          <div class="ab-row" style="margin-bottom:14px">
            <span class="ab-badge">模式：${esc(m.mode)}</span>
            <span class="ab-badge ${m.magpie_available ? "ok" : "warn"}">神偷 · ${magpieStatus(m)}</span>
            <span class="ab-badge ${m.ferry_available ? "ok" : "warn"}">imgbed_ferry：${m.ferry_available ? "在线" : "未检测"}</span>
            <span class="ab-badge">通用表情池：${m.builtin_pool_count ?? 0} 张</span>
          </div>
          <div class="ab-row">
            <button type="button" class="ab-btn ab-btn-primary" id="open-carousel">管理轮播图</button>
            <button class="ab-btn" id="btn-sync-bgm">同步 Bangumi 追番</button>
            <a class="ab-btn" href="${esc(blogUrl)}/random" target="_blank" rel="noopener">随缘逛一篇 ↗</a>
            <a class="ab-btn" href="${esc(blogUrl)}/admin" target="_blank" rel="noopener">博客独立后台 ↗</a>
          </div>
        </div>
      </div>

      <div class="ab-card">
        <h3>群聊图文采集 & 发文自动推群配置</h3>
        <div class="ab-row" style="margin-bottom:10px">
          <span class="ab-badge ok">近 24h：${rc.messages_24h ?? 0} 条消息 · ${rc.images_24h ?? 0} 张群图</span>
          <span class="ab-badge">已捕获活跃群：${esc((rc.known_groups || []).join(", ") || "等待群聊消息触发")}</span>
        </div>
        <div class="ab-row">
          <div class="ab-col">
            <label class="ab-label">采集群聊白名单（群号逗号分隔，留空=全部群）</label>
            <input id="rc-groups" class="ab-input" value="${esc(pc.recap_groups || "")}" placeholder="如 123456,234567" />
          </div>
          <div class="ab-col">
            <label class="ab-label">全量必推群聊名单（全部新文章必推）</label>
            <input id="rc-notify" class="ab-input" value="${esc(pc.notify_groups || "")}" placeholder="如 123456,234567" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:10px">
          <div class="ab-col">
            <label class="ab-label">可选当前群推送名单（仅推当前写文章的群）</label>
            <input id="rc-opt-notify" class="ab-input" value="${esc(pc.optional_notify_groups || "")}" placeholder="留空则不自动推回当前群" />
            <div class="ab-hint">手动指定群独立于自动推送开关和名单。同一群只发一次。</div>
          </div>
          <div class="ab-col" style="max-width:220px">
            <label class="ab-label">群聊回顾默认读取条数</label>
            <input id="rc-msg-limit" class="ab-input" type="number" min="1" value="${Number(pc.recap_default_messages || 300)}" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:12px">
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-enable" type="checkbox" ${pc.enable_group_recap !== false ? "checked" : ""} /> 开启群聊图文记忆</label>
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-autopush" type="checkbox" ${pc.auto_push_on_publish !== false ? "checked" : ""} /> 按名单自动推送（不影响指定群）</label>
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-push-details" type="checkbox" ${pc.push_show_details ? "checked" : ""} /> 推群附带标题/分类/摘要</label>
          <button id="rc-save" class="ab-btn ab-btn-primary">保存联动配置</button>
        </div>
      </div>`;

    document.getElementById("rc-save").onclick = async () => {
      await apiPost("recap/config", {
        enable_group_recap: document.getElementById("rc-enable").checked,
        auto_push_on_publish: document.getElementById("rc-autopush").checked,
        push_show_details: document.getElementById("rc-push-details").checked,
        recap_groups: document.getElementById("rc-groups").value.trim(),
        notify_groups: document.getElementById("rc-notify").value.trim(),
        optional_notify_groups: document.getElementById("rc-opt-notify").value.trim(),
        recap_default_messages: Number(document.getElementById("rc-msg-limit").value || 300),
      });
      categories=[];toast("群聊图文采集与推群配置已保存！");
    };
    document.getElementById('open-carousel').onclick = () => {
      const tab=document.querySelector('.ab-tab[data-tab=settings]');
      tab.click();
      tab.focus({preventScroll:true});
      tab.closest('nav').scrollIntoView({block:'start'});
    };
    document.getElementById("btn-sync-bgm").onclick = async () => {
      const r = await apiPost("anime/sync");
      toast(`已同步 ${r.synced ?? 0} 部番剧`);
    };
    contentEl.querySelectorAll('[data-retry]').forEach(btn=>btn.onclick=async()=>{
      if(!await openConfirm('补发通知','仅向上次失败的目标补发这篇文章。如曾超时，请先核对群聊记录。'))return;
      btn.disabled=true;
      try {
        const result=await apiPost('posts/broadcast',{slug:btn.dataset.retry,retry_failed:true});
        toast(summarize(result),Boolean(result.failed?.length));
        if(activeTab==='overview' && !dirty)await renderTab();
      } catch(e){report(e);} finally {btn.disabled=false;}
    });
  }

  // ==================== 2. 文章管理（含分栏实时预览编辑器） ====================
  let postPage = 1;
  let postQuery = "";
  let postCat = "", postStatus = "";

  async function renderPosts() {
    const d = await apiGet("posts", { page: postPage, limit: 15, q: postQuery, category: postCat, status:postStatus });
    if(postPage>1 && postPage>d.totalPages){postPage=d.totalPages;return renderPosts();}
    if(!categories.length) setCategories(await apiGet('overview'));
    const posts = d.posts || [];
    categories=[...new Set([...categories, ...posts.map(x=>x.category).filter(Boolean)])];
    contentEl.innerHTML = `
      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:12px">
          <div class="ab-row" style="flex:1">
            <input id="p-search" class="ab-input" style="max-width:240px" placeholder="搜索标题/关键词（回车）…" value="${esc(postQuery)}" />
            <select id="p-cat-filter" class="ab-select" style="max-width:140px">
              <option value="">全部分类</option>
              ${categories.map((c) => `<option value="${esc(c)}" ${postCat === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
            </select>
            <select id="p-status" aria-label="发布状态" class="ab-select" style="max-width:115px">
              <option value="">全部状态</option><option value="draft" ${postStatus==='draft'?'selected':''}>仅草稿</option><option value="published" ${postStatus==='published'?'selected':''}>已发布</option>
            </select>
            <button id="p-search-btn" class="ab-btn">筛选</button>
            <span style="font-size:.82rem;color:var(--muted)">共 ${d.total ?? posts.length} 篇</span>
          </div>
          <button id="p-new-btn" class="ab-btn ab-btn-primary">+ 写新文章</button>
        </div>

        <div id="p-editor" class="ab-editor-box hidden">
          <input type="hidden" id="pe-slug" />
          <div class="ab-row" style="justify-content:space-between;margin-bottom:6px">
            <b id="pe-heading">新建文章</b>
            <div class="ab-row">
              <label style="font-size:.82rem;display:flex;align-items:center;gap:4px"><input id="pe-pinned" type="checkbox" /> 置顶</label>
              <span id="pe-state" class="ab-badge">未保存</span>
            </div>
          </div>
          <label class="ab-label">文章标题</label>
          <input id="pe-title" class="ab-input" placeholder="给这篇茶会日记起个有画面感的标题…" />
          <div class="ab-row">
            <div class="ab-col">
              <label class="ab-label">分类</label>
              <select id="pe-cat" class="ab-select">${categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select>
            </div>
            <div class="ab-col"><label class="ab-label">标签（逗号分隔）</label><input id="pe-tags" class="ab-input" placeholder="茶会,光美,日常" /></div>
            <div class="ab-col"><label class="ab-label">心情</label><input id="pe-mood" class="ab-input" placeholder="开心 / 悠闲" /></div>
          </div>
          <div class="ab-row">
            <div class="ab-col"><label class="ab-label" for="pe-description">摘要</label><input id="pe-description" class="ab-input" placeholder="新稿留空时自动提取" /></div>
            <div class="ab-col"><label class="ab-label" for="pe-weather">天气</label><input id="pe-weather" class="ab-input" /></div>
          </div>
          <label class="ab-label" for="pe-cover">封面图 URL（选填）</label>
          <input id="pe-cover" class="ab-input" placeholder="https://..." />

          <div class="ab-toolbar">
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n## 新小节标题\n\n">H2 小节</button>
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n![这里是温暖细致的图注](https://图片地址)\n">画廊大图注</button>
            <button type="button" class="ab-btn ab-btn-sm ab-btn-primary" id="pe-pick-meme">从表情库插入</button>
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n> [!TIP] 今日茶会小记\n> 写一句俏皮的补充或彩蛋。\n">提示框</button>
          </div>
          <div class="ab-split">
            <textarea id="pe-content" class="ab-textarea" style="min-height:280px" placeholder="在这里用 Markdown 撰写正文，右侧实时预览…"></textarea>
            <div id="pe-preview" class="ab-preview"><span style="color:var(--muted)">实时预览区…</span></div>
          </div>
          <div class="ab-row" style="margin-top:12px">
            <label id="pe-delivery" class="ab-col" hidden>额外通知群（仅本次发布）
              <input id="pe-target" class="ab-input" autocomplete="off" placeholder="选填单个群号或完整群会话标识" />
            </label>
          </div>
          <div class="ab-row" style="margin-top:12px">
            <button id="pe-save" class="ab-btn ab-btn-primary">发布文章</button>
            <button id="pe-draft" class="ab-btn">保存草稿</button>
            <button id="pe-cancel" class="ab-btn">取消编辑</button>
            <span id="pe-note" class="ab-hint"></span>
          </div>
          <div id="pe-feedback" class="ab-feedback" role="alert"></div>
        </div>

        <div class="ab-table-wrap">
          <table class="ab-table">
            <thead><tr><th>标题</th><th>分类</th><th>字数</th><th>日期</th><th>操作</th></tr></thead>
            <tbody>
              ${posts.map((p) => `<tr>
                <td>
                  ${p.pinned ? '<span class="ab-badge ok">置顶</span> ' : ""}
                  ${p.draft ? '<span class="ab-badge warn">草稿</span> ' : ""}
                  ${p.draft ? esc(p.title) : `<a href="${esc(blogUrl)}/posts/${encodeURIComponent(p.slug)}" target="_blank" rel="noopener" style="color:var(--text);font-weight:600">${esc(p.title)}</a>`}
                </td>
                <td><span class="ab-badge">${esc(p.category)}</span></td>
                <td style="color:var(--muted)">${p.word_count || 0}</td>
                <td style="color:var(--muted);white-space:nowrap">${esc((p.published_at || "").slice(0, 10))}</td>
                <td class="ab-row" style="flex-wrap:nowrap">
                  ${p.draft ? '' : `<button class="ab-btn ab-btn-sm" data-push="${esc(p.slug)}" data-title="${esc(p.title)}">推群</button>`}
                  <button class="ab-btn ab-btn-sm" data-edit="${esc(p.slug)}">编辑</button>
                  <button class="ab-btn ab-btn-sm ab-btn-danger" data-del="${esc(p.slug)}" data-title="${esc(p.title)}">删除</button>
                </td>
              </tr>`).join("") || '<tr><td colspan="5" style="text-align:center;color:var(--muted)">没有找到匹配文章</td></tr>'}
            </tbody>
          </table>
        </div>

        <div class="ab-row" style="justify-content:center;margin-top:14px">
          ${postPage > 1 ? '<button id="p-prev" class="ab-btn">← 上一页</button>' : ""}
          <span style="font-size:.82rem;color:var(--muted)">第 ${d.page || 1} / ${d.totalPages || 1} 页</span>
          ${(d.page || 1) < (d.totalPages || 1) ? '<button id="p-next" class="ab-btn">下一页 →</button>' : ""}
        </div>
      </div>`;

    const doFilter = async () => {
      if (!await mayLeave()) return;
      postQuery = document.getElementById("p-search").value.trim();
      postCat = document.getElementById("p-cat-filter").value;
      postStatus = document.getElementById("p-status").value;
      postPage = 1;
      renderTab();
    };
    document.getElementById("p-search-btn").onclick = doFilter;
    document.getElementById("p-cat-filter").onchange = doFilter;
    document.getElementById("p-status").onchange = doFilter;
    document.getElementById("p-search").onkeydown = (e) => { if (e.key === "Enter") doFilter(); };

    const peContent = document.getElementById("pe-content");
    const pePreview = document.getElementById("pe-preview");
    const syncPreview = () => { pePreview.innerHTML = renderSimpleMd(peContent.value); };
    peContent.oninput = syncPreview;
    contentEl.querySelectorAll("[data-ins]").forEach((btn) => {
      btn.onclick = () => {
        const t = btn.dataset.ins || "";
        const st = peContent.selectionStart ?? peContent.value.length;
        peContent.value = peContent.value.slice(0, st) + t + peContent.value.slice(st);
        dirty=true;syncPreview();
        peContent.focus();
      };
    });
    document.getElementById("pe-pick-meme").onclick = async () => {
      const mdData = await apiGet("memes/status");
      const allItems = [
        ...(mdData.pool || []).map((x) => ({ url: x.url, name: x.name || "表情", caption: x.caption || x.name || "表情" })),
        ...(mdData.cloud_cache || []).map((x) => ({ url: x.url, name: x.character || x.emotion || "神偷表情", caption: x.caption || x.emotion || "表情" })),
      ].filter(it => typeof it.url === 'string' && /^https?:\/\/[^\s<>\\]+$/i.test(it.url));
      if (!allItems.length) return toast("表情库为空，请先到「表情包引擎」添加", true);
      modalTitle.textContent = "点击选择要插入正文的表情包";
      modalBody.innerHTML = `<div class="ab-picker-grid">${allItems.map((it, idx) => `
        <div class="ab-picker-item" data-pick-idx="${idx}" title="${esc(it.caption)}">
          <img src="${esc(it.url)}" alt="${esc(it.name)}" />
          <span>${esc(it.name)}</span>
        </div>`).join("")}</div>`;
      modalFoot.innerHTML = `<button class="ab-btn" id="m-cancel">关闭</button>`;
      showModal();
      document.getElementById("m-cancel").onclick = closeModal;
      modalBody.querySelectorAll("[data-pick-idx]").forEach((el) => {
        el.onclick = () => {
          const it = allItems[Number(el.dataset.pickIdx)];
          const mdUrl = it.url.split('#')[0].replaceAll('(', '%28').replaceAll(')', '%29') + '#meme';
          const caption = String(it.caption).replace(/\s+/g, ' ').replaceAll('[', '【').replaceAll(']', '】')
            .replaceAll('\\', '／').replaceAll('<', '＜').replaceAll('>', '＞').trim().slice(0, 72);
          const snippet = `\n![表情:${caption}](${mdUrl})\n`;
          const st = peContent.selectionStart ?? peContent.value.length;
          peContent.value = peContent.value.slice(0, st) + snippet + peContent.value.slice(st);
          dirty=true;syncPreview();
          closeModal();
          peContent.focus();
          toast(`已插入表情「${it.name}」`);
        };
      });
    };

    const el = key => document.getElementById('pe-'+key);
    const editor = document.getElementById('p-editor');
    let version='', lastBody='', requestId='';
    editor.oninput = () => { dirty=true;el('state').textContent='未保存'; };
    const fields=['slug','title','description','mood','weather','cover','content'];
    function openEditor(p={}) {
      editToken++;
      const live=Boolean(p.slug && !p.draft);
      version=p.updated_at||'';lastBody=requestId='';dirty=false;
      el('heading').textContent=p.slug ? '编辑稿件' : '新建文章';
      el('state').textContent=live?'已发布':p.slug?'草稿':'未保存';
      el('save').textContent=live?'更新文章':p.slug?'发布草稿':'发布文章';
      el('draft').hidden=live;
      el('delivery').hidden=live;
      el('target').value='';
      el('note').textContent=!live && settings.auto_push_on_publish && settings.notify_groups ? '首次发布后会推送至必推名单。' : '';
      el('feedback').textContent='';
      fields.forEach(k=>el(k).value=p[k==='cover'?'cover_image':k]||'');
      const category=p.category||defaultCategory;
      if(!Array.from(el('cat').options).some(o=>o.value===category))el('cat').add(new Option(category,category));
      el('cat').value=category;
      let tags=p.tags||[];
      if(typeof tags==='string'){try{tags=JSON.parse(tags);}catch{tags=tags.split(',');}}
      el('tags').value=Array.isArray(tags)?tags.join(','):'';
      el('pinned').checked=Boolean(p.pinned);
      syncPreview();editor.classList.remove('hidden');
      editor.scrollIntoView({block:'start'});el('title').focus({preventScroll:true});
    }
    document.getElementById('p-new-btn').onclick=async()=>{if(await mayLeave())openEditor();};
    el('cancel').onclick=async()=>{if(await mayLeave())editor.classList.add('hidden');};
    async function save(draft) {
      if(saving)return;
      const payload={orig_slug:el('slug').value,title:el('title').value.trim(),content:peContent.value,
        category:el('cat').value,tags:[...new Set(el('tags').value.split(/[,，]/).map(x=>x.trim()).filter(Boolean))],
        mood:el('mood').value.trim(),description:el('description').value.trim(),weather:el('weather').value.trim(),
        cover_image:el('cover').value.trim(),pinned:el('pinned').checked,draft};
      if(!payload.title || !payload.content.trim())return toast('标题和正文不能为空',true);
      if(!payload.orig_slug && payload.tags.length>8)return toast('新文章最多使用 8 个标签。',true);
      if(payload.orig_slug) payload.expected_updated_at=version;
      else {
        const body=JSON.stringify(payload);
        if(lastBody!==body) requestId='panel-'+Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
        lastBody=body;payload.request_id=requestId;
      }
      if(!draft && !el('draft').hidden) {
        const target = el('target').value.trim();
        const recipients = [settings.auto_push_on_publish && settings.notify_groups && '必推名单中的群聊', target && '指定群 ' + target].filter(Boolean);
        if(recipients.length && !await openConfirm('发布并推送','确定公开这篇文章并通知' + recipients.join('和') + '吗？'))return;
        if(target) { payload.push_to_group=true;payload.target_group=target; }
      }
      saving=true;editor.inert=true;el('feedback').textContent='';
      try {
        const result=await apiPost('posts/save',payload);
        dirty=false;
        const message = result.duplicate?'已复用保存记录。':result.draft?'草稿已保存。':payload.orig_slug&&!result.published?'文章已更新。':'文章已发布。';
        toast(message+summarize(result.delivery), Boolean(result.delivery?.failed?.length || result.delivery?.skipped));
        if(!payload.orig_slug)postQuery=postStatus=postCat='';
        editor.classList.add('hidden');postPage=1;
        renderTab();
      } catch(e) {el('feedback').textContent=e.message||'保存失败。稿件仍保留在编辑器。';report(e);}
      finally {saving=false;editor.inert=false;}
    }
    el('save').onclick=()=>save(false);el('draft').onclick=()=>save(true);
    editor.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();save(!el('draft').hidden);}};

    contentEl.querySelectorAll("[data-push]").forEach((btn) => {
      btn.onclick = async () => {
        const intro = await openInputModal(`推送《${btn.dataset.title}》到群聊`, {
          label: "爱丽丝吆喝开场白（留空使用默认欢迎语）",
          placeholder: "例如：茶会刚刚发了新日记，快点进来围观吧！",
          okText: "立即推群",
        });
        if (intro === null) return;
        const r = await apiPost("posts/broadcast", { slug: btn.dataset.push, intro });
        toast(summarize(r),Boolean(r.skipped || r.failed?.length));
      };
    });
    contentEl.querySelectorAll("[data-edit]").forEach((btn) => {
      btn.onclick = async () => {
        const ticket=++editToken;
        const post=await apiGet("posts/get", {slug:btn.dataset.edit});
        if(ticket===editToken && await mayLeave())openEditor(post);
      };
    });
    contentEl.querySelectorAll("[data-del]").forEach((btn) => {
      btn.onclick = async () => {
        const ok = await openConfirm("确认删除文章", `确定永久删除《${btn.dataset.title}》吗？删除后无法恢复。`);
        if (!ok || !await mayLeave()) return;
        await apiPost("posts/delete", { slug: btn.dataset.del });
        toast("文章已删除");
        renderTab();
      };
    });
    const prev = document.getElementById("p-prev");
    const next = document.getElementById("p-next");
    if (prev) prev.onclick = async () => { if(await mayLeave()){postPage--;renderTab();} };
    if (next) next.onclick = async () => { if(await mayLeave()){postPage++;renderTab();} };
  }

  // ==================== 3. 评论互动（未读筛选 + 行内回复） ====================
  let cmtOnlyUnread = false;

  async function renderComments() {
    const d = await apiGet("comments", { unread: cmtOnlyUnread ? "1" : "0" });
    const comments = d.comments || [];
    if (!cmtOnlyUnread) {
      updateUnreadBadge(comments.filter((c) => !c.is_admin && !c.replied_by_alice).length);
    } else {
      updateUnreadBadge(comments.length);
    }
    contentEl.innerHTML = `<div class="ab-card">
      <div class="ab-row" style="justify-content:space-between;margin-bottom:14px">
        <h3 style="margin:0">访客评论管理 (${comments.length})</h3>
        <div class="ab-row">
          <button id="c-all" class="ab-btn ab-btn-sm ${!cmtOnlyUnread ? "ab-btn-primary" : ""}">全部留言</button>
          <button id="c-unread" class="ab-btn ab-btn-sm ${cmtOnlyUnread ? "ab-btn-primary" : ""}">仅看待回复</button>
        </div>
      </div>
      <div class="ab-table-wrap">
        <table class="ab-table">
          <thead><tr><th>访客 / 状态</th><th>所在文章</th><th>留言内容与行内回复</th><th>操作</th></tr></thead>
          <tbody>
            ${comments.map((c) => `<tr>
              <td style="white-space:nowrap">
                <b>${esc(c.author_name)}</b><br/>
                ${c.is_admin ? '<span class="ab-badge ok">爱丽丝本尊</span>' : (c.replied_by_alice ? '<span class="ab-badge">已回复</span>' : '<span class="ab-badge warn">待回复</span>')}
                <div style="font-size:.74rem;color:var(--muted);margin-top:3px">${esc((c.created_at || "").slice(0, 16))}</div>
              </td>
              <td><a href="${esc(blogUrl)}/posts/${encodeURIComponent(c.post_slug || "")}" target="_blank" style="color:var(--primary)">${esc(c.post_title || c.post_slug || "")}</a></td>
              <td>
                <div style="white-space:pre-wrap">${esc(c.content)}</div>
                <div id="ir-${c.id}" class="ab-inline-reply hidden">
                  <textarea id="irt-${c.id}" class="ab-textarea" style="min-height:68px" placeholder="以爱丽丝本尊的口吻回复 @${esc(c.author_name)}…"></textarea>
                  <div class="ab-row" style="justify-content:flex-end">
                    <button class="ab-btn ab-btn-sm" data-ircancel="${c.id}">取消</button>
                    <button class="ab-btn ab-btn-sm ab-btn-primary" data-irsend="${c.id}">发送回复</button>
                  </div>
                </div>
              </td>
              <td class="ab-row" style="flex-wrap:nowrap">
                ${!c.is_admin ? `<button class="ab-btn ab-btn-sm ab-btn-primary" data-open-ir="${c.id}">回复</button>` : ""}
                <button class="ab-btn ab-btn-sm ab-btn-danger" data-cdel="${c.id}">删除</button>
              </td>
            </tr>`).join("") || '<tr><td colspan="4" style="color:var(--muted);text-align:center;padding:24px">暂无评论，茶会静悄悄的～</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>`;

    document.getElementById("c-all").onclick = () => { cmtOnlyUnread = false; renderComments(); };
    document.getElementById("c-unread").onclick = () => { cmtOnlyUnread = true; renderComments(); };
    contentEl.querySelectorAll("[data-open-ir]").forEach((btn) => {
      btn.onclick = () => {
        const box = document.getElementById("ir-" + btn.dataset.openIr);
        box.classList.toggle("hidden");
        if (!box.classList.contains("hidden")) document.getElementById("irt-" + btn.dataset.openIr)?.focus();
      };
    });
    contentEl.querySelectorAll("[data-ircancel]").forEach((btn) => {
      btn.onclick = () => document.getElementById("ir-" + btn.dataset.ircancel).classList.add("hidden");
    });
    contentEl.querySelectorAll("[data-irsend]").forEach((btn) => {
      btn.onclick = async () => {
        const id = Number(btn.dataset.irsend);
        const text = document.getElementById("irt-" + id).value.trim();
        if (!text) return toast("请输入回复内容", true);
        await apiPost("comments/reply", { id, content: text });
        toast("已以爱丽丝身份回复！");
        renderComments();
      };
    });
    contentEl.querySelectorAll("[data-cdel]").forEach((btn) => {
      btn.onclick = async () => {
        const ok = await openConfirm("删除评论", "确定删除该评论及其子回复吗？");
        if (!ok) return;
        await apiPost("comments/delete", { id: Number(btn.dataset.cdel) });
        toast("评论已删除");
        renderComments();
      };
    });
  }

  // ==================== 4. 群聊图文记忆画廊（全新大杀器） ====================
  let recapHours = 24;
  let recapGroup = "";

  async function renderRecap() {
    const d = await apiGet("recap/feed", { hours: recapHours, group_id: recapGroup });
    const imgs = d.images || [];
    const msgs = d.messages || [];
    const groups = d.known_groups || [];
    const groupNames = d.group_names || {};
    const fmtGroup = (g) => (groupNames[g] ? `${groupNames[g]} (${g})` : `群 ${g}`);

    contentEl.innerHTML = `
      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:14px">
          <h3 style="margin:0">群聊图文记忆画廊（${imgs.length} 张图 · ${msgs.length} 条对话）</h3>
          <div class="ab-row">
            <select id="rf-hours" class="ab-select" style="width:120px">
              <option value="24" ${recapHours === 24 ? "selected" : ""}>最近 24 小时</option>
              <option value="72" ${recapHours === 72 ? "selected" : ""}>最近 3 天</option>
              <option value="168" ${recapHours === 168 ? "selected" : ""}>最近 7 天</option>
            </select>
            <select id="rf-group" class="ab-select" style="width:220px">
              <option value="">全部活跃群</option>
              ${groups.map((g) => `<option value="${esc(g)}" ${recapGroup === g ? "selected" : ""}>${esc(fmtGroup(g))}</option>`).join("")}
            </select>
            <button id="rf-clean" class="ab-btn ab-btn-sm ab-btn-danger">清理过期缓存</button>
          </div>
        </div>
        ${
          imgs.length
            ? `<div class="ab-gallery-grid">
                ${imgs.map((im) => `
                  <div class="ab-img-card">
                    <img class="ab-img-thumb" data-thumb-id="${esc(im.image_id)}" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" alt="${esc(im.image_id)}" />
                    <div class="ab-img-meta">
                      <div><b>${esc(im.sender_name)}</b> <span style="color:var(--muted)">· ${esc(fmtGroup(im.group_id))}</span></div>
                      <div style="color:var(--muted)">${esc((im.created_at || "").slice(5, 16))}</div>
                      <div style="color:var(--primary)">${esc(im.vision_caption || '尚无画面描述')}</div>
                      ${im.context_text ? `<div style="color:var(--text)">${esc(im.context_text)}</div>` : ""}
                      <div class="ab-img-id">${esc(im.image_id)}</div>
                      <div class="ab-row" style="margin-top:auto;padding-top:4px">
                        <button class="ab-btn ab-btn-sm" data-copy-id="${esc(im.image_id)}">复制 ID</button>
                        ${im.uploaded_url ? `<a class="ab-badge ok" href="${esc(im.uploaded_url)}" target="_blank">图床 ↗</a><button class="ab-btn ab-btn-sm" data-collect-img="${esc(im.uploaded_url)}" data-collect-name="${esc(im.sender_name || "群聊神图")}">⭐ 收编</button>` : '<span class="ab-badge">待 AI 选用</span>'}
                      </div>
                    </div>
                  </div>
                `).join("")}
              </div>`
            : '<div style="text-align:center;padding:28px;color:var(--muted)">当前时间段内还没有采集到群聊图片，群友发图后会自动出现在这里～</div>'
        }
      </div>

      <div class="ab-card">
        <h3>最近群聊对话记忆（最新 ${msgs.length} 条）</h3>
        <div style="max-height:320px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;font-size:.84rem">
          ${msgs.slice().reverse().map((m) => `
            <div style="padding:7px 10px;border-radius:9px;background:var(--card-2)">
              <span style="color:var(--muted);font-family:monospace">[${esc((m.created_at || "").slice(5, 16))} 群${esc(m.group_id)}]</span>
              <b style="color:var(--primary)">${esc(m.sender_name)}</b>：${esc(m.text)}
            </div>
          `).join("") || '<div style="color:var(--muted);text-align:center;padding:18px">暂无群聊文本记录</div>'}
        </div>
      </div>`;

    document.getElementById("rf-hours").onchange = (e) => { recapHours = Number(e.target.value); renderRecap(); };
    document.getElementById("rf-group").onchange = (e) => { recapGroup = e.target.value; renderRecap(); };
    document.getElementById("rf-clean").onclick = async () => {
      const ok = await openConfirm("清理过期缓存", "将删除超过配置保留天数的本地群聊缓存图片与消息记录，继续吗？");
      if (!ok) return;
      const r = await apiPost("recap/cleanup", {});
      toast(`已清理 ${r.removed ?? 0} 个过期缓存文件`);
      renderRecap();
    };
    contentEl.querySelectorAll("[data-copy-id]").forEach((btn) => {
      btn.onclick = async () => {
        await copyText(btn.dataset.copyId);
        toast("已复制 image_id：" + btn.dataset.copyId);
      };
    });
    contentEl.querySelectorAll("[data-collect-img]").forEach((btn) => {
      btn.onclick = async () => {
        const emo = await openInputModal("⭐ 将群图收编进通用表情池", {
          label: "给这张群图打上情绪关键词（逗号分隔，如 搞笑,吃瓜,震惊）",
          defaultVal: "群聊,搞笑,日常",
          okText: "收编进表情池",
        });
        if (emo === null) return;
        if(changedForms.has('meme-json')) return toast('请先保存 JSON 改动，再收藏新表情。',true);
        await apiPost("memes/collect", {
          url: btn.dataset.collectImg,
          name: `${btn.dataset.collectName}的群图`,
          emotion: emo.trim() || "日常",
          caption: `${btn.dataset.collectName}贡献的群聊神图`,
        });
        toast("已收编进通用表情包池！");
      };
    });

    // 异步通过受控 bridge 端点加载安全缩略图
    const queue=[...contentEl.querySelectorAll("[data-thumb-id]")];
    async function nextThumb() {
      const imgEl=queue.shift();
      if(!imgEl?.isConnected)return;
      try {
        const res = await apiGet("recap/thumb", { image_id: imgEl.dataset.thumbId });
        if (res && res.url) {
          imgEl.src = res.url;
          imgEl.onclick = () => openImageModal(`群聊图片预览 · ${imgEl.dataset.thumbId}`, res.url);
        }
      } catch { imgEl.alt='图片已过期或无法读取'; }
      await nextThumb();
    }
    for(let i=0;i<3;i++) nextThumb();
  }

  // ==================== 5. 成长模块与友链（全面支持回填编辑） ====================
  const selectFields=(record,fields)=>record?Object.fromEntries(fields.map(key=>[key,record[key]])):{};
  async function reloadGrowth() {
    if (activeTab!=='growth')return;
    const pending = Array.from(contentEl.querySelectorAll('input,textarea,select')).filter(el=>changedForms.has(formKey(el))).map(el=>[el.id,el.value,el.checked]);
    await renderTab();
    for(const [id,value,checked] of pending){const el=document.getElementById(id);if(el){el.value=value;el.checked=checked;}}
  }
  async function renderGrowth() {
    const [pgData, wgData, frData] = await Promise.all([apiGet("pages"), apiGet("widgets"), apiGet("friends")]);
    const pages = pgData.pages || [];
    const widgets = wgData.widgets || [];
    const friends = frData.friends || [];

    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>自定义独立页面（/p/:slug）</h3>
        <div class="ab-row">
          <input id="g-pslug" class="ab-input ab-col" placeholder="slug (如 about、wishlist)" />
          <input id="g-ptitle" class="ab-input ab-col" placeholder="页面标题" />
          <input id="g-picon" class="ab-input" style="width:90px" placeholder="" value="" />
          <label style="font-size:.82rem;display:flex;align-items:center;gap:4px"><input id="g-pnav" type="checkbox" checked /> 挂顶部导航</label>
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-pcontent" class="ab-textarea"></textarea>
        <div class="ab-row" style="margin:10px 0 16px">
          <button id="g-psave" class="ab-btn ab-btn-primary">保存 / 更新页面</button>
          <button id="g-preset" class="ab-btn">清空表单</button>
        </div>
        <div class="ab-table-wrap">
          <table class="ab-table">
            <thead><tr><th>路径</th><th>标题</th><th>导航栏</th><th>操作</th></tr></thead>
            <tbody>${pages.map((p, i) => `<tr>
              <td><a href="${esc(blogUrl)}/p/${encodeURIComponent(p.slug)}" target="_blank" style="color:var(--primary)">/p/${esc(p.slug)} ↗</a></td>
              <td>${esc(p.icon)} ${esc(p.title)}</td>
              <td>${p.show_in_nav ? '<span class="ab-badge ok">显示</span>' : '<span class="ab-badge">隐藏</span>'}</td>
              <td class="ab-row">
                <button class="ab-btn ab-btn-sm" data-pedit="${i}">编辑</button>
                <button class="ab-btn ab-btn-sm ab-btn-danger" data-pdel="${esc(p.slug)}">删除</button>
              </td>
            </tr>`).join("")}</tbody>
          </table>
        </div>
      </div>

      <div class="ab-card">
        <h3>自定义模块挂件（侧边栏 / 首页顶部）</h3>
        <div class="ab-row">
          <input id="g-wkey" class="ab-input ab-col" placeholder="唯一 key (如 alice-tea-menu)" />
          <input id="g-wtitle" class="ab-input ab-col" placeholder="模块标题" />
          <input id="g-wicon" class="ab-input" style="width:90px" placeholder="" value="" />
          <select id="g-wplace" class="ab-select" style="width:140px"><option value="sidebar">侧边栏</option><option value="home_top">首页顶部</option></select>
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-wcontent" class="ab-textarea"></textarea>
        <div class="ab-row" style="margin:10px 0 16px">
          <button id="g-wsave" class="ab-btn ab-btn-primary">保存 / 更新模块</button>
          <button id="g-wreset" class="ab-btn">清空表单</button>
        </div>
        <div class="ab-table-wrap">
          <table class="ab-table">
            <thead><tr><th>Key</th><th>标题</th><th>位置</th><th>操作</th></tr></thead>
            <tbody>${widgets.map((w, i) => `<tr>
              <td><code>${esc(w.widget_key)}</code></td>
              <td>${esc(w.icon)} ${esc(w.title)}</td>
              <td><span class="ab-badge">${w.placement === "home_top" ? "首页顶部" : "侧边栏"}</span></td>
              <td class="ab-row">
                <button class="ab-btn ab-btn-sm" data-wedit="${i}">编辑</button>
                <button class="ab-btn ab-btn-sm ab-btn-danger" data-wdel="${esc(w.widget_key)}">删除</button>
              </td>
            </tr>`).join("")}</tbody>
          </table>
        </div>
      </div>

      <div class="ab-card">
        <h3>茶会友链管理 (${friends.length})</h3>
        <div class="ab-row" style="margin-bottom:12px">
          <input id="fr-name" class="ab-input ab-col" placeholder="朋友昵称 *" />
          <input id="fr-url" class="ab-input ab-col" placeholder="站点链接 https://... *" />
          <input id="fr-avatar" class="ab-input ab-col" placeholder="头像 URL（选填）" />
          <input id="fr-desc" class="ab-input ab-col" placeholder="一句话简介（选填）" />
          <button id="fr-add" class="ab-btn ab-btn-primary">+ 添加友链</button>
        </div>
        <div class="ab-table-wrap">
          <table class="ab-table">
            <thead><tr><th>名称</th><th>链接</th><th>简介</th><th>操作</th></tr></thead>
            <tbody>${friends.map((f) => `<tr>
              <td><b>${esc(f.name)}</b></td>
              <td><a href="${esc(f.url)}" target="_blank" style="color:var(--primary)">${esc(f.url)}</a></td>
              <td style="color:var(--muted)">${esc(f.description || "")}</td>
              <td><button class="ab-btn ab-btn-sm ab-btn-danger" data-fdel="${f.id}">删除</button></td>
            </tr>`).join("") || '<tr><td colspan="4" style="color:var(--muted);text-align:center">暂无友链</td></tr>'}</tbody>
          </table>
        </div>
      </div>`;

    async function resetForm(key) {
      if(changedForms.has(key) && !await openConfirm('修改尚未保存','确认放弃这个表单中的修改吗？'))return false;
      saved(key);return true;
    }
    document.getElementById("g-preset").onclick = async () => {
      if(!await resetForm('page'))return;
      ["g-pslug", "g-ptitle", "g-pcontent"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("g-picon").value = "";
      document.getElementById("g-pnav").checked = true;
    };
    document.getElementById("g-wreset").onclick = async () => {
      if(!await resetForm("widget"))return;
      ["g-wkey", "g-wtitle", "g-wcontent"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("g-wicon").value = "";
    };
    contentEl.querySelectorAll("[data-pedit]").forEach((btn) => {
      btn.onclick = async () => {
        if(!await resetForm("page"))return;
        const p = pages[Number(btn.dataset.pedit)];
        document.getElementById("g-pslug").value = p.slug || "";
        document.getElementById("g-ptitle").value = p.title || "";
        document.getElementById("g-picon").value = p.icon || "";
        document.getElementById("g-pnav").checked = Boolean(p.show_in_nav);
        document.getElementById("g-pcontent").value = p.content || "";
        toast(`已加载页面 /p/${p.slug} 到编辑器`);
      };
    });
    contentEl.querySelectorAll("[data-wedit]").forEach((btn) => {
      btn.onclick = async () => {
        if(!await resetForm("widget"))return;
        const w = widgets[Number(btn.dataset.wedit)];
        document.getElementById("g-wkey").value = w.widget_key || "";
        document.getElementById("g-wtitle").value = w.title || "";
        document.getElementById("g-wicon").value = w.icon || "";
        document.getElementById("g-wplace").value = w.placement || "sidebar";
        document.getElementById("g-wcontent").value = w.content || "";
        toast(`已加载模块 ${w.widget_key} 到编辑器`);
      };
    });
    document.getElementById("g-psave").onclick = async () => {
      await apiPost("pages/save", {
        slug: document.getElementById("g-pslug").value.trim(),
        title: document.getElementById("g-ptitle").value.trim(),
        icon: document.getElementById("g-picon").value.trim() || "",
        content: document.getElementById("g-pcontent").value,
        show_in_nav: document.getElementById("g-pnav").checked ? 1 : 0,
        ...selectFields(pages.find(p=>p.slug===document.getElementById('g-pslug').value.trim().toLowerCase()),['enabled','description','sort_order']),
      });
      toast("自定义页面已保存。"); await reloadGrowth();
    };
    document.getElementById("g-wsave").onclick = async () => {
      await apiPost("widgets/save", {
        widget_key: document.getElementById("g-wkey").value.trim(),
        title: document.getElementById("g-wtitle").value.trim(),
        icon: document.getElementById("g-wicon").value.trim() || "",
        placement: document.getElementById("g-wplace").value,
        content: document.getElementById("g-wcontent").value,
        ...selectFields(widgets.find(w=>w.widget_key===document.getElementById('g-wkey').value.trim().toLowerCase()),['widget_type','enabled','sort_order']),
      });
      toast("自定义模块已保存。"); await reloadGrowth();
    };
    document.getElementById("fr-add").onclick = async () => {
      const name = document.getElementById("fr-name").value.trim();
      const url = document.getElementById("fr-url").value.trim();
      if (!name || !url) return toast("昵称和链接不能为空", true);
      await apiPost("friends/add", {
        name, url,
        avatar: document.getElementById("fr-avatar").value.trim(),
        description: document.getElementById("fr-desc").value.trim(),
      });
      toast("友链已添加！"); await reloadGrowth();
    };
    contentEl.querySelectorAll("[data-pdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除自定义页面", `确定删除 /p/${b.dataset.pdel} 吗？`))) return;
      await apiPost("pages/delete", { slug: b.dataset.pdel }); toast("已删除"); await reloadGrowth();
    }));
    contentEl.querySelectorAll("[data-wdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除自定义模块", `确定删除模块 ${b.dataset.wdel} 吗？`))) return;
      await apiPost("widgets/delete", { widget_key: b.dataset.wdel }); toast("已删除"); await reloadGrowth();
    }));
    contentEl.querySelectorAll("[data-fdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除友链", "确定移除这条友链吗？"))) return;
      await apiPost("friends/delete", { id: Number(b.dataset.fdel) }); toast("已删除"); await reloadGrowth();
    }));
  }

  // ==================== 6. 表情包引擎 2.0（双源试搜 + Magpie 上云记录 + 可视化编辑 + 坏链检测） ====================
  let memeJsonMode = false;
  let pendingMeme = {};
  let memeFilter = "";
  let memeBrokenSet = new Set();
  let memeGeneration = 0;

  async function renderMemes() {
    const generation=++memeGeneration;
    const d = await apiGet("memes/status");
    if(generation!==memeGeneration)return;
    for(const el of contentEl.querySelectorAll('input,select,textarea')) {
      if(changedForms.has(formKey(el))) pendingMeme[el.id]=el.value;
    }
    const st = d.status || {};
    const pool = Array.isArray(d.pool) ? d.pool.filter(it=>it && typeof it === "object") : [];
    const cloudCache = Array.isArray(d.cloud_cache) ? d.cloud_cache : [];

    const filteredPool = pool.map((item, idx) => ({ item, idx }));
    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>表情图库 · 配图与轮换</h3>
        <div class="ab-row" style="margin-bottom:12px">
          <span class="ab-badge ${st.magpie_available ? "ok" : "warn"}" id="m-magpie">神偷 · ${magpieStatus(st)}</span>
          <span class="ab-badge ${st.ferry_available ? "ok" : "warn"}">imgbed_ferry：${st.ferry_available ? "已就绪" : "未检测到"}</span>
          <span class="ab-badge">已核验 ${st.cloud_cache_count ?? cloudCache.length} 张</span>
          <span class="ab-badge" id="m-recent">近 7 天用图 ${st.recent_count ?? 0} / ${st.window ?? 18} 次</span>
          ${st.legacy_cache_count ? `<span class="ab-badge warn">已隔离 ${st.legacy_cache_count} 条旧编号记录</span>` : ''}
        </div>
        <p style="color:var(--muted);font-size:.85rem">封面和正文在同一轮写稿中不会选到同一张图。跨文章优先换图，最近记录在插件重载后仍有效。没有合适的图时可以不配图。</p>
        <div class="ab-row">
          <div class="ab-col">
            <label class="ab-label">表情包工作模式</label>
            <select id="m-mode" class="ab-select">
              <option value="auto" ${st.mode === "auto" ? "selected" : ""}>auto（优先 Magpie+图床，自动回退通用池）</option>
              <option value="magpie_ferry" ${st.mode === "magpie_ferry" ? "selected" : ""}>magpie_ferry（仅使用 Magpie + 图床联动）</option>
              <option value="builtin_pool" ${st.mode === "builtin_pool" ? "selected" : ""}>builtin_pool（仅使用通用内置表情池）</option>
              <option value="disabled" ${st.mode === "disabled" ? "selected" : ""}>disabled（关闭表情包配图）</option>
            </select>
          </div>
          <div class="ab-col">
            <label class="ab-label">图床上传目录 (imgbed_folder)</label>
            <input id="m-folder" class="ab-input" value="${esc(st.imgbed_folder || "alice-blog/memes")}" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:12px">
          <button id="m-save-mode" class="ab-btn ab-btn-primary">保存模式配置</button>
        </div>
      </div>
      <div class="ab-card">
        <h3>试搜配图</h3>
        <p style="color:var(--muted);font-size:.85rem">试搜只展示公开候选的画面描述或通用池预览，不上传，也不计入轮换。标有「近似匹配」的图片只符合部分动作，使用前请核对画面。</p>
        <form id="m-test-form" class="ab-row" style="margin-top:12px">
          <select id="m-test-src" class="ab-select" style="width:145px" aria-label="试搜来源">
            <option value="magpie">神偷公开图库</option>
            <option value="builtin">通用表情池</option>
          </select>
          <input id="m-test-q" class="ab-input ab-col" maxlength="160" placeholder="画面，如 歪头不解" aria-label="画面关键词" />
          <input id="m-test-emotion" class="ab-input ab-col" maxlength="48" placeholder="情绪（可选）" aria-label="情绪筛选" />
          <input id="m-test-character" class="ab-input ab-col" maxlength="64" placeholder="角色（可选）" aria-label="角色筛选" />
          <button id="m-test-btn" class="ab-btn ab-btn-primary" type="submit">试搜</button>
        </form>
        <div id="m-test-out" role="status" class="hidden" style="margin-top:12px;padding:12px;border-radius:12px;background:var(--card-2);overflow-wrap:anywhere"></div>
      </div>

      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:10px">
          <h3 style="margin:0">神偷 · 已核验的图床记录（最近 ${cloudCache.length} 张）</h3>
          ${cloudCache.length ? '<button id="m-clear-cache" class="ab-btn ab-btn-sm ab-btn-danger">清空记录</button>' : ""}
        </div>
        ${
          cloudCache.length
            ? `<div class="ab-meme-grid">
                ${cloudCache.map((c) => `
                  <div class="ab-meme-card">
                    <img class="ab-meme-thumb" loading="lazy" src="${esc(c.url)}" data-preview-img="${esc(c.url)}" alt="${esc(c.caption || c.character || '神偷表情')}" />
                    <div class="ab-row" style="justify-content:space-between">
                      <b style="font-size:.82rem;overflow-wrap:anywhere">${esc(c.character || c.emotion || '神偷表情')}</b>
                      <span class="ab-badge ok">用过 ${c.use_count || 1} 次</span>
                    </div>
                    <div style="font-size:.74rem;color:var(--muted);flex:1">${esc(c.caption || c.work || "")}</div>
                    <div class="ab-row">
                      <button class="ab-btn ab-btn-sm" data-collect-cloud="${esc(c.url)}" data-cc-name="${esc(c.character || c.emotion || "Magpie表情")}" data-cc-emo="${esc(c.emotion || "日常")}" data-cc-cap="${esc(c.caption || "")}">⭐ 收藏</button>
                      <button class="ab-btn ab-btn-sm ab-btn-danger" data-del-cache="${esc(c.emoji_id)}">移除记录</button>
                    </div>
                  </div>
                `).join("")}
              </div>`
            : '<div style="color:var(--muted);font-size:.86rem;padding:10px 0">爱丽丝选图后，这里会显示经神偷核对内容、由图床摆渡确认的图片。旧临时编号不会用于配图。</div>'
        }
      </div>

      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:10px">
          <h3 style="margin:0">通用内置表情包池（<span id="m-count">${pool.length}</span>/${pool.length} 张）</h3>
          <div class="ab-row">
            <input id="m-filter" ${memeJsonMode ? "hidden" : ""} class="ab-input" style="max-width:170px" placeholder="按名称/情绪筛选…" value="${esc(memeFilter)}" />
            <button id="m-health-btn" class="ab-btn ab-btn-sm">一键坏链检测</button>
            <button id="m-toggle-json" class="ab-btn ab-btn-sm">${memeJsonMode ? "可视化卡片" : "高级 JSON"}</button>
          </div>
        </div>
        ${
          memeJsonMode
            ? `<textarea id="m-pool-json" class="ab-textarea" style="min-height:240px;font-family:monospace">${esc(JSON.stringify(pool, null, 2))}</textarea>
               <div style="margin-top:10px"><button id="m-save-json" class="ab-btn ab-btn-primary">保存 JSON 表情池</button></div>`
            : `<div class="ab-row" style="background:var(--card-2);padding:12px;border-radius:12px;margin-bottom:10px">
                <input id="mn-name" class="ab-input ab-col" placeholder="表情名称（如 喝茶看戏）" />
                <input id="mn-emo" class="ab-input ab-col" placeholder="情绪关键词（逗号分隔，如 悠闲,得意）" />
                <input id="mn-url" class="ab-input ab-col" placeholder="图片直链 URL *" />
                <input id="mn-cap" class="ab-input ab-col" placeholder="默认图注吐槽" />
                <button id="mn-add" class="ab-btn ab-btn-primary">+ 添加</button>
              </div>
              <div class="ab-meme-grid">
                ${filteredPool.map(({ item, idx }) => `
                  <div data-meme-index="${idx}" class="ab-meme-card ${memeBrokenSet.has(idx) ? "is-broken" : ""}">
                    <img class="ab-meme-thumb" src="${esc(item.url)}" data-preview-img="${esc(item.url)}" alt="${esc(item.name)}" />
                    <div class="ab-row" style="justify-content:space-between">
                      <b style="font-size:.85rem">${esc(item.name || "未命名")}</b>
                      ${memeBrokenSet.has(idx) ? '<span class="ab-badge warn">坏链</span>' : ""}
                    </div>
                    <div style="font-size:.75rem;color:var(--primary)">${esc(item.emotion || "")}</div>
                    <div style="font-size:.75rem;color:var(--muted);flex:1">${esc(item.caption || "")}</div>
                    <div class="ab-row">
                      <button class="ab-btn ab-btn-sm" data-medit="${idx}">编辑</button>
                      <button class="ab-btn ab-btn-sm ab-btn-danger" data-mdel="${idx}">移除</button>
                    </div>
                  </div>
                `).join("")}
              </div>`
        }
      </div>`;

    for (const [id, value] of Object.entries(pendingMeme)) {
      const el = document.getElementById(id);
      if(el && changedForms.has(formKey(el))) el.value=value;
    }
    const saveAll = async (newPool, savedForm) => {
      const body = {
        mode: document.getElementById("m-mode").value,
        imgbed_folder: document.getElementById("m-folder").value.trim(),
      };
      if (newPool) body.pool=newPool;
      try { await apiPost("memes/config",body); }
      catch(error) { report(error);return false; }
      if(savedForm) saved(savedForm);
      if(newPool) memeBrokenSet.clear();
      for(const id of Object.keys(pendingMeme)) {
        const el=document.getElementById(id);
        if(el&&!changedForms.has(formKey(el))) delete pendingMeme[id];
      }
      toast("表情包配置已保存！");
      renderMemes().catch(report);
      return true;
    };

    document.getElementById("m-save-mode").onclick = () => saveAll();
    document.getElementById("m-toggle-json").onclick = async () => {
      if(memeJsonMode && changedForms.has('meme-json')) {
        if(!await openConfirm('表情池尚未保存','切换到卡片会放弃 JSON 修改，确定切换吗？'))return;
        saved('meme-json');delete pendingMeme['m-pool-json'];
      }
      memeJsonMode = !memeJsonMode;
      await renderMemes();
    };
    const mf = document.getElementById("m-filter");
    const filterPool = () => {
      if (memeJsonMode) return;
      memeFilter=mf.value.trim();
      let count=0;
      for(const card of contentEl.querySelectorAll('[data-meme-index]')) {
        const item=pool[Number(card.dataset.memeIndex)];
        const hay=[item.name,item.emotion,item.caption,...(Array.isArray(item.tags)?item.tags:[])].join(' ');
        const match=hay.toLowerCase().includes(memeFilter.toLowerCase());
        card.hidden=!match;
        if(match)count++;
      }
      document.getElementById('m-count').textContent=String(count);
    };
    mf.oninput=filterPool;
    filterPool();

    contentEl.querySelectorAll("[data-preview-img]").forEach((img) => {
      img.onclick = () => openImageModal("表情大图预览", img.dataset.previewImg);
    });

    document.getElementById("m-health-btn").onclick = async () => {
      toast("正在并发检测所有表情图链接…");
      const r = await apiPost("memes/health", {});
      memeBrokenSet = new Set((r.results || []).filter((x) => !x.ok).map((x) => x.index));
      if (r.broken > 0) toast(`检测完成：发现 ${r.broken} 张失效链接（已标红）`, true);
      else toast(`检测完成：全部 ${r.total} 张表情图片链接健康 `);
      renderMemes();
    };

    const clearAllBtn = document.getElementById("m-clear-cache");
    if (clearAllBtn) {
      clearAllBtn.onclick = async () => {
        if (!(await openConfirm("清空图床使用记录", "确定清空全部已核验记录吗？图床文件、最近轮换和已隔离的旧记录都会保留。"))) return;
        await apiPost("memes/cache/delete", {});
        toast("已清空核验记录");
        renderMemes();
      };
    }
    contentEl.querySelectorAll("[data-del-cache]").forEach((b) => {
      b.onclick = async () => {
        await apiPost("memes/cache/delete", { emoji_id: b.dataset.delCache });
        toast("已移除该条记录");
        renderMemes();
      };
    });
    contentEl.querySelectorAll("[data-collect-cloud]").forEach((b) => {
      b.onclick = async () => {
        if(changedForms.has('meme-json')) return toast('请先保存 JSON 改动，再收藏新表情。',true);
        await apiPost("memes/collect", {
          url: b.dataset.collectCloud,
          name: b.dataset.ccName,
          emotion: b.dataset.ccEmo,
          caption: b.dataset.ccCap,
        });
        toast("已收藏进通用表情包池！");
        renderMemes();
      };
    });

    document.getElementById("m-test-form").onsubmit = async event => {
      event.preventDefault();
      const button = document.getElementById("m-test-btn");
      if(button.disabled) return;
      const q = document.getElementById("m-test-q").value.trim();
      const emotion = document.getElementById("m-test-emotion").value.trim();
      const character = document.getElementById("m-test-character").value.trim();
      const source = document.getElementById("m-test-src").value;
      const out = document.getElementById("m-test-out");
      out.classList.remove("hidden");
      if(!q && !emotion) { out.textContent = '请输入一个动作或情绪。'; return; }
      out.textContent = '正在匹配画面…';
      button.disabled = true;
      let res;
      try { res = await apiPost("memes/test", { query: q, emotion, character, source }); }
      catch(error) { out.textContent = '试搜暂不可用，请稍后再试。'; report(error); return; }
      finally { button.disabled = false; }
      const mark = recent => recent ? '<span class="ab-badge warn">近期用过</span>' : '<span class="ab-badge ok">近期未用</span>';
      const matchNote = item => item.approximate ? '<span class="ab-badge warn">近似匹配</span>' : '';
      if (!res.ok) {
        out.innerHTML = `<span style="color:var(--danger)">未命中 / 提示：${esc(res.error)}</span>`;
      } else if (res.source === "magpie") {
        const items = res.items || [];
        out.innerHTML = items.length
          ? `<div style="font-size:.84rem;display:flex;flex-direction:column;gap:6px">
              <b>神偷 · ${items.length} 张公开候选</b>
              ${items.map((it) => `<div style="padding:6px 10px;border-radius:8px;background:var(--card)">
                <div class="ab-row"><b>${esc([it.work, it.character, it.emotion].filter(Boolean).join(' · ') || '未标记角色')}</b> ${matchNote(it)} ${mark(it.recent)}</div>
                <div style="margin-top:4px">${esc(it.scene || '暂无描述')}</div>
                ${it.overlay ? `<div style="color:var(--muted)">图中文字「${esc(it.overlay)}」</div>` : ''}
              </div>`).join("")}
            </div>`
          : `<span style="color:var(--muted)">没有找到匹配「${esc(q || emotion)}」的公开表情。可换个动作或情绪再试。</span>`;
      } else {
        out.innerHTML = `<div class="ab-row">
          <img src="${esc(res.url)}" style="width:72px;height:72px;object-fit:contain;border-radius:8px;background:var(--card)" />
          <div style="flex:1;min-width:0">
            <div><b>命中：${esc(res.meta?.name || res.caption)}</b> ${matchNote(res)} ${mark(res.recent)}</div>
            ${res.meta?.scene ? `<div>${esc(res.meta.scene)}</div>` : ''}
            <code style="font-size:.78rem;word-break:break-all;color:var(--primary)">${esc(res.markdown)}</code>
          </div>
        </div>`;
      }
    };

    if (memeJsonMode) {
      document.getElementById("m-save-json").onclick = async () => {
        try {
          const parsed = JSON.parse(document.getElementById("m-pool-json").value);
          if (!Array.isArray(parsed)) throw new Error("必须是 JSON 数组");
          await saveAll(parsed, 'meme-json');
        } catch (e) {
          toast("JSON 格式错误：" + e.message, true);
        }
      };
    } else {
      document.getElementById("mn-add").onclick = async () => {
        const url = document.getElementById("mn-url").value.trim();
        if (!url) return toast("图片 URL 不能为空", true);
        const emo = document.getElementById("mn-emo").value.trim() || "日常";
        const nextPool = [
          ...pool,
          {
            name: document.getElementById("mn-name").value.trim() || "新表情",
            emotion: emo,
            tags: emo.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
            url,
            caption: document.getElementById("mn-cap").value.trim(),
          },
        ];
        await saveAll(nextPool, 'meme-add');
      };
      contentEl.querySelectorAll("[data-medit]").forEach((btn) => {
        btn.onclick = () => {
          const idx = Number(btn.dataset.medit);
          const it = pool[idx];
          modalTitle.textContent = `编辑表情：${it.name || ""}`;
          modalBody.innerHTML = `
            <label class="ab-label" style="margin-top:0">表情名称</label>
            <input id="me-name" class="ab-input" value="${esc(it.name || "")}" />
            <label class="ab-label">情绪关键词（逗号分隔）</label>
            <input id="me-emo" class="ab-input" value="${esc(it.emotion || "")}" />
            <label class="ab-label">图片直链 URL</label>
            <input id="me-url" class="ab-input" value="${esc(it.url || "")}" />
            <label class="ab-label">默认吐槽图注</label>
            <input id="me-cap" class="ab-input" value="${esc(it.caption || "")}" />`;
          modalFoot.innerHTML = `
            <button class="ab-btn" id="m-cancel">取消</button>
            <button class="ab-btn ab-btn-primary" id="m-ok">保存修改</button>`;
          showModal();
          document.getElementById("m-cancel").onclick = closeModal;
          document.getElementById("m-ok").onclick = async () => {
            const emo = document.getElementById("me-emo").value.trim() || "日常";
            const updated = pool.map((x, i) =>
              i === idx
                ? {
                    ...x,
                    name: document.getElementById("me-name").value.trim() || "未命名",
                    emotion: emo,
                    tags: emo.split(/[,，]/).map((t) => t.trim()).filter(Boolean),
                    url: document.getElementById("me-url").value.trim(),
                    caption: document.getElementById("me-cap").value.trim(),
                  }
                : x
            );
            if (!updated[idx].url) return toast('图片 URL 不能为空',true);
            if (await saveAll(updated)) closeModal();
          };
        };
      });
      contentEl.querySelectorAll("[data-mdel]").forEach((btn) => {
        btn.onclick = async () => {
          const idx = Number(btn.dataset.mdel);
          if(!await openConfirm('移除表情',`确定从表情池移除「${pool[idx].name || '未命名'}」吗？`)) return;
          const nextPool = pool.filter((_, i) => i !== idx);
          await saveAll(nextPool);
        };
      });
    }
  }

  // ==================== 7. 站点设置（全中文分组 + 主题色相可视化滑块） ====================
  async function renderSettings() {
    const s = await apiGet("settings");
    const hue = Number(s.theme_hue || 265);
    const lineSettings = ['home_subtitles'];
    const initial = {...s,theme_hue:String(hue)};
    for(const key of lineSettings){
      try{initial[key]=(Array.isArray(s[key])?s[key]:JSON.parse(s[key]||'[]')).join('\n');}
      catch{initial[key]=s[key]||'';}
    }
    contentEl.innerHTML = `
      <div class="ab-card carousel-editor" id="ab-carousel">正在读取轮播图…</div>
      <div class="ab-card">
        <h3>基础信息</h3>
        <div class="ab-row">
          <div class="ab-col"><label class="ab-label">博客标题</label><input id="s-site_title" class="ab-input" value="${esc(s.site_title ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">首页英文标题</label><input id="s-home_title" class="ab-input" value="${esc(s.home_title ?? "")}" /></div>
        </div>
        <label class="ab-label">站点副标题</label><input id="s-site_subtitle" class="ab-input" value="${esc(s.site_subtitle ?? "")}" />
        <div class="ab-row">
          <div class="ab-col"><label class="ab-label">博主昵称</label><input id="s-profile_name" class="ab-input" value="${esc(s.profile_name ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">网易云歌单 ID</label><input id="s-music_playlist_id" class="ab-input" value="${esc(s.music_playlist_id ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">Bangumi 用户 ID</label><input id="s-bangumi_user_id" class="ab-input" value="${esc(s.bangumi_user_id ?? "")}" /></div>
        </div>
        <label class="ab-label" for="s-home_subtitles">爱丽丝的台词，每行一句</label>
        <textarea id="s-home_subtitles" class="ab-textarea" style="min-height:92px">${esc(initial.home_subtitles)}</textarea>
        <label class="ab-label">博主个人简介</label>
        <textarea id="s-profile_bio" class="ab-textarea" style="min-height:72px">${esc(s.profile_bio ?? "")}</textarea>
      </div>

      <div class="ab-card">
        <h3>茶会公告与默认主题色相</h3>
        <div class="ab-row">
          <div class="ab-col"><label class="ab-label">公告标题</label><input id="s-announcement_title" class="ab-input" value="${esc(s.announcement_title ?? "")}" /></div>
          <div class="ab-col">
            <label class="ab-label">默认 OKLCH 主题色相：<b id="s-hue-txt">${hue}°</b> <span id="s-hue-dot" style="display:inline-block;width:14px;height:14px;border-radius:50%;vertical-align:-2px;background:oklch(0.65 0.17 ${hue})"></span></label>
            <input id="s-theme_hue" class="ab-hue-slider" type="range" min="0" max="360" value="${hue}" />
          </div>
        </div>
        <label class="ab-label">公告正文</label>
        <textarea id="s-announcement_content" class="ab-textarea" style="min-height:72px">${esc(s.announcement_content ?? "")}</textarea>
      </div>

      <div class="ab-card">
        <h3>高级自定义 CSS（实时注入前台）</h3>
        <textarea id="s-custom_css" class="ab-textarea" style="min-height:110px;font-family:monospace" placeholder="/* 可选：输入自定义 CSS 覆写前台样式 */">${esc(s.custom_css ?? "")}</textarea>
        <div style="margin-top:14px"><button id="s-save" class="ab-btn ab-btn-primary">保存修改</button></div>
      </div>`;

    const carousel = document.getElementById('ab-carousel');
    window.mountCarousel(carousel,{
      load: () => apiGet('banners'),
      save: payload => apiPost('banners/save',payload),
      upload: data => apiPost('banners/upload',{data}),
      dirty: value => {
        if(value){changedForms.add('carousel');dirty=true;}
        else saved('carousel');
      },
      busy: value => { saving=value;contentEl.inert=value; },
      confirm: openConfirm,toast,
    }).catch(error => {
      if (error.name!=='AbortError') carousel.textContent='轮播图读取失败。'+error.message;
    });
    const hueInput = document.getElementById("s-theme_hue");
    hueInput.oninput = () => {
      document.getElementById("s-hue-txt").textContent = hueInput.value + "°";
      document.getElementById("s-hue-dot").style.background = `oklch(0.65 0.17 ${hueInput.value})`;
    };
    document.getElementById("s-save").onclick = async () => {
      const keys = ["site_title", "site_subtitle", "theme_hue", "profile_name", "profile_bio", "announcement_title", "announcement_content", "home_title", ...lineSettings, "music_playlist_id", "bangumi_user_id", "custom_css"];
      const body = {};
      for(const k of keys) {
        const value=document.getElementById('s-'+k).value;
        if(value!==(initial[k]??''))body[k]=lineSettings.includes(k)?value.split('\n').map(line=>line.trim()).filter(Boolean):value;
      }
      if(!Object.keys(body).length){saved('settings');toast('没有需要保存的更改。');return;}
      await apiPost("settings/save", body);
      for (const k of keys) initial[k]=document.getElementById("s-"+k).value;
      toast("站点设置已保存。");
    };
  }

  // ==================== 8. 发文节奏模板 ====================
  async function renderCron() {
    const d = await apiGet("templates");
    const list = d.templates || [];
    contentEl.innerHTML = `<div class="ab-card">
      <h3>⏰ 推荐发文节奏模板（共 ${list.length} 套 · 自由组合爱丽丝的茶会日常）</h3>
      <p style="color:var(--muted);font-size:.86rem;margin-top:0">复制下方 Cron 表达式和提示词到 AstrBot「未来任务 / Cron Jobs」即可自由启用或调整频率。</p>
      ${list.map((t, i) => `
        <div class="ab-card" style="background:var(--card-2);box-shadow:none">
          <div class="ab-row" style="justify-content:space-between">
            <div class="ab-row">
              <b>${esc(t.name)}</b>
              ${t.tag ? `<span class="ab-badge ok">${esc(t.tag)}</span>` : ""}
            </div>
            <span class="ab-badge">Cron: ${esc(t.cron)}</span>
          </div>
          <p style="font-size:.84rem;color:var(--muted);margin:6px 0">${esc(t.desc)}</p>
          <pre class="ab-pre" id="tpl-${i}">${esc(t.prompt)}</pre>
          <div class="ab-row">
            <button class="ab-btn ab-btn-primary" data-copy="tpl-${i}">复制提示词</button>
            <button class="ab-btn" data-copy-cron="${esc(t.cron)}">⏱️ 复制 Cron (${esc(t.cron)})</button>
          </div>
        </div>
      `).join("")}
    </div>`;
    contentEl.querySelectorAll("[data-copy]").forEach((btn) => {
      btn.onclick = async () => {
        if(!await copyText(document.getElementById(btn.dataset.copy).textContent))return toast("复制失败，请手动选择文字。",true);
        toast("提示词已复制到剪贴板！");
      };
    });
    contentEl.querySelectorAll("[data-copy-cron]").forEach((btn) => {
      btn.onclick = async () => {
        if(!await copyText(btn.dataset.copyCron))return toast("复制失败，请手动选择表达式。",true);
        toast("Cron 表达式已复制：" + btn.dataset.copyCron);
      };
    });
  }

  renderTab();
})();
