// The editor only receives the AstrBot bridge helpers. It never holds site credentials.
window.mountLetters = async ({root, apiGet, apiPost, esc, toast, confirm, report, saved, mark, blogUrl, unread}) => {
  let status=null, pane='inbox', onlyUnread=false, requestId=0, statusId=0, totalUnread=null;
  const labels={off:'已关闭',draft:'仅草稿',auto:'自动发布'};
  const phases={operator:'仅手动',waiting:'待巡查',manual:'手动回复',sent:'自动发布',draft:'待审核',held:'已跳过',failed:'需检查',queued:'待处理'};
  const q=key=>root.querySelector(key);
  // SQLite stores UTC. Use the same UTC+8 clock for the article, inbox, log and daily limit.
  const atBeijing=ms=>new Date(ms+8*3600000).toISOString().slice(0,16).replace('T',' ');
  const when=ts=>ts ? atBeijing(ts*1000).slice(5) : '尚未检查';
  function posted(value){
    const raw=String(value||'').trim(), iso=raw.replace(' ','T');
    const time=Date.parse(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso)?iso:iso+'Z');
    return Number.isFinite(time)?atBeijing(time):raw;
  }
  const button=(key,text,style='')=>`<button class="ab-btn ${style}" type="button" ${key}>${text}</button>`;
  const bind=(key,fn)=>{q(key).onclick=fn;};
  const spin=async(el,text,fn)=>{
    if(el.disabled)return;
    const old=el.textContent;el.disabled=true;el.textContent=text;
    try{await fn();}catch(e){report(e);}finally{el.disabled=false;el.textContent=old;}
  };
  root.innerHTML=`<section class="letters ab-card">
    <div class="letters-top"><div class="letters-identity"><span class="letter-seal" aria-hidden="true"></span><div><h2>爱丽丝的回信 <span id="reply-mode" role="status">读取中</span></h2><p id="reply-summary"></p></div></div>
    <div class="letters-actions">${button('id="reply-refresh"','刷新')}${button('id="reply-settings" aria-expanded="false"','回信设置','ab-btn-primary')}</div></div>
    <p id="reply-note" role="alert" hidden></p>
    <section id="reply-editor" hidden></section>
    <div class="letters-nav" role="group" aria-label="评论视图">${button('data-pane="inbox"','访客留言')}${button('data-pane="drafts"','草稿箱 <span id="reply-count"></span>')}${button('data-pane="recent"','回信记录')}</div>
    <div id="reply-list"></div>
  </section>`;
  const list=q('#reply-list'), editor=q('#reply-editor');
  const anchor=q('#reply-settings');
  const unsavedEditors=()=>[...list.querySelectorAll('textarea')].some(el=>el.value!==el.defaultValue);
  const canDiscard=async()=>!unsavedEditors()||await confirm('放弃正在编辑的回信？','这次修改还没有发送。');
  function summary(data) {
    const {settings:s,state:z,choices}=data;
    const mode=q('#reply-mode');mode.textContent=labels[s.mode];mode.dataset.state=s.mode;
    const who=s.persona||choices.default_persona||'跟随默认人格';
    const count=z.draft_count??z.counts.draft??0;
    q('#reply-count').textContent=count ? ' '+count : '';
    const texts=[who, s.mode==='off'?'仅手动回复':`每 ${s.interval} 分钟检查`,`今日生成 ${z.used} / ${s.daily}`];
    if(s.mode!=='off')texts.push(z.active?'正在为 #'+z.active+' 写信':(z.checked?'上次检查 '+when(z.checked):'等待首次检查'));
    q('#reply-summary').replaceChildren(...texts.map(value=>{const part=document.createElement('span');part.textContent=value;return part;}));
    const conflict=editor.childElementCount&&editor.dataset.revision!==data.revision;
    const warning=(conflict?'回信设置已在其他页面更改。请保留你的修改，取消后重新打开设置。':'') || z.error || (s.mode!=='off'&&z.used>=s.daily?'今日自动生成已达上限，明天再继续。':'');
    q('#reply-note').hidden=!warning;q('#reply-note').textContent=warning;
  }
  async function refreshStatus(){
    const id=++statusId;
    try{
      const res=await apiGet('replies/status');
      if(id!==statusId)return;
      status=res;
      summary(res);
    } catch(e){
      if(e?.name==='AbortError')throw e;
      if(id!==statusId)return;
      q('#reply-mode').textContent='未连接';q('#reply-note').textContent=e.message;q('#reply-note').hidden=false;
    }
  }
  function edit(data) {
    const s=data.settings, c=data.choices;editor.dataset.revision=data.revision;
    const choices=(key,values,defaultName)=>{
      const entries=[...new Set(['',...values,s[key]])];
      return entries.map(v=>`<option value="${esc(v)}" ${s[key]===v?'selected':''}>${v?esc(v):'跟随默认'+(defaultName?' · '+esc(defaultName):'')}</option>`).join('');
    };
    const field=(label,body,hint='')=>`<label class="letter-field"><span>${label}</span>${body}${hint?'<small>'+hint+'</small>':''}</label>`;
    const number=(key,label,lo,hi)=>field(label,`<input class="ab-input" type="number" name="${key}" value="${s[key]}" min="${lo}" max="${hi}" step="1" required>`);
    const area=(key,label,limit,placeholder,hint='')=>field(label,`<textarea name="${key}" class="ab-textarea" rows="2" maxlength="${limit}" placeholder="${esc(placeholder)}">${esc(s[key])}</textarea>`,hint);
    editor.innerHTML=`<form id="reply-form">
      <fieldset class="reply-modes"><legend>新留言的处理方式</legend>
        ${[['off','关闭','由你手动回复'],['draft','仅生成草稿','审核后再发布'],['auto','自动发布','以博主身份公开回复']].map(([value,title,help])=>`<label><input type="radio" name="mode" value="${value}" ${value===s.mode?'checked':''}><span><b>${title}</b><small>${help}</small></span></label>`).join('')}
      </fieldset>
      <p class="letter-tip" id="reply-rule"></p>
      <div class="letter-grid">
        ${field('回信人格',`<select class="ab-select" name="persona">${choices('persona',c.personas,c.default_persona)}</select>`)}
        ${field('对话模型',`<select class="ab-select" name="provider">${choices('provider',c.providers,c.default_provider)}</select>`)}
        ${area('style','回信口吻',800,'例如，稍微俏皮些，别每次都用相同的开场。')}
        ${area('notes','公开记忆',1500,'例如，每年初雪那天，茶会都供应橙皮热可可。','这里的内容可能出现在公开回信中，请勿填写私人信息。')}
      </div>
      <div class="letter-limits">${number('interval','间隔（分钟）',1,1440)}${number('batch','每轮上限',1,10)}${number('daily','每日生成上限',1,500)}${number('depth','记住上文（条）',0,12)}${number('length','最多字数',20,500)}</div>
      <p class="letter-tip">读取当前文章节选和本条对话的公开上文。上文条数填 0 可关闭对话记忆。每日额度按北京时间重置，包含模型重试。</p>
      ${field('跳过词',`<input name="skip_words" class="ab-input" maxlength="500" value="${esc(s.skip_words.replace(/\n/g,'，'))}" placeholder="昵称或留言中出现这些词时，留给你来回复。多个词用逗号分开。">`)}
      <details class="letter-sampler"><summary>试写一封回信</summary>
        <p class="letter-tip">用当前设置和模拟留言试写，调用一次模型。不会公开或存入草稿，也不占用自动生成额度。</p>
        <div class="sample-row"><input id="reply-sample" type="text" class="ab-input" aria-label="模拟留言" maxlength="1500" placeholder="我下次还能来喝热可可吗？"/>${button('id="reply-preview"','试写')}</div>
        <div id="reply-result" aria-live="polite" hidden></div>
      </details>
      <div class="letters-actions letter-save">${button('id="reply-cancel"','取消')}<button id="reply-save" class="ab-btn ab-btn-primary" type="submit">保存回信设置</button></div>
    </form>`;
    const form=q('#reply-form');
    const read=()=>{
      const result=Object.fromEntries(new FormData(form));
      for(const key of ['interval','batch','daily','depth','length'])result[key]=Number(result[key]);
      return result;
    };
    function rule(){
      q('#reply-rule').textContent={off:'关闭后，未发布的自动任务会停止，已有草稿保留。',draft:'只为新留言写草稿，保留 30 天。可编辑、发布或跳过。',auto:'只回复开启后的新留言。旧留言和已有草稿不会自动发出。'}[read().mode];
    }
    rule(); form.onchange=rule;
    form.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='reply-sample'){e.preventDefault();q('#reply-preview').click();}});
    form.onsubmit=async e=>{
      e.preventDefault();
      const settings=read(),enable=settings.mode==='auto' && s.mode!=='auto';
      if(enable && !await confirm('开启自动发布？','爱丽丝会以博主身份公开回复启用后的新评论。原有留言和草稿不会补发。'))return;
      await spin(q('#reply-save'),'保存中…',async()=>{
        status=await apiPost('replies/config',{settings,revision:data.revision,confirm_publish:enable});
        ++statusId; close();toast('回信设置已保存。');
        if(pane==='recent'||(pane==='inbox'&&!unsavedEditors()))await select(pane);
      });
    };
    bind('#reply-cancel',async()=>{close();await refreshStatus();});
    bind('#reply-preview',e=>spin(e.currentTarget,'试写中…',async()=>{
      if(!form.reportValidity())return;
      const result=q('#reply-result');result.hidden=false;result.textContent='爱丽丝正在写信…';
      const input=q('#reply-sample');
      try{
        const out=await apiPost('replies/preview',{settings:read(),content:input.value.trim()||input.placeholder});
        result.textContent=out.content;
      } catch(err){result.textContent=err.message;}
    }));
    editor.hidden=false;anchor.textContent='收起设置';anchor.setAttribute('aria-expanded','true');
  }
  function close(){
    saved('reply-settings');editor.hidden=true;editor.replaceChildren();anchor.textContent='回信设置';anchor.setAttribute('aria-expanded','false');
    if(status)summary(status);
  }
  anchor.onclick=async()=>{
    if(!editor.hidden){
      editor.hidden=true;anchor.textContent='回信设置';anchor.setAttribute('aria-expanded','false');return;
    }
    if(editor.childElementCount){editor.hidden=false;anchor.textContent='收起设置';anchor.setAttribute('aria-expanded','true');return;}
    if(!status)await refreshStatus();if(status&&!editor.childElementCount)edit(status);
  };
  function entry(c,draft=null){
    const id=Number(c.id),admin=!!c.is_admin,answered=!!c.replied_by_alice;
    const hidden=c.status && c.status!=='approved';
    const phase=Object.prototype.hasOwnProperty.call(phases,c.reply_phase)?c.reply_phase:'';
    const canSkip=['waiting','queued','draft','failed'].includes(phase);
    const name=esc(c.author_name||'访客'),title=esc(c.post_title||'文章');
    const icon=admin?'博':esc(Array.from(c.author_name||'客')[0]);
    const article=c.post_slug?`<a target="_blank" rel="noopener" href="${esc(blogUrl)}/posts/${encodeURIComponent(c.post_slug)}">${title} ↗</a>`:title;
    const actions=draft ? button('data-skip="'+id+'"','跳过') :
      (admin||hidden?'':button('data-open-ir="'+id+'"',answered?'追评':'回复','ab-btn-primary')+(!answered && canSkip ? button('data-skip="'+id+'"','跳过自动回复') : ''))+button('data-cdel="'+id+'"','删除','letter-remove');
    return `<article class="letter-entry" id="comment-${id}">
      <div class="letter-stamp ${admin?'is-alice':''}" aria-hidden="true">${icon}</div>
      <div class="letter-main">
        <div class="letter-meta"><strong>${name}</strong><span>${admin?'博主':hidden?'未公开':answered?'已回复':draft?'待审核':phases[phase]||'访客'}　#${id}</span>${article}</div>
        <p class="letter-body">${esc(c.content)}</p>
        <div class="letter-foot"><time title="北京时间">${esc(posted(c.created_at))}</time><div class="letters-actions">${actions}</div></div>
        ${admin?'':`<div id="ir-${id}" class="letter-answer ${draft?'':'hidden'}">
          <textarea id="irt-${id}" maxlength="1500" class="ab-textarea" aria-label="回复 ${name}" placeholder="回复 ${name}…">${esc(draft?.draft||'')}</textarea>
          <div class="letters-actions">${draft?'':button('data-ircancel="'+id+'"','取消')}${button('data-irsend="'+id+'" data-follow="'+Number(answered)+'"','发布回复','ab-btn-primary')}</div></div>`}
      </div></article>`;
  }
  function timeline(){
    const z=status.state;
    const start=z.started?'启用时间 '+atBeijing(z.started*1000)+'　·　已检查到 #'+z.cursor+'　·　':'记录时间均为';
    return `<div class="letter-log"><p class="letter-tip">${start}北京时间</p><p class="letter-tip">${z.counts.queued||0} 条等待处理　·　${z.counts.sent||0} 条自动发布　·　${z.counts.held||0} 条已跳过　·　展示近 30 天最新 12 条记录</p>
      ${z.recent.map(j=>`<div><time>${when(j.changed)}</time><strong>#${j.id}</strong><span>${phases[j.phase]}</span><span>${esc(j.note||'')}${j.due?' 下次重试不早于 '+when(j.due):''}</span></div>`).join('')||'<p class="letter-quiet">还没有回信记录。</p>'}</div>`;
  }
  let before=0, previous=[];
  async function select(next){
    const token=++requestId;
    pane=next;saved('reply-text');
    root.querySelectorAll('[data-pane]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.pane===next)));
    list.innerHTML='<p class="letter-quiet">正在拆信…</p>';
    try{
      if(next==='recent'){
        await refreshStatus();if(token!==requestId)return;
        if(!status)throw new Error('回信记录暂不可用。');
        list.innerHTML=timeline();
      }else if(next==='drafts'){
        const d=await apiGet('replies/drafts',{before}); if(token!==requestId)return;
        if(!d.items.length&&before){before=previous.pop()||0;return select('drafts');}
        list.innerHTML=d.items.map(item=>`<div class="letter-original" data-draftid="${item.id}"><span>评论 #${item.id}</span><p class="letter-body">${esc(item.draft)}</p><div class="letters-actions">${button('data-skip="'+item.id+'"','跳过')}${button('data-check="'+item.id+'"','核对并编辑','ab-btn-primary')}</div></div>`).join('')||'<p class="letter-quiet">没有待审核的草稿。仅草稿模式下，写好的回信会留在这里。</p>';
        if(d.more||before){
          list.insertAdjacentHTML('beforeend',`<div class="letters-actions">${before?button('data-page="back"','上一页'):''}${d.more?button('data-page="'+d.items[d.items.length-1].id+'"','下一页'):''}</div>`);
        }
        list.querySelectorAll('[data-check]').forEach(b=>b.onclick=()=>spin(b,'核对中…',async()=>{
          const id=Number(b.dataset.check);const comment=await apiGet('replies/original',{id});
          b.closest('[data-draftid]').innerHTML=entry(comment,d.items.find(x=>x.id===id));
        }));
      }else{
        const d=await apiGet('comments',{unread:onlyUnread?'1':'0'});if(token!==requestId)return;
        const items=d.comments||[];
        totalUnread=d.unread_total??items.filter(x=>!x.is_admin&&!x.replied_by_alice&&x.status==='approved').length;
        unread(totalUnread);
        list.innerHTML=`<div class="letter-filter"><span>最近 ${items.length} 条</span><div class="letters-actions">${button('id="c-all" aria-pressed="'+!onlyUnread+'"','全部留言')}${button('id="c-unread" aria-pressed="'+onlyUnread+'"','未回复')}</div></div>`+ (items.map(c=>entry(c)).join('')||'<p class="letter-quiet">没有新的留言。</p>');
        for(const key of ['all','unread'])bind('#c-'+key,async()=>{if(await canDiscard()){onlyUnread=key==='unread';await select('inbox');}});
      }
    }catch(e){if(token===requestId&&e?.name!=='AbortError')list.innerHTML=`<p class="letter-quiet" role="alert">${esc(e.message)}</p>`;}
  }
  list.addEventListener('input',()=>{if(unsavedEditors())mark('reply-text');else saved('reply-text');});
  list.addEventListener('click',async e=>{
    const b=e.target.closest('button');if(!b||b.disabled)return;
    const a=b.dataset;
    if(a.page){if(!await canDiscard())return;if(a.page==='back')before=previous.pop()||0;else{previous.push(before);before=Number(a.page);}return select(pane);}
    if(a.openIr){const box=q('#ir-'+a.openIr);box.classList.toggle('hidden');if(!box.classList.contains('hidden'))q('#irt-'+a.openIr).focus();return;}
    if(a.ircancel){
      const box=q('#irt-'+a.ircancel);
      if(box.value!==box.defaultValue && !await confirm('放弃这封回信？','其他正在编辑的回信会保留。'))return;
      box.value=box.defaultValue;q('#ir-'+a.ircancel).classList.add('hidden');
      if(!unsavedEditors())saved('reply-text');return;
    }
    if(a.irsend){
      const id=Number(a.irsend),input=q('#irt-'+id),text=input.value.trim();if(!text)return toast('请填写回信。',true);
      if(!await confirm('公开发布这封回信？','将以博主身份回复评论 #'+id+'。'))return;
      return spin(b,'发布中…',async()=>{
        input.readOnly=true;
        try{await apiPost('comments/reply',{id,content:text,follow_up:a.follow==='1'});}finally{input.readOnly=false;}
        if(a.follow!=='1'&&totalUnread!==null){totalUnread=Math.max(0,totalUnread-1);unread(totalUnread);}
        input.defaultValue=input.value;b.closest('.letter-entry').innerHTML='<p>已公开回复 #'+id+'。</p>';
        if(!unsavedEditors()){saved('reply-text');await select(pane);}
        toast('回信已发布。');await refreshStatus();
      });
    }
    if(a.cdel||a.skip){
      const remove=!!a.cdel, id=Number(a.cdel||a.skip);
      if(!await confirm(remove?'删除这条评论？':'跳过这封回信？',remove?'该评论与所有子回复都会删除。':'保留原留言，停止自动处理并移除相应草稿。之后仍可手动回复。'))return;
      return spin(b,'处理中…',async()=>{
        await apiPost(remove?'comments/delete':'replies/dismiss',{id});
        if(remove || pane==='drafts')(b.closest('[data-draftid]')||b.closest('.letter-entry')).remove();else{const label=b.closest('.letter-entry').querySelector('.letter-meta span');label.textContent='已跳过　#'+id;b.remove();}
        if(!unsavedEditors()){saved('reply-text');if(remove||pane==='drafts')await select(pane);}
        else if(remove){const counts=await apiGet('comments',{unread:'1'});if(counts.unread_total!=null){totalUnread=counts.unread_total;unread(totalUnread);}}
        toast(remove?'已删除。':'已跳过。');await refreshStatus();
      });
    }
  });
  root.querySelectorAll('[data-pane]').forEach(b=>b.onclick=async()=>{if(b.dataset.pane!==pane&&await canDiscard()){before=0;previous=[];await select(b.dataset.pane);}});
  bind('#reply-refresh',async e=>{const b=e.currentTarget;if(await canDiscard())await spin(b,'刷新中…',async()=>{if(pane!=='recent')await refreshStatus();await select(pane);});});
  await Promise.all([refreshStatus(),select('inbox')]);
};
