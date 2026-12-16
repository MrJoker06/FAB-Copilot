const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const knowledge = require('../frontend/static/app/knowledge/controller.js');
const model = require('../frontend/static/app/model/controller.js');
const dashboard = require('../frontend/static/app/dashboard/controller.js');

const element = (extra = {}) => ({
  value: '', textContent: '', innerHTML: '', hidden: false, disabled: false, classList: { add() {}, remove() {}, toggle() {} },
  setAttribute() {}, getAttribute() { return null; }, removeAttribute() {}, closest() { return this; }, ...extra,
});

test('knowledge uses the factory catalog without querying retired uploads', async () => {
  const elements = {'#knowledgeCount':element(),'#knowledgeDocuments':element(), '#knowledgeFilter':element()};
  const calls=[];
  const state={knowledgeDocuments:[]};
  const controller=knowledge.createKnowledgeController({state, $:id=>elements[id], escapeHtml:String,
    api: async url=>{calls.push(url);return [{title:'PH SOP',first_chunk_id:13,version:2}];}});
  await controller.loadKnowledgeIndex();
  assert.deepEqual(calls, ['/api/knowledge/documents']);
  assert.match(elements['#knowledgeDocuments'].innerHTML,/PH SOP/);
  assert.equal(controller.loadPersonalKnowledgeDocuments,undefined);
});

test('model controller sends the original settings POST payload and reconciles Thinking effort through injected facade', async () => {
  const nodes = {
    '#activeModelLabel': element(), '#agentMode': element(), '#modelSelect': element({ value: 'model-b' }),
    '#thinkingEffort': element({ value: 'low', disabled: true }),
    '#saveModelSettings': element(), '#modelSettingsMessage': element(), '#modelDialog': element({ open: false }),
  };
  const requests = [];
  const controller = model.createModelController({
    state: { modelConfig: null }, $: selector => nodes[selector], escapeHtml: value => String(value), showToast() {}, updateSystemStatus() {},
    thinkingControl: {
      defaultEffort: config => config.thinking.effort,
      options: () => [{value: 'off', label: '关闭'}, {value: 'low', label: '低'}, {value: 'medium', label: '中'}],
      reconcile: (config, effort) => ({ enabled: config.model === 'model-b' && effort !== 'off', supported: config.model === 'model-b', effort: config.model === 'model-b' ? effort : 'off' }),
    },
    api: async (url, options) => { requests.push([url, options]); return { model: 'model-b', display_name: 'Model B', allowed_models: ['model-b'], thinking: { effort: 'medium' } }; },
    windowImpl: { setTimeout() { return 1; } }, alertImpl() {},
  });
  await controller.saveModelSettings({ preventDefault() {} });
  assert.equal(requests[0][0], '/api/settings/model');
  assert.equal(requests[0][1].method, 'POST');
  assert.equal(requests[0][1].body, JSON.stringify({ model: 'model-b' }));
  assert.equal(nodes['#modelSettingsMessage'].textContent, '已切换到 Model B');
  assert.equal(nodes['#thinkingEffort'].disabled, false);
  assert.equal(nodes['#thinkingEffort'].value, 'medium');
  assert.equal(controller.thinkingEffort(), 'medium');
  assert.equal(controller.thinkingEnabled(), true);
});

test('dashboard controller requests the selected date range and stores the rendered dashboard state', async () => {
  const context = { clearRect() {}, scale() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, fillText() {}, setLineDash() {}, arc() {}, fill() {} };
  const nodes = {
    '#startDate': element({ value: '2026-01-01' }), '#endDate': element({ value: '2026-01-31' }), '#errorBanner': element(),
    '#kpiGrid': element(), '#equipmentCount': element(), '#equipmentBody': element(), '#defectBars': element(), '#excursionBody': element(),
    '#yieldChart': element({ getBoundingClientRect: () => ({ width: 200, height: 100 }), getContext: () => context }), '#rangeSummary': element(),
  };
  const state = { dashboard: null, chartPoints: [] };
  const controller = dashboard.createDashboardController({
    state, $: selector => nodes[selector], escapeHtml: value => String(value), formatNumber: value => String(value), processLabels: {},
    api: async url => { assert.equal(url, '/api/reports/dashboard?start=2026-01-01&end=2026-01-31'); return { overview: { yield_pct: 90, good_wafers: 1, lots: 2, wafers: 3, avg_cycle_hours: 4, avg_hold_hours: 5, excursions: 0, held_lots: 0 }, equipment: [], defects: [], excursions: [], yield_trend: [] }; },
    windowImpl: { devicePixelRatio: 1 },
  });
  await controller.loadDashboard();
  assert.equal(state.dashboard.overview.lots, 2);
  assert.equal(nodes['#rangeSummary'].textContent, '2026-01-01 至 2026-01-31 · 2 个批次');
});

test('app mounts business, session, and chat facades without retaining migrated implementations', () => {
  const source = fs.readFileSync(path.join(__dirname, '../frontend/static/app.js'), 'utf8');
  for (const factory of ['FabKnowledgeController', 'FabModelController', 'FabDashboardController', 'FabSessionController', 'FabChatController']) assert.match(source, new RegExp(`globalThis\\.${factory}\\.create`));
  for (const declaration of ['function loadPersonalKnowledgeDocuments', 'function saveModelSettings', 'function loadDashboard', 'function createConversation', 'function streamAgent']) assert.equal(source.includes(declaration), false);
  assert.doesNotMatch(source, /personalUploadQueue:\s*globalThis\.FabPersonalUploadQueue/);
  const sessionFactory = source.indexOf('FabSessionController.createSessionController');
  const layoutFactory = source.indexOf('FabLayoutController.createLayoutController');
  assert.ok(sessionFactory >= 0 && sessionFactory < layoutFactory);
  assert.match(source, /createLayoutController\(\{\s*state, \$, \.\.\.knowledge, \.\.\.dashboard, \.\.\.sessions,/s);
  const bootstrap = fs.readFileSync(path.join(__dirname, '../frontend/static/app/bootstrap.js'), 'utf8');
  assert.doesNotMatch(bootstrap, /personalUploadQueue\.remove\(/);
});
