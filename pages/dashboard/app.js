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
  const CATEGORIES = ["日常日记", "晚间茶会", "ACG杂谈", "游戏随笔", "奇思妙想", "技术折腾"];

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
      document.execCommand("copy");
      ta.remove();
      return true;
    } catch {
      return false;
    }
  }

  // --- 主题跟随宿主（支持 AstrBot data-theme="dark"） / 手动切换 ---
  function getBridge() {
    return window.AstrBotPluginView || window.AstrBotPluginPage || null;
  }
  function applyTheme(dark, persist = true) {
    document.documentElement.classList.toggle("dark", Boolean(dark));
    document.documentElement.classList.toggle("light", !dark);
    if (persist) safeSetStorage("ab_webui_dark", dark ? "1" : "0");
  }
  const savedTheme = safeGetStorage("ab_webui_dark");
  if (savedTheme === "1") {
    applyTheme(true, false);
  } else if (savedTheme === "0") {
    applyTheme(false, false);
  } else {
    const hostDark =
      document.documentElement.getAttribute("data-theme") === "dark" ||
      getBridge()?.getContext?.()?.isDark === true ||
      matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(hostDark, false);
  }
  document.getElementById("ab-btn-theme").onclick = () => {
    applyTheme(!document.documentElement.classList.contains("dark"), true);
  };
  // 监听 AstrBot 宿主后续动态推送的主题变化
  try {
    getBridge()?.onContextChange?.((ctx) => {
      if (typeof ctx?.isDark === "boolean" && safeGetStorage("ab_webui_dark") === null) {
        applyTheme(ctx.isDark, false);
      }
    });
  } catch {}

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
    toastEl.style.background = isErr ? "#ef4444" : "#10b981";
    toastEl.style.display = "block";
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(() => (toastEl.style.display = "none"), 2600);
  }

  // --- 精致模态框系统（替代 prompt / confirm） ---
  function closeModal() {
    modalEl.classList.add("hidden");
  }
  modalClose.onclick = closeModal;
  modalEl.onclick = (e) => { if (e.target === modalEl) closeModal(); };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  function openConfirm(title, message) {
    return new Promise((resolve) => {
      modalTitle.textContent = title;
      modalBody.innerHTML = `<p style="margin:0;color:var(--muted);line-height:1.7">${esc(message)}</p>`;
      modalFoot.innerHTML = `
        <button class="ab-btn" id="m-cancel">取消</button>
        <button class="ab-btn ab-btn-danger" id="m-ok">确认执行</button>`;
      modalEl.classList.remove("hidden");
      document.getElementById("m-cancel").onclick = () => { closeModal(); resolve(false); };
      document.getElementById("m-ok").onclick = () => { closeModal(); resolve(true); };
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
      modalEl.classList.remove("hidden");
      const inp = document.getElementById("m-input");
      setTimeout(() => inp.focus(), 40);
      document.getElementById("m-cancel").onclick = () => { closeModal(); resolve(null); };
      document.getElementById("m-ok").onclick = () => { const v = inp.value; closeModal(); resolve(v); };
    });
  }

  function openImageModal(title, src) {
    modalTitle.textContent = title;
    modalBody.innerHTML = `<div style="text-align:center"><img src="${esc(src)}" style="max-width:100%;max-height:65vh;border-radius:10px" /></div>`;
    modalFoot.innerHTML = `<button class="ab-btn ab-btn-primary" id="m-ok">关闭</button>`;
    modalEl.classList.remove("hidden");
    document.getElementById("m-ok").onclick = closeModal;
  }

  // --- API 封装 ---
  async function apiGet(ep, params = {}) {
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
    if (res && res.status === "error") throw new Error(res.message || "请求失败");
    return res?.data ?? res;
  }

  async function apiPost(ep, body = {}) {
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
  document.getElementById("ab-tabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".ab-tab");
    if (!btn) return;
    document.querySelectorAll(".ab-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeTab = btn.dataset.tab;
    renderTab();
  });
  document.getElementById("ab-btn-refresh").onclick = () => renderTab();

  async function renderTab() {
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
      contentEl.innerHTML = `<div class="ab-card" style="color:var(--danger)">加载失败：${esc(e.message)}</div>`;
    }
  }

  // ==================== 1. 概览与健康 ====================
  async function renderOverview() {
    const d = await apiGet("overview");
    if (d.blog_url) {
      blogUrl = d.blog_url;
      visitLink.href = blogUrl;
    }
    if (!d.connected) {
      updateConnBadge(false, "博客远端暂不可用：" + (d.error || "请检查配置或稍后重试"));
      const m = d.meme || {};
      const rc = d.recap || {};
      const pc = d.push_config || {};
      contentEl.innerHTML = `
        <div class="ab-card" style="border-color:var(--warn)">
          <h3>⚠️ 博客远端暂未连通（本地群聊记忆与表情包管理仍可正常使用）</h3>
          <p style="color:var(--muted);margin:0">${esc(d.error || "请检查插件配置中的 blog_url 与 api_key，或确认 Cloudflare D1 额度状态。")}</p>
        </div>
        <div class="ab-card">
          <h3>🎭 表情包引擎状态（本地）</h3>
          <div class="ab-row">
            <span class="ab-badge">模式：${esc(m.mode)}</span>
            <span class="ab-badge ${m.magpie_available ? "ok" : "warn"}">meme_magpie：${m.magpie_available ? "在线" : "未检测"}</span>
            <span class="ab-badge ${m.ferry_available ? "ok" : "warn"}">imgbed_ferry：${m.ferry_available ? "在线" : "未检测"}</span>
            <span class="ab-badge">通用池：${m.builtin_pool_count ?? 0} 张 · 上云缓存：${m.cloud_cache_count ?? 0} 张</span>
          </div>
        </div>
        <div class="ab-card">
          <h3>📣 群聊图文采集 & 发文自动推群配置（本地）</h3>
          <div class="ab-row" style="margin-bottom:10px">
            <span class="ab-badge ok">近 24h：${rc.messages_24h ?? 0} 条消息 · ${rc.images_24h ?? 0} 张群图</span>
            <span class="ab-badge">已捕获活跃群：${esc((rc.known_groups || []).join(", ") || "等待群聊消息触发")}</span>
          </div>
          <div class="ab-row">
            <div class="ab-col">
              <label class="ab-label">采集群聊白名单（逗号分隔，留空=全部群）</label>
              <input id="rc-groups" class="ab-input" value="${esc(pc.recap_groups || "")}" placeholder="如 1091576468,932436510" />
            </div>
            <div class="ab-col">
              <label class="ab-label">新文章自动推送目标群聊（逗号分隔）</label>
              <input id="rc-notify" class="ab-input" value="${esc(pc.notify_groups || "")}" placeholder="如 1091576468,932436510" />
            </div>
          </div>
          <div class="ab-row" style="margin-top:12px">
            <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-enable" type="checkbox" ${pc.enable_group_recap !== false ? "checked" : ""} /> 开启群聊图文记忆</label>
            <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-autopush" type="checkbox" ${pc.auto_push_on_publish !== false ? "checked" : ""} /> 发文后自动推群</label>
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
        toast("群聊图文采集与推群配置已保存！");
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

      <div class="ab-row" style="align-items:stretch">
        <div class="ab-card ab-col">
          <h3>📊 分类文章分布</h3>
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
          <h3>🎭 表情包引擎 & 运维快捷</h3>
          <div class="ab-row" style="margin-bottom:14px">
            <span class="ab-badge">模式：${esc(m.mode)}</span>
            <span class="ab-badge ${m.magpie_available ? "ok" : "warn"}">meme_magpie：${m.magpie_available ? "在线" : "未检测"}</span>
            <span class="ab-badge ${m.ferry_available ? "ok" : "warn"}">imgbed_ferry：${m.ferry_available ? "在线" : "未检测"}</span>
            <span class="ab-badge">通用表情池：${m.builtin_pool_count ?? 0} 张</span>
          </div>
          <div class="ab-row">
            <button class="ab-btn ab-btn-primary" id="btn-sync-bgm">🔄 同步 Bangumi 追番</button>
            <a class="ab-btn" href="${esc(blogUrl)}/random" target="_blank">🎲 随缘逛一篇 ↗</a>
            <a class="ab-btn" href="${esc(blogUrl)}/admin" target="_blank">博客独立后台 ↗</a>
          </div>
        </div>
      </div>

      <div class="ab-card">
        <h3>📣 群聊图文采集 & 发文自动推群配置</h3>
        <div class="ab-row" style="margin-bottom:10px">
          <span class="ab-badge ok">近 24h：${rc.messages_24h ?? 0} 条消息 · ${rc.images_24h ?? 0} 张群图</span>
          <span class="ab-badge">已捕获活跃群：${esc((rc.known_groups || []).join(", ") || "等待群聊消息触发")}</span>
        </div>
        <div class="ab-row">
          <div class="ab-col">
            <label class="ab-label">采集群聊白名单（群号逗号分隔，留空=全部群）</label>
            <input id="rc-groups" class="ab-input" value="${esc(pc.recap_groups || "")}" placeholder="如 1091576468,932436510" />
          </div>
          <div class="ab-col">
            <label class="ab-label">全量必推群聊名单（全部新文章必推）</label>
            <input id="rc-notify" class="ab-input" value="${esc(pc.notify_groups || "")}" placeholder="如 1091576468,932436510" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:10px">
          <div class="ab-col">
            <label class="ab-label">可选当前群推送名单（仅推当前写文章的群）</label>
            <input id="rc-opt-notify" class="ab-input" value="${esc(pc.optional_notify_groups || "")}" placeholder="留空则按提示词 target_group 控制" />
          </div>
          <div class="ab-col" style="max-width:220px">
            <label class="ab-label">群聊回顾默认读取条数</label>
            <input id="rc-msg-limit" class="ab-input" type="number" min="1" value="${Number(pc.recap_default_messages || 300)}" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:12px">
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-enable" type="checkbox" ${pc.enable_group_recap !== false ? "checked" : ""} /> 开启群聊图文记忆</label>
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-autopush" type="checkbox" ${pc.auto_push_on_publish !== false ? "checked" : ""} /> 发文后自动推群</label>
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
      toast("群聊图文采集与推群配置已保存！");
    };
    document.getElementById("btn-sync-bgm").onclick = async () => {
      const r = await apiPost("anime/sync");
      toast(`已同步 ${r.synced ?? 0} 部番剧`);
    };
  }

  // ==================== 2. 文章管理（含分栏实时预览编辑器） ====================
  let postPage = 1;
  let postQuery = "";
  let postCat = "";

  async function renderPosts() {
    const d = await apiGet("posts", { page: postPage, limit: 15, q: postQuery, category: postCat });
    const posts = d.posts || [];
    contentEl.innerHTML = `
      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:12px">
          <div class="ab-row" style="flex:1">
            <input id="p-search" class="ab-input" style="max-width:240px" placeholder="搜索标题/关键词（回车）…" value="${esc(postQuery)}" />
            <select id="p-cat-filter" class="ab-select" style="max-width:140px">
              <option value="">全部分类</option>
              ${CATEGORIES.map((c) => `<option value="${c}" ${postCat === c ? "selected" : ""}>${c}</option>`).join("")}
            </select>
            <button id="p-search-btn" class="ab-btn">筛选</button>
            <span style="font-size:.82rem;color:var(--muted)">共 ${d.total ?? posts.length} 篇</span>
          </div>
          <button id="p-new-btn" class="ab-btn ab-btn-primary">+ 写新文章</button>
        </div>

        <div id="p-editor" class="ab-editor-box hidden">
          <input type="hidden" id="pe-slug" />
          <div class="ab-row" style="justify-content:space-between;margin-bottom:6px">
            <b id="pe-heading">✍️ 新建文章</b>
            <div class="ab-row">
              <label style="font-size:.82rem;display:flex;align-items:center;gap:4px"><input id="pe-pinned" type="checkbox" /> 置顶</label>
              <label style="font-size:.82rem;display:flex;align-items:center;gap:4px"><input id="pe-draft" type="checkbox" /> 草稿</label>
            </div>
          </div>
          <label class="ab-label">文章标题</label>
          <input id="pe-title" class="ab-input" placeholder="给这篇茶会日记起个有画面感的标题…" />
          <div class="ab-row">
            <div class="ab-col">
              <label class="ab-label">分类</label>
              <select id="pe-cat" class="ab-select">${CATEGORIES.map((c) => `<option value="${c}">${c}</option>`).join("")}</select>
            </div>
            <div class="ab-col"><label class="ab-label">标签（逗号分隔）</label><input id="pe-tags" class="ab-input" placeholder="茶会,光美,日常" /></div>
            <div class="ab-col"><label class="ab-label">心情</label><input id="pe-mood" class="ab-input" placeholder="开心 / 悠闲" /></div>
          </div>
          <label class="ab-label">封面图 URL（选填）</label>
          <input id="pe-cover" class="ab-input" placeholder="https://..." />

          <div class="ab-toolbar">
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n## 新小节标题\n\n">H2 小节</button>
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n![这里是温暖细致的图注](https://图片地址)\n">🖼️ 画廊大图注</button>
            <button type="button" class="ab-btn ab-btn-sm ab-btn-primary" id="pe-pick-meme">🎭 从表情库插入</button>
            <button type="button" class="ab-btn ab-btn-sm" data-ins="\n> [!TIP] 今日茶会小记\n> 写一句俏皮的补充或彩蛋。\n">💡 提示框</button>
          </div>
          <div class="ab-split">
            <textarea id="pe-content" class="ab-textarea" style="min-height:280px" placeholder="在这里用 Markdown 撰写正文，右侧实时预览…"></textarea>
            <div id="pe-preview" class="ab-preview"><span style="color:var(--muted)">实时预览区…</span></div>
          </div>
          <div class="ab-row" style="margin-top:12px">
            <button id="pe-save" class="ab-btn ab-btn-primary">💾 保存并发布</button>
            <button id="pe-cancel" class="ab-btn">收起编辑器</button>
          </div>
        </div>

        <div class="ab-table-wrap">
          <table class="ab-table">
            <thead><tr><th>标题</th><th>分类</th><th>字数</th><th>日期</th><th>操作</th></tr></thead>
            <tbody>
              ${posts.map((p) => `<tr>
                <td>
                  ${p.pinned ? '<span class="ab-badge ok">置顶</span> ' : ""}
                  ${p.draft ? '<span class="ab-badge warn">草稿</span> ' : ""}
                  <a href="${esc(blogUrl)}/posts/${encodeURIComponent(p.slug)}" target="_blank" style="color:var(--text);font-weight:600">${esc(p.title)}</a>
                </td>
                <td><span class="ab-badge">${esc(p.category)}</span></td>
                <td style="color:var(--muted)">${p.word_count || 0}</td>
                <td style="color:var(--muted);white-space:nowrap">${esc((p.published_at || "").slice(0, 10))}</td>
                <td class="ab-row" style="flex-wrap:nowrap">
                  <button class="ab-btn ab-btn-sm" data-push="${esc(p.slug)}" data-title="${esc(p.title)}">📣 推群</button>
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

    const doFilter = () => {
      postQuery = document.getElementById("p-search").value.trim();
      postCat = document.getElementById("p-cat-filter").value;
      postPage = 1;
      renderPosts();
    };
    document.getElementById("p-search-btn").onclick = doFilter;
    document.getElementById("p-cat-filter").onchange = doFilter;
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
        syncPreview();
        peContent.focus();
      };
    });
    document.getElementById("pe-pick-meme").onclick = async () => {
      const mdData = await apiGet("memes/status");
      const allItems = [
        ...(mdData.pool || []).map((x) => ({ url: x.url, name: x.name || "表情", caption: x.caption || x.name || "表情" })),
        ...(mdData.cloud_cache || []).map((x) => ({ url: x.url, name: x.character || x.emotion || x.emoji_id, caption: x.caption || x.emotion || "表情" })),
      ];
      if (!allItems.length) return toast("表情库为空，请先到「表情包引擎」添加", true);
      modalTitle.textContent = "🎭 点击选择要插入正文的表情包";
      modalBody.innerHTML = `<div class="ab-picker-grid">${allItems.map((it, idx) => `
        <div class="ab-picker-item" data-pick-idx="${idx}" title="${esc(it.caption)}">
          <img src="${esc(it.url)}" alt="${esc(it.name)}" />
          <span>${esc(it.name)}</span>
        </div>`).join("")}</div>`;
      modalFoot.innerHTML = `<button class="ab-btn" id="m-cancel">关闭</button>`;
      modalEl.classList.remove("hidden");
      document.getElementById("m-cancel").onclick = closeModal;
      modalBody.querySelectorAll("[data-pick-idx]").forEach((el) => {
        el.onclick = () => {
          const it = allItems[Number(el.dataset.pickIdx)];
          const mdUrl = it.url.includes("#") ? it.url : `${it.url}#meme`;
          const snippet = `\n![表情:${it.caption}](${mdUrl})\n`;
          const st = peContent.selectionStart ?? peContent.value.length;
          peContent.value = peContent.value.slice(0, st) + snippet + peContent.value.slice(st);
          syncPreview();
          closeModal();
          peContent.focus();
          toast(`已插入表情「${it.name}」`);
        };
      });
    };

    document.getElementById("p-new-btn").onclick = () => {
      document.getElementById("pe-heading").textContent = "✍️ 新建文章";
      ["pe-slug", "pe-title", "pe-tags", "pe-mood", "pe-cover", "pe-content"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("pe-cat").value = "日常日记";
      document.getElementById("pe-pinned").checked = false;
      document.getElementById("pe-draft").checked = false;
      syncPreview();
      document.getElementById("p-editor").classList.remove("hidden");
    };
    document.getElementById("pe-cancel").onclick = () => document.getElementById("p-editor").classList.add("hidden");
    document.getElementById("pe-save").onclick = async () => {
      const title = document.getElementById("pe-title").value.trim();
      if (!title || !peContent.value.trim()) return toast("标题和正文不能为空", true);
      await apiPost("posts/save", {
        orig_slug: document.getElementById("pe-slug").value.trim(),
        title,
        category: document.getElementById("pe-cat").value,
        tags: document.getElementById("pe-tags").value.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
        mood: document.getElementById("pe-mood").value.trim(),
        cover_image: document.getElementById("pe-cover").value.trim(),
        pinned: document.getElementById("pe-pinned").checked ? 1 : 0,
        draft: document.getElementById("pe-draft").checked ? 1 : 0,
        content: peContent.value,
      });
      toast("文章已保存并生效！");
      renderPosts();
    };

    contentEl.querySelectorAll("[data-push]").forEach((btn) => {
      btn.onclick = async () => {
        const intro = await openInputModal(`推送《${btn.dataset.title}》到群聊`, {
          label: "爱丽丝吆喝开场白（留空使用默认欢迎语）",
          placeholder: "例如：茶会刚刚发了新日记，快点进来围观吧！",
          okText: "📣 立即推群",
        });
        if (intro === null) return;
        const r = await apiPost("posts/broadcast", { slug: btn.dataset.push, intro });
        if (r.skipped) toast(r.skipped, true);
        else toast(`已推送到 ${(r.sent || []).length} 个群聊！`);
      };
    });
    contentEl.querySelectorAll("[data-edit]").forEach((btn) => {
      btn.onclick = async () => {
        const p = await apiGet("posts/get", { slug: btn.dataset.edit });
        document.getElementById("pe-heading").textContent = `✍️ 编辑文章：${p.slug}`;
        document.getElementById("pe-slug").value = p.slug;
        document.getElementById("pe-title").value = p.title || "";
        document.getElementById("pe-cat").value = CATEGORIES.includes(p.category) ? p.category : "日常日记";
        document.getElementById("pe-tags").value = (JSON.parse(p.tags || "[]") || []).join(",");
        document.getElementById("pe-mood").value = p.mood || "";
        document.getElementById("pe-cover").value = p.cover_image || "";
        document.getElementById("pe-pinned").checked = Boolean(p.pinned);
        document.getElementById("pe-draft").checked = Boolean(p.draft);
        peContent.value = p.content || "";
        syncPreview();
        document.getElementById("p-editor").classList.remove("hidden");
        window.scrollTo({ top: 0, behavior: "smooth" });
      };
    });
    contentEl.querySelectorAll("[data-del]").forEach((btn) => {
      btn.onclick = async () => {
        const ok = await openConfirm("确认删除文章", `确定永久删除《${btn.dataset.title}》吗？删除后无法恢复。`);
        if (!ok) return;
        await apiPost("posts/delete", { slug: btn.dataset.del });
        toast("文章已删除");
        renderPosts();
      };
    });
    const prev = document.getElementById("p-prev");
    const next = document.getElementById("p-next");
    if (prev) prev.onclick = () => { postPage--; renderPosts(); };
    if (next) next.onclick = () => { postPage++; renderPosts(); };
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
        <h3 style="margin:0">💬 访客评论管理 (${comments.length})</h3>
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
                    <button class="ab-btn ab-btn-sm ab-btn-primary" data-irsend="${c.id}">🎀 发送回复</button>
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
          <h3 style="margin:0">📸 群聊图文记忆画廊（${imgs.length} 张图 · ${msgs.length} 条对话）</h3>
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
            <button id="rf-clean" class="ab-btn ab-btn-sm ab-btn-danger">🧹 清理过期缓存</button>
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
        <h3>💬 最近群聊对话记忆（最新 ${msgs.length} 条）</h3>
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
    contentEl.querySelectorAll("[data-thumb-id]").forEach(async (imgEl) => {
      try {
        const res = await apiGet("recap/thumb", { image_id: imgEl.dataset.thumbId });
        if (res && res.url) {
          imgEl.src = res.url;
          imgEl.onclick = () => openImageModal(`群聊图片预览 · ${imgEl.dataset.thumbId}`, res.url);
        }
      } catch {}
    });
  }

  // ==================== 5. 成长模块与友链（全面支持回填编辑） ====================
  async function renderGrowth() {
    const [pgData, wgData, frData] = await Promise.all([apiGet("pages"), apiGet("widgets"), apiGet("friends")]);
    const pages = pgData.pages || [];
    const widgets = wgData.widgets || [];
    const friends = frData.friends || [];

    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>📄 自定义独立页面（/p/:slug）</h3>
        <div class="ab-row">
          <input id="g-pslug" class="ab-input ab-col" placeholder="slug (如 about、wishlist)" />
          <input id="g-ptitle" class="ab-input ab-col" placeholder="页面标题" />
          <input id="g-picon" class="ab-input" style="width:90px" placeholder="🍵" value="📄" />
          <label style="font-size:.82rem;display:flex;align-items:center;gap:4px"><input id="g-pnav" type="checkbox" checked /> 挂顶部导航</label>
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-pcontent" class="ab-textarea"></textarea>
        <div class="ab-row" style="margin:10px 0 16px">
          <button id="g-psave" class="ab-btn ab-btn-primary">💾 保存 / 更新页面</button>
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
        <h3>🧩 自定义模块挂件（侧边栏 / 首页顶部）</h3>
        <div class="ab-row">
          <input id="g-wkey" class="ab-input ab-col" placeholder="唯一 key (如 alice-tea-menu)" />
          <input id="g-wtitle" class="ab-input ab-col" placeholder="模块标题" />
          <input id="g-wicon" class="ab-input" style="width:90px" placeholder="🍵" value="✨" />
          <select id="g-wplace" class="ab-select" style="width:140px"><option value="sidebar">侧边栏</option><option value="home_top">首页顶部</option></select>
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-wcontent" class="ab-textarea"></textarea>
        <div class="ab-row" style="margin:10px 0 16px">
          <button id="g-wsave" class="ab-btn ab-btn-primary">💾 保存 / 更新模块</button>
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
        <h3>🤝 茶会友链管理 (${friends.length})</h3>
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

    document.getElementById("g-preset").onclick = () => {
      ["g-pslug", "g-ptitle", "g-pcontent"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("g-picon").value = "📄";
      document.getElementById("g-pnav").checked = true;
    };
    document.getElementById("g-wreset").onclick = () => {
      ["g-wkey", "g-wtitle", "g-wcontent"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("g-wicon").value = "✨";
    };
    contentEl.querySelectorAll("[data-pedit]").forEach((btn) => {
      btn.onclick = () => {
        const p = pages[Number(btn.dataset.pedit)];
        document.getElementById("g-pslug").value = p.slug || "";
        document.getElementById("g-ptitle").value = p.title || "";
        document.getElementById("g-picon").value = p.icon || "📄";
        document.getElementById("g-pnav").checked = Boolean(p.show_in_nav);
        document.getElementById("g-pcontent").value = p.content || "";
        toast(`已加载页面 /p/${p.slug} 到编辑器`);
      };
    });
    contentEl.querySelectorAll("[data-wedit]").forEach((btn) => {
      btn.onclick = () => {
        const w = widgets[Number(btn.dataset.wedit)];
        document.getElementById("g-wkey").value = w.widget_key || "";
        document.getElementById("g-wtitle").value = w.title || "";
        document.getElementById("g-wicon").value = w.icon || "✨";
        document.getElementById("g-wplace").value = w.placement || "sidebar";
        document.getElementById("g-wcontent").value = w.content || "";
        toast(`已加载模块 ${w.widget_key} 到编辑器`);
      };
    });
    document.getElementById("g-psave").onclick = async () => {
      await apiPost("pages/save", {
        slug: document.getElementById("g-pslug").value.trim(),
        title: document.getElementById("g-ptitle").value.trim(),
        icon: document.getElementById("g-picon").value.trim() || "📄",
        content: document.getElementById("g-pcontent").value,
        show_in_nav: document.getElementById("g-pnav").checked ? 1 : 0,
        enabled: 1,
      });
      toast("自定义页面已生效！"); renderGrowth();
    };
    document.getElementById("g-wsave").onclick = async () => {
      await apiPost("widgets/save", {
        widget_key: document.getElementById("g-wkey").value.trim(),
        title: document.getElementById("g-wtitle").value.trim(),
        icon: document.getElementById("g-wicon").value.trim() || "✨",
        placement: document.getElementById("g-wplace").value,
        content: document.getElementById("g-wcontent").value,
        widget_type: "markdown", enabled: 1,
      });
      toast("自定义模块已生效！"); renderGrowth();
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
      toast("友链已添加！"); renderGrowth();
    };
    contentEl.querySelectorAll("[data-pdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除自定义页面", `确定删除 /p/${b.dataset.pdel} 吗？`))) return;
      await apiPost("pages/delete", { slug: b.dataset.pdel }); toast("已删除"); renderGrowth();
    }));
    contentEl.querySelectorAll("[data-wdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除自定义模块", `确定删除模块 ${b.dataset.wdel} 吗？`))) return;
      await apiPost("widgets/delete", { widget_key: b.dataset.wdel }); toast("已删除"); renderGrowth();
    }));
    contentEl.querySelectorAll("[data-fdel]").forEach((b) => (b.onclick = async () => {
      if (!(await openConfirm("删除友链", "确定移除这条友链吗？"))) return;
      await apiPost("friends/delete", { id: Number(b.dataset.fdel) }); toast("已删除"); renderGrowth();
    }));
  }

  // ==================== 6. 表情包引擎 2.0（双源试搜 + Magpie 上云记录 + 可视化编辑 + 坏链检测） ====================
  let memeJsonMode = false;
  let memeFilter = "";
  let memeBrokenSet = new Set();

  async function renderMemes() {
    const d = await apiGet("memes/status");
    const st = d.status || {};
    const pool = Array.isArray(d.pool) ? d.pool : [];
    const cloudCache = Array.isArray(d.cloud_cache) ? d.cloud_cache : [];

    const filteredPool = pool
      .map((item, idx) => ({ item, idx }))
      .filter(({ item }) => {
        if (!memeFilter) return true;
        const hay = `${item.name || ""} ${item.emotion || ""} ${item.caption || ""} ${(item.tags || []).join(" ")}`.toLowerCase();
        return hay.includes(memeFilter.toLowerCase());
      });

    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>🎭 表情包引擎 2.0 · 模式与双源联调</h3>
        <div class="ab-row" style="margin-bottom:12px">
          <span class="ab-badge ${st.magpie_available ? "ok" : "warn"}">meme_magpie：${st.magpie_available ? "已就绪" : "未检测到"}</span>
          <span class="ab-badge ${st.ferry_available ? "ok" : "warn"}">imgbed_ferry：${st.ferry_available ? "已就绪" : "未检测到"}</span>
          <span class="ab-badge">Magpie 上云缓存：${st.cloud_cache_count ?? cloudCache.length} 张</span>
          <span class="ab-badge">内置防复读队列：近 18 次自动避重</span>
        </div>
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
          <button id="m-save-mode" class="ab-btn ab-btn-primary">💾 保存模式配置</button>
          <select id="m-test-src" class="ab-select" style="width:140px;margin-left:auto">
            <option value="magpie">试搜 Magpie 库</option>
            <option value="builtin">试搜通用表情池</option>
          </select>
          <input id="m-test-q" class="ab-input" style="max-width:200px" placeholder="输入情绪词，如 开心 / 喝茶" />
          <button id="m-test-btn" class="ab-btn">🔍 在线试搜</button>
        </div>
        <div id="m-test-out" class="hidden" style="margin-top:12px;padding:12px;border-radius:10px;background:var(--card-2)"></div>
      </div>

      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:10px">
          <h3 style="margin:0">📜 Magpie 已上云直链缓存 & 使用记录（${cloudCache.length} 张 · 二次命中 0ms 秒出）</h3>
          ${cloudCache.length ? '<button id="m-clear-cache" class="ab-btn ab-btn-sm ab-btn-danger">🧹 清空全部缓存</button>' : ""}
        </div>
        ${
          cloudCache.length
            ? `<div class="ab-meme-grid">
                ${cloudCache.map((c) => `
                  <div class="ab-meme-card">
                    <img class="ab-meme-thumb" src="${esc(c.url)}" data-preview-img="${esc(c.url)}" alt="${esc(c.emoji_id)}" />
                    <div class="ab-row" style="justify-content:space-between">
                      <b style="font-size:.82rem">${esc(c.character || c.emotion || c.emoji_id)}</b>
                      <span class="ab-badge ok">用过 ${c.use_count || 1} 次</span>
                    </div>
                    <div style="font-size:.74rem;color:var(--muted);flex:1">${esc(c.caption || c.work || "")}</div>
                    <div class="ab-row">
                      <button class="ab-btn ab-btn-sm" data-collect-cloud="${esc(c.url)}" data-cc-name="${esc(c.character || c.emotion || "Magpie表情")}" data-cc-emo="${esc(c.emotion || "日常")}" data-cc-cap="${esc(c.caption || "")}">⭐ 收藏</button>
                      <button class="ab-btn ab-btn-sm ab-btn-danger" data-del-cache="${esc(c.emoji_id)}">清缓存</button>
                    </div>
                  </div>
                `).join("")}
              </div>`
            : '<div style="color:var(--muted);font-size:.86rem;padding:10px 0">爱丽丝通过 Magpie+图床用过表情包后，所有上云直链会自动记录在这里，避免重复上传图床～</div>'
        }
      </div>

      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:10px">
          <h3 style="margin:0">🖼️ 通用内置表情包池（${filteredPool.length}/${pool.length} 张）</h3>
          <div class="ab-row">
            <input id="m-filter" class="ab-input" style="max-width:170px" placeholder="按名称/情绪筛选…" value="${esc(memeFilter)}" />
            <button id="m-health-btn" class="ab-btn ab-btn-sm">🩺 一键坏链检测</button>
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
                  <div class="ab-meme-card ${memeBrokenSet.has(idx) ? "is-broken" : ""}">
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

    const saveAll = async (newPool) => {
      await apiPost("memes/config", {
        mode: document.getElementById("m-mode").value,
        imgbed_folder: document.getElementById("m-folder").value.trim(),
        pool: newPool,
      });
      toast("表情包配置已保存！");
      renderMemes();
    };

    document.getElementById("m-save-mode").onclick = () => saveAll(pool);
    document.getElementById("m-toggle-json").onclick = () => { memeJsonMode = !memeJsonMode; renderMemes(); };
    const mf = document.getElementById("m-filter");
    if (mf) {
      mf.onkeydown = (e) => { if (e.key === "Enter") { memeFilter = mf.value.trim(); renderMemes(); } };
      mf.onchange = () => { memeFilter = mf.value.trim(); renderMemes(); };
    }

    contentEl.querySelectorAll("[data-preview-img]").forEach((img) => {
      img.onclick = () => openImageModal("表情大图预览", img.dataset.previewImg);
    });

    document.getElementById("m-health-btn").onclick = async () => {
      toast("正在并发检测所有表情图链接…");
      const r = await apiPost("memes/health", {});
      memeBrokenSet = new Set((r.results || []).filter((x) => !x.ok).map((x) => x.index));
      if (r.broken > 0) toast(`检测完成：发现 ${r.broken} 张失效链接（已标红）`, true);
      else toast(`检测完成：全部 ${r.total} 张表情图片链接健康 ✓`);
      renderMemes();
    };

    const clearAllBtn = document.getElementById("m-clear-cache");
    if (clearAllBtn) {
      clearAllBtn.onclick = async () => {
        if (!(await openConfirm("清空上云缓存", "确定清空全部 Magpie 图床映射缓存吗？下次命中同图时会重新上传图床。"))) return;
        await apiPost("memes/cache/delete", {});
        toast("缓存已清空");
        renderMemes();
      };
    }
    contentEl.querySelectorAll("[data-del-cache]").forEach((b) => {
      b.onclick = async () => {
        await apiPost("memes/cache/delete", { emoji_id: b.dataset.delCache });
        toast("已清除该条缓存");
        renderMemes();
      };
    });
    contentEl.querySelectorAll("[data-collect-cloud]").forEach((b) => {
      b.onclick = async () => {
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

    document.getElementById("m-test-btn").onclick = async () => {
      const q = document.getElementById("m-test-q").value.trim() || "开心";
      const source = document.getElementById("m-test-src").value;
      const res = await apiPost("memes/test", { query: q, source });
      const out = document.getElementById("m-test-out");
      out.classList.remove("hidden");
      if (!res.ok) {
        out.innerHTML = `<span style="color:var(--danger)">未命中 / 提示：${esc(res.error)}</span>`;
      } else if (res.source === "magpie") {
        const items = res.items || [];
        out.innerHTML = items.length
          ? `<div style="font-size:.84rem;display:flex;flex-direction:column;gap:6px">
              <b>Magpie 命中 ${items.length} 条候选：</b>
              ${items.map((it) => `<div style="padding:6px 10px;border-radius:8px;background:var(--card)">
                <code>${esc(it.emoji_id)}</code> · <b>${esc(it.character || "未标记角色")}</b> (${esc(it.emotion || "")}) ${esc(it.scene || "")}
                ${it.cached_url ? `<a class="ab-badge ok" style="margin-left:6px" href="${esc(it.cached_url)}" target="_blank">已上云 ↗</a>` : ""}
              </div>`).join("")}
            </div>`
          : `<span style="color:var(--muted)">Magpie 没有找到匹配「${esc(q)}」的表情</span>`;
      } else {
        out.innerHTML = `<div class="ab-row">
          <img src="${esc(res.url)}" style="width:72px;height:72px;object-fit:contain;border-radius:8px;background:var(--card)" />
          <div style="flex:1;min-width:0">
            <div><b>命中：${esc(res.meta?.name || res.caption)}</b></div>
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
          await saveAll(parsed);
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
        await saveAll(nextPool);
      };
      contentEl.querySelectorAll("[data-medit]").forEach((btn) => {
        btn.onclick = () => {
          const idx = Number(btn.dataset.medit);
          const it = pool[idx];
          modalTitle.textContent = `✏️ 编辑表情：${it.name || ""}`;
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
          modalEl.classList.remove("hidden");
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
            closeModal();
            await saveAll(updated);
          };
        };
      });
      contentEl.querySelectorAll("[data-mdel]").forEach((btn) => {
        btn.onclick = async () => {
          const idx = Number(btn.dataset.mdel);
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
    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>🏠 基础信息</h3>
        <div class="ab-row">
          <div class="ab-col"><label class="ab-label">博客标题</label><input id="s-site_title" class="ab-input" value="${esc(s.site_title ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">首页主大字 (Hero Title)</label><input id="s-home_title" class="ab-input" value="${esc(s.home_title ?? "")}" /></div>
        </div>
        <label class="ab-label">站点副标题</label><input id="s-site_subtitle" class="ab-input" value="${esc(s.site_subtitle ?? "")}" />
        <div class="ab-row">
          <div class="ab-col"><label class="ab-label">博主昵称</label><input id="s-profile_name" class="ab-input" value="${esc(s.profile_name ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">网易云歌单 ID</label><input id="s-music_playlist_id" class="ab-input" value="${esc(s.music_playlist_id ?? "")}" /></div>
          <div class="ab-col"><label class="ab-label">Bangumi 用户 ID</label><input id="s-bangumi_user_id" class="ab-input" value="${esc(s.bangumi_user_id ?? "")}" /></div>
        </div>
        <label class="ab-label">博主个人简介</label>
        <textarea id="s-profile_bio" class="ab-textarea" style="min-height:72px">${esc(s.profile_bio ?? "")}</textarea>
      </div>

      <div class="ab-card">
        <h3>📢 茶会公告与默认主题色相</h3>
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
        <h3>🎨 高级自定义 CSS（实时注入前台）</h3>
        <textarea id="s-custom_css" class="ab-textarea" style="min-height:110px;font-family:monospace" placeholder="/* 可选：输入自定义 CSS 覆写前台样式 */">${esc(s.custom_css ?? "")}</textarea>
        <div style="margin-top:14px"><button id="s-save" class="ab-btn ab-btn-primary">💾 保存全部站点设置</button></div>
      </div>`;

    const hueInput = document.getElementById("s-theme_hue");
    hueInput.oninput = () => {
      document.getElementById("s-hue-txt").textContent = hueInput.value + "°";
      document.getElementById("s-hue-dot").style.background = `oklch(0.65 0.17 ${hueInput.value})`;
    };
    document.getElementById("s-save").onclick = async () => {
      const keys = ["site_title", "site_subtitle", "theme_hue", "profile_name", "profile_bio", "announcement_title", "announcement_content", "home_title", "music_playlist_id", "bangumi_user_id", "custom_css"];
      const body = {};
      keys.forEach((k) => (body[k] = document.getElementById("s-" + k).value));
      await apiPost("settings/save", body);
      toast("站点设置已实时同步到 Cloudflare D1！");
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
            <button class="ab-btn ab-btn-primary" data-copy="tpl-${i}">📋 复制提示词</button>
            <button class="ab-btn" data-copy-cron="${esc(t.cron)}">⏱️ 复制 Cron (${esc(t.cron)})</button>
          </div>
        </div>
      `).join("")}
    </div>`;
    contentEl.querySelectorAll("[data-copy]").forEach((btn) => {
      btn.onclick = async () => {
        await copyText(document.getElementById(btn.dataset.copy).textContent);
        toast("提示词已复制到剪贴板！");
      };
    });
    contentEl.querySelectorAll("[data-copy-cron]").forEach((btn) => {
      btn.onclick = async () => {
        await copyText(btn.dataset.copyCron);
        toast("Cron 表达式已复制：" + btn.dataset.copyCron);
      };
    });
  }

  renderTab();
})();
