/* The board has its own audience and attachments. Nothing here sends a chat message. */
globalThis.FabShiftBoard = ({$, api, escapeHtml: esc, showToast}) => {
  const base = '/api/shift-board', filter = $('#boardFilters'), modal = $('#boardDialog');
  const list = $('#boardList'), content = $('#boardContent'), area = $('#boardArea');
  const titles = {note:'普通留言', handover:'交接事项', incident:'异常跟进', notice:'部门通知'};
  const states = {pending:'待跟进', claimed:'跟进中', resolved:'已解决', archived:'已归档', open:'已发布'};
  const actions = {create:'发布', take:'接手', release:'交回待跟进', resolve:'解决', reopen:'重开',
    reply:'回复', correct:'更正原文', archive:'归档', pin:'置顶', unpin:'取消置顶', image:'分享图片'};
  const shifts = {day:'白班', night:'夜班', unknown:'班次未知'};
  const post = (url, data) => api(url, {method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const path = () => base + '/' + area.value + '/messages';
  const op = () => Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
  const stamp = s => s.slice(0,16).replace('T',' ');
  const fields = form => Object.fromEntries([...new FormData(form)].filter(([,v])=>v));
  const admin = () => access.managed.includes(area.value);
  let access, ready, version = 0, next = null, preview, detailRequest = 0;
  function badge(count) {
    $('#boardBadge').hidden = !count;
    $('#boardBadge').textContent = count || '';
  }
  async function init() {
    access = await api(base);
    $('#boardNav').hidden = !access.departments.length;
    area.innerHTML = '<option value="">选择部门</option>' +
      access.departments.map(d=>`<option>${esc(d)}</option>`).join('');
    area.value = access.current;
    area.hidden = !access.departments.length || (access.departments.length === 1 && !!access.current);
    if (access.current) badge((await api(path()+'?limit=1')).unread);
  }
  async function load(more=false) {
    const id = ++version;
    const summary = $('#boardSummary');
    if (!more) list.replaceChildren();
    $('#boardMore').hidden = true;
    try {
      await (ready ||= init());
      if (id !== version) return;
      $('#boardNew').disabled = filter.hidden = !area.value;
      if (!area.value) {
        summary.textContent = access.departments.length ? '请选择要管理的部门。' : '当前部门未启用值班留言板。';
        return;
      }
      const query = new URLSearchParams(fields(filter));
      if (more) query.set('cursor', next);
      const data = await api(path()+'?'+query);
      if (id !== version) return;
      if (data.department === access.current) badge(data.unread);
      summary.textContent = data.department+' 部门 · '+data.unread+' 条未读';
      next = data.next_cursor;
      $('#boardMore').hidden = next == null;
      list.insertAdjacentHTML('beforeend',data.items.map(row=>`
        <button class="board-row" data-key="${esc(row.id)}">
          <span class="board-meta">${row.unread?'<b>未读</b>':''}${row.pinned?'置顶 · ':''}${titles[row.kind]} · ${esc(row.author)} · ${shifts[row.shift]}
            <time>${stamp(row.updated)}</time></span>
          <strong>${esc(row.title)} <small>${row.expired?'已到期':states[row.status]}${row.assignee?' · '+esc(row.assignee):''}</small></strong>
          <span>${esc(row.body)}</span>
          ${row.next_step?`<span>下一步 · ${esc(row.next_step)}</span>`:''}
        </button>`).join(''));
      if (!list.children.length) list.innerHTML='<p>暂无符合条件的留言</p>';
    } catch (error) {
      if (id !== version) return;
      list.replaceChildren();
      badge(0);
      summary.textContent = error.message;
      if (!access) ready = null;
    }
  }
  function open(title, html) {
    $('#boardTitle').textContent = title;
    content.innerHTML = html;
    $('#boardProblem').textContent = '';
    if (!modal.open) modal.showModal();
  }
  function submit(form, fn) {
    let request = op();
    form.oninput = () => {request=op();};
    form.onsubmit = async e => {
      e.preventDefault();
      const button = form.querySelector('button[type=submit]');
      if (button.disabled) return;
      button.disabled=true;
      try {
        const result = await fn(request);
        if (modal.open && form.isConnected) {
          if (preview) URL.revokeObjectURL(preview);
          await show(result.id);
        } else {
          await load();
        }
      } catch (error) {
        button.disabled=false;
        $('#boardProblem').textContent = error.message;
      }
    };
  }
  function compose() {
    open('发布到 '+area.value+' 部门', `<form id="boardPost" class="board-fields">
      <label class="wide">类型<select name="kind">${Object.entries(titles).filter(([k])=>k!=='notice'||admin()).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
      <label class="wide">标题<input name="title" maxlength="120" required></label>
      <label class="wide">内容 / 观察与已做事项<textarea name="body" rows="4" maxlength="4000" required></textarea></label>
      <label>设备<input name="equipment" maxlength="80"></label><label>Lot<input name="lot" maxlength="80"></label>
      <label>观察时间（UTC+8）<input name="observed" type="datetime-local"></label>
      <label hidden>有效期至（UTC+8）<input name="expires" type="datetime-local" disabled></label>
      <label class="wide" hidden>下一步<textarea name="next_step" rows="2" maxlength="600" disabled></textarea></label>
      <button type="submit" class="primary-btn wide">发布到 ${esc(area.value)} 部门</button></form>`);
    const form = $('#boardPost'), f = form.elements;
    f.kind.onchange = () => {
      const tracked=['handover','incident'].includes(f.kind.value);
      f.next_step.parentNode.hidden = f.next_step.disabled = !tracked;
      f.observed.required = f.next_step.required = tracked;
      f.expires.parentNode.hidden = f.expires.disabled = f.kind.value !== 'notice';
    };
    submit(form,operation_id=>{
      const data = fields(form);
      for (const key of ['observed','expires']) if (data[key]) data[key]+=':00+08:00';
      return post(path(),{...data,operation_id});
    });
  }
  function controls(item,url) {
    if (item.status === 'archived') return;
    const options = ['reply'];
    if (item.author===access.actor) options.push('correct');
    if (item.status==='pending') options.push('take');
    if (admin() || item.assignee===access.actor) {
      if (item.status==='claimed') options.push('release','resolve');
      if (item.status==='resolved') options.push('reopen');
    }
    if (admin()) {
      if (!item.expired) options.push(item.pinned?'unpin':'pin');
      if (['open','resolved'].includes(item.status)) options.push('archive');
    }
    content.insertAdjacentHTML('beforeend', `
      <form id="boardAction" class="board-fields">
        <label class="wide">操作<select name="action">${options.map(k=>`<option value="${k}">${actions[k]}</option>`).join('')}</select></label>
        <label class="wide">回复 / 处理说明<textarea name="body" rows="2" maxlength="4000" required></textarea></label>
        <button type="submit" class="primary-btn wide">确认回复</button>
      </form>
      <details><summary>向 ${esc(area.value)} 部门分享图片</summary><form id="boardImage" class="board-fields">
        <input class="wide" type="file" accept="image/png,image/jpeg" name="file" required aria-label="选择部门图片">
        <img id="boardPreview" class="wide" alt="共享图片预览" hidden>
        <label class="wide"><span><input type="checkbox" name="confirm_department" value="${esc(area.value)}" required> 确认向 ${esc(area.value)} 部门共享所选图片</span></label>
        <button type="submit" class="secondary-btn wide">确认分享</button></form></details>`);
    const change=$('#boardAction'), {action,body}=change.elements;
    action.onchange = () => {
      body.parentNode.hidden=body.disabled=['take','pin','unpin'].includes(action.value);
      body.value=action.value==='correct'?item.body:'';
      change.querySelector('button').textContent='确认'+actions[action.value];
    };
    submit(change,operation_id=>post(url+'/events',{...fields(change), operation_id,version:item.version}));
    const upload=$('#boardImage'), file=upload.elements.file;
    file.onchange = () => {
      upload.elements.confirm_department.checked=false;
      if (preview) URL.revokeObjectURL(preview);
      $('#boardPreview').hidden=true;
      if (file.files[0]) {
        preview=URL.createObjectURL(file.files[0]);
        $('#boardPreview').src=preview;
        $('#boardPreview').hidden=false;
      }
    };
    submit(upload,operation_id=>{
      const data=new FormData(upload);
      data.set('version',item.version);
      data.set('operation_id',operation_id);
      return api(url+'/images',{method:'POST',body:data});
    });
  }
  async function show(key) {
    const id=++detailRequest, url=path()+'/'+encodeURIComponent(key);
    try {
      const row=await api(url);
      if (id!==detailRequest || row.department!==area.value) return;
      open(row.title,`<div class="board-meta">${esc(row.department)} · ${titles[row.kind]} · ${states[row.status]} · ${esc(row.author)}</div>
        <p>观察于 ${stamp(row.observed)} · ${shifts[row.shift]} ${esc(row.equipment)} ${esc(row.lot)}</p>
        ${row.expires?`<p>有效期至 ${stamp(row.expires)}${row.expired?'（已到期）':''}</p>`:''}
        <p>${esc(row.body)}</p>${row.next_step?`<p>下一步 · ${esc(row.next_step)}</p>`:''}
        <ol id="boardHistory"></ol><button id="boardHistoryMore" class="secondary-btn" hidden>后续记录</button>`);
      const more=$('#boardHistoryMore');
      const events=async data=>{
        if (id!==detailRequest || !modal.open) return;
        if (data.version!==row.version) return show(key);
        $('#boardHistory').insertAdjacentHTML('beforeend',data.events.map(e=>`
          <li><span class="board-meta">${esc(e.actor)} · ${actions[e.action]} · ${stamp(e.created)}</span>
          ${e.action==='create' && e.body===row.body?'':esc(e.body)}
          ${e.image_id?`<img src="${url}/images/${encodeURIComponent(e.image_id)}" alt="部门图片">`:''}</li>`).join(''));
        more.hidden=data.next_cursor==null;
        more.onclick=async()=>{
          more.disabled=true;
          try { await events(await api(url+'?cursor='+data.next_cursor)); }
          catch(error) { showToast(error.message); }
          finally { more.disabled=false; }
        };
        if (data.events.length) await post(url+'/read',{version:data.events.at(-1).seq});
        await load();
      };
      controls(row,url);
      await events(row);
    } catch(error) { showToast(error.message); }
  }
  function bind() {
    if (document.body.dataset.employeeLogin==='on') (ready ||= init()).catch(()=>{ready=null;});
    area.onchange=()=>{filter.reset(); load();};
    $('#boardNew').onclick=compose;
    $('#boardMore').onclick=()=>load(true);
    filter.onsubmit=e=>{e.preventDefault();load();};
    filter.elements.status.onchange=()=>load();
    list.onclick=e=>{const key=e.target.closest('[data-key]')?.dataset.key;if(key) show(key);};
    $('#boardClose').onclick=()=>modal.close();
    modal.onclose=()=>{
      if (modal.open) return;
      if ($('#checklistView').classList.contains('active')) highlights();
      detailRequest++;
      content.replaceChildren();
      if (preview) URL.revokeObjectURL(preview);
    };
  }
  let highlightVersion=0;
  async function highlights() {
    const id=++highlightVersion, box=$('#boardHighlights');
    box.hidden=true;
    box.replaceChildren();
    if (document.body.dataset.employeeLogin!=='on') return;
    try {
      await (ready ||= init());
      if (!access.current) return;
      const data=await api(base+'/highlights');
      if (id!==highlightVersion) return;
      box.innerHTML=[[data.known_shift?'上一班待跟进 · 含更早未结':'待跟进 · 班次未知',data.active],['部门通知',data.notices]]
        .map(([title,group])=>`<section class="panel"><h3>${title} · ${group.items.length}${group.next_cursor==null?'':'+'}</h3>
          ${group.items.map(row=>`<button class="board-row" data-id="${esc(row.id)}">${esc(row.title)} · ${states[row.status]}</button>`).join('')||'<p>暂无记录</p>'}
          ${group.next_cursor!=null?'<button class="secondary-btn">查看留言板</button>':''}</section>`).join('');
      box.onclick=e=>{
        const button=e.target.closest('button');
        if (!button) return;
        area.value=data.department;
        if (button.dataset.id) show(button.dataset.id);
        else $('#boardNav').click();
      };
      box.hidden=false;
    } catch {
      if (id===highlightVersion && access?.current) {
        box.hidden=false;
        box.textContent='部门留言暂不可用。';
      }
    }
  }
  return {bind,load,highlights};
};
