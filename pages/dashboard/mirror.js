// Only this illustrated scene and the decorative portrait participate in the cycle.
// Never replace, clone or scramble form values, labels, comments or other live data.
(() => {
  const root = document.documentElement;
  const desk = document.getElementById('desk');
  if (!desk) return;
  const q = selector => desk.querySelector(selector);
  const first = q('.desk-print'), other = q('.desk-other');
  const curtain = q('.desk-rift'), title = q('h2 span'), speaker = q('[data-speaker]');
  const speech = q('[data-dialogue]'), line = q('[data-line]');
  const mirror = q('[data-mirror]'), motion = q('#btn-fx');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const pages = [
    ['林中茶会', '欢迎回来。今天想先拆哪封信？', '白兔的杯子，怎么还冒着热气？', '你也收到了那封没有署名的信吗？', '你写的每个字，我都读过。'],
    ['阁楼藏书', '把灯拨亮些，陪我读完这一页吧。', '刚才替我翻页的，是你吗？', '书架旁的玩偶又不见了。', '别回头。下一页写着你的名字。'],
    ['玫瑰庭院', '摘一朵白玫瑰，夹在信里好不好？', '猫的脚印停在了这里。', '为什么这朵花只肯在夜里开？', '是你说，白色太寂寞了。'],
  ];
  const alias = ['茶会管理室','茶会管理室','茶会縺理室','譁逅ノ縺壹','镜中茶会','镜中茶会','茶会管理室'];
  const sen = ['100','085','067','045','021','006','000'];
  const lengths = [7300,3200,3550,3550,3900,4480,4200];
  const day = ['今天的第一封信，闻起来像阳光。','桌边的书摊开了，要一起翻翻吗？','花园里有一朵玫瑰，刚好可以夹进日记。'];
  const night = () => root.classList.contains('dark');
  const saved = () => { try { return localStorage.getItem('ab_webui_motion') !== '0' && localStorage.getItem('alice_fx') !== '0'; } catch { return true; } };
  let book=0, pendingBook=0, act=0, enabled=saved(), variation=0, cut=null;
  let tick=0, started=0, left=lengths[0], sequence=0, active=true;
  const playing = () => enabled && !reduce.matches;
  const ready = (image) => image.complete && image.naturalWidth>0;
  const visible = () => active && !document.hidden;
  const disturbed = () => act>=3 && act<6;
  function paint() {
    const dark = night(), ink = dark && disturbed(), page = pages[book];
    desk.dataset.act = act;
    desk.dataset.book = book;
    root.classList.toggle('desk-ink',ink);
    mirror.hidden = !dark;
    q('[data-sen]').textContent = 'SEN '+sen[act];
    q('[data-mirror-label]').textContent = act>0 ? '返回' : '入境';
    mirror.setAttribute('aria-pressed',String(act>0));
    title.textContent=alias[act];
    speaker.textContent = ink ? (act===5 ? '奈亚' : '奈亚　繧｢繝ｪ') : (act===2 ? '爱丽縺' : '爱丽丝');
    const normal = dark ? page[1] : day[book];
    const saying = [normal,page[2],page[3],page[4],'信封上的字，怎么都变成了縺ゅ……','这一次，轮到我来找你了。','刚刚……你在和谁说话？'][act];
    line.textContent = variation ? (ink ? '不要念出我的名字。' : '留一张纸条，写给明天的自己吧。') : saying;
    speech.setAttribute('aria-label', (ink?'奈亚':'爱丽丝')+'说，'+line.textContent+' 下一句');
    q('#desk-chapter').textContent = page[0];
    q('#desk-number').textContent = '0'+(book+1);
    q('#desk-step').textContent = (book+1)+' / 3';
    motion.querySelector('span').textContent = reduce.matches ? '静态' : playing() ? '暂停' : '继续';
    motion.setAttribute('aria-pressed',String(playing()));
    motion.title = reduce.matches ? '系统已启用减少动态效果' : playing() ? '暂停自动演出' : '继续自动演出';
    motion.disabled=reduce.matches;
    motion.querySelector('path').setAttribute('d', playing() ? 'M7 5v10m6-10v10' : 'M6 4l9 6-9 6z');
  }
  function clearCut() {
    if (!cut) return;
    clearTimeout(cut.timer);
    cut=null;
    curtain.replaceChildren();
    desk.classList.remove('tearing');
  }
  function stop() {
    if (tick) left=Math.max(0,left-(performance.now()-started));
    clearTimeout(tick); tick=0;
    if (cut) { clearCut(); left=480; }
  }
  function plan() {
    if (!playing() || !visible() || tick || cut || pendingBook!==book) return;
    started=performance.now();
    tick=setTimeout(()=>{
      tick=0;
      if (!night() || act===6) { turn(1); return; }
      transition(act+1);
    },left);
  }
  function settle(next) {
    clearCut(); act=next; variation=0;
    left=night() ? lengths[act] : 14500;
    paint(); plan();
  }
  function transition(next) {
    stop();
    if (!playing() || !visible() || ![0,1,3,6].includes(next) || !ready(first) || !ready(other)) {
      settle(!ready(other) ? 0 : next); return;
    }
    // Four held, irregular exposures of the current scene. The next illustration
    // stays completely hidden until the cut, including the face and flowers.
    const main=next===3, duration=main ? 300+Math.random()*120 : 210+Math.random()*65;
    const sign=Math.random()>.5?1:-1;
    const bands=[.18,.36,.46,.60,.80].map((center,i)=>{
      const slice=document.createElement('div');
      const y=100*center+Math.random()*6-3;
      slice.style.clipPath='inset('+y+'% 0 '+(100-y-(i%2?7:2.8))+'% 0)';
      slice.append(first.parentElement.cloneNode(true),other.parentElement.cloneNode(true));curtain.append(slice);
      return slice;
    });
    desk.classList.add('tearing');
    cut={timer:0};
    const hold=[.29+Math.random()*.06,.18,.30,.23];hold[3]=1-hold[0]-hold[1]-hold[2];
    function exposure(n) {
      if (n===4) { settle(next);return; }
      const x=(main ? 1 : .60)*sign*[1,-.5,.8,-.22][n];
      bands.forEach((slice,i)=>slice.style.transform='translateX('+(i%2?-1:1)*x*(.6+.45*Math.random())+'%)');
      curtain.style.setProperty('--shade',String([.11,.24,.17,.39][n]));
      cut.timer=setTimeout(()=>exposure(n+1),duration*hold[n]);
    }
    exposure(0);
  }
  async function turn(delta) {
    stop();const serial=++sequence, next=(pendingBook+delta+pages.length)%pages.length;
    pendingBook=next;
    const prefix = matchMedia('(max-width: 660px)').matches ? './mini-' : './desk-';
    const file = n => String(next)+n+'.webp'+(next===2 && n===1?'?v=2':'');
    const pair = [0,1].map(n=>{const el=new Image();el.src=prefix+file(n);return el;});
    try { await Promise.all(pair.map(img=>img.decode())); }
    catch { if (serial===sequence) { pendingBook=book; settle(0); } return; }
    if (serial!==sequence) return;
    book=next;
    [first,other].forEach((img,n)=>{
      img.previousElementSibling.srcset='./mini-'+file(n);
      img.src='./desk-'+file(n);
    });
    settle(0);
  }
  function reset() { sequence++; pendingBook=book; stop(); settle(0); }
  mirror.onclick=()=>{
    if (!night()) return;
    if(cut){reset();return;}
    sequence++;pendingBook=book;transition(act===0?3:0);
  };
  motion.onclick=()=>{
    stop();enabled=!enabled;
    try { localStorage.setItem('ab_webui_motion',enabled?'1':'0'); if(enabled)localStorage.removeItem('alice_fx'); } catch {}
    paint();plan();
  };
  q('#desk-prev').onclick=()=>turn(-1);
  q('#desk-next').onclick=()=>turn(1);
  speech.onclick=()=>{variation=1-variation;paint();};
  document.addEventListener('keydown',e=>{if(e.key==='Escape' && !e.defaultPrevented && (act||cut||pendingBook!==book))reset();});
  document.addEventListener('visibilitychange',()=>visible()?plan():stop());
  reduce.addEventListener('change',reset);
  let wasNight=night();
  new MutationObserver(()=>{if(night()!==wasNight){wasNight=night();reset();}}).observe(root,{attributeFilter:['class']});
  if(window.IntersectionObserver)new IntersectionObserver(([entry])=>{
    active=entry.isIntersecting;
    if (visible()) plan(); else stop();
  }).observe(desk);
  reset();
})();
