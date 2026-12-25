// Shared appearance settings for the two management panels. The AstrBot
// dashboard may update data-theme after the first render or deny storage.
(() => {
  const group = document.querySelector('[data-appearance]');
  if (!group) return;
  const root = document.documentElement;
  const plugin = group.dataset.appearance === 'plugin';
  const prefix = plugin ? 'ab_webui_' : 'tea_admin_';
  const scheme = window.matchMedia('(prefers-color-scheme: dark)');
  const read = key => { try { return localStorage.getItem(prefix+key); } catch { return null; } };
  const save = (key,val) => {
    try {
      if (val===null) localStorage.removeItem(prefix+key);
      else localStorage.setItem(prefix+key,String(val));
    } catch {}
  };
  const stored = read('dark');
  let manual = ['0','1'].includes(stored) ? stored === '1' : null;
  let night;
  const colors = {light:read('hue'),dark:read('night_hue')};
  const hues = [[265,'爱丽丝梦境紫'],[345,'红心皇后玫瑰'],[232,'柴郡猫星夜蓝'],[42,'大吉岭红茶金'],[318,'光美莓果粉']];
  const svg = path => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
  const sun = svg('M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5');
  const moon = svg('M20.8 14.3A9 9 0 0 1 9.7 3.2 9 9 0 1 0 20.8 14.3Z');
  const palette = svg('M12 21a9 9 0 1 1 9-9c0 2-1.4 3-3.5 3H15a2 2 0 0 0-2 2c0 1.4 2 4-1 4ZM7.4 10h.2m2.6-3h.2m4 0h.2m2.3 3h.2');
  group.innerHTML = `<button type="button" id="${plugin?'ab-btn-theme':'admin-theme'}"></button>
    <button type="button" title="面板配色" aria-label="面板配色" aria-expanded="false" aria-controls="desk-colors">${palette}</button>
    <div id="desk-colors" hidden>
      <label for="desk-color"><span></span><output for="desk-color"></output></label>
      <input id="desk-color" type="range" min="0" max="360">
      <div class="desk-dots">${hues.map(([h,label])=>`<button type="button" data-color="${h}" title="${label}" aria-label="${label}" style="--dot:${h}"></button>`).join('')}</div>
      <div class="desk-choices"><button type="button" data-auto>跟随${plugin?'宿主':'系统'}</button><button type="button" data-reset>恢复配色</button></div>
    </div>`;
  const get = q=>group.querySelector(q);
  const toggle = group.firstElementChild, editor = get('#desk-colors'), open = get('[aria-controls]');
  const slider = get('input'), auto = get('[data-auto]');
  function paint(value) {
    const custom = value !== null && /^\d{1,3}$/.test(String(value)) && Number(value) <= 360;
    const hue = custom ? Number(value) : night ? 18 : 265;
    slider.value = String(hue);
    get('output').value = hue+'°';
    get('label span').textContent = night ? '夜间面板配色' : '白天面板配色';
    root.style.setProperty('--desk-hue', String(hue));
    root.classList.toggle('desk-custom',custom);
    group.querySelectorAll('[data-color]').forEach(btn => btn.setAttribute('aria-pressed',String(+btn.dataset.color===hue)));
  }
  function apply() {
    const host = root.dataset.theme;
    night = manual ?? (plugin ? host !== 'light' : scheme.matches);
    root.style.colorScheme = night ? 'dark' : 'light';
    root.classList.toggle('dark',night);
    root.classList.toggle('light',!night);
    toggle.innerHTML = night ? sun : moon;
    toggle.title = night ? '切换到白天' : '切换到夜间';
    toggle.setAttribute('aria-label',toggle.title);
    toggle.setAttribute('aria-pressed',String(night));
    auto.setAttribute('aria-pressed',String(manual===null));
    paint(night ? colors.dark : colors.light);
  }
  function setColor(hue) {
    colors[night?'dark':'light']=hue;
    save(night?'night_hue':'hue',hue);
    paint(hue);
  }
  function show(flag) {
    editor.hidden=!flag;
    open.setAttribute('aria-expanded',String(flag));
    if (flag) {
      const parent=group.getBoundingClientRect();
      editor.style.left=Math.max(10,Math.min(parent.right-editor.offsetWidth,innerWidth-editor.offsetWidth-10))-parent.left+'px';
    }
  }
  toggle.onclick=()=>{manual=!night;save('dark',Number(manual));apply();};
  auto.onclick=()=>{manual=manual===null?night:null;save('dark',manual===null?null:Number(manual));apply();};
  open.onclick=()=>show(editor.hidden);
  slider.oninput=()=>setColor(slider.value);
  get('[data-reset]').onclick=()=>setColor(null);
  for (const btn of group.querySelectorAll('[data-color]')) btn.onclick=()=>setColor(btn.dataset.color);
  window.addEventListener('resize',()=>{if(!editor.hidden)show(true);},{passive:true});
  document.addEventListener('click',e=>{if(!group.contains(e.target))show(false);});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!editor.hidden){
      e.stopImmediatePropagation();
      show(false);
      open.focus();
    }
  },true);
  group.addEventListener('focusout',e=>{if(e.relatedTarget&&!group.contains(e.relatedTarget))show(false);});
  if(plugin)new MutationObserver(apply).observe(root,{attributeFilter:['data-theme']});
  else scheme.addEventListener('change',apply);
  apply();
})();
