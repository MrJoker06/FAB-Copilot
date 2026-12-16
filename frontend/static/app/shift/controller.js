(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.FabShiftController = api;
})(globalThis, (root) => {
  function safeLink(value) {
    if (typeof value !== 'string' || !value || /[\s\\]/.test(value)) return null;
    if (value.startsWith('/') && !value.startsWith('//')) return value;
    try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null; }
    catch { return null; }
  }
  function filterItems(items, query, role = '', process = '') {
    const text = String(query || '').trim().toLowerCase();
    return items.filter(item => (!role || item.roles?.includes(role)) && (!process || item.process === process)
      && (!text || JSON.stringify(item).toLowerCase().includes(text)));
  }
  function createShiftController(deps) {
    const { $, escapeHtml: esc, showToast, setAgentOpen, showView, api, identityHeaders, processLabels,
      fetchImpl = root.fetch.bind(root), windowImpl = root } = deps;
    const board = root.FabShiftBoard?.(deps);
    let reports = [], documents = [], kind = 'case', selected = null, renderVersion = 0, refreshTimer = null;
    const recent = [];
    const statuses = {processing:'正在处理', ready:'可阅读', failed:'处理失败'};
    const reportAction = item => safeLink(item.url) ? `<a class="shift-report-link" href="${esc(safeLink(item.url))}" target="_blank" rel="noopener noreferrer" data-open-report="${esc(item.id)}" aria-label="打开${esc(item.title)}">打开报表<svg class="icon" aria-hidden="true"><use href="#i-external"/></svg></a>` : '<span class="shift-unavailable">链接未配置</span>';

    function renderReports() {
      const items = filterItems(reports, $('#shiftReportSearch').value);
      $('#shiftReportCards').innerHTML = items.map(item => `<article class="panel shift-report-card"><div class="shift-report-heading"><h2>${esc(item.title)}</h2></div><p>${esc(item.description)}</p><div class="shift-report-object">${esc(item.object)}</div><div class="shift-report-footer"><small>更新时间：${esc(item.updated_at)}</small>${reportAction(item)}</div></article>`).join('') || '<p class="empty">没有符合条件的报表</p>';
      $('#shiftRecentReports').innerHTML = recent.map(id => reports.find(item => item.id === id)).filter(Boolean).map(item => `<tr><td>${esc(item.title)}</td><td>${esc(item.object)}</td><td>${esc(item.updated_at)}</td><td>${reportAction(item)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">尚未查看报表</td></tr>';
    }

    function historicalItem(item) {
      const sections = [['问题',item.problem],['解决方案',item.solution],['解决结果',item.result],['案例总结',item.summary]];
      if (item.root_cause) sections.unshift(['已验证根因', [item.root_cause,item.validation_method,item.recurrence_status,item.approved_by].filter(Boolean).join(' · ')]);
      return {key:`case:${item.case_id}`, id:item.case_id, title:item.title, kind:'case', process:item.process_step,
        roles:['PE','EE'], summary:item.summary || item.problem, updated_at:item.occurred_date,
        sections:sections.filter(([,text]) => text).map(([title,text]) => ({title,text})), source:'案例库'};
    }

    function updateProcessOptions() {
      const control = $('#shiftDocumentProcess'), previous = control.value;
      control.innerHTML = '<option value="">全部制程</option>' + [...new Set(documents.map(item => item.process).filter(Boolean))].sort().map(process => `<option value="${esc(process)}">${esc(process)}</option>`).join('');
      if ([...control.options].some(option => option.value === previous)) control.value = previous;
    }

    async function renderDocuments() {
      const version = ++renderVersion;
      const items = filterItems(documents.filter(item => item.kind === kind && (item.area || '') === $('[data-shift-area]').value), $('#shiftDocumentSearch').value, $('#shiftDocumentRole').value, $('#shiftDocumentProcess').value);
      if (!items.some(item => item.key === selected)) selected = items[0]?.key || null;
      $('#shiftDocumentCount').textContent = `共 ${items.length} 份${kind === 'sop' ? ' SOP' : '历史case'}`;
      $('#shiftDocumentList').innerHTML = items.map(item => `<button type="button" class="shift-document-item${item.key === selected ? ' selected' : ''}" data-shift-document="${esc(item.key)}" aria-pressed="${item.key === selected}"><strong>${esc(item.title)}</strong><span>${item.process ? `<span class="shift-tag">${esc(item.process)}</span> ` : ''}<span class="shift-tag">${esc(item.source)}</span></span><small>${esc(item.summary || '')}</small><time>${esc(item.updated_at)}</time></button>`).join('');
      const item = items.find(value => value.key === selected);
      if (!item) { $('#shiftDocumentReader').innerHTML = '<p class="empty">没有符合条件的资料</p>'; return; }
      if (item.shared && (!item.enabled || item.status !== 'ready')) {
        $('#shiftDocumentReader').innerHTML = `<h2>${esc(item.title)}</h2><p>${esc(!item.enabled ? '资料已被管理员停用' : statuses[item.status] || item.status)}</p><p>${esc(item.error_message || '')}</p>`;
        return;
      }
      if (item.shared) {
        $('#shiftDocumentReader').innerHTML = '<p class="empty">正在读取资料…</p>';
        try {
          const detail = await api(`/api/knowledge/shared/documents/${encodeURIComponent(item.id)}`);
          if (version !== renderVersion) return;
          item.sections = detail.sections;
        } catch (error) { if (version === renderVersion) $('#shiftDocumentReader').textContent = error.message; return; }
      } else if (item.knowledge_source) {
        $('#shiftDocumentReader').textContent = '正在读取知识库 SOP…';
        try {
          const index = await api('/api/knowledge/documents');
          const ref = index.find(doc => doc.source === item.knowledge_source && doc.doc_type === 'SOP');
          if (!ref) throw new Error('当前知识来源没有可读的该份 SOP。');
          const detail = await api(`/api/knowledge/chunks/${encodeURIComponent(ref.first_chunk_id)}`);
          if (version !== renderVersion) return;
          if (detail.document.source !== item.knowledge_source) throw new Error('知识来源已更新，请刷新。');
          item.sections = detail.chunks.map(chunk => ({title:chunk.section, text:chunk.content}));
        } catch (error) { if (version === renderVersion) $('#shiftDocumentReader').textContent = error.message; return; }
      } else if (item.key.startsWith('case:')) {
        try {
          const detail = await api(`/api/cases/${encodeURIComponent(item.id)}`);
          if (version !== renderVersion) return;
          item.sections = historicalItem(detail).sections;
        } catch (error) { if (version === renderVersion) $('#shiftDocumentReader').textContent = error.message; return; }
      }
      const related = documents.find(value => value.id === item.related_sop && value.source === item.source);
      $('#shiftDocumentReader').innerHTML = `<header><h2>${esc(item.title)}</h2><p class="shift-document-meta">${esc(item.id)} · ${esc(item.version || item.updated_at)}</p></header>${(item.sections || []).map(section => `<section><h3>${esc(section.title)}</h3>${section.steps ? `<ol>${section.steps.map(step => `<li>${esc(step)}</li>`).join('')}</ol>` : `<p class="shift-section-text">${esc(section.text)}</p>`}</section>`).join('')}${related ? `<section><h3>关联 SOP</h3><button type="button" class="shift-related" data-related-sop="${esc(related.key)}"><span>${esc(related.title)} · ${esc(related.version)}</span><svg class="icon" aria-hidden="true"><use href="#i-chevron-right"/></svg></button></section>` : ''}<div class="shift-reader-actions"><button type="button" class="secondary-btn" id="askShiftAssistant">向值班智能助手提问</button>${item.shared ? '<button type="button" class="secondary-btn" id="downloadSharedDocument">下载原文</button>' : ''}</div>`;
    }

    let checkLoadVersion = 0;
    let recentChecks = [];
    const checkStatuses = {
      exception: '待跟进', clear: '已检查 · 无异常', resolved: '事项已处理', unavailable: '数据不足', error: '来源失败',
    };

    function checkDetail(check) {
      return `
            <p>${esc(check.source)} · ${check.count === null ? '数量待确认' : `${check.count} 条`}</p>
            <p>${esc(check.window.start.replace('T', ' '))} 至 ${esc(check.window.end.replace('T', ' '))}</p>
            ${check.updated_at ? `<p>更新时间 ${esc(check.updated_at.replace('T', ' '))}</p>` : ''}
            <ul>${check.records.map(row => `<li><strong>${esc(row.object)}</strong> ${esc(row.detail)}${row.follow_up ? ` · ${esc(row.follow_up)}` : ''}</li>`).join('')}</ul>
            <div class="shift-reader-actions">
              ${safeLink(check.report_url) ? `<a class="shift-report-link" href="${esc(safeLink(check.report_url))}" target="_blank" rel="noopener noreferrer">打开对应报表</a>` : ''}
              <button type="button" class="secondary-btn" data-check-assistant="${esc(check.id)}">带入值班助手</button>
            </div>`;
    }

    function bindEmployeeDetail(element, reference, version) {
      let revision = 0;
      const content = element.querySelector('[data-duty-detail]');
      element.addEventListener('toggle', async () => {
        const current = ++revision;
        content.replaceChildren();
        if (!element.open) return;
        content.textContent = '正在核对开班权限…';
        try {
          const item = await api('/api/reports/duty-check?' + new URLSearchParams({reference}));
          if (version !== checkLoadVersion || current !== revision || !element.open) return;
          content.innerHTML = checkDetail(item);
        } catch (error) {
          if (version !== checkLoadVersion || current !== revision || !element.open) return;
          content.textContent = error.message;
        }
      });
    }

    async function loadChecklist() {
      const version = ++checkLoadVersion;
      board?.highlights();
      const status = $('#dutyChecklistStatus');
      const area = $('#dutyChecklistItems');
      const role = $('#dutyChecklistRole');
      const day = $('#dutyChecklistDate');
      const query = new URLSearchParams({shift: $('#dutyChecklistShift').value});
      if (role.value) query.set('role', role.value);
      if (day.value) query.set('work_date', day.value);
      const replay = $('#dutyReplayAt');
      if (replay?.value && !$('#dutyReplayField').hidden) query.set('as_of', replay.value + '+08:00');
      status.textContent = '正在读取开班检查…';
      recentChecks = [];
      area.replaceChildren();
      try {
        const data = await api(`/api/reports/duty-checklist?${query}`);
        if (version !== checkLoadVersion) return;
        role.replaceChildren(...data.available_roles.map(name => new root.Option(name, name)));
        role.value = data.role;
        day.value = data.work_date;
        if ($('#dutyReplayField')) $('#dutyReplayField').hidden = !data.replay_supported;
        const employee = root.document?.body?.dataset.employeeLogin === 'on';
        recentChecks = employee ? data.checks.map(({id, title, reference, status}) =>
          ({id, title, reference, status})) : data.checks;
        status.textContent = `${data.window.start.replace('T', ' ')} 至 ${data.window.end.replace('T', ' ')}${data.data_mode === 'synthetic' ? ' · 合成数据' : ''}`;
        if (data.as_of) status.textContent += ` · 可核对至 ${data.as_of.replace('T', ' ')}`;
        area.innerHTML = recentChecks.map(check => `
          <details class="panel duty-checklist-item">
            <summary><strong>${esc(check.title)}</strong><span class="shift-tag">${esc(checkStatuses[check.status])}</span></summary>
            <div data-duty-detail>${employee ? '' : checkDetail(check)}</div>
          </details>`).join('');
        if (employee) area.querySelectorAll('details').forEach((element, i) =>
          bindEmployeeDetail(element, recentChecks[i].reference, version));
      } catch (error) {
        if (version !== checkLoadVersion) return;
        role.replaceChildren(new root.Option('默认岗位', ''));
        status.textContent = error.message;
      }
    }

    let portalGeneration = 0, readyTimer = null, activeFrame = null, portalOrigin = '';
    function leavePortal() {
      portalGeneration++;
      windowImpl.clearTimeout(readyTimer);
      activeFrame?.remove();
      activeFrame = null;
      portalOrigin = '';
      $('#portalOpen')?.removeAttribute('href');
    }
    function portalMessage(event) {
      if (!activeFrame || event.source !== activeFrame.contentWindow || event.origin !== portalOrigin
          || event.data?.type !== 'fab.knowledge.ready' || event.data.version !== 1) return;
      windowImpl.clearTimeout(readyTimer);
      $('#portalStatus').textContent = '';
    }
    async function openPortal() {
      leavePortal();
      const generation = portalGeneration;
      $('#portalSwitch').hidden = $('#knowledgePortal').hidden = $('#localDocuments').hidden = true;
      let config;
      try { config = await api('/api/knowledge/portal'); }
      catch {
        if (generation === portalGeneration) {
          $('#localDocuments').hidden = false;
          await loadLocalDocuments('知识系统入口暂不可用');
        }
        return;
      }
      if (generation !== portalGeneration) return;
      const url = safeLink(config.url), openUrl = safeLink(config.open_url || config.url);
      if (!config.enabled || !url || !openUrl) {
        $('#localDocuments').hidden = false;
        return loadLocalDocuments();
      }
      $('#portalSwitch').hidden = $('#knowledgePortal').hidden = false;
      $('#toggleLocalDocuments').textContent = '查看原共享资料';
      $('#portalTitle').textContent = config.title;
      $('#portalOpen').href = openUrl;
      portalOrigin = new URL(url).origin;
      const embed = config.mode === 'iframe' && portalOrigin !== windowImpl.location.origin;
      $('#portalReload').hidden = !embed;
      $('#portalStatus').textContent = embed ? '' : '请独立打开知识系统';
      if (!embed) return;
      const frame = document.createElement('iframe');
      frame.title = config.title;
      frame.setAttribute('sandbox','allow-scripts allow-same-origin allow-forms');
      frame.referrerPolicy = 'origin';
      frame.src = url;
      activeFrame = frame;
      $('#portalFrame').replaceChildren(frame);
      readyTimer = windowImpl.setTimeout(() => {
        if (frame === activeFrame) $('#portalStatus').textContent = '若页面未显示或无法登录，请独立打开';
      },8000);
    }
    async function loadShiftView(name) {
      if (name === 'board') return board?.load();
      if (name === 'checklist') return loadChecklist();
      if (name === 'reports') {
        $('#shiftReportsStatus').textContent = '正在读取目录…';
        try {
          const payload = await api('/api/reports/directory');
          reports = payload.reports;
          renderReports(); $('#shiftReportsStatus').textContent = '';
        } catch (error) {
          reports = []; renderReports(); $('#shiftReportsStatus').textContent = error.message;
        }
        return;
      }
      windowImpl.clearTimeout(refreshTimer);
      return openPortal();
    }
    loadShiftView.leavePortal = leavePortal;
    async function loadLocalDocuments(warning = '') {
      windowImpl.clearTimeout(refreshTimer);
      const generation = portalGeneration;
      $('#shiftDocumentsStatus').textContent = '正在读取资料…';
      let areas = [];
      const results = await Promise.allSettled([
        fetchImpl('/display_mock_data/catalog.json', {cache:'no-store'}).then(async response => {
          if (!response.ok) throw new Error('展示资料暂不可用');
          const data = await response.json();
          if (!Array.isArray(data.documents)) throw new Error('展示资料格式不正确');
          return data.documents.map(item => ({...item,key:`sample:${item.id}`,source:'值班资料'}));
        }),
        api('/api/cases').then(items => items.map(historicalItem)),
        api('/api/knowledge/shared/documents').then(data => {
          areas = data.areas || [];
          return data.items.map(item => ({...item,key:`shared:${item.document_id}`,id:item.document_id,shared:true,roles:['PE','EE'],source:item.own ? '我的共享上传' : '共享上传',summary:!item.enabled ? '已停用' : statuses[item.status]}));
        }),
      ]);
      if (generation !== portalGeneration) return;
      const currentArea = $('[data-shift-area]').value;
      const options = '<option value="">通用资料区</option>' + areas.map(({owner}) => `<option value="${esc(owner)}">${esc(owner)}</option>`).join('');
      $('[data-shift-area]').innerHTML = options;
      if (areas.some(area => area.owner === currentArea)) $('[data-shift-area]').value = currentArea;
      documents = results.flatMap(result => result.status === 'fulfilled' ? result.value : []);
      const errors = results.map((result,index) => result.status === 'rejected' ? `${['值班资料','案例库','共享资料'][index]}：${result.reason.message}` : '').filter(Boolean);
      $('#shiftDocumentsStatus').textContent = [warning,...errors].filter(Boolean).join('；');
      updateProcessOptions(); await renderDocuments();
      if (documents.some(item => item.shared && item.status === 'processing') && $('#proceduresView').classList.contains('active')) {
        refreshTimer = windowImpl.setTimeout(() => { if ($('#proceduresView').classList.contains('active') && generation === portalGeneration) loadLocalDocuments(warning); }, 1500);
      }
    }

    function switchKind(value) {
      kind = value;
      $('#shiftDocumentTabs').querySelectorAll('[data-document-kind]').forEach(button => {
        button.classList.toggle('active', button.dataset.documentKind === kind);
        button.setAttribute('aria-pressed', String(button.dataset.documentKind === kind));
      });
    }
    function resetDocumentFilters() { $('#shiftDocumentSearch').value = ''; $('#shiftDocumentRole').value = ''; $('#shiftDocumentProcess').value = ''; }
    async function openHistoricalCase(id) {
      switchKind('case'); resetDocumentFilters(); $('[data-shift-area]').value = ''; selected = `case:${id}`;
      showView('procedures');
      await openPortal();
      if (!$('#knowledgePortal').hidden) await showLocalDocuments();
      if (!documents.some(item => item.key === `case:${id}`)) { showToast('案例不存在或暂不可用'); return; }
      selected = `case:${id}`; await renderDocuments();
    }

    async function uploadSharedDocument(event) {
      event.preventDefault();
      const file = $('#sharedUploadFile').files[0]; if (!file) return;
      $('#confirmSharedUpload').disabled = true; $('#sharedUploadMessage').textContent = '正在上传…';
      const form = new root.FormData(); form.append('file',file); form.append('kind',$('#sharedUploadKind').value);
      const area = $('[data-shift-upload-area]').value;
      if (area) form.append('area', area);
      form.append('title',$('#sharedUploadTitle').value); form.append('process',$('#sharedUploadProcess').value);
      try {
        const uploaded = await api('/api/knowledge/shared/documents',{method:'POST',body:form});
        $('[data-shift-area]').value = area;
        switchKind($('#sharedUploadKind').value); resetDocumentFilters(); selected = `shared:${uploaded.document_id}`;
        $('#sharedUploadDialog').close(); $('#sharedUploadForm').reset();
        showToast(`上传已接收，处理完成后将在${area || '通用资料区'}共享。`);
        await loadLocalDocuments();
      } catch (error) { $('#sharedUploadMessage').textContent = error.message; }
      finally { $('#confirmSharedUpload').disabled = false; }
    }

    async function downloadSharedDocument(item) {
      try {
        const response = await fetchImpl(`/api/knowledge/shared/documents/${encodeURIComponent(item.id)}/file`,{headers:identityHeaders()});
        if (!response.ok) throw new Error('原文不可用或已停用');
        const url = root.URL.createObjectURL(await response.blob()), anchor = root.document.createElement('a');
        anchor.href = url; anchor.download = item.filename; anchor.click(); windowImpl.setTimeout(() => root.URL.revokeObjectURL(url),1000);
      } catch (error) { showToast(error.message,{tone:'error'}); }
    }

    function showLocalDocuments() {
      leavePortal();
      $('#knowledgePortal').hidden = true;
      $('#localDocuments').hidden = false;
      $('#toggleLocalDocuments').textContent = '返回公司知识库';
      return loadLocalDocuments();
    }
    function bindShiftEvents() {
      board?.bind();
      windowImpl.addEventListener('message', portalMessage);
      windowImpl.addEventListener('pagehide', leavePortal);
      $('#portalReload').addEventListener('click', openPortal);
      $('#toggleLocalDocuments').addEventListener('click', () =>
        $('#localDocuments').hidden ? showLocalDocuments() : openPortal());
      $('#dutyChecklistForm')?.addEventListener('submit', event => { event.preventDefault(); loadChecklist(); });
      $('#dutyChecklistItems')?.addEventListener('click', event => {
        const button = event.target.closest('[data-check-assistant]');
        if (!button) return;
        const check = recentChecks.find(item => item.id === button.dataset.checkAssistant);
        if (check) deps.askChecklist({
          dutyCheckRef: check.reference,
          label: check.title,
          message: `请说明这项开班检查的结果与限制。
${check.title}`,
        });
      });
      $('#shiftReportSearch').addEventListener('input', renderReports);
      $('#reportsView').addEventListener('click', event => {
        const anchor = event.target.closest('[data-open-report]'); if (!anchor) return;
        const id = anchor.dataset.openReport, previous = recent.indexOf(id);
        if (previous !== -1) recent.splice(previous,1); recent.unshift(id); recent.splice(6);
        windowImpl.setTimeout(renderReports,0);
      });
      $('#shiftDocumentSearch').addEventListener('input', renderDocuments);
      $('#shiftDocumentProcess').addEventListener('change', renderDocuments);
      $('[data-shift-area]').addEventListener('change', renderDocuments);
      $('#shiftDocumentRole').addEventListener('change', renderDocuments);
      $('#shiftDocumentTabs').addEventListener('click', event => { const button = event.target.closest('[data-document-kind]'); if (button) { switchKind(button.dataset.documentKind); renderDocuments(); } });
      $('#shiftDocumentList').addEventListener('click', event => { const button = event.target.closest('[data-shift-document]'); if (button) { selected = button.dataset.shiftDocument; renderDocuments(); } });
      $('#shiftDocumentReader').addEventListener('click', event => {
        const related = event.target.closest('[data-related-sop]');
        if (related) { selected = related.dataset.relatedSop; switchKind('sop'); resetDocumentFilters(); renderDocuments(); return; }
        const item = documents.find(value => value.key === selected); if (!item) return;
        if (event.target.closest('#downloadSharedDocument')) { downloadSharedDocument(item); return; }
        if (event.target.closest('#askShiftAssistant')) {
          const context = (item.sections || []).map(section => `${section.title}：${section.text || section.steps.join('；')}`).join('\n');
          const input = $('#chatInput'); input.value = `请协助复核以下资料，并指出还需确认的信息。\n${item.title}（${item.id}，${item.updated_at}）\n${context}`.slice(0,input.maxLength > 0 ? input.maxLength : 4000);
          input.dispatchEvent(new root.Event('input',{bubbles:true})); setAgentOpen(true);
        }
      });
      $('#openSharedUpload').addEventListener('click', () => { $('[data-shift-upload-area]').innerHTML = $('[data-shift-area]').innerHTML; $('[data-shift-upload-area]').value = $('[data-shift-area]').value; $('#sharedUploadKind').value = kind; $('#sharedUploadMessage').textContent = ''; $('#sharedUploadDialog').showModal(); $('#sharedUploadFile').focus(); });
      $('#closeSharedUpload').addEventListener('click', () => $('#sharedUploadDialog').close());
      $('#sharedUploadForm').addEventListener('submit', uploadSharedDocument);
      $('#refreshShiftDocuments').addEventListener('click', () => loadLocalDocuments());
      $('#sharedUploadProcess').insertAdjacentHTML('beforeend',Object.entries(processLabels).map(([code,name]) => `<option value="${esc(code)}">${esc(name)}</option>`).join(''));
      $('#autosystemLink').addEventListener('click', async () => {
        try {
          const response = await fetchImpl('/display_mock_data/catalog.json',{cache:'no-store'});
          if (!response.ok) throw new Error();
          const data = await response.json(), url = safeLink(data.autosystem_url);
          if (url) windowImpl.open(url,'_blank','noopener,noreferrer'); else showView('autosystem');
        } catch { showToast('Autosystem 配置读取失败'); }
      });
    }
    return {loadShiftView,bindShiftEvents,openHistoricalCase};
  }
  return {safeLink,filterItems,createShiftController};
});
