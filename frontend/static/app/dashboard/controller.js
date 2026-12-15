(function (root, factory) { const api = factory(root); if (typeof module === "object" && module.exports) module.exports = api; root.FabDashboardController = api; })(globalThis, (root) => {
  function createDashboardController(deps = {}) {
    const { state, $, escapeHtml, formatNumber, api, processLabels, windowImpl = root, AbortControllerImpl = root.AbortController } = deps;
    const window = windowImpl, AbortController = AbortControllerImpl;
function renderKpis(data) {
  const items = [
    ['综合良率', data.yield_pct, '%', `${formatNumber(data.good_wafers)} 片良品`],
    ['统计批次', data.lots, '', `${formatNumber(data.wafers)} 片投产`],
    ['平均周期', data.avg_cycle_hours, 'h', `平均 Hold ${data.avg_hold_hours}h`],
    ['制程异常', data.excursions, '次', '控制计划规则触发'],
    ['Hold 批次', data.held_lots, '批', '当前查询窗口'],
  ];
  $('#kpiGrid').innerHTML = items.map(([label, value, unit, meta]) => `<div class="kpi"><span class="kpi-label">${label}</span><span class="kpi-value">${formatNumber(value)}<span class="kpi-unit">${unit}</span></span><span class="kpi-meta">${meta}</span></div>`).join('');
}

function renderEquipment(rows) {
  $('#equipmentCount').textContent = `${rows.length} 台设备`;
  $('#equipmentBody').innerHTML = rows.map(row => {
    const missing = { partial: '覆盖不全', conflict: '状态冲突' }[row.state_coverage] || '状态缺失';
    const unit = row.time_basis === 'chamber' ? '腔分钟' : '整机分钟';
    const downtime = row.downtime_minutes == null || !['chamber', 'equipment'].includes(row.time_basis)
      ? `未知 · ${missing}` : `${formatNumber(row.downtime_minutes)} ${unit}`;
    const eventTime = row.event_minutes == null ? '—' : `${formatNumber(row.event_minutes)} 分钟`;
    const chamberOnly = row.time_basis === 'chamber' && row.state_coverage === 'complete';
    const health = row.health === 'Unknown' ? (chamberOnly ? '仅腔级数据' : '数据不足') : escapeHtml(row.health);
    return `<tr><td><strong>${escapeHtml(row.equipment_id)}</strong></td>
      <td><span class="status-pill status-${escapeHtml(row.health.toLowerCase())}">${health}</span></td>
      <td>${formatNumber(row.runs)}</td><td class="${row.excursions >= 3 ? 'metric-alert' : ''}">${row.excursions}</td>
      <td>${row.pass_pct}%</td><td>${formatNumber(row.events)} 次 · ${eventTime}</td><td>${downtime}</td></tr>`;
  }).join('') || '<tr><td colspan="7">当前范围没有设备运行记录</td></tr>';
}

function renderDefects(rows) {
  const max = Math.max(...rows.map(row => row.defect_count), 1);
  $('#defectBars').innerHTML = rows.length ? rows.map(row => `<div class="bar-row"><span class="bar-label" title="${escapeHtml(row.defect_type)} · ${escapeHtml(row.process_steps)}">${escapeHtml(row.defect_type)}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.max(3, row.defect_count / max * 100)}%"></span></span><span class="bar-value">${row.defect_count}</span></div>`).join('') : '<p class="empty">范围内没有缺陷记录</p>';
}

function renderExcursions(rows) {
  $('#excursionBody').innerHTML = rows.map(row => {
    const metric = row.measurement_value == null
      ? `缺陷密度 ${row.defect_density}`
      : `${row.measurement_name} ${row.measurement_value} ${row.measurement_unit}`;
    return `<tr><td>${escapeHtml(row.run_time.slice(0, 10))}</td><td>${escapeHtml(row.lot_id)}</td><td><strong>${escapeHtml(row.equipment_id)}</strong></td><td><span class="status-pill status-critical">${escapeHtml(row.excursion_code)}</span></td><td>${metric}</td></tr>`;
  }).join('') || '<tr><td colspan="5">范围内没有制程异常</td></tr>';
}

function drawYieldChart(rows) {
  const canvas = $('#yieldChart');
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, rect.width * dpr); canvas.height = Math.max(1, rect.height * dpr);
  const ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr);
  const w = rect.width, h = rect.height, pad = {l: 42, r: 20, t: 12, b: 28};
  ctx.clearRect(0, 0, w, h); ctx.font = '11px "Segoe UI", "Microsoft YaHei", sans-serif'; ctx.lineWidth = 1;
  if (!rows.length) return;
  const values = rows.map(r => Number(r.yield_pct));
  const minY = Math.min(88, Math.floor(Math.min(...values) - 1));
  const maxY = Math.max(98, Math.ceil(Math.max(...values) + 1));
  const x = i => pad.l + (rows.length === 1 ? 0 : i * (w-pad.l-pad.r)/(rows.length-1));
  const y = v => pad.t + (maxY-v)*(h-pad.t-pad.b)/(maxY-minY);
  ctx.strokeStyle = '#e4e7ec'; ctx.fillStyle = '#5c6678';
  for (let tick=minY; tick<=maxY; tick+=2) { ctx.beginPath(); ctx.moveTo(pad.l,y(tick)); ctx.lineTo(w-pad.r,y(tick)); ctx.stroke(); ctx.fillText(`${tick}%`,4,y(tick)+4); }
  ctx.setLineDash([4,4]); ctx.strokeStyle='#d08a1e'; ctx.lineWidth=1.5; ctx.beginPath(); ctx.moveTo(pad.l,y(90)); ctx.lineTo(w-pad.r,y(90)); ctx.stroke(); ctx.setLineDash([]);
  ctx.beginPath(); rows.forEach((r,i) => i ? ctx.lineTo(x(i),y(Number(r.yield_pct))) : ctx.moveTo(x(i),y(Number(r.yield_pct)))); ctx.strokeStyle='#2251cc'; ctx.lineWidth=2; ctx.stroke();
  ctx.fillStyle='#2251cc'; rows.forEach((r,i) => { ctx.beginPath(); ctx.arc(x(i),y(Number(r.yield_pct)),2.5,0,Math.PI*2); ctx.fill(); });
  const labelEvery = Math.max(1, Math.ceil(rows.length / 7)); ctx.fillStyle='#5c6678';
  rows.forEach((r,i) => { if ((i % labelEvery === 0 && rows.length-1-i >= labelEvery) || i === rows.length-1) ctx.fillText(r.week_start.slice(5), x(i)-14, h-7); });
  state.chartPoints = rows.map((r,i) => ({x:x(i), y:y(Number(r.yield_pct)), row:r}));
}

async function loadDashboard() {
  const start = $('#startDate').value, end = $('#endDate').value;
  $('#errorBanner').hidden = true;
  try {
    const data = await api(`/api/reports/dashboard?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`);
    state.dashboard = data;
    renderKpis(data.overview); renderEquipment(data.equipment); renderDefects(data.defects); renderExcursions(data.excursions); drawYieldChart(data.yield_trend);
    $('#rangeSummary').textContent = `${start} 至 ${end} · ${formatNumber(data.overview.lots)} 个批次`;
  } catch (error) {
    $('#equipmentCount').textContent = '读取失败';
    $('#equipmentBody').replaceChildren();
    $('#errorBanner').textContent = error.message;
    $('#errorBanner').hidden = false;
  }
}

async function loadCapability(step = state.activeStep) {
  state.activeStep = step;
  const start = $('#startDate').value, end = $('#endDate').value;
  const cacheKey = `${step}:${start}:${end}`;
  const table = $('#capabilityBody').closest('table');
  state.capabilityController?.abort();
  state.capabilityController = null;
  const requestId = ++state.capabilityRequestId;
  table.removeAttribute('aria-busy');
  table.classList.remove('table-loading');
  const cachedRows = state.capabilityCache.get(cacheKey);
  if (cachedRows) { renderCapability(step, cachedRows); return; }

  const controller = new AbortController();
  state.capabilityController = controller;
  table.setAttribute('aria-busy', 'true');
  table.classList.add('table-loading');
  $('#capabilityTitle').textContent = `${processLabels[step] || step} · 制程能力`;
  $('#capabilityMetric').textContent = '正在计算制程能力…';
  $('#capabilityBody').replaceChildren();
  try {
    const rows = await api(`/api/reports/capability?process_step=${encodeURIComponent(step)}&start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`, {signal: controller.signal});
    if (requestId !== state.capabilityRequestId) return;
    state.capabilityCache.set(cacheKey, rows);
    renderCapability(step, rows);
  } catch (error) {
    if (error.name === 'AbortError') return;
    if (requestId === state.capabilityRequestId) $('#capabilityMetric').textContent = `读取失败：${error.message}`;
  } finally {
    if (requestId === state.capabilityRequestId) {
      table.removeAttribute('aria-busy');
      table.classList.remove('table-loading');
      state.capabilityController = null;
    }
  }
}

function renderCapability(step, rows) {
  const text = value => escapeHtml(String(value ?? '—'));
  const dateRange = [$('#startDate').value, $('#endDate').value].filter(Boolean).join(' 至 ');
  $('#capabilityTitle').textContent = `${processLabels[step] || step} · 制程能力`;
  $('#capabilityMetric').textContent = rows.length
    ? `${dateRange} · ${rows.length} 组 · σ 按组内总体标准差计算`
    : `${dateRange} · 当前范围没有可用量测`;
  $('#capabilityBody').innerHTML = rows.map(row => {
    const unit = text(row.metric_unit);
    const scope = [row.product, row.layer_name].filter(Boolean).map(text).join(' · ');
    const grain = { wafer: '片级量测', run: '过站记录' }[row.sample_grain] || '来源样本';
    const limits = [row.spec_lsl == null ? '' : `LSL ${text(row.spec_lsl)}`,
      row.spec_usl == null ? '' : `USL ${text(row.spec_usl)}`].filter(Boolean);
    const reason = row.samples < 2 ? '样本不足' : row.sigma === 0 ? '无变异' : '不可计算';
    return `<tr>
      <td data-label="设备 / 指标"><strong>${text(row.equipment_id)}</strong><small>${text(row.metric_name)} · ${unit}</small></td>
      <td data-label="Recipe" class="capability-recipe">${text(row.recipe)}${scope ? `<small>${scope}</small>` : ''}</td>
      <td data-label="规格">${limits.length ? limits.join('<br>') : '未提供'}</td>
      <td data-label="样本">${text(row.samples)}<small>${grain}</small></td>
      <td data-label="均值 / σ">${text(row.mean_value)}<small>σ ${text(row.sigma)}</small></td>
      <td data-label="最小 / 最大">${text(row.min_value)}<small>${text(row.max_value)}</small></td>
      <td data-label="Cpk"><strong>${text(row.cpk)}</strong>${row.cpk == null ? `<small>${reason}</small>` : ''}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="7" class="empty">当前范围没有可用量测</td></tr>';
}

    return { renderKpis, renderEquipment, renderDefects, renderExcursions, drawYieldChart, loadDashboard, loadCapability, renderCapability };
  }
  return { createDashboardController };
});
