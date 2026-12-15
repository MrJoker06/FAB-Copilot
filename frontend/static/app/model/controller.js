(function (root, factory) { const api = factory(root); if (typeof module === "object" && module.exports) module.exports = api; root.FabModelController = api; })(globalThis, (root) => {
  function createModelController(deps = {}) {
    const { state, $, escapeHtml, api, updateSystemStatus, thinkingControl, windowImpl = root, alertImpl = root.alert } = deps;
    const window = windowImpl, alert = alertImpl;
    let configRequest = 0, generation = 0, sample = null, configUnavailable = false;
    const formatTokens = number => Number(number).toLocaleString('zh-CN');

function windowInfo(profile) {
  return `部署窗口 ${profile?.deployment_tokens ? formatTokens(profile.deployment_tokens) + ' tokens' : '未配置'} · 标称上限 ${profile?.model_tokens ? formatTokens(profile.model_tokens) + ' tokens' : '未登记'}`;
}

function compactTokens(n) {
  if (!Number.isSafeInteger(n) || n < 0) return '未知';
  return n < 1000 ? String(n) : Number((n / 1000).toFixed(2)) + 'k';
}

const categories = [
  ['system', '系统提示', 'procedures'],
  ['definitions', '工具定义', 'sliders'],
  ['content', '内容消息', 'history'],
  ['tool', '工具消息', 'autosystem'],
];

function breakdownRows(groups) {
  const rows = categories.map(([key, label, icon]) => {
    const group = groups[key];
    const count = key !== 'system' && Number.isSafeInteger(group?.count) ? '（' + group.count + '）' : '';
    return `<span class="context-category"><svg class="icon" aria-hidden="true" focusable="false"><use href="#i-${icon}"/></svg><span>${label}${count}</span><span>${compactTokens(group?.tokens)}</span></span>`;
  });
  return '<span class="context-caption">上次输入构成</span>' + rows.join('');
}

function renderUsage(value = sample) {
  const profile = configUnavailable ? null : state.modelConfig?.context_profile;
  sample = value && profile && value.model_id === profile.model_id && value.revision === profile.revision ? value : null;
  const reading = $('#contextReading'), fill = $('#contextFill');
  if (!reading || !fill) return;
  const used = sample?.input_tokens, limit = profile?.effective_tokens;
  // Preview an ordinary chat before history fitting. Ready, contextualization and
  // tool execution assemble different instructions, evidence and output budgets.
  const history = (state.history || []).slice(-8).filter(m => ['user','assistant'].includes(m.role))
    .map(m => ({role:m.role, content:Array.from(String(m.content || '')).slice(0,4000).join('')}));
  const draft = $('#chatInput')?.value?.trim();
  if (draft) history.push({role:'user', content:draft});
  const wire = JSON.stringify({messages:history});
  let ascii = 0, other = 0;
  for (const ch of wire) { if (ch.codePointAt(0) < 128) ascii++; else other++; }
  const content = Math.ceil(ascii / 3) + other + history.length * 4;
  const reserve = limit ? Math.min(1024, Math.max(1, Math.floor(limit / 4))) : null;
  const subtotal = reserve === null ? content : content + reserve;
  const percent = history.length && limit && !state.conversationReadOnly ? subtotal / limit * 100 : null;
  fill.hidden = !Number.isFinite(percent);
  if (!fill.hidden) fill.style.setProperty('--context-angle', Math.min(100, percent) * 3.6 + 'deg');
  const windowLabel = limit ? '窗口 ' + compactTokens(limit) : '窗口未配置';
  if (configUnavailable) reading.textContent = '模型配置暂不可用';
  else if (state.conversationReadOnly) reading.textContent = '只读会话';
  else if (!history.length) reading.textContent = '等待输入 · ' + windowLabel;
  else if (!limit) reading.textContent = '窗口未配置';
  else reading.textContent = (percent >= 100 ? '预计需裁剪 · ' : percent >= 85 ? '接近窗口上限 · ' : '') +
    '≈ ' + compactTokens(subtotal) + ' / ' + compactTokens(limit);
  $('#contextTrigger')?.setAttribute('aria-label', '上下文使用情况，' + reading.textContent);
  const detail = $('#contextDetail');
  if (configUnavailable || state.conversationReadOnly) { detail.textContent = ''; return; }
  const lines = [];
  if (sample && sample.source !== 'not_sent') {
    lines.push(sample.source === 'reported' ? '上次请求 · 服务回报' : '上次请求', '输入 ' + compactTokens(used) + ' · 输出 ' + compactTokens(sample.output_tokens) + ' · 推理 ' + compactTokens(sample.reasoning_tokens));
  }
  detail.innerHTML = lines.map(line => '<span>' + line + '</span>').join('') +
    (sample?.input_breakdown ? breakdownRows(sample.input_breakdown) : '') +
    (sample?.source === 'not_sent' ? '<span>上次请求因窗口限制未发送</span>' : '') +
    (sample?.trimmed_messages > 0 ? '<span>上次已裁剪 ' + Number(sample.trimmed_messages) + ' 条历史消息</span>' : '');
}

function bindContextRing() {
  const wrapper = $('#chatContextMeter'), trigger = $('#contextTrigger'), popup = $('#contextPopup');
  $('#chatInput')?.addEventListener('input', () => renderUsage());
  let pinned = false;
  function show(open) {
    if (open) renderUsage();
    popup.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
  }
  wrapper.addEventListener('pointerenter', event => { if (event.pointerType !== 'touch') show(true); });
  wrapper.addEventListener('pointerleave', () => { if (!pinned && !trigger.matches(':focus-visible')) show(false); });
  trigger.addEventListener('focus', () => { if (trigger.matches(':focus-visible')) show(true); });
  trigger.addEventListener('click', () => { pinned = !pinned; show(pinned); });
  trigger.addEventListener('blur', () => { pinned = false; show(false); });
  document.addEventListener('pointerdown', event => { if (!wrapper.contains(event.target)) { pinned = false; show(false); } });
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && !popup.hidden) { pinned = false; show(false); } });
}

function previewWindow() {
  const config = state.modelConfig;
  if (!config || !$('#selectedWindow')) return;
  const selected = config.model_options?.find(item => item.model_id === $('#modelSelect').value);
  const caps = selected?.capabilities;
  $('#selectedWindow').textContent = windowInfo(caps ? {deployment_tokens:caps.deployment_context_tokens, model_tokens:caps.model_context_tokens} : config.context_profile);
}

function renderModelConfig(config) {
  configUnavailable = false;
  if (state.modelConfig?.model !== config.model || state.modelConfig?.context_profile?.revision !== config.context_profile?.revision) {
    generation++;
    sample = null;
  }
  const sameControls = state.modelConfig?.model === config.model &&
    JSON.stringify(state.modelConfig?.thinking) === JSON.stringify(config.thinking);
  state.modelConfig = config;
  const activeLabel = config.display_name || config.model;
  $('#activeModelLabel').textContent = activeLabel;
  $('#agentMode').textContent = `${activeLabel} · 工具分析`;
  const select = $('#modelSelect');
  const options = config.model_options?.length ? config.model_options : config.allowed_models.map(model => ({model_id:model, display_name:model, provider_model:model}));
  select.innerHTML = options.map(model => `<option value="${escapeHtml(model.model_id)}" ${model.model_id === config.model ? 'selected' : ''}>${escapeHtml(model.display_name)} · ${escapeHtml(model.provider_model)}</option>`).join('');
  syncThinkingToggle(sameControls);
  renderUsage();
  previewWindow();
}

function syncThinkingToggle(keepSelection = true) {
  const select = $('#thinkingEffort');
  const options = thinkingControl.options(state.modelConfig);
  const selected = keepSelection && select.value || thinkingControl.defaultEffort(state.modelConfig);
  select.innerHTML = options.map(item => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join('');
  const next = thinkingControl.reconcile(state.modelConfig, selected);
  select.value = next.effort;
  select.disabled = !next.supported;
  select.hidden = !next.supported;
  select.title = next.supported ? '选择思考强度' : '当前模型不支持 Thinking';
}

function thinkingEffort() {
  return thinkingControl.reconcile(state.modelConfig, $('#thinkingEffort').value).effort;
}

function thinkingEnabled() {
  return thinkingEffort() !== 'off';
}

async function loadModelConfig() {
  const request = ++configRequest;
  const config = await api('/api/settings/model');
  if (request === configRequest) renderModelConfig(config);
  return config;
}

async function refreshContextConfig() {
  const request = ++configRequest;
  try {
    const config = await api('/api/settings/model');
    if (request === configRequest && (configUnavailable || state.modelConfig?.model !== config.model ||
        JSON.stringify(state.modelConfig?.thinking) !== JSON.stringify(config.thinking) ||
        state.modelConfig?.context_profile?.revision !== config.context_profile?.revision)) renderModelConfig(config);
  } catch {
    if (request === configRequest) {
      configUnavailable = true;
      renderUsage(null);
    }
  }
}

async function openModelSettings() {
  const message = $('#modelSettingsMessage'); message.hidden = true; message.classList.remove('error');
  try { await loadModelConfig(); $('#modelDialog').showModal(); $('#modelSelect').focus(); }
  catch (error) { alert(`无法加载模型配置：${error.message}`); }
}

async function saveModelSettings(event) {
  event.preventDefault();
  const button = $('#saveModelSettings'), message = $('#modelSettingsMessage');
  const body = {model: $('#modelSelect').value};
  button.disabled = true; message.hidden = true;
  try {
    ++configRequest;
    const config = await api('/api/settings/model', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    ++configRequest;
    renderModelConfig(config);
    message.textContent = `已切换到 ${config.display_name || config.model}`; message.classList.remove('error'); message.hidden = false;
    updateSystemStatus(config.display_name || config.model);
    window.setTimeout(() => $('#modelDialog').open && $('#modelDialog').close(), 700);
  } catch (error) {
    message.textContent = error.message; message.classList.add('error'); message.hidden = false;
  } finally { button.disabled = false; }
}

    return { renderModelConfig, syncThinkingToggle, thinkingEnabled, thinkingEffort, loadModelConfig, openModelSettings, saveModelSettings,
      renderUsage, bindContextRing, previewWindow, refreshContextConfig, contextGeneration: () => generation };
  }
  return { createModelController };
});
