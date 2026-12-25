// Shared by the blog admin and the AstrBot sandbox. The host owns transport,
// auth, notifications and the unsaved-changes guard. No keys enter the DOM.
(() => {
  'use strict';
  const names = { desktop: '桌面横图', mobile: '手机竖图' };
  const escape = s => String(s).replace(/[&<>"']/g, ch => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const draft = data => ({ ...data, initial: data.items.slice(), at: 0, history: [] });
  const icon = d => `<svg width="18" height="18" viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
  const devices = {
    desktop: icon('M4 4h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2M12 17v4M8 21h8'),
    mobile: icon('M8 2h8q2 0 2 2v16q0 2-2 2H8q-2 0-2-2V4q0-2 2-2M11 19h2'),
  };

  window.mountCarousel = async (root, host) => {
    const data = await host.load();
    const groups = {desktop: draft(data.desktop), mobile: draft(data.mobile)};
    let device = 'desktop', edit = null, busy = false, delay;
    const changed = d => !same(groups[d].items, groups[d].initial);
    const sync = () => host.dirty(!!edit || Object.keys(names).some(changed));
    const qs = query => root.querySelector(query);
    const address = raw => {
      if (!raw || raw.length > 2048 || /[\s\\\u0000-\u001f\u007f]/.test(raw)) return '';
      if (!/^https?:\/\/[^/]/i.test(raw) && !raw.startsWith('/assets/')) return '';
      try {
        const u = new URL(raw, data.base_url || location.origin);
        if (!/^https?:$/.test(u.protocol) || u.username || u.password ||
            (raw[0] === '/' && (!u.pathname.startsWith('/assets/') || u.pathname.length < 9))) return '';
        return u.href;
      } catch { return ''; }
    };
    const button = (key, label, disabled=false, style='', title='') =>
      `<button type="button" data-gallery="${key}" class="cg-btn ${style}" ${disabled ? 'disabled' : ''} ${title ? `title="${title}" aria-label="${title}"` : ''}>${label}</button>`;
    const put = (items, at) => {
      const g = groups[device];
      if (!same(items, g.items)) {
        g.history.push({items: g.items, at: g.at});
        if (g.history.length > 50) g.history.shift();
      }
      g.items = items;
      g.at = Math.max(0, Math.min(at, items.length - 1));
      edit = null;
    };
    const setPreview = url => {
      const stage = qs('.cg-screen');
      const image = new Image();
      image.alt = '';
      image.referrerPolicy = 'no-referrer';
      stage.replaceChildren();
      const status = qs('.cg-dim');
      status.textContent = '';
      if (!url) {
        stage.textContent = edit ? '请选择图片或粘贴地址' : '仅显示主题背景';
        return;
      }
      image.onload = () => {
        if (image.isConnected) status.textContent = `${image.naturalWidth} × ${image.naturalHeight}`;
      };
      image.onerror = () => {
        if (image.isConnected) stage.textContent = '预览失败，请检查图片地址';
      };
      image.src = url;
      stage.append(image);
    };
    const render = focus => {
      clearTimeout(delay);
      sync();
      const g = groups[device], n = g.items.length, index = g.at;
      const item = g.items[index];
      const isAdd = edit?.mode === 'add';
      const upload = data.upload && host.upload;
      const thumbs = g.items.map((path, i) =>
        `<button type="button" class="cg-thumb" data-thumb="${i}" aria-pressed="${i===index}" aria-label="选择第 ${i+1} 张图片">
          <img referrerpolicy="no-referrer" loading="lazy" alt="" src="${escape(address(path))}"><span>${i+1}</span></button>`
      ).join('');
      root.innerHTML = `<section class="cg" aria-label="轮播图管理" data-device="${device}">
        <div class="cg-head">
          <h3>首页轮播图</h3>
          <div class="cg-devices" role="group" aria-label="选择设备">${Object.keys(names).map(d=>
            `<button type="button" data-device-choice="${d}" aria-pressed="${d===device}" ${edit?'disabled':''}>${devices[d]}${names[d]}<span>${groups[d].items.length}${changed(d)?' •':''}</span></button>`
          ).join('')}</div>
        </div>
        <div class="cg-work">
          <div class="cg-stage">
            <div class="cg-screen"></div>
            <div class="cg-caption"><span>${edit ? '新图预览' : n ? `第 ${index+1} 张，共 ${n} 张` : '暂无图片'}</span><span class="cg-dim"></span></div>
          </div>
          <div class="cg-details">
            ${edit ? `<h4>${isAdd ? '添加图片' : `替换第 ${index + 1} 张`}</h4>
              <form class="cg-form">
                <label for="cg-url">图片地址</label>
                <input id="cg-url" type="text" maxlength="2048" autocomplete="off" spellcheck="false" placeholder="https://… 或 /assets/…" value="${escape(edit.url)}">
                ${upload ? `<div class="cg-files"><label for="cg-file">从本机选图</label>
                  <input id="cg-file" type="file" accept="image/jpeg,image/png,image/webp">
                  <p>可选 JPG、PNG、WebP 静态图，最大 8 MB。确认时上传到图床，保存轮播后在首页生效。</p></div>` : ''}
                <div class="cg-actions">${button('cancel','取消')}
                  <button type="submit" class="cg-btn cg-primary" data-apply>${isAdd?'确认添加':'确认替换'}</button>
                </div>
              </form>` : `
              <div class="cg-row">
                <h4>播放顺序</h4>
                ${button('add','＋ 添加图片', n >= g.limit, 'cg-accent')}
              </div>
              <div class="cg-thumbs">${thumbs || '<p>可以添加图片，或恢复这一端的原图。</p>'}</div>
              ${n ? `<div class="cg-address" title="${escape(item)}">${escape(item)}</div>
              <div class="cg-actions cg-ops">
                ${button('left','前移',index===0)}
                ${button('right','后移',index===n-1)}
                ${button('replace','替换')}
                ${button('delete','删除',false,'cg-delete')}
              </div>` : ''}
              <p class="cg-hint">首张优先显示，选中缩略图可调整顺序。删除只移除轮播引用，原文件会保留。</p>`}
          </div>
        </div>
        ${edit ? '' : `<footer class="cg-footer">
          <div class="cg-actions">${button('undo','撤销',!g.history.length)}${button('reset','恢复原图',same(g.items,g.defaults))}${button('reload','重新载入')}</div>
          <div class="cg-actions"><span class="cg-state" role="status">${changed(device)?'有未保存的修改':'已同步'}</span>${button('save',`保存${names[device].slice(0,2)}轮播`,!changed(device),'cg-primary')}</div>
        </footer>`}
      </section>`;
      setPreview(address(edit ? edit.url : item));
      for (const el of root.querySelectorAll('.cg-thumb img')) el.onerror = () => el.classList.add('cg-failed');
      if (edit) {
        const input = qs('#cg-url'), file = qs('#cg-file');
        input.oninput = () => {
          if (file) file.value = '';
          releaseFile();
          edit.url = input.value.trim();
          clearTimeout(delay);
          delay = setTimeout(() => setPreview(address(edit.url)), 350);
        };
        if (file) file.onchange = () => {
          const selected = file.files[0];
          if (!selected) return;
          if (!['image/jpeg','image/png','image/webp'].includes(selected.type) || selected.size > 8*1024*1024) {
            file.value = '';
            host.toast('请选择 8 MB 以内的 JPG、PNG 或 WebP 静态图。',true);
            return;
          }
          clearTimeout(delay);
          releaseFile();
          edit.file = selected;
          edit.preview = URL.createObjectURL(selected);
          input.value = edit.url = '';
          setPreview(edit.preview);
        };
        qs('form').onsubmit = event => { event.preventDefault(); handle('apply'); };
      }
      const active = qs('.cg-thumb[aria-pressed=true]');
      if (active) {
        const strip=active.parentElement;
        strip.scrollLeft = active.offsetLeft - (strip.clientWidth-active.offsetWidth)/2;
      }
      if (focus) qs(focus)?.focus({preventScroll:true});
    };
    const releaseFile = () => {
      if (!edit) return;
      if (edit.preview) URL.revokeObjectURL(edit.preview);
      edit.file = edit.preview = null;
    };
    const encode = file => new Promise((resolve,reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = () => reject(new Error('读取本地图片失败。'));
      reader.readAsDataURL(file);
    });
    const waiting = async (label, fn) => {
      const btn = qs('[data-apply]') || qs('[data-gallery=save]');
      const previous = btn.textContent;
      btn.textContent = label;
      root.inert = busy = true;
      host.busy(true);
      try {return await fn();}
      finally {root.inert = busy = false;host.busy(false);btn.textContent=previous;}
    };
    const handle = async (key, choice) => {
      if (busy) return;
      const g = groups[device], i = g.at, items = g.items.slice(), n = items.length;
      let focus = '.cg-thumb[aria-pressed=true]';
      try {
        if (key === 'device') {
          if(edit || choice === device) return;
          device = choice;
          focus = '[data-device-choice][aria-pressed=true]';
        } else if (key === 'select') {
          g.at = Number(choice);
        } else if (key === 'add' || key === 'replace') {
          edit = {mode:key, url:key==='add'?'':items[i]};
          focus = '#cg-url';
        } else if (key === 'cancel') {
          releaseFile();
          edit = null;
        } else if (key === 'apply') {
          if (edit.file) {
            const {url} = await waiting('正在上传…',async()=>host.upload(await encode(edit.file)));
            releaseFile();
            qs('#cg-url').value = edit.url = url;
            setPreview(address(url));
          }
          if (!address(edit.url)) throw new Error('请填写有效的 /assets/ 站内图片路径或完整图片网址。');
          const target = edit.mode === 'add' ? n : i;
          items[target] = edit.url;
          put(items, target);
        } else if (key === 'left' || key === 'right') {
          const target = i + (key === 'left' ? -1 : 1);
          if (target < 0 || target >= n) return;
          [items[target], items[i]] = [items[i], items[target]];
          put(items, target);
        } else if (key === 'delete') {
          if (!await host.confirm('移除轮播图片',`确定移除${names[device]}中的第 ${i+1} 张吗？${n===1?'移除后仅显示主题背景。':''}保存前可以撤销。`)) return;
          items.splice(i,1);
          put(items,i);
          if (!items.length) focus='[data-gallery=add]';
        } else if (key === 'reset') {
          if (!await host.confirm('恢复原图',`将${names[device]}恢复为原版的 ${g.defaults.length} 张图，保存后生效。`)) return;
          put(g.defaults.slice(),0);
        } else if (key === 'undo') {
          const prev = g.history.pop();
          if (prev) Object.assign(g,prev);
        } else if (key === 'reload') {
          if (changed(device) && !await host.confirm('重新载入',`确定丢弃${names[device]}尚未保存的修改吗？另一端的修改会保留。`)) return;
          const updated = await waiting('正在读取…', host.load);
          groups[device] = draft(updated[device]);
        } else if (key === 'save') {
          const updated = await waiting('正在保存…',()=>host.save({device, version:g.version, items}));
          groups[device] = {...draft(updated), at:i};
          host.toast(names[device] + '已保存，刷新首页即可查看。');
        } else return;
        render(focus);
      } catch(e) {
        if(e?.name !== 'AbortError') host.toast(e?.message || '操作失败，当前修改已保留。',true);
      }
    };
    root.onclick = event => {
      const button = event.target.closest('button');
      if (!button || !root.contains(button) || button.disabled) return;
      if (button.hasAttribute('data-device-choice')) handle('device',button.dataset.deviceChoice);
      else if (button.hasAttribute('data-thumb')) handle('select',button.dataset.thumb);
      else if (button.dataset.gallery) handle(button.dataset.gallery);
    };
    const cleanup = new MutationObserver(() => {
      if (!root.isConnected || root.closest('.panel.hidden')) {
        clearTimeout(delay);
        releaseFile();
        cleanup.disconnect();
      }
    });
    cleanup.observe(root.parentElement, {childList:true,attributes:true,attributeFilter:['class']});
    render();
  };
})();
