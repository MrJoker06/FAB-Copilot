const adminState = { token: sessionStorage.getItem('fabInsightAdminToken') || '', activeView: 'runtime', refreshTimer: null, models: [], reportDirectory: null, editingReportId: null };
const employeeAdmin = document.body.dataset.employeeLogin === 'on';
const $ = selector => document.querySelector(selector);
const escapeHtml = value => String(value ?? '').replace(/[&<>'"]/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[character]));
const formatNumber = value => Number.isFinite(Number(value)) ? Number(value).toLocaleString('zh-CN') : '—';
const formatDate = value => value ? new Date(value).toLocaleString('zh-CN', {hour12:false}) : '—';
const statusLabels = {running:'运行中', idle:'空闲', error:'异常', offline:'离线', published:'已发布', retired:'已停用', success:'成功'};

class AdminApiError extends Error {
  constructor(message, status = 0) { super(message); this.status = status; }
}

async function adminApi(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (!employeeAdmin) {
    headers.set('Authorization', `Bearer ${adminState.token}`);
    headers.set('X-Tenant-ID', 'platform');
    headers.set('X-User-ID', 'administrator');
    headers.set('X-Roles', 'admin');
  }
  let response;
  try { response = await fetch(url, {...options, headers}); }
  catch { throw new AdminApiError('无法连接管理服务'); }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail;
    const message = typeof detail === 'string' ? detail : detail?.message || '管理请求失败';
    throw new AdminApiError(message, response.status);
  }
  return payload;
}

function setConnection(connected) {
  $('#adminConnection').classList.toggle('connected', connected);
  $('#adminConnection').lastChild.textContent = connected ? '已连接' : '未连接';
}

function showToast(message, { centered = false } = {}) {
  const toast = $('#adminToast');
  toast.classList.toggle('admin-toast-centered', centered);
  toast.textContent = message; toast.hidden = false;
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => { toast.hidden = true; }, 3800);
}

function showNotice(selector, message, error = false) {
  const notice = $(selector); notice.textContent = message; notice.classList.toggle('error', error); notice.hidden = !message;
}

function showAuth(message = '') {
  if (employeeAdmin) { window.location.replace('/login'); return; }
  $('#adminWorkspace').hidden = true;
  if ($('#publishModelDialog').open) $('#publishModelDialog').close();
  if ($('#editCapabilitiesDialog').open) $('#editCapabilitiesDialog').close();
  if ($('#modelCredentialDialog').open) $('#modelCredentialDialog').close();
  $('#modelCredentialApiKey').value = '';
  $('#adminToast').hidden = true;
  setConnection(false);
  $('#adminAuthMessage').textContent = message;
  $('#adminAuthMessage').hidden = !message;
  if (!$('#adminAuthDialog').open) $('#adminAuthDialog').showModal();
}

function showWorkspace() {
  $('#adminWorkspace').hidden = false;
  if ($('#adminAuthDialog').open) $('#adminAuthDialog').close();
  setConnection(true);
}

function statusChip(status) {
  const normalized = statusLabels[status] ? status : 'offline';
  return `<span class="status-chip status-${normalized}">${statusLabels[normalized]}</span>`;
}

function successRate(user) {
  const runs = Number(user.run_count) || 0;
  return runs ? `${((Number(user.success_runs) || 0) * 100 / runs).toFixed(1)}%` : '—';
}

function runContext(run) {
  const question = run.question_preview || '未记录该次问题';
  const sessionTitle = run.session_title || '未命名会话';
  const sessionId = run.session_id || 'unknown';
  return `<div class="run-context-cell"><strong title="${escapeHtml(question)}">${escapeHtml(question)}</strong><span title="${escapeHtml(sessionTitle)}">会话：${escapeHtml(sessionTitle)}</span><code title="Session ID">${escapeHtml(sessionId)}</code></div>`;
}

function logPolicyMessage(policy) {
  const reason = {
    requested_metadata: '按默认安全策略，仅记录元数据。',
    requested_redacted: '当前为脱敏摘要模式。',
    full_test_window_active: '完整内容测试窗口处于有效期内。',
    test_mode_disabled: '未开启测试开关，已自动回退为 metadata。',
    expiry_missing: '未配置到期时间，已自动回退为 metadata。',
    expiry_invalid: '到期时间格式无效，已自动回退为 metadata。',
    expiry_naive: '到期时间必须包含时区，已自动回退为 metadata。',
    expiry_expired: '完整内容测试窗口已到期，已自动回退为 metadata。',
    expiry_exceeds_max_duration: '到期时间超过 24 小时上限，已自动回退为 metadata。',
  };
  const base = reason[policy?.reason] || '已使用安全 metadata 回退策略。';
  if (policy?.effective_mode === 'full' && policy.expires_at) {
    return `${base} 到期：${formatDate(policy.expires_at)}。`;
  }
  return base;
}

function renderLogPolicy(policy = {}) {
  const effectiveMode = policy.effective_mode || 'metadata';
  const mode = $('#logPolicyMode');
  mode.textContent = effectiveMode;
  mode.className = `log-policy-mode log-policy-mode-${effectiveMode}`;
  $('#logPolicyDetail').textContent = logPolicyMessage(policy);
  $('#logPolicyPanel').classList.toggle('log-policy-panel-active', effectiveMode === 'full');
}

function renderOverview(data) {
  const summary = data.summary || {};
  const agent = data.agent || {};
  const kpis = [
    ['用户', summary.users, `${summary.online_users || 0} 在线`],
    ['运行中', summary.running_users, '实时任务'],
    ['Agent Runs', summary.runs, `失败 ${summary.failed_runs || 0}`],
    ['成功率', agent.success_rate_pct, '%'],
    ['输入 Token', summary.input_tokens, '窗口累计'],
    ['输出 Token', summary.output_tokens, '窗口累计'],
  ];
  $('#runtimeKpis').innerHTML = kpis.map(([label, value, meta]) => `<div class="admin-kpi"><span>${escapeHtml(label)}</span><strong>${formatNumber(value)}</strong><small>${escapeHtml(meta)}</small></div>`).join('');
  $('#userStatusBody').innerHTML = (data.users || []).map(user => `<tr><td><div class="identity-cell"><strong>${escapeHtml(user.tenant_id)} / ${escapeHtml(user.user_id)}</strong><span>${escapeHtml(user.question_preview || user.session_id || '')}</span></div></td><td>${statusChip(user.status)}</td><td>${escapeHtml(user.model || '—')}</td><td>${formatNumber(user.session_count)}</td><td>${formatNumber(user.run_count)}</td><td>${successRate(user)}</td><td>${formatNumber((Number(user.input_tokens)||0) + (Number(user.output_tokens)||0))}</td><td>${formatDate(user.last_seen_at)}</td></tr>`).join('') || '<tr><td class="empty-row" colspan="8">当前窗口没有用户活动</td></tr>';
  $('#recentAdminRuns').innerHTML = (data.recent_runs || []).map(run => `<tr><td>${formatDate(run.completed_at)}</td><td><div class="identity-cell"><strong>${escapeHtml(run.tenant_id)} / ${escapeHtml(run.user_id)}</strong><span>${escapeHtml(run.run_id)}</span></div></td><td>${runContext(run)}</td><td>${escapeHtml(run.model || '—')}</td><td>${statusChip(run.status)}</td><td>${run.duration_ms == null ? '—' : `${formatNumber(Math.round(run.duration_ms))} ms`}</td><td>${formatNumber((Number(run.input_tokens)||0) + (Number(run.output_tokens)||0))}</td></tr>`).join('') || '<tr><td class="empty-row" colspan="7">当前窗口没有运行记录</td></tr>';
  $('#runtimeWindow').textContent = `最近 ${data.window_hours} 小时 · 10 秒刷新`;
  $('#runtimeUpdated').textContent = `更新于 ${new Date(data.generated_at).toLocaleTimeString('zh-CN',{hour12:false})}`;
  $('#adminBuild').textContent = `${data.build?.version || 'unknown'} · ${data.build?.git_commit || ''}`;
  renderLogPolicy(agent.log_policy);
}

async function loadOverview() {
  try {
    const data = await adminApi(`/api/admin/overview?hours=${$('#runtimeHours').value}&recent_limit=40`);
    renderOverview(data); renderResultStorage(data.tool_result_storage); setConnection(true); showNotice('#adminNotice', '');
  } catch (error) {
    if (error.status === 401 || !employeeAdmin && error.status === 503) showAuth(error.message);
    else showNotice('#adminNotice', error.message, true);
    throw error;
  }
}

function renderResultStorage(settings) {
  const button = $('#toggleResultStorage');
  if (!button) return;
  const valid = typeof settings?.enabled === 'boolean';
  adminState.resultStorageEnabled = valid ? settings.enabled : null;
  button.disabled = !valid;
  button.textContent = valid ? (settings.enabled ? '关闭卸载' : '开启卸载') : '设置不可用';
  button.setAttribute('aria-pressed', String(valid && settings.enabled));
  $('#resultStorageDetail').textContent = valid ? (settings.enabled ? '当前已开启：超限结果保存后可按需回读。' : '当前已关闭：超限结果仅保留截断预览，省略内容不可回读。') : '未能读取设置，请刷新重试。';
}

async function toggleResultStorage() {
  if (typeof adminState.resultStorageEnabled !== 'boolean') return;
  const button = $('#toggleResultStorage');
  button.disabled = true;
  try {
    const settings = await adminApi('/api/admin/tool-result-storage', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({enabled:!adminState.resultStorageEnabled})});
    renderResultStorage(settings);
    showNotice('#resultStorageNotice', '设置已保存，对新运行生效；已有结果保留。');
  } catch (error) {
    button.disabled = false;
    showNotice('#resultStorageNotice', error.message, true);
  }
}

function renderModels(models) {
  adminState.models = models;
  const published = models.filter(model => model.status === 'published').length;
  $('#modelCatalogCount').textContent = `${models.length} 个版本 · ${published} 个可供用户选择`;
  const capabilityChips = model => FabModelCapabilities.enabledEntries(model.capabilities).map(({key, label}) => `<span class="capability-chip capability-chip-${key}">${escapeHtml(label)}</span>`).join('') || '<span class="capability-chip capability-chip-empty">无</span>';
  const compatibilityLabels = {connectivity_streaming:'基础流式连接', tool_calls:'工具调用', context:'上下文负载', context_load:'上下文负载', structured_context:'结构化上下文', thinking:'Thinking', thinking_answer:'Thinking 回答', thinking_tool_roundtrip:'Thinking 工具续接', native_multimodal:'原生多模态', limits:'安全上限'};
  const compatibility = model => {
    const report = model.compatibility || {};
    const summary = report.status === 'passed' ? `能力探针通过 · ${formatDate(model.compatibility_checked_at)}` : (report.summary || '未验证');
    const checks = Array.isArray(report.checks) ? report.checks : [];
    if (!checks.length) return escapeHtml(summary);
    const items = checks.map(check => `<li>${escapeHtml(compatibilityLabels[check?.name] || check?.name || '兼容性检查')}：${check?.status === 'passed' ? '通过' : '未通过'}</li>`).join('');
    return `<details class="compatibility-details"><summary>${escapeHtml(summary)}</summary><ul>${items}</ul></details>`;
  };
  const health = model => { const item = model.health || {}; const names = {unknown:'未知',healthy:'正常',degraded:'降级',open:'熔断中',half_open:'恢复试探'}; const detail = item.status === 'open' && item.open_until ? `至 ${formatDate(item.open_until)}` : item.consecutive_failures ? `${item.consecutive_failures} 次失败` : ''; return `<div class="model-health"><span class="health-chip health-${escapeHtml(item.status || 'unknown')}">${escapeHtml(names[item.status] || '未知')}</span>${detail ? `<small>${escapeHtml(detail)}</small>` : ''}</div>`; };
  const credentialLabels = {local_file:'本地凭据', environment:'环境变量', missing:'未配置'};
  const credential = model => {
    const source = model.credential_source || 'missing';
    const label = source === 'missing' && model.api_format === 'ollama_chat' ? '无需凭据 / 可配置' : credentialLabels[source] || '未配置';
    return `<div class="model-credential"><span class="credential-chip credential-${escapeHtml(source)}">${escapeHtml(label)}</span><button class="quiet-button" type="button" data-action="credential" data-model-id="${escapeHtml(model.model_id)}">配置</button></div>`;
  };
  $('#modelCatalogBody').innerHTML = models.map(model => `<tr><td data-label="模型"><div class="identity-cell model-identity"><strong>${escapeHtml(model.display_name)}</strong><code>${escapeHtml(model.model_id)}</code><span>${escapeHtml(model.base_url)}</span></div></td><td data-label="提供方"><div class="identity-cell provider-identity"><strong>${escapeHtml(modelFormats[model.api_format || 'openai_chat']?.[0] || model.api_format)}</strong><span>${escapeHtml(model.provider_model)}</span></div></td><td data-label="凭据">${credential(model)}</td><td data-label="能力"><div class="capability-chips">${capabilityChips(model)}</div></td><td data-label="兼容性">${compatibility(model)}</td><td data-label="健康">${health(model)}</td><td data-label="使用用户">${formatNumber(model.selected_user_count)}</td><td data-label="状态">${statusChip(model.status)}</td><td data-label="发布时间">${formatDate(model.published_at)}</td><td data-label="操作"><div class="catalog-actions"><button class="quiet-button" type="button" data-action="status" data-model-id="${escapeHtml(model.model_id)}" data-model-status="${model.status === 'published' ? 'retired' : 'published'}">${model.status === 'published' ? '停用' : '重新发布'}</button><button class="quiet-button" type="button" data-action="capabilities" data-model-id="${escapeHtml(model.model_id)}">编辑能力</button><button class="quiet-button" type="button" data-action="compatibility" data-model-id="${escapeHtml(model.model_id)}">兼容性探针</button><button class="quiet-button" type="button" data-action="delete" data-model-id="${escapeHtml(model.model_id)}" data-model-name="${escapeHtml(model.display_name)}">删除</button></div></td></tr>`).join('') || '<tr><td class="empty-row" colspan="10">模型目录为空</td></tr>';
}

async function loadModels() {
  try { renderModels(await adminApi('/api/admin/models')); setConnection(true); showNotice('#modelNotice', ''); }
  catch (error) { if (error.status === 401 || !employeeAdmin && error.status === 503) showAuth(error.message); else showNotice('#modelNotice', error.message, true); throw error; }
}

const modelFormats = {
  openai_chat: ['Chat Completions', '/chat/completions', ''],
  openai_responses: ['OpenAI Responses', '/v1/responses', 'reasoning.effort'],
  anthropic_messages: ['Anthropic Messages', '/v1/messages', 'thinking / output_config.effort'],
  ollama_chat: ['Ollama Chat', '/api/chat'],
};

const drafts = {};
const levelNames = {off:'关闭', on:'开启', low:'低', medium:'中', high:'高', xhigh:'极高'};
const controlKey = value => value === true ? 'on' : value === false ? 'off' : value;
function part(prefix, key) { return document.getElementById(prefix + key); }
function entry(prefix) {
  return prefix === 'edit' ? adminState.models.find(m => m.model_id === $('#editCapabilitiesModelId').value) : null;
}
function configureDraft(prefix, model) {
  const caps = model?.capabilities || {}, controls = caps.thinking_controls;
  const enabled = part(prefix,'Thinking').checked;
  const format = part(prefix,'ApiFormat').value;
  drafts[prefix] = {
    controls, legacy: !!model && !controls,
    opened: new Set(model?.thinking?.options || []),
    selected: model?.thinking?.effort || 'off', source: controls ? '已登记' : '管理员声明',
    version:0, format,
  };
  part(prefix,'Mode').value = controls ? (controls.values.includes(true) ? 'toggle' : 'levels') : format === 'ollama_chat' ? 'toggle' : 'levels';
  part(prefix,'Advanced').open = false;
  part(prefix,'ReasoningPreview').open = false;
  part(prefix,'Json').value = '';
  part(prefix,'Json').setCustomValidity('');
}
function setOptions(select, values, active, label) {
  select.replaceChildren(...values.map(v => new Option(label(v),v)));
  if (values.includes(active)) select.value = active;
}
function refreshPreview(prefix) {
  const d = drafts[prefix], pre = part(prefix,'NativeReasoning'), selected = part(prefix,'Sample').value || 'off';
  const version = ++d.version;
  pre.textContent = '读取中…';
  if (!part(prefix,'ReasoningPreview').open || !part(prefix,'Thinking').checked || !part(prefix,'Sample').value) return;
  const model = entry(prefix);
  const payload = {api_format:d.format, provider:model?.provider || $('#publishProvider').value,
    provider_model:model?.provider_model || $('#publishProviderModel').value,
    reasoning_dialect:d.format === 'openai_chat' ? part(prefix,'ReasoningDialect').value || null : null,
    thinking:part(prefix,'Thinking').checked, thinking_controls:d.legacy ? null : d.effective, levels:[selected]};
  adminApi('/api/admin/model-reasoning/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    .then(result => {
      if (drafts[prefix] !== d || version !== d.version) return;
      const params = result[selected];
      pre.textContent = Object.keys(params).length ? JSON.stringify(params,null,2) : '未发送思考参数，使用服务默认设置。';
    }).catch(error => { if (drafts[prefix] === d && version === d.version) pre.textContent = error.status === 404 ? '当前后台缺少请求预览接口，请检查前后端版本是否一致。' : error.message; });
}
function showApiFormat(prefix) {
  if (!drafts[prefix]) configureDraft(prefix,entry(prefix));
  const d = drafts[prefix], format = part(prefix,'ApiFormat').value, enabled = part(prefix,'Thinking').checked;
  const mode = part(prefix,'Mode');
  if (d.format !== format) {
    const previewOpen = part(prefix,'ReasoningPreview').open;
    configureDraft(prefix,null);
    part(prefix,'ReasoningPreview').open = previewOpen;
    return showApiFormat(prefix);
  }
  const model = entry(prefix), provider = model?.provider || $('#publishProvider').value;
  const modelName = model?.provider_model || $('#publishProviderModel').value;
  const dialect = part(prefix,'ReasoningDialect').value || (provider === 'deepseek' ? 'deepseek' : /qwen/i.test(modelName) ? 'qwen' : 'openai');
  const toggleAllowed = format === 'ollama_chat' || format === 'openai_chat' && ['qwen','deepseek'].includes(dialect);
  mode.options[1].disabled = !toggleAllowed;
  if (!toggleAllowed && mode.value === 'toggle') mode.value = 'levels';
  part(prefix,'ApiPath').textContent = 'POST ' + modelFormats[format][1];
  part(prefix,'Parameters').hidden = format !== 'openai_chat' || !enabled;
  part(prefix,'ModeLabel').hidden = !enabled;
  part(prefix,'Discover').hidden = format !== 'ollama_chat';
  part(prefix,'Levels').hidden = !enabled;
  part(prefix,'DefaultLabel').hidden = !enabled;
  const toggle = mode.value === 'toggle';
  const suggested = toggle ? [false,true] : (format === 'openai_chat' && dialect === 'qwen' ? ['low','medium','xhigh'] : ['low','medium','high','xhigh']);
  const controls = d.controls || {values:suggested,default:suggested[0]};
  d.effective = enabled || d.controls ? controls : {values:[],default:null};
  let keys = controls.values.map(controlKey);
  const legacyToggle = d.legacy && enabled && format === 'ollama_chat';
  if (legacyToggle) keys = ['off',model.thinking.effort !== 'off' ? model.thinking.effort : model.thinking.options[0]];
  else if (d.legacy) keys = [...new Set(['off', ...keys,...model.thinking.options])];
  const label = v => legacyToggle && v !== 'off' ? '开启' : d.legacy && v === 'off' && !legacyToggle && dialect !== 'deepseek' ? '使用服务默认' : levelNames[v] || v;
  const opened = keys.filter(v => d.opened.has(v) || d.legacy && v === 'off');
  part(prefix,'OpenOptions').replaceChildren(...keys.map(v => {
    const wrap = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox'; box.id = prefix+'Thinking'+v[0].toUpperCase()+v.slice(1); box.value = v;
    box.checked = opened.includes(v); box.disabled = d.legacy && (v === 'off' || legacyToggle);
    wrap.append(box,document.createTextNode(label(v)));return wrap;
  }));
  const first = part(prefix,'OpenOptions').querySelector('input');
  if (first) first.setCustomValidity(enabled && !opened.some(v => v !== 'off') ? '请选择开放给工程师的档位' : '');
  if (!opened.includes(d.selected)) d.selected = opened.includes(controlKey(controls.default)) ? controlKey(controls.default) : opened[0] || 'off';
  const menu = enabled ? opened : [];
  setOptions(part(prefix,'ThinkingEffort'),menu,d.selected,label);
  setOptions(part(prefix,'Sample'),menu,d.selected,label);
  part(prefix,'Advanced').hidden = !enabled;
  part(prefix,'Json').disabled = !enabled;
  part(prefix,'SampleLabel').closest('aside').hidden = !enabled;
  part(prefix,'Mode').closest('.thinking-config').classList.toggle('control-idle', !enabled);
  part(prefix,'ReasoningPreview').hidden = !menu.length;
  if (!menu.length) part(prefix,'ReasoningPreview').open = false;
  part(prefix,'SampleLabel').hidden = !menu.length;
  part(prefix,'NoControl').hidden = !!menu.length;
  part(prefix,'SampleModel').textContent = model?.display_name || $('#publishDisplayName').value || '当前登记模型';
  part(prefix,'ReasoningHint').textContent = enabled ? d.source : '工程师聊天时不会看到档位菜单。勾选上方 Thinking 后，可设置开放档位。';
  if (!part(prefix,'Advanced').open) part(prefix,'Json').value = JSON.stringify(controls,null,2);
  refreshPreview(prefix);
}
function postControls(url, data) {
  return adminApi('/api/admin/model-reasoning/'+url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
}
async function readControls(prefix, discovery) {
  const d = drafts[prefix], model = entry(prefix), hint = part(prefix,'ReasoningHint');
  const base = model?.base_url || $('#publishBaseUrl').value.trim(), name = model?.provider_model || $('#publishProviderModel').value.trim();
  const version = d.version;
  try {
    const controls = discovery ? (await postControls('discover',{base_url:base,provider_model:name,model_id:model?.api_format === 'ollama_chat' ? model.model_id : null})).controls : JSON.parse(part(prefix,'Json').value);
    if (drafts[prefix] !== d || d.version !== version) return;
    if (!controls) {hint.textContent = '服务未提供能力信息，可按部署说明手动登记。';return;}
    await postControls('preview',{api_format:d.format,provider:model?.provider || $('#publishProvider').value,provider_model:name,
      reasoning_dialect:part(prefix,'ReasoningDialect').value || null, thinking:true, thinking_controls:controls, levels:[]});
    if (drafts[prefix] !== d || d.version !== version) return;
    d.controls=controls; d.legacy=false; d.source=discovery ? '来自服务声明' : '来自 JSON 声明';
    const available = controls.values.map(controlKey);
    const previous = [...d.opened].filter(v => available.includes(v));
    d.opened = new Set(previous.length ? previous : available);
    d.selected = d.opened.has(d.selected) ? d.selected : controlKey(controls.default);
    part(prefix,'Mode').value = controls.values.includes(true) ? 'toggle' : 'levels';
    part(prefix,'Thinking').checked = controls.values.some(v=>v!==false);
    part(prefix,'Json').setCustomValidity('');
    part(prefix,'Json').value = JSON.stringify(controls,null,2);
    showApiFormat(prefix);
  } catch (error) {if (drafts[prefix] === d && version === d.version) hint.textContent = '能力未应用：'+error.message;}
}
for (const prefix of ['publish','edit']) {
  part(prefix,'Discover').onclick = () => readControls(prefix,true);
  part(prefix,'Import').onclick = () => readControls(prefix,false);
  part(prefix,'Json').oninput = e => e.target.setCustomValidity('请先应用能力声明');
  part(prefix,'ReasoningPreview').ontoggle = () => refreshPreview(prefix);
  part(prefix,'Sample').onchange = () => refreshPreview(prefix);
  part(prefix,'ThinkingEffort').onchange = e => {drafts[prefix].selected=e.target.value;showApiFormat(prefix);};
  part(prefix,'OpenOptions').onchange = e => {
    const d = drafts[prefix]; if (e.target.checked) d.opened.add(e.target.value); else d.opened.delete(e.target.value);
    showApiFormat(prefix);
  };
  part(prefix,'Mode').onchange = () => {
    const d = drafts[prefix];d.controls=null;d.legacy=false;d.opened=new Set(part(prefix,'Mode').value==='toggle'?['off','on']:[]);d.source='管理员声明';showApiFormat(prefix);
  };
  part(prefix,'Thinking').onchange = () => {
    const d = drafts[prefix];
    if (!entry(prefix)?.capabilities?.thinking) d.legacy = false;
    if (part(prefix,'Thinking').checked && d.controls && !d.controls.values.some(v => v !== false)) {
      d.controls = null;
      d.source = '管理员声明';
    }
    showApiFormat(prefix);
  };
  part(prefix,'ReasoningDialect').onchange = () => {const d=drafts[prefix];d.controls=null;d.legacy=false;d.source='管理员声明';showApiFormat(prefix);};
  part(prefix,'ApiFormat').onchange = () => {
    if (prefix === 'publish' && part(prefix,'ApiFormat').value !== 'openai_chat' && $('#publishProvider').value === 'deepseek') {
      $('#publishProvider').value='openai-compatible'; if ($('#publishBaseUrl').value==='https://api.deepseek.com') $('#publishBaseUrl').value='';
    }
    showApiFormat(prefix);
  };
}
$('#publishProvider').onchange = () => {
  if ($('#publishProvider').value==='deepseek') { $('#publishApiFormat').value='openai_chat'; if (!$('#publishBaseUrl').value) $('#publishBaseUrl').value='https://api.deepseek.com'; }
  else if ($('#publishBaseUrl').value==='https://api.deepseek.com') $('#publishBaseUrl').value='';
  publishConnectionChanged();
};
function publishConnectionChanged() {
  const d = drafts.publish;
  if (d?.controls) configureDraft('publish',null);
  showApiFormat('publish');
}
$('#publishDisplayName').oninput = () => showApiFormat('publish');
$('#publishProviderModel').oninput = publishConnectionChanged;
$('#publishBaseUrl').oninput = publishConnectionChanged;
function declaredModelOptions(prefix, enabled, current = {}) {
  const d = drafts[prefix], model = entry(prefix);
  const dialect = d.format === 'openai_chat' ? part(prefix,'ReasoningDialect').value : '';
  const levels = d.legacy && d.format === 'ollama_chat' ? model.thinking.options :
    Array.from(part(prefix,'ThinkingEffort').options, o=>o.value).filter(v=>!d.legacy || v!=='off');
  const windows = {};
  for (const [key, suffix] of [['model_context_tokens', 'ModelTokens'], ['deployment_context_tokens', 'DeploymentTokens']]) {
    const input = $(`#${prefix}${suffix}`);
    const value = input.value === '' ? null : input.valueAsNumber;
    if (value !== (current[key] ?? null)) windows[key] = value;
  }
  return {
    ...windows,
    ...(d.legacy ? {} : {thinking_controls:d.effective}),
    thinking_effort: enabled ? ($(`#${prefix}ThinkingEffort`).value || 'off') : 'off',
    thinking_effort_options: enabled ? levels : [],
    ...(dialect || prefix === 'edit' && d.format === 'openai_chat' && current.reasoning_dialect ? {reasoning_dialect: dialect || null} : {}),
  };
}

function resetPublishThinking() {
  $('#publishReasoningDialect').value = '';
  configureDraft('publish',null);
  showApiFormat('publish');
}

async function publishModel(event) {
  event.preventDefault();
  const button = $('#confirmPublishModel'); button.disabled = true;
  $('#publishModelMessage').hidden = true;
  const thinking = $('#publishThinking').checked;
  const payload = {
    model_id: $('#publishModelId').value.trim(), display_name: $('#publishDisplayName').value.trim(),
    provider: $('#publishProvider').value, provider_model: $('#publishProviderModel').value.trim(),
    base_url: $('#publishBaseUrl').value.trim(),
    ...($('#publishApiFormat').value === 'openai_chat' ? {} : {api_format: $('#publishApiFormat').value}),
    capabilities: {
      ...FabModelCapabilities.publishPayload({streaming: $('#publishStreaming').checked, tool_calls: $('#publishToolCalls').checked, thinking, native_multimodal: $('#publishNativeMultimodal').checked}),
      ...declaredModelOptions('publish', thinking),
    },
  };
  try {
    await adminApi('/api/admin/models', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    $('#publishModelDialog').close(); $('#publishModelForm').reset(); showApiFormat('publish'); $('#publishBaseUrl').value = 'https://api.deepseek.com'; $('#publishStreaming').checked = true; $('#publishToolCalls').checked = true; $('#publishThinking').checked = false; $('#publishNativeMultimodal').checked = false; resetPublishThinking();
    await loadModels(); showToast(`模型 ${payload.display_name} 已发布（尚未验证）`);
  } catch (error) { $('#publishModelMessage').textContent = error.message; $('#publishModelMessage').hidden = false; }
  finally { button.disabled = false; }
}

async function updateModelStatus(modelId, status, button) {
  button.disabled = true;
  try {
    await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}`, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({status})});
    await loadModels(); showToast(status === 'published' ? '模型已重新发布' : '模型已停用');
  } catch (error) { showNotice('#modelNotice', error.message, true); button.disabled = false; }
}

function openCapabilities(modelId) {
  const model = adminState.models.find(item => item.model_id === modelId); if (!model) return;
  $('#editCapabilitiesModelId').value = modelId;
  $('#editApiFormat').value = model.api_format || 'openai_chat';
  $('#editModelTokens').value = model.capabilities?.model_context_tokens ?? '';
  $('#editDeploymentTokens').value = model.capabilities?.deployment_context_tokens ?? '';
  $('#editCapabilitiesTitle').textContent = `编辑能力：${model.display_name}`;
  ['Streaming','ToolCalls','Thinking','NativeMultimodal'].forEach(name => { $(`#edit${name}`).checked = !!model.capabilities?.[{Streaming:'streaming',ToolCalls:'tool_calls',Thinking:'thinking',NativeMultimodal:'native_multimodal'}[name]]; });
  $('#editReasoningDialect').value = model.capabilities?.reasoning_dialect || model.thinking?.dialect || '';
  configureDraft('edit',model);
  $('#editReasoningPreview').open = false;
  showApiFormat('edit');
  $('#editCapabilitiesMessage').hidden = true; $('#editCapabilitiesDialog').showModal();
}

async function saveCapabilities(event) {
  event.preventDefault(); const button = $('#confirmCapabilities'); button.disabled = true;
  const modelId = $('#editCapabilitiesModelId').value;
  const thinking = $('#editThinking').checked;
  const current = adminState.models.find(item => item.model_id === modelId)?.capabilities;
  const payload = {streaming:$('#editStreaming').checked, tool_calls:$('#editToolCalls').checked, thinking, native_multimodal:$('#editNativeMultimodal').checked, ...declaredModelOptions('edit', thinking, current)};
  if ($('#editApiFormat').value !== (current?.api_format || 'openai_chat')) payload.api_format = $('#editApiFormat').value;
  try { await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}/capabilities`, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)}); localStorage.setItem('fabModelCatalogChanged', String(Date.now())); $('#editCapabilitiesDialog').close(); await loadModels(); showToast('能力声明已保存，兼容性状态已失效'); }
  catch (error) { $('#editCapabilitiesMessage').textContent = error.message; $('#editCapabilitiesMessage').hidden = false; }
  finally { button.disabled = false; }
}

function openCredential(modelId) {
  const model = adminState.models.find(item => item.model_id === modelId); if (!model) return;
  const source = model.credential_source || 'missing';
  const labels = {local_file:'本地凭据文件', environment:'环境变量', missing:'未配置'};
  $('#modelCredentialModelId').value = modelId;
  $('#modelCredentialTitle').textContent = `配置模型凭据：${model.display_name}`;
  $('#modelCredentialApiKey').value = '';
  $('#modelCredentialSource').textContent = source === 'environment'
    ? `当前来源：${labels[source]}（清除本地条目不会删除环境变量）`
    : `当前来源：${labels[source] || '未配置'}`;
  $('#clearModelCredential').disabled = source !== 'local_file';
  $('#modelCredentialMessage').hidden = true;
  $('#modelCredentialDialog').showModal();
  $('#modelCredentialApiKey').focus();
}

async function saveCredential(event) {
  event.preventDefault();
  const button = $('#confirmModelCredential'); button.disabled = true;
  const modelId = $('#modelCredentialModelId').value;
  const apiKey = $('#modelCredentialApiKey').value.trim();
  $('#modelCredentialMessage').hidden = true;
  if (!apiKey) {
    $('#modelCredentialMessage').textContent = 'API Key 不能为空';
    $('#modelCredentialMessage').hidden = false; button.disabled = false; return;
  }
  try {
    await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}/credential`, {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({api_key:apiKey})});
    $('#modelCredentialApiKey').value = '';
    $('#modelCredentialDialog').close();
    await loadModels();
    showToast('模型凭据已保存；兼容性结果已失效，请重新测试');
  } catch (error) {
    $('#modelCredentialMessage').textContent = error.message;
    $('#modelCredentialMessage').hidden = false;
  } finally { button.disabled = false; }
}

async function clearCredential() {
  const modelId = $('#modelCredentialModelId').value;
  if (!window.confirm('清除该模型的本地凭据？清除后会回退到环境变量。')) return;
  const button = $('#clearModelCredential'); button.disabled = true;
  $('#modelCredentialMessage').hidden = true;
  try {
    await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}/credential`, {method:'DELETE'});
    $('#modelCredentialApiKey').value = '';
    $('#modelCredentialDialog').close();
    await loadModels();
    showToast('本地凭据已清除');
  } catch (error) {
    $('#modelCredentialMessage').textContent = error.message;
    $('#modelCredentialMessage').hidden = false;
  } finally { button.disabled = false; }
}

async function runCompatibilityCheck(modelId, button) {
  button.disabled = true; const original = button.textContent; button.textContent = '探针中…';
  try { await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}/compatibility-check`, {method:'POST'}); await loadModels(); showToast('能力探针通过', {centered:true}); }
  catch (error) { try { await loadModels(); } catch {} showNotice('#modelNotice', `能力探针失败：${error.message}`, true); }
  finally { button.disabled = false; button.textContent = original; }
}

async function deleteModel(modelId, displayName) {
  if (!window.confirm(`删除模型“${displayName}”？这会移除目录记录、用户选择和本地凭据，且无法撤销。`)) return;
  try {
    await adminApi(`/api/admin/models/${encodeURIComponent(modelId)}`, {method:'DELETE'});
    await loadModels();
    showToast('模型已删除');
  } catch (error) { showNotice('#modelNotice', error.message, true); }
}

let selectedReportFolder = null;
let editingReportFolder = null;

function reportFolderPath(id) {
  const folders = adminState.reportDirectory?.folders || [];
  const names = [], seen = new Set();
  while (id && !seen.has(id)) {
    seen.add(id);
    const folder = folders.find(item => item.id === id);
    if (!folder) break;
    names.unshift(folder.name); id = folder.parent_id;
  }
  return names.join(' / ') || '根目录';
}

function renderReportDirectory() {
  $('#reportAccessResult').textContent = '';
  const data = adminState.reportDirectory;
  if (!data) return;
  const tree = parent => `<ul>${data.folders.filter(folder => folder.parent_id === parent).map(folder => `<li><button type="button" class="report-folder-button${folder.id === selectedReportFolder ? ' active' : ''}" data-report-folder="${escapeHtml(folder.id)}" aria-pressed="${folder.id === selectedReportFolder}"><svg class="icon" aria-hidden="true"><use href="#i-folder"/></svg><span>${escapeHtml(folder.name)}</span></button>${tree(folder.id)}</li>`).join('')}</ul>`;
  $('#reportFolderTree').innerHTML = tree(null);
  $('#allReportFolders').classList.toggle('active', selectedReportFolder === null);
  $('#allReportFolders').setAttribute('aria-pressed', String(selectedReportFolder === null));
  $('#editReportFolder').disabled = selectedReportFolder === null;
  const selected = $('#reportFolder').value;
  $('#reportFolder').innerHTML = '<option value="">根目录</option>' + data.folders.map(folder => `<option value="${escapeHtml(folder.id)}">${escapeHtml(reportFolderPath(folder.id))}</option>`).join('');
  $('#reportFolder').value = selected;
  const reports = data.reports.filter(item => selectedReportFolder === null || item.folder_id === selectedReportFolder).slice().sort((a,b) => a.sort_order - b.sort_order || a.id.localeCompare(b.id));
  $('#reportDirectoryCount').textContent = `${selectedReportFolder ? reportFolderPath(selectedReportFolder) : '全部报表'} · ${reports.length} 份（目录共 ${data.reports.length} 份）`;
  $('#reportDirectoryBody').innerHTML = reports.map(item => `<tr><td><strong>${escapeHtml(item.title)}</strong><div class="report-directory-url" title="${escapeHtml(item.url)}">${escapeHtml(item.url)}</div></td><td>${escapeHtml(reportFolderPath(item.folder_id))}</td><td>${item.sort_order}</td><td><span class="report-state" data-enabled="${item.enabled}">${item.enabled ? '启用' : '停用'}</span></td><td><div class="report-row-actions"><button type="button" class="quiet-button" data-edit-report="${escapeHtml(item.id)}">编辑</button><button type="button" class="quiet-button" data-toggle-report="${escapeHtml(item.id)}">${item.enabled ? '停用' : '启用'}</button><button type="button" class="quiet-button" data-remove-report="${escapeHtml(item.id)}">移除</button></div></td></tr>`).join('') || '<tr><td colspan="5" class="empty-row">此目录暂无报表</td></tr>';
  $('#saveReportDirectory').disabled = false;
}

async function loadReportDirectory() {
  try {
    const data = await adminApi('/api/admin/report-directory');
    adminState.reportDirectory = data;
    if (!data.folders.some(folder => folder.id === selectedReportFolder)) selectedReportFolder = null;
    renderReportDirectory();
    showNotice('#reportDirectoryNotice', '');
  } catch (error) {
    showNotice('#reportDirectoryNotice', error.message, true);
    if (error.status === 401) showAuth();
  }
}

function resetReportEditor() {
  adminState.editingReportId = null;
  $('#reportEditorForm').reset();
  $('#reportFolder').value = selectedReportFolder || '';
  $('#reportSortOrder').value = adminState.reportDirectory?.reports.length || 0;
  $('#reportEditorTitle').textContent = '新增报表';
  $('#stageReportEdit').textContent = '加入目录';
}

function stageReportEdit(event) {
  event.preventDefault();
  const data = adminState.reportDirectory;
  if (!data) return;
  const item = {id:adminState.editingReportId || `report-${crypto.randomUUID()}`, title:$('#reportTitle').value.trim(), url:$('#reportUrl').value.trim(), description:$('#reportDescription').value.trim(), object:$('#reportObject').value.trim(), folder_id:$('#reportFolder').value || null, sort_order:Number($('#reportSortOrder').value), enabled:$('#reportEnabled').checked, updated_at:''};
  const previous = data.reports.findIndex(row => row.id === item.id);
  if (previous < 0) data.reports.push(item); else data.reports[previous] = item;
  renderReportDirectory(); resetReportEditor();
  $('#reportEditorForm').closest('dialog').close();
  showNotice('#reportDirectoryNotice', '报表已加入本页修改，请点击「保存目录」使前台生效。');
}

async function saveReportDirectory() {
  if (!adminState.reportDirectory) return;
  $('#saveReportDirectory').disabled = true;
  try {
    adminState.reportDirectory = await adminApi('/api/admin/report-directory', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(adminState.reportDirectory)});
    renderReportDirectory();
    showNotice('#reportDirectoryNotice', '目录已保存。用户重新进入基础报表页后生效。');
  } catch (error) { showNotice('#reportDirectoryNotice', error.message, true); }
  finally { $('#saveReportDirectory').disabled = false; }
}

function openReportFolder(edit = false) {
  if (!adminState.reportDirectory) return;
  editingReportFolder = edit ? selectedReportFolder : null;
  const current = adminState.reportDirectory.folders.find(folder => folder.id === editingReportFolder);
  $('#reportFolderDialogTitle').textContent = current ? '编辑文件夹' : '新建文件夹';
  $('#reportFolderName').value = current?.name || '';
  $('#reportOwnerModule').value = current?.access?.owner || '';
  $('#reportReaderModules').value = (current?.access?.readers || []).join('，');
  $('#reportFolderParent').innerHTML = '<option value="">根目录</option>' + adminState.reportDirectory.folders.filter(folder => folder.id !== editingReportFolder).map(folder => `<option value="${escapeHtml(folder.id)}">${escapeHtml(reportFolderPath(folder.id))}</option>`).join('');
  $('#reportFolderParent').value = current ? current.parent_id || '' : selectedReportFolder || '';
  $('#removeReportFolder').hidden = !current;
  $('#reportFolderMessage').hidden = true;
  $('#reportFolderDialog').showModal(); $('#reportFolderName').focus();
}

function applyReportFolder(event) {
  event.preventDefault();
  const data = adminState.reportDirectory;
  const id = editingReportFolder || `folder-${crypto.randomUUID()}`;
  const parent = $('#reportFolderParent').value || null, name = $('#reportFolderName').value.trim();
  let ancestor = parent;
  while (ancestor) {
    if (ancestor === id) { $('#reportFolderMessage').textContent = '不能将文件夹移到自己的子目录。'; $('#reportFolderMessage').hidden = false; return; }
    ancestor = data.folders.find(folder => folder.id === ancestor)?.parent_id;
  }
  if (!name || data.folders.some(folder => folder.id !== id && folder.parent_id === parent && folder.name === name)) {
    $('#reportFolderMessage').textContent = '名称不能为空，也不能与同级文件夹重名。'; $('#reportFolderMessage').hidden = false; return;
  }
  const owner = $('#reportOwnerModule').value.trim();
  const readers = moduleList($('#reportReaderModules').value);
  if ((!owner && readers.length) || ![...(owner ? [owner] : []), ...readers].every(validModuleId) || readers.length > 100) {
    $('#reportFolderMessage').textContent = '请填写归属部门，再按需添加最多 100 个开放部门。名称限 1～64 个字母、汉字、数字、下划线或短横线。';
    $('#reportFolderMessage').hidden = false;
    return;
  }
  const folder = {id, name, parent_id:parent, access:owner ? {owner, readers} : null};
  const previous = data.folders.findIndex(item => item.id === id);
  if (previous < 0) data.folders.push(folder); else data.folders[previous] = folder;
  selectedReportFolder = id; $('#reportFolderDialog').close(); renderReportDirectory(); resetReportEditor();
  showNotice('#reportDirectoryNotice', '文件夹已应用到本页，请保存目录。');
}

function moduleList(value) {
  return [...new Set(value.split(/[,，\n]/).map(item => item.trim()).filter(Boolean))];
}

function validModuleId(value) {
  return /^[\p{L}\p{N}_-]{1,64}$/u.test(value);
}

async function previewReportAccess(event) {
  event.preventDefault();
  const result = $('#reportAccessResult');
  const modules = moduleList($('#previewReportModules').value);
  result.textContent = '正在读取已保存的目录…';
  try {
    const data = await adminApi('/api/admin/report-directory/preview', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({modules}),
    });
    const summary = document.createElement('strong');
    summary.textContent = `${modules.join('、') || '公共目录'} · ${data.reports.length} 份报表`;
    const list = document.createElement('ul');
    for (const report of data.reports) {
      const item = document.createElement('li');
      item.textContent = report.title;
      list.append(item);
    }
    result.replaceChildren(summary, list);
  } catch (error) {
    result.textContent = error.message;
  }
}

function bindReportDirectory() {
  const editor = $('#reportEditorForm').closest('dialog');
  $('[data-new-report]').addEventListener('click', () => {
    resetReportEditor();
    editor.showModal();
    $('#reportTitle').focus();
  });
  $('[data-close-report]').addEventListener('click', () => editor.close());
  $('#reportAccessPreview').addEventListener('submit', previewReportAccess);
  $('#refreshReportDirectory').addEventListener('click', loadReportDirectory);
  $('#saveReportDirectory').addEventListener('click', saveReportDirectory);
  $('#reportEditorForm').addEventListener('submit', stageReportEdit);
  $('#cancelReportEdit').addEventListener('click', () => editor.close());
  $('#addReportFolder').addEventListener('click', () => openReportFolder());
  $('#editReportFolder').addEventListener('click', () => openReportFolder(true));
  $('#closeReportFolder').addEventListener('click', () => $('#reportFolderDialog').close());
  $('#reportFolderForm').addEventListener('submit', applyReportFolder);
  $('#removeReportFolder').addEventListener('click', () => {
    const data = adminState.reportDirectory;
    if (data.folders.some(folder => folder.parent_id === editingReportFolder) || data.reports.some(item => item.folder_id === editingReportFolder)) {
      $('#reportFolderMessage').textContent = '请先移走子文件夹和报表，再移除空文件夹。'; $('#reportFolderMessage').hidden = false; return;
    }
    data.folders = data.folders.filter(folder => folder.id !== editingReportFolder);
    selectedReportFolder = null; $('#reportFolderDialog').close(); renderReportDirectory();
    showNotice('#reportDirectoryNotice', '已从本页移除空文件夹，请保存目录。');
  });
  $('#allReportFolders').addEventListener('click', () => { selectedReportFolder = null; renderReportDirectory(); });
  $('#reportFolderTree').addEventListener('click', event => { const button = event.target.closest('[data-report-folder]'); if (button) { selectedReportFolder = button.dataset.reportFolder; renderReportDirectory(); resetReportEditor(); } });
  $('#reportDirectoryBody').addEventListener('click', event => {
    const button = event.target.closest('button'); if (!button) return;
    const data = adminState.reportDirectory, id = button.dataset.editReport || button.dataset.toggleReport || button.dataset.removeReport;
    const item = data.reports.find(row => row.id === id); if (!item) return;
    if (button.dataset.toggleReport) item.enabled = !item.enabled;
    else if (button.dataset.removeReport) data.reports = data.reports.filter(row => row.id !== id);
    else {
      adminState.editingReportId = id;
      for (const [selector, value] of [['#reportTitle',item.title],['#reportUrl',item.url],['#reportDescription',item.description],['#reportObject',item.object],['#reportFolder',item.folder_id || ''],['#reportSortOrder',item.sort_order]]) $(selector).value = value;
      $('#reportEnabled').checked = item.enabled; $('#reportEditorTitle').textContent = '编辑报表'; $('#stageReportEdit').textContent = '应用修改';
      editor.showModal(); $('#reportTitle').focus(); return;
    }
    renderReportDirectory(); showNotice('#reportDirectoryNotice', '修改尚未保存，请点击「保存目录」。');
  });
}

function showView(name) {
  adminState.activeView = name;
  document.querySelectorAll('.admin-view').forEach(view => view.classList.toggle('active', view.id === `${name}View`));
  document.querySelectorAll('.admin-nav').forEach(button => button.classList.toggle('active', button.dataset.adminView === name));
  document.querySelectorAll('.admin-nav').forEach(button => {
    if (button.dataset.adminView === name) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  $('#adminReportFolders').hidden = name !== 'reports';
  if (name === 'models') loadModels().catch(() => {});
  else if (name === 'reports') loadReportDirectory();
  else if (name === 'abilities') loadAbilities();
  else if (name === 'documents') { loadSharedDocuments(); loadPortalSettings(); }
  else if (name === 'runtime') loadOverview().catch(() => {});
}

let managedSharedDocuments = [], editingSharedDocumentId = null;

async function loadPortalSettings() {
  if (!employeeAdmin) return;
  const form = $('#portalForm'), address = $('#portalAddress');
  $('#portalSettings').hidden = false;
  form.hidden = true;
  try {
    const {config,options,can_edit_address:editable} = await adminApi('/api/admin/knowledge-portal');
    $('#portalSummary').textContent = config.enabled ? '已启用' : '未启用';
    address.hidden = !editable;
    for (const input of address.querySelectorAll('input,select')) {
      input.disabled = !editable;
      if (input.type === 'checkbox') input.checked = config.enabled;
      else input.value = config[input.name] || '';
    }
    $('#portalDepartments').replaceChildren(...options.map(code => {
      const label = document.createElement('label'), input = document.createElement('input');
      input.type = 'checkbox'; input.name = 'departments'; input.value = code;
      input.checked = config.departments.includes(code);
      label.append(input, code);
      return label;
    }));
    form.hidden = false;
    showNotice('#portalNotice','');
    form.onsubmit = async event => {
      event.preventDefault();
      const data = new FormData(form);
      const body = {revision:config.revision, departments:data.getAll('departments')};
      if (editable) Object.assign(body,{title:data.get('title'),url:data.get('url'),
        open_url:data.get('open_url'),mode:data.get('mode'),enabled:data.has('enabled')});
      try {
        await adminApi('/api/admin/knowledge-portal', {method:'PUT', headers:{'Content-Type':'application/json'},
          body:JSON.stringify(body)});
        await loadPortalSettings();
        showToast('知识系统入口已保存');
      } catch(error) { showNotice('#portalNotice',error.message,true); }
    };
  } catch(error) { showNotice('#portalNotice',error.message,true); }
}
let documentAreas = [];
const commonAreaName = '通用资料区';
function areaOptions(commonValue = '') {
  return `<option value="${commonValue}">通用资料区</option>` + documentAreas.map(({owner}) =>
    `<option value="${escapeHtml(owner)}">${escapeHtml(owner)}</option>`).join('');
}
function renderManagedDocuments() {
    const filter = $('[data-doc-filter]').value;
    const items = managedSharedDocuments.filter(item => filter === '*' || (item.area || '') === filter);
    $('#sharedDocumentsCount').textContent = `${items.length} 份`;
    const status = {processing:'正在处理',ready:'可阅读',failed:'处理失败'};
    $('#sharedDocumentsBody').innerHTML = items.map(item => `<tr><td><strong>${escapeHtml(item.title)}</strong><div>${escapeHtml(item.filename)}</div>${item.error_message ? `<small class="shared-document-error">${escapeHtml(item.error_message)}</small>` : ''}</td><td>${item.kind === 'sop' ? 'SOP' : '历史case'} · ${escapeHtml(item.process || '通用')}</td><td>${escapeHtml(item.area || commonAreaName)}</td><td>${escapeHtml(item.tenant_id)} / ${escapeHtml(item.user_id)}</td><td>${escapeHtml(status[item.status] || item.status)}</td><td>${item.enabled ? '启用' : '停用'}</td><td><button type="button" class="quiet-button" data-manage-document="${escapeHtml(item.document_id)}">查看 / 编辑</button>${item.status === 'failed' ? `<button type="button" class="quiet-button" data-retry-document="${escapeHtml(item.document_id)}">重试</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="7" class="empty-row">该范围内暂无共享上传资料</td></tr>';
}

async function loadSharedDocuments() {
  try {
    const data = await adminApi('/api/admin/shared-documents');
    managedSharedDocuments = data.items;
    documentAreas = data.areas;
    const previous = $('[data-doc-filter]').value;
    const options = areaOptions();
    $('[data-doc-filter]').innerHTML = '<option value="*">全部资料区</option>' + options;
    $('[data-doc-filter]').value = previous;
    $('[data-admin-upload] [name=area]').innerHTML = '<option value="" disabled selected>请选择资料区</option>' + areaOptions('*');
    $('[data-doc-areas]').innerHTML = documentAreas.map(({owner, readers}) =>
      `<li><span><strong>${escapeHtml(owner)}</strong><br>${escapeHtml(readers.length ? '也向 ' + readers.join('、') + ' 开放' : '仅本部门')}</span><button type="button" class="quiet-button" data-edit-area="${escapeHtml(owner)}">编辑</button></li>`).join('');
    $('[data-doc-preview-result]').textContent = '';
    renderManagedDocuments();
    showNotice('#sharedDocumentsNotice','');
  } catch (error) { showNotice('#sharedDocumentsNotice',error.message,true); if (error.status === 401) showAuth(); }
}

async function openSharedDocument(id) {
  try {
    const item = await adminApi(`/api/admin/shared-documents/${encodeURIComponent(id)}`);
    editingSharedDocumentId = id;
    $('[data-doc-destination]').innerHTML = areaOptions();
    $('[data-doc-destination]').value = item.area || '';
    $('#sharedDocumentTitle').value = item.title; $('#sharedDocumentKind').value = item.kind;
    $('#sharedDocumentProcess').value = item.process; $('#sharedDocumentEnabled').checked = item.enabled;
    $('#sharedDocumentMessage').hidden = true;
    $('#sharedDocumentPreview').innerHTML = (item.sections || []).map(section => `<section><h3>${escapeHtml(section.title)}</h3><p>${escapeHtml(section.text)}</p></section>`).join('') || `<p>${escapeHtml(item.error_message || '资料还在处理中')}</p>`;
    $('#sharedDocumentDialog').showModal(); $('#sharedDocumentTitle').focus();
  } catch (error) { showNotice('#sharedDocumentsNotice',error.message,true); }
}

function bindSharedDocuments() {
  $('[data-doc-filter]').addEventListener('change', renderManagedDocuments);
  const areaForm = $('[data-doc-area-form]');
  $('[data-doc-areas]').addEventListener('click', event => {
    const button = event.target.closest('[data-edit-area]');
    if (!button) return;
    const area = documentAreas.find(item => item.owner === button.dataset.editArea);
    areaForm.closest('details').open = true;
    areaForm.elements.owner.readOnly = true;
    areaForm.elements.owner.value = area.owner;
    areaForm.elements.readers.value = area.readers.join('，');
    areaForm.elements.readers.focus();
  });
  areaForm.addEventListener('reset', () => { areaForm.elements.owner.readOnly = false; });
  areaForm.addEventListener('submit', async event => {
    event.preventDefault();
    const owner = areaForm.elements.owner.value.trim();
    const readers = moduleList(areaForm.elements.readers.value);
    if (!areaForm.elements.owner.readOnly && documentAreas.some(area => area.owner === owner)) {
      showNotice('#sharedDocumentsNotice','部门区已存在，请点击该部门旁的编辑按钮',true); return;
    }
    if (![owner, ...readers].every(validModuleId)) { showNotice('#sharedDocumentsNotice','请检查部门名称',true); return; }
    try {
      await adminApi('/api/admin/shared-document-areas',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({owner, readers})});
      areaForm.reset(); await loadSharedDocuments(); showToast('资料区可见范围已保存');
    } catch (error) { showNotice('#sharedDocumentsNotice', error.message, true); }
  });
  $('[data-doc-preview]').addEventListener('submit', async event => {
    event.preventDefault();
    const modules = moduleList(event.currentTarget.elements.modules.value);
    const out = $('[data-doc-preview-result]');
    try {
      const result = await adminApi('/api/admin/shared-document-areas/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({modules})});
      const heading = document.createElement('p');
      heading.textContent = [commonAreaName, ...result.areas.map(area => area.owner)].join('、') + ` · ${result.items.length} 份共享上传`;
      const list = document.createElement('ul');
      for (const item of result.items) {
        const row = document.createElement('li');
        row.textContent = item.title;
        list.append(row);
      }
      out.replaceChildren(heading, list);
    } catch (error) { out.textContent = error.message; }
  });
  $('[data-admin-upload]').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget, data = new FormData(form), button = form.querySelector('button');
    if (data.get('area') === '*') data.delete('area');
    button.disabled = true;
    try {
      await adminApi('/api/admin/shared-documents',{method:'POST',body:data});
      form.reset(); await loadSharedDocuments(); showToast('上传已接收，可刷新查看处理结果');
    } catch (error) { showNotice('#sharedDocumentsNotice',error.message,true); }
    finally { button.disabled = false; }
  });
  $('#refreshSharedDocuments').addEventListener('click',() => { loadSharedDocuments(); loadPortalSettings(); });
  $('#closeSharedDocument').addEventListener('click',() => $('#sharedDocumentDialog').close());
  $('#sharedDocumentsBody').addEventListener('click',async event => {
    const button = event.target.closest('button'); if (!button) return;
    if (button.dataset.manageDocument) { openSharedDocument(button.dataset.manageDocument); return; }
    if (button.dataset.retryDocument) {
      button.disabled = true;
      try { await adminApi(`/api/admin/shared-documents/${encodeURIComponent(button.dataset.retryDocument)}/retry`,{method:'POST'}); await loadSharedDocuments(); }
      catch (error) { showNotice('#sharedDocumentsNotice',error.message,true); button.disabled = false; }
    }
  });
  $('#sharedDocumentForm').addEventListener('submit',async event => {
    event.preventDefault(); const submit = event.submitter; if (submit) submit.disabled = true;
    try {
      await adminApi(`/api/admin/shared-documents/${encodeURIComponent(editingSharedDocumentId)}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:$('#sharedDocumentTitle').value,kind:$('#sharedDocumentKind').value,process:$('#sharedDocumentProcess').value,enabled:$('#sharedDocumentEnabled').checked,area:$('[data-doc-destination]').value || null})});
      $('#sharedDocumentDialog').close(); await loadSharedDocuments(); showToast('共享资料已更新');
    } catch (error) { $('#sharedDocumentMessage').textContent = error.message; $('#sharedDocumentMessage').hidden = false; }
    finally { if (submit) submit.disabled = false; }
  });
}

async function authenticate(event) {
  event.preventDefault();
  adminState.token = $('#adminToken').value.trim();
  try {
    await loadOverview();
    sessionStorage.setItem('fabInsightAdminToken', adminState.token);
    $('#adminToken').value = '';
    showWorkspace();
  } catch { adminState.token = ''; sessionStorage.removeItem('fabInsightAdminToken'); }
}

function init() {
  bindReportDirectory();
  bindSharedDocuments();
  bindAbilities();
  document.querySelectorAll('[data-admin-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.adminView)));
  $('#adminAuthDialog').addEventListener('cancel', event => event.preventDefault());
  $('#adminAuthForm').addEventListener('submit', authenticate);
  $('#adminLogout').addEventListener('click', async () => {
    if (employeeAdmin) {
      try {
        await adminApi('/api/auth/logout', {method:'POST'});
        localStorage.setItem('fabEmployeeLoginChanged', String(Date.now()));
        window.location.replace('/login');
      } catch (error) { showToast(error.message); }
      return;
    }
    adminState.token = ''; sessionStorage.removeItem('fabInsightAdminToken'); showAuth();
  });
  $('#refreshRuntime').addEventListener('click', () => loadOverview().catch(() => {}));
  $('#toggleResultStorage')?.addEventListener('click', toggleResultStorage);
  $('#runtimeHours').addEventListener('change', () => loadOverview().catch(() => {}));
  $('#refreshModels').addEventListener('click', () => loadModels().catch(() => {}));
  $('#openPublishModel').addEventListener('click', () => { $('#publishReasoningPreview').open = false; showApiFormat('publish'); $('#publishModelMessage').hidden = true; $('#publishModelDialog').showModal(); $('#publishDisplayName').focus(); });
  $('#closePublishModel').addEventListener('click', () => $('#publishModelDialog').close());
  $('#cancelPublishModel').addEventListener('click', () => $('#publishModelDialog').close());
  $('#publishModelForm').addEventListener('submit', publishModel);
  $('#closeCapabilities').addEventListener('click', () => $('#editCapabilitiesDialog').close());
  $('#cancelCapabilities').addEventListener('click', () => $('#editCapabilitiesDialog').close());
  $('#editCapabilitiesForm').addEventListener('submit', saveCapabilities);
  $('#closeModelCredential').addEventListener('click', () => $('#modelCredentialDialog').close());
  $('#cancelModelCredential').addEventListener('click', () => $('#modelCredentialDialog').close());
  $('#modelCredentialForm').addEventListener('submit', saveCredential);
  $('#clearModelCredential').addEventListener('click', clearCredential);
  $('#modelCredentialDialog').addEventListener('close', () => { $('#modelCredentialApiKey').value = ''; });
  $('#modelCatalogBody').addEventListener('click', event => { const button = event.target.closest('[data-action]'); if (!button) return; if (button.dataset.action === 'status') updateModelStatus(button.dataset.modelId, button.dataset.modelStatus, button); else if (button.dataset.action === 'capabilities') openCapabilities(button.dataset.modelId); else if (button.dataset.action === 'credential') openCredential(button.dataset.modelId); else if (button.dataset.action === 'compatibility') runCompatibilityCheck(button.dataset.modelId, button); else if (button.dataset.action === 'delete') deleteModel(button.dataset.modelId, button.dataset.modelName); });
  if (employeeAdmin) {
    initPeopleAdmin().then(() => { showView('people'); showWorkspace(); }).catch(error => {
      if (error.status === 401) showAuth(); else { showWorkspace(); showView('people'); $('#peopleNotice').textContent = error.message; }
    });
  } else if (adminState.token) loadOverview().then(showWorkspace).catch(() => {}); else showAuth();
  adminState.refreshTimer = window.setInterval(() => (employeeAdmin || adminState.token) && adminState.activeView === 'runtime' && loadOverview().catch(() => {}), 10000);
}

document.addEventListener('DOMContentLoaded', init);
