// Only the banner changes. Article and editor content never enter the effect.
(() => {
  const media = window.matchMedia('(prefers-reduced-motion: reduce)');
  const narrow = window.matchMedia('(max-width: 768px)');
  const echoes = ['你在找谁？', '镜子里还有一个空位。', '请不要叫出我的名字。', '这一次，轮到我来找你了。'];
  const read = (key, fallback = true) => {
    try { return localStorage.getItem(key) !== '0'; } catch { return fallback; }
  };
  const save = (key, value) => { try { localStorage.setItem(key, value ? '1' : '0'); } catch {} };
  let enabled = read('alice_fx');
  let auto = read('alice_slides');
  let dispose = () => {};
  let refresh = () => {};
  const reduced = () => !enabled || media.matches;
  function distort(text) {
    try {
      const bytes = new TextEncoder().encode(text);
      const wrong = new TextDecoder('shift_jis').decode(bytes);
      return Array.from(wrong.replace(/[\uFFFD\uE000-\uF8FF]/gu, '・'));
    } catch { return [...'譁縺闌隱荳豁繧']; }
  }

  // All lettering on the animated rings comes from a fixed line of dialogue.
  // Keep it out of the page's heading, accessible name and screen-reader text.
  function makeGlass(scene) {
    if (scene.querySelector('.looking-glass')) return;
    const ns = 'http://www.w3.org/2000/svg';
    const svg = (type, attrs, parent) => {
      const node = document.createElementNS(ns, type);
      for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
      parent.append(node);
      return node;
    };
    const glass = document.createElement('div');
    glass.className = 'looking-glass';
    glass.setAttribute('aria-hidden', 'true');
    scene.append(glass);
    const dial = svg('svg',{viewBox:'-250 -250 500 500',class:'mirror-dial',fill:'none',stroke:'currentColor'},glass);
    const ring = svg('g',{class:'mirror-ring'},dial);
    for (const r of [163,168,202,207,227]) svg('circle',{r,'stroke-width':r===207?1.7:.8},ring);
    svg('circle',{r:218,'stroke-width':10,'stroke-dasharray':'1 5.68'},ring);
    const glyphs = distort('爱丽丝。爱丽丝。红茶里映着谁的眼睛？醒来，你还记得我的名字吗？');
    for (let n=0;n<56;n++) {
      const t = svg('text',{y:-179,fill:'currentColor',stroke:'none',transform:`rotate(${n*360/56})`,'text-anchor':'middle'},ring);
      t.textContent = n%7 ? glyphs[n%glyphs.length] : '✦';
    }
    const hands = svg('g',{class:'mirror-hands'},dial);
    for (let n=0;n<8;n++){
      const g = svg('g',{transform:`rotate(${n*45})`},hands);
      svg('path',{d:'M0 -247L6 -227L0 -199L-6 -227ZM0 -199V-156L-5 -149L0 -138L5 -149L0 -156'},g);
      svg('path',{d:'M-9 -226Q-30 -210 -49 -200M9 -226Q30 -210 49 -200'},g);
      svg('circle',{cy:-227,r:2.4,fill:'currentColor'},g);
    }
    const eye = svg('svg',{class:'mirror-eye',viewBox:'0 0 180 90',fill:'none',stroke:'currentColor','stroke-width':1.4},glass);
    svg('path',{d:'M6 48Q36 45 51 32Q90 6 129 32Q144 45 174 48M24 49Q90 112 156 49M37 51Q90 1 143 51Q90 90 37 51Z',fill:'#210813'},eye);
    svg('path',{d:'M44 39L34 28M54 30L43 14M66 24L59 5M78 19L75 3M90 18V0M102 19L105 3M114 24L121 5M126 30L137 14M136 39L146 28M90 68V87M84 81L90 89L96 81'},eye);
    const iris = svg('g',{class:'mirror-iris'},eye);
    svg('circle',{cx:90,cy:48,r:19,fill:'#b71737'},iris);
    svg('circle',{cx:90,cy:48,r:15,'stroke-width':1,'stroke-dasharray':'1 2'},iris);
    svg('path',{d:'M90 30Q79 49 90 66Q101 49 90 30Z',fill:'#140410',stroke:'none'},iris);
    svg('circle',{cx:97,cy:42,r:3,fill:'#ffe2af',stroke:'none'},iris);
    for (let i=0;i<2;i++){
      const side = document.createElement('div');
      side.className = 'mirror-script';
      for (let row=0;row<5;row++){
        const span = document.createElement('span');
        const start=(i*17+row*11)%glyphs.length;
        span.textContent = glyphs.concat(glyphs).slice(start, start+12+row%3*3).join('');
        side.append(span);
      }
      glass.append(side);
    }
  }

  function syncMotion() {
    document.documentElement.classList.toggle('still', reduced());
    window.dispatchEvent(new Event('tea:motion'));
    for (const btn of document.querySelectorAll('#btn-fx,#rail-fx,#menu-fx')) {
      btn.classList.toggle('active', !reduced());
      btn.setAttribute('aria-pressed', String(!reduced()));
      btn.title = media.matches ? '系统已启用减少动态效果' : (enabled ? '关闭动态演出' : '开启动画');
      btn.disabled = media.matches;
      btn.onclick = () => { enabled = !enabled; save('alice_fx', enabled); syncMotion(); refresh(); };
    }
  }

  function mount() {
    dispose();
    refresh = dispose = () => {};
    syncMotion();
    const scene = document.querySelector('[data-scene]');
    if (!scene || !scene.querySelector('.scene-art')) return;
    const trigger = scene.querySelector('[data-mirror]');
    const speech = scene.querySelector('[data-dialogue]');
    const heading = scene.querySelector('#hero-title');
    if (heading) heading.dataset.echo = scene.dataset.title || heading.textContent;
    const name = scene.querySelector('[data-speaker]');
    const line = scene.querySelector('[data-line]');
    const speaker = name?.textContent;
    const lines = JSON.parse(scene.dataset.subtitles || '[]').filter(Boolean);
    if (!lines.length && line) lines.push(line.textContent);
    const controls = scene.querySelector('.slide-controls');
    const backgrounds = JSON.parse(scene.dataset.backgrounds || '[[],[]]');
    const slides = () => narrow.matches ? backgrounds[1] : backgrounds[0];
    const available = () => slides().length ? slides() : [scene.dataset.emptyArt];
    const panelArt = !controls && scene.querySelector('.scene-art');
    const original = panelArt && panelArt.getAttribute('src');
    let dark = false, page = 0, mirrorPage = 0, frame, timer;
    let n = 0, sequence = 0, inView = true, busy = false;
    const listeners = new AbortController();
    const listen = (el, type, handler) => el?.addEventListener(type, handler, {signal: listeners.signal});

    function show(animate, initial = false) {
      if (!trigger) return;
      clearTimeout(frame);
      const text = dark ? echoes[mirrorPage] : lines[page];
      const label = dark ? '奈亚' : speaker;
      if (dark) makeGlass(scene);
      scene.classList.toggle('through', dark);
      window.dispatchEvent(new Event('tea:motion'));
      trigger.setAttribute('aria-pressed', String(dark));
      trigger.querySelector('[data-sen]').textContent = dark ? 'SEN 000' : 'SEN 100';
      trigger.querySelector('[data-mirror-label]').textContent = dark ? '返回茶会' : '窥视镜中';
      if (panelArt) {
        const next = dark ? original.replace('midnight.webp', 'mirror.webp') : original;
        if (panelArt.getAttribute('src') !== next) panelArt.src = next;
      }
      speech.title = text + ' · 下一句';
      speech.setAttribute('aria-label', label + '说，' + text + '。点击下一句');
      const settle = () => {
        scene.classList.remove('disturbed');
        line.textContent = text;
        name.textContent = dark ? '奈亚  ‧  ' + distort('爱丽丝奈亚').slice(0, 6).join('') : speaker;
      };
      if (reduced() || !animate || document.hidden) return settle();
      const chars = typeof Intl.Segmenter === 'function'
        ? Array.from(new Intl.Segmenter('zh', { granularity: 'grapheme' }).segment(text), s => s.segment)
        : Array.from(text);
      if (!dark) {
        scene.classList.remove('disturbed');
        name.textContent = speaker;
        if (!controls || document.documentElement.classList.contains('dark')) {
          settle();
          if (!initial) line.animate?.([{opacity: .2}, {opacity: 1}], {duration: 950, easing:'ease-out'});
          return;
        }
        // Type each complete Unicode glyph once. The pause control holds
        // both the text and the image, including in the middle of a sentence.
        let count = 0;
        const type = () => {
          if (document.hidden || !auto) return settle();
          line.textContent = chars.slice(0, ++count).join('');
          if (count < chars.length) frame = setTimeout(type, Math.min(115, 4200 / chars.length));
        };
        type();
        return;
      }
      const wrong = distort(text + '爱丽丝奈亚');
      const alias = distort('爱丽丝奈亚').slice(0, 6).join('');
      name.textContent = '奈亚  ‧  ' + alias;
      let beat = 0;
      scene.classList.add('disturbed');
      const step = () => {
        if (beat === 7 || document.hidden) return settle();
        const count = Math.floor(chars.length * Math.max(0, beat - 1) / 6);
        line.textContent = chars.map((ch, i) => i < count ? ch : wrong[(i + (beat < 2 ? 0 : 2)) % wrong.length]).join('');
        beat++;
        frame = setTimeout(step, 480);
      };
      step();
    }

    function updateControls() {
      if (!controls) return;
      const count = slides().length;
      scene.classList.toggle('art-free', !count);
      controls.hidden = count <= 1 && (lines.length <= 1 || reduced());
      for (const part of controls.querySelectorAll('[data-prev],[data-next],[data-slide-position]')) part.hidden = count <= 1;
      controls.querySelector('[data-slide-position]').textContent = count ? `${n + 1} / ${count}` : '';
      const pause = controls.querySelector('[data-pause]');
      pause.hidden = reduced();
      pause.classList.toggle('paused', !auto);
      pause.title = auto ? '暂停轮播' : '继续轮播';
      pause.setAttribute('aria-label', pause.title);
    }
    function schedule() {
      clearTimeout(timer);
      if (!controls || reduced() || !auto || dark || document.hidden || !inView || busy) return;
      const delay = Math.max(12000, Array.from(lines[page] || '').length * 330 + 4200);
      timer = setTimeout(() => {
        if (slides().length > 1) change(1);
        if (speech && lines.length > 1) { page = (page + 1) % lines.length; show(true); }
        schedule();
      }, delay);
    }
    async function change(delta, resize = false) {
      const list = available();
      const token = ++sequence;
      const target = resize ? (n + delta) % list.length : (n + delta + list.length) % list.length;
      const current = scene.querySelector('.hero-slide.current');
      const picture = document.createElement('picture');
      picture.className = 'hero-slide';
      picture.setAttribute('aria-hidden', 'true');
      const img = new Image();
      img.className = 'scene-art';
      img.alt = '';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      picture.append(img);
      img.src = list[target];
      try { await img.decode(); }
      catch {
        if (token !== sequence) return;
        // A broken custom URL should never replace a working slide.
        const step = delta || 1;
        const canKeep = !resize && current.querySelector('img').naturalWidth;
        if (Math.abs(delta) < list.length - 1) {
          return change(delta + Math.sign(step), resize);
        }
        if (canKeep) return;
        img.src = narrow.matches ? '/assets/banner-m1.webp' : '/assets/banner-d1.webp';
        try { await img.decode(); } catch { return; }
      }
      if (token !== sequence || !scene.isConnected) return;
      n = target;
      current.classList.remove('current');
      picture.classList.add('current');
      current.after(picture);
      if (!reduced() && !resize && picture.animate) {
        const fade = picture.animate([{opacity: 0}, {opacity: 1}], {duration: 1600, easing:'ease-in-out'});
        fade.finished.then(() => current.remove(), () => current.remove());
      } else current.remove();
      updateControls();
    }
    const reset = () => {
      if (dark) { dark = false; show(false); }
      schedule();
    };
    const toggle = () => { dark = !dark; mirrorPage = 0; show(true); schedule(); };
    listen(trigger, 'click', toggle);
    listen(speech, 'click', () => {
      if (dark) mirrorPage = (mirrorPage + 1) % echoes.length;
      else page = (page + 1) % lines.length;
      show(true);
      schedule();
    });
    listen(document, 'keydown', event => {
      if (!event.defaultPrevented && event.key === 'Escape' && dark && !document.querySelector('.search-modal.open,.lightbox.open,.hue-popover.open,.mobile-open')) reset();
    });
    listen(document, 'visibilitychange', () => { if (document.hidden) show(false); schedule(); });
    let observer;
    if (controls) {
      const current = scene.querySelector('.hero-slide.current img');
      const initial = slides().findIndex(url => {
        try { return new URL(url, document.baseURI).href === current.currentSrc; } catch { return false; }
      });
      if (initial >= 0) n = initial;
      listen(current, 'error', () => change(0, true));
      if (current.complete && !current.naturalWidth) change(0, true);
      listen(narrow, 'change', () => { n = 0; updateControls(); change(0, true); schedule(); });
      for (const [key, step] of [['prev', -1], ['next', 1]]) {
        listen(controls.querySelector(`[data-${key}]`), 'click', () => { change(step); schedule(); });
      }
      listen(controls.querySelector('[data-pause]'), 'click', () => {
        auto = !auto; save('alice_slides', auto); if (!auto) show(false); updateControls(); schedule();
      });
      listen(speech, 'pointerenter', event => { if (event.pointerType === 'mouse') { busy = true; schedule(); } });
      listen(speech, 'pointerleave', () => { busy = false; schedule(); });
      if (window.IntersectionObserver) {
        observer = new IntersectionObserver(([entry]) => { inView = entry.isIntersecting; schedule(); });
        observer.observe(scene);
      }
      updateControls();
    }
    refresh = () => {
      show(false);
      updateControls();
      schedule();
    };
    show(!!controls && auto, true);
    schedule();
    dispose = () => {
      sequence++;
      clearTimeout(frame);
      clearTimeout(timer);
      observer?.disconnect();
      listeners.abort();
      if (scene.isConnected) { dark = false; show(false); }
    };
  }
  window.addEventListener('tea:page', mount);
  window.addEventListener('tea:theme', () => refresh());
  media.addEventListener('change', () => { syncMotion(); refresh(); });
  mount();
})();
