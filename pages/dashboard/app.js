(() => {
  const PLUGIN_PREFIX = "/api/astrbot_plugin_alice_blog";
  const contentEl = document.getElementById("ab-content");
  const connBadge = document.getElementById("ab-conn-badge");
  const visitLink = document.getElementById("ab-visit-link");
  const toastEl = document.getElementById("ab-toast");

  let activeTab = "overview";
  let blogUrl = "https://blog.aliceteaparty.top";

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
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function toast(msg, isErr = false) {
    toastEl.textContent = msg;
    toastEl.style.background = isErr ? "#ef4444" : "#10b981";
    toastEl.style.display = "block";
    setTimeout(() => (toastEl.style.display = "none"), 2500);
  }
  async function apiGet(ep, params = {}) {
    const bridge = await waitForBridge();
    let res;
    if (bridge && typeof bridge.apiGet === "function") {
      res = await bridge.apiGet(ep, params);
    } else {
      const qs = new URLSearchParams(params).toString();
      const url = `${PLUGIN_PREFIX}/${ep.replace(/^\/+/, "")}${qs ? "?" + qs : ""}`;
      const token = localStorage.getItem("token") || "";
      const r = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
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
      const token = localStorage.getItem("token") || "";
      const r = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(body),
      });
      res = await r.json();
    }
    if (res && res.status === "error") throw new Error(res.message || "提交失败");
    return res?.data ?? res;
  }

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
    contentEl.innerHTML = '<div class="ab-card" style="color:var(--muted)">加载中…</div>';
    try {
      if (activeTab === "overview") await renderOverview();
      else if (activeTab === "posts") await renderPosts();
      else if (activeTab === "comments") await renderComments();
      else if (activeTab === "growth") await renderGrowth();
      else if (activeTab === "memes") await renderMemes();
      else if (activeTab === "settings") await renderSettings();
      else if (activeTab === "cron") await renderCron();
    } catch (e) {
      contentEl.innerHTML = `<div class="ab-card" style="color:#ef4444">加载失败：${esc(e.message)}</div>`;
    }
  }

  async function renderOverview() {
    const d = await apiGet("overview");
    if (d.blog_url) {
      blogUrl = d.blog_url;
      visitLink.href = blogUrl;
    }
    if (!d.connected) {
      connBadge.textContent = "未连接：" + (d.error || "请检查插件配置中的 blog_url 和 api_key");
      contentEl.innerHTML = `<div class="ab-card">
        <h3>⚠️ 博客未连接</h3>
        <p style="color:var(--muted)">${esc(d.error || "请先在插件配置中填写 blog_url 与 api_key。")}</p>
      </div>`;
      return;
    }
    connBadge.textContent = `已连接 · ${blogUrl}`;
    const s = d.stats || {};
    const m = d.meme || {};
    const rc = d.recap || {};
    const pc = d.push_config || {};
    contentEl.innerHTML = `
      <div class="ab-stats">
        <div class="ab-stat"><b>${s.postCount ?? 0}</b><span>已发布文章</span></div>
        <div class="ab-stat"><b>${s.totalWords ?? 0}</b><span>累计字数</span></div>
        <div class="ab-stat"><b>${s.totalViews ?? 0}</b><span>累计阅读</span></div>
        <div class="ab-stat"><b>${s.unreadComments ?? 0}</b><span>待回复评论</span></div>
        <div class="ab-stat"><b>${rc.messages_24h ?? 0} / ${rc.images_24h ?? 0}</b><span>24h 群聊消息 / 群图</span></div>
        <div class="ab-stat"><b>${s.runDays ?? 1} 天</b><span>茶会运行</span></div>
      </div>
      <div class="ab-card">
        <h3>📸 群聊图文记忆 & 发文自动推群配置</h3>
        <div class="ab-row" style="margin-bottom:10px">
          <span class="ab-badge ok">近24h采集：${rc.messages_24h ?? 0} 条消息 · ${rc.images_24h ?? 0} 张群聊图</span>
          <span class="ab-badge">已知活跃群：${esc((rc.known_groups || []).join(", ") || "等待群聊消息触发")}</span>
        </div>
        <div class="ab-row">
          <div class="ab-col">
            <label class="ab-label">采集群聊白名单（群号逗号分隔，留空=全部群）</label>
            <input id="rc-groups" class="ab-input" value="${esc(pc.recap_groups || "")}" placeholder="如 1091576468,932436510" />
          </div>
          <div class="ab-col">
            <label class="ab-label">新文章自动推送目标群聊（群号逗号分隔）</label>
            <input id="rc-notify" class="ab-input" value="${esc(pc.notify_groups || "")}" placeholder="如 1091576468,932436510" />
          </div>
        </div>
        <div class="ab-row" style="margin-top:12px">
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-enable" type="checkbox" ${pc.enable_group_recap !== false ? "checked" : ""} /> 采集群聊消息与图片</label>
          <label style="display:flex;align-items:center;gap:6px;font-size:.85rem"><input id="rc-autopush" type="checkbox" ${pc.auto_push_on_publish !== false ? "checked" : ""} /> 发文后自动推送到群</label>
          <button id="rc-save" class="ab-btn ab-btn-primary">保存群聊联动配置</button>
        </div>
      </div>
      <div class="ab-card">
        <h3>🎭 表情包引擎状态</h3>
        <div class="ab-row">
          <span class="ab-badge">当前模式：${esc(m.mode)}</span>
          <span class="ab-badge ${m.magpie_available ? "ok" : "warn"}">meme_magpie：${m.magpie_available ? "在线" : "未检测到"}</span>
          <span class="ab-badge ${m.ferry_available ? "ok" : "warn"}">imgbed_ferry：${m.ferry_available ? "在线" : "未检测到"}</span>
          <span class="ab-badge">通用表情池：${m.builtin_pool_count ?? 0} 张</span>
        </div>
      </div>
      <div class="ab-card">
        <h3>⚡ 快捷运维</h3>
        <div class="ab-row">
          <button class="ab-btn ab-btn-primary" id="btn-sync-bgm">🔄 立即同步 Bangumi 追番</button>
          <a class="ab-btn" href="${esc(blogUrl)}/admin" target="_blank">打开博客独立后台 ↗</a>
        </div>
      </div>`;
    document.getElementById("rc-save").onclick = async () => {
      await apiPost("recap/config", {
        enable_group_recap: document.getElementById("rc-enable").checked,
        auto_push_on_publish: document.getElementById("rc-autopush").checked,
        recap_groups: document.getElementById("rc-groups").value.trim(),
        notify_groups: document.getElementById("rc-notify").value.trim(),
      });
      toast("群聊图文采集与推群配置已保存！");
    };
    document.getElementById("btn-sync-bgm").onclick = async () => {
      const r = await apiPost("anime/sync");
      toast(`已同步 ${r.synced ?? 0} 部番剧`);
    };
  }

  let postPage = 1;
  let postQuery = "";
  async function renderPosts() {
    const d = await apiGet("posts", { page: postPage, limit: 15, q: postQuery });
    const posts = d.posts || [];
    contentEl.innerHTML = `
      <div class="ab-card">
        <div class="ab-row" style="justify-content:space-between;margin-bottom:12px">
          <div class="ab-row" style="flex:1">
            <input id="p-search" class="ab-input" style="max-width:280px" placeholder="搜索标题 / 关键词…" value="${esc(postQuery)}" />
            <button id="p-search-btn" class="ab-btn">搜索</button>
            <span style="font-size:.82rem;color:var(--muted)">共 ${d.total ?? posts.length} 篇</span>
          </div>
          <button id="p-new-btn" class="ab-btn ab-btn-primary">+ 写新文章</button>
        </div>
        <div id="p-editor" style="display:none;background:var(--card-2);padding:14px;border-radius:12px;margin-bottom:14px">
          <input type="hidden" id="pe-slug" />
          <label class="ab-label">标题</label><input id="pe-title" class="ab-input" />
          <div class="ab-row">
            <div class="ab-col"><label class="ab-label">分类</label><input id="pe-cat" class="ab-input" value="日常日记" /></div>
            <div class="ab-col"><label class="ab-label">标签（逗号分隔）</label><input id="pe-tags" class="ab-input" /></div>
            <div class="ab-col"><label class="ab-label">心情</label><input id="pe-mood" class="ab-input" /></div>
          </div>
          <label class="ab-label">封面图 URL</label><input id="pe-cover" class="ab-input" />
          <label class="ab-label">正文 Markdown（支持 ![图注](url) 与 ![表情:说明](url#meme)）</label>
          <textarea id="pe-content" class="ab-textarea" style="min-height:180px"></textarea>
          <div class="ab-row" style="margin-top:10px">
            <button id="pe-save" class="ab-btn ab-btn-primary">保存并发布</button>
            <button id="pe-cancel" class="ab-btn">取消</button>
          </div>
        </div>
        <table class="ab-table">
          <thead><tr><th>标题</th><th>分类</th><th>日期</th><th>操作</th></tr></thead>
          <tbody>
            ${posts.map((p) => `<tr>
              <td><a href="${esc(blogUrl)}/posts/${encodeURIComponent(p.slug)}" target="_blank" style="color:var(--text);font-weight:600">${esc(p.title)}</a></td>
              <td><span class="ab-badge">${esc(p.category)}</span></td>
              <td>${esc((p.published_at || "").slice(0, 10))}</td>
              <td class="ab-row">
                <button class="ab-btn" data-push="${esc(p.slug)}">📣 推群</button>
                <button class="ab-btn" data-edit="${esc(p.slug)}">编辑</button>
                <button class="ab-btn ab-btn-danger" data-del="${esc(p.slug)}">删除</button>
              </td>
            </tr>`).join("")}
          </tbody>
        </table>
        <div class="ab-row" style="justify-content:center;margin-top:12px">
          ${postPage > 1 ? '<button id="p-prev" class="ab-btn">上一页</button>' : ""}
          <span style="font-size:.82rem;color:var(--muted)">第 ${d.page || 1} / ${d.totalPages || 1} 页</span>
          ${(d.page || 1) < (d.totalPages || 1) ? '<button id="p-next" class="ab-btn">下一页</button>' : ""}
        </div>
      </div>`;

    document.getElementById("p-search-btn").onclick = () => {
      postQuery = document.getElementById("p-search").value.trim();
      postPage = 1;
      renderPosts();
    };
    document.getElementById("p-new-btn").onclick = () => {
      ["pe-slug", "pe-title", "pe-tags", "pe-mood", "pe-cover", "pe-content"].forEach((id) => (document.getElementById(id).value = ""));
      document.getElementById("pe-cat").value = "日常日记";
      document.getElementById("p-editor").style.display = "block";
    };
    document.getElementById("pe-cancel").onclick = () => (document.getElementById("p-editor").style.display = "none");
    document.getElementById("pe-save").onclick = async () => {
      await apiPost("posts/save", {
        orig_slug: document.getElementById("pe-slug").value.trim(),
        title: document.getElementById("pe-title").value.trim(),
        category: document.getElementById("pe-cat").value.trim() || "日常日记",
        tags: document.getElementById("pe-tags").value.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
        mood: document.getElementById("pe-mood").value.trim(),
        cover_image: document.getElementById("pe-cover").value.trim(),
        content: document.getElementById("pe-content").value,
      });
      toast("文章已发布！");
      renderPosts();
    };
    contentEl.querySelectorAll("[data-push]").forEach((btn) => {
      btn.onclick = async () => {
        const intro = prompt("推送到群聊的开场白（留空使用默认）：", "");
        if (intro === null) return;
        const r = await apiPost("posts/broadcast", { slug: btn.dataset.push, intro });
        if (r.skipped) toast(r.skipped, true);
        else toast(`已推送到 ${(r.sent || []).length} 个群聊！`);
      };
    });
    contentEl.querySelectorAll("[data-edit]").forEach((btn) => {
      btn.onclick = async () => {
        const p = await apiGet("posts/get", { slug: btn.dataset.edit });
        document.getElementById("pe-slug").value = p.slug;
        document.getElementById("pe-title").value = p.title || "";
        document.getElementById("pe-cat").value = p.category || "日常日记";
        document.getElementById("pe-tags").value = (JSON.parse(p.tags || "[]") || []).join(",");
        document.getElementById("pe-mood").value = p.mood || "";
        document.getElementById("pe-cover").value = p.cover_image || "";
        document.getElementById("pe-content").value = p.content || "";
        document.getElementById("p-editor").style.display = "block";
      };
    });
    contentEl.querySelectorAll("[data-del]").forEach((btn) => {
      btn.onclick = async () => {
        if (!confirm("确定删除这篇文章？")) return;
        await apiPost("posts/delete", { slug: btn.dataset.del });
        toast("已删除");
        renderPosts();
      };
    });
    const prev = document.getElementById("p-prev");
    const next = document.getElementById("p-next");
    if (prev) prev.onclick = () => { postPage--; renderPosts(); };
    if (next) next.onclick = () => { postPage++; renderPosts(); };
  }

  async function renderComments() {
    const d = await apiGet("comments", { unread: "0" });
    const comments = d.comments || [];
    contentEl.innerHTML = `<div class="ab-card">
      <h3>💬 访客评论管理 (${comments.length})</h3>
      <table class="ab-table">
        <thead><tr><th>访客</th><th>文章</th><th>内容</th><th>操作</th></tr></thead>
        <tbody>
          ${comments.map((c) => `<tr>
            <td><b>${esc(c.author_name)}</b> ${c.is_admin ? '<span class="ab-badge ok">爱丽丝</span>' : (c.replied_by_alice ? '<span class="ab-badge">已回</span>' : '<span class="ab-badge warn">待回</span>')}</td>
            <td><a href="${esc(blogUrl)}/posts/${encodeURIComponent(c.post_slug || "")}" target="_blank" style="color:var(--primary)">${esc(c.post_title || c.post_slug || "")}</a></td>
            <td style="white-space:pre-wrap">${esc(c.content)}</td>
            <td class="ab-row">
              ${!c.is_admin ? `<button class="ab-btn ab-btn-primary" data-reply="${c.id}">以爱丽丝回复</button>` : ""}
              <button class="ab-btn ab-btn-danger" data-cdel="${c.id}">删除</button>
            </td>
          </tr>`).join("") || '<tr><td colspan="4" style="color:var(--muted);text-align:center">暂无评论</td></tr>'}
        </tbody>
      </table>
    </div>`;
    contentEl.querySelectorAll("[data-reply]").forEach((btn) => {
      btn.onclick = async () => {
        const text = prompt("输入爱丽丝的回复：");
        if (!text) return;
        await apiPost("comments/reply", { id: Number(btn.dataset.reply), content: text });
        toast("回复成功！");
        renderComments();
      };
    });
    contentEl.querySelectorAll("[data-cdel]").forEach((btn) => {
      btn.onclick = async () => {
        if (!confirm("删除该评论？")) return;
        await apiPost("comments/delete", { id: Number(btn.dataset.cdel) });
        toast("已删除");
        renderComments();
      };
    });
  }

  async function renderGrowth() {
    const [pgData, wgData] = await Promise.all([apiGet("pages"), apiGet("widgets")]);
    const pages = pgData.pages || [];
    const widgets = wgData.widgets || [];
    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>📄 自定义页面 (/p/:slug)</h3>
        <div class="ab-row">
          <input id="g-pslug" class="ab-input ab-col" placeholder="slug (如 wishlist)" />
          <input id="g-ptitle" class="ab-input ab-col" placeholder="页面标题" />
          <input id="g-picon" class="ab-input" style="width:90px" placeholder="🎀" value="📄" />
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-pcontent" class="ab-textarea"></textarea>
        <div style="margin:10px 0 14px"><button id="g-psave" class="ab-btn ab-btn-primary">保存页面</button></div>
        <table class="ab-table">
          <thead><tr><th>路径</th><th>标题</th><th>操作</th></tr></thead>
          <tbody>${pages.map((p) => `<tr><td>/p/${esc(p.slug)}</td><td>${esc(p.icon)} ${esc(p.title)}</td><td><button class="ab-btn ab-btn-danger" data-pdel="${esc(p.slug)}">删除</button></td></tr>`).join("")}</tbody>
        </table>
      </div>
      <div class="ab-card">
        <h3>🧩 自定义模块（侧边栏 / 首页挂件）</h3>
        <div class="ab-row">
          <input id="g-wkey" class="ab-input ab-col" placeholder="唯一 key (如 alice-tea-menu)" />
          <input id="g-wtitle" class="ab-input ab-col" placeholder="模块标题" />
          <select id="g-wplace" class="ab-select" style="width:160px"><option value="sidebar">侧边栏</option><option value="home_top">首页顶部</option></select>
        </div>
        <label class="ab-label">Markdown 内容</label>
        <textarea id="g-wcontent" class="ab-textarea"></textarea>
        <div style="margin:10px 0 14px"><button id="g-wsave" class="ab-btn ab-btn-primary">保存模块</button></div>
        <table class="ab-table">
          <thead><tr><th>Key</th><th>标题</th><th>位置</th><th>操作</th></tr></thead>
          <tbody>${widgets.map((w) => `<tr><td>${esc(w.widget_key)}</td><td>${esc(w.icon)} ${esc(w.title)}</td><td><span class="ab-badge">${esc(w.placement)}</span></td><td><button class="ab-btn ab-btn-danger" data-wdel="${esc(w.widget_key)}">删除</button></td></tr>`).join("")}</tbody>
        </table>
      </div>`;
    document.getElementById("g-psave").onclick = async () => {
      await apiPost("pages/save", {
        slug: document.getElementById("g-pslug").value.trim(),
        title: document.getElementById("g-ptitle").value.trim(),
        icon: document.getElementById("g-picon").value.trim() || "📄",
        content: document.getElementById("g-pcontent").value,
        show_in_nav: 1, enabled: 1,
      });
      toast("自定义页面已生效！"); renderGrowth();
    };
    document.getElementById("g-wsave").onclick = async () => {
      await apiPost("widgets/save", {
        widget_key: document.getElementById("g-wkey").value.trim(),
        title: document.getElementById("g-wtitle").value.trim(),
        placement: document.getElementById("g-wplace").value,
        content: document.getElementById("g-wcontent").value,
        widget_type: "markdown", enabled: 1,
      });
      toast("自定义模块已生效！"); renderGrowth();
    };
    contentEl.querySelectorAll("[data-pdel]").forEach((b) => (b.onclick = async () => { await apiPost("pages/delete", { slug: b.dataset.pdel }); toast("已删除"); renderGrowth(); }));
    contentEl.querySelectorAll("[data-wdel]").forEach((b) => (b.onclick = async () => { await apiPost("widgets/delete", { widget_key: b.dataset.wdel }); toast("已删除"); renderGrowth(); }));
  }

  async function renderMemes() {
    const d = await apiGet("memes/status");
    const st = d.status || {};
    const pool = d.pool || [];
    contentEl.innerHTML = `
      <div class="ab-card">
        <h3>🎭 双模式表情包引擎配置</h3>
        <div class="ab-row" style="margin-bottom:12px">
          <span class="ab-badge ${st.magpie_available ? "ok" : "warn"}">astrbot_plugin_meme_magpie：${st.magpie_available ? "已就绪" : "未检测到"}</span>
          <span class="ab-badge ${st.ferry_available ? "ok" : "warn"}">astrbot_plugin_imgbed_ferry：${st.ferry_available ? "已就绪" : "未检测到"}</span>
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
            <label class="ab-label">图床目录 (imgbed_folder)</label>
            <input id="m-folder" class="ab-input" value="${esc(st.imgbed_folder || "alice-blog/memes")}" />
          </div>
        </div>
        <label class="ab-label">通用表情包池 JSON（可在任意环境下脱离外部插件使用）</label>
        <textarea id="m-pool" class="ab-textarea" style="min-height:200px;font-family:monospace">${esc(JSON.stringify(pool, null, 2))}</textarea>
        <div style="margin-top:12px"><button id="m-save" class="ab-btn ab-btn-primary">保存表情包配置</button></div>
      </div>`;
    document.getElementById("m-save").onclick = async () => {
      try {
        const parsed = JSON.parse(document.getElementById("m-pool").value);
        if (!Array.isArray(parsed)) throw new Error("表情池必须是 JSON 数组");
        await apiPost("memes/config", {
          mode: document.getElementById("m-mode").value,
          imgbed_folder: document.getElementById("m-folder").value.trim(),
          pool: parsed,
        });
        toast("表情包配置已保存！");
        renderMemes();
      } catch (e) {
        toast("JSON 格式错误：" + e.message, true);
      }
    };
  }

  async function renderSettings() {
    const s = await apiGet("settings");
    const keys = ["site_title", "site_subtitle", "theme_hue", "profile_name", "profile_bio", "announcement_title", "announcement_content", "home_title", "music_playlist_id", "bangumi_user_id", "custom_css"];
    contentEl.innerHTML = `<div class="ab-card">
      <h3>⚙️ 博客站点设置（实时同步至 Cloudflare D1）</h3>
      ${keys.map((k) => `<label class="ab-label">${k}</label>${
        ["profile_bio", "announcement_content", "custom_css"].includes(k)
          ? `<textarea id="s-${k}" class="ab-textarea" style="min-height:76px">${esc(s[k] ?? "")}</textarea>`
          : `<input id="s-${k}" class="ab-input" value="${esc(s[k] ?? "")}" />`
      }`).join("")}
      <div style="margin-top:14px"><button id="s-save" class="ab-btn ab-btn-primary">保存站点设置</button></div>
    </div>`;
    document.getElementById("s-save").onclick = async () => {
      const body = {};
      keys.forEach((k) => (body[k] = document.getElementById("s-" + k).value));
      await apiPost("settings/save", body);
      toast("站点设置已更新！");
    };
  }

  async function renderCron() {
    const d = await apiGet("templates");
    const list = d.templates || [];
    contentEl.innerHTML = `<div class="ab-card">
      <h3>⏰ 推荐发文节奏模板（共 ${list.length} 套 · 自由组合爱丽丝的茶会日常）</h3>
      <p style="color:var(--muted);font-size:.86rem;margin-top:0">复制下方 Cron 表达式和提示词到 AstrBot「未来任务 / Cron Jobs」即可自由启用或调整频率。</p>
      ${list.map((t, i) => `
        <div class="ab-card" style="background:var(--card-2)">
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
        const text = document.getElementById(btn.dataset.copy).textContent;
        await navigator.clipboard.writeText(text);
        toast("提示词已复制到剪贴板！");
      };
    });
    contentEl.querySelectorAll("[data-copy-cron]").forEach((btn) => {
      btn.onclick = async () => {
        await navigator.clipboard.writeText(btn.dataset.copyCron);
        toast("Cron 表达式已复制：" + btn.dataset.copyCron);
      };
    });
  }

  renderTab();
})();
