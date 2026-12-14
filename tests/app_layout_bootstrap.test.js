const assert = require('node:assert/strict');
const test = require('node:test');
const layoutModule = require('../frontend/static/app/layout/controller.js');
const bootstrapModule = require('../frontend/static/app/bootstrap.js');

test('layout controller updates view ARIA and clamps persisted panel widths', () => {
  const attributes = {};
  const shellClasses = new Set();
  const fakeShell = {
    classList: {
      contains: name => shellClasses.has(name),
      toggle: (name, enabled) => enabled ? shellClasses.add(name) : shellClasses.delete(name),
    },
    style: {
      setProperty: (name, value) => { attributes[name] = value; },
      removeProperty: name => { delete attributes[name]; },
    },
  };
  const fakeResizeHandle = {
    setAttribute: (name, value) => { attributes[name] = value; },
    addEventListener() {},
  };
  const fakePanel = {
    classList: { remove() {}, add() {} },
    getBoundingClientRect: () => ({ width: 400 }),
    offsetWidth: 0,
  };
  const fakeNode = {
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute() {},
    removeAttribute() {},
  };
  const fakeNodes = {
    '#agentResizeHandle': fakeResizeHandle,
    '.sidebar': { getBoundingClientRect: () => ({ width: 120 }) },
    '#sessionHistoryButton': fakeNode,
    '#focusAgent': fakeNode,
    '#mobileAgentToggle': fakeNode,
    '#collapseAgent': fakeNode,
    '#dashboardView': fakeNode,
  };
  const fakeDocument = {
    querySelector: selector => {
      if (selector === '.app-shell') return fakeShell;
      if (selector === '.agent-panel') return fakePanel;
      return fakeNodes[selector] || fakeNode;
    },
    querySelectorAll: () => [fakeNode],
    body: { classList: { remove() {} } },
  };
  const persistedWidths = [];
  const fakeStorage = {
    setItem: (key, value) => persistedWidths.push([key, value]),
    getItem: () => null,
    removeItem() {},
  };
  let loads = 0;
  const controller = layoutModule.createLayoutController({
    loadDashboard: async () => { loads++; },
    state: { knowledgeMode: 'factory' },
    $: selector => fakeNodes[selector] || fakeNode,
    documentImpl: fakeDocument,
    windowImpl: { innerWidth: 1400 },
    localStorageImpl: fakeStorage,
    requestAnimationFrameImpl: callback => callback(),
  });

  controller.showView('reports');
  assert.equal(loads, 0);
  controller.showView('dashboard');
  controller.showView('dashboard');
  assert.equal(loads, 1, 'a second click shares the pending dashboard request');
  controller.setAgentPanelWidth(999);

  assert.equal(attributes['--agent-width'], '620px');
  assert.deepEqual(persistedWidths[0], ['fabInsightAgentWidth', '620']);
  assert.equal(attributes['aria-valuenow'], '620');
});

test('bootstrap preserves the server-selected view while initializing and marks the document ready', async () => {
  const calls = [];
  const fakeNode = {
    addEventListener() {},
    value: '',
    classList: { contains: () => false },
  };
  const fakeDocument = {
    documentElement: { dataset: {} },
    body: { dataset: { initialView: 'reports' } },
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const state = { capabilityCache: new Map() };
  const app = bootstrapModule.createBootstrap({
    state,
    $: () => fakeNode,
    documentImpl: fakeDocument,
    windowImpl: {
      location: { search: '?view=reports' },
      addEventListener() {},
      clearTimeout() {},
      setTimeout() {},
    },
    localStorageImpl: { getItem: () => null },
    setInitialDates: () => calls.push('dates'),
    initializeAgentResize: () => calls.push('resize'),
    restoreAgentPanelWidth: () => calls.push('restore'),
    api: async () => {
      assert.equal(state.activeView, 'reports');
      assert.equal(state.previousView, 'reports');
      return {};
    },
    loadModelConfig: async () => ({ api_key_configured: false }),
    updateSystemStatus: () => calls.push('status'),
    handleBuildVersion() {},
    loadDashboard: async () => calls.push('dashboard'),
    restoreConversation: async () => calls.push('conversation'),
    setAgentOpen: () => calls.push('open'),
    showView: name => calls.push(`view:${name}`),
  });

  await app.init();

  assert.deepEqual(calls, ['dates', 'resize', 'restore', 'status', 'conversation', 'open', 'view:reports']);
  assert.equal(fakeDocument.documentElement.dataset.appReady, 'true');
});

test('bootstrap retains the migrated dialog, session, source, and chart bindings', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const source = fs.readFileSync(path.join(__dirname, '../frontend/static/app/bootstrap.js'), 'utf8');
  const requiredSelectors = [
    '#personalKnowledgeDeleteForm',
    '#personalKnowledgeMetadataForm',
    '#sessionRenameForm',
    '#sessionDeleteForm',
    '#newSessionFromLibrary',
    '#sessionLibraryMessages',
    '#chatMessages',
    '#yieldChart',
    '#knowledgeUploadDrop',
    '#sessionLibraryList',
  ];
  for (const selector of requiredSelectors) {
    assert.match(source, new RegExp(selector.replace(/[#$]/g, '\\$&')));
  }
  const requiredEventNames = ['mousemove', 'mouseleave', 'visibilitychange', 'resize'];
  for (const eventName of requiredEventNames) {
    assert.match(source, new RegExp(`['"]${eventName}['"]`));
  }
  assert.match(source, /document\.addEventListener\('click'/);
});

test('layout records only the view name in history when navigation asks for it', () => {
  const fakeNode = { classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, setAttribute() {}, removeAttribute() {} };
  const pushed = [];
  const location = { pathname: '/', search: '?view=reports', hash: '' };
  const controller = layoutModule.createLayoutController({
    state: { knowledgeMode: 'factory' },
    $: () => fakeNode,
    documentImpl: { querySelector: () => fakeNode, querySelectorAll: () => [] },
    windowImpl: { innerWidth: 1400 },
    localStorageImpl: { getItem: () => null, setItem() {}, removeItem() {} },
    requestAnimationFrameImpl: () => {},
    historyImpl: {
      pushState: (state, title, url) => { pushed.push(['push', state, url]); location.search = url.slice(1); },
      replaceState: (state, title, url) => pushed.push(['replace', state, url]),
    },
    locationImpl: location,
  });
  controller.showView('commonality', { history: 'push' });
  controller.showView('commonality', { history: 'push' });
  controller.showView('reports');
  controller.showView('cases', { history: 'replace' });
  assert.deepEqual(pushed, [
    ['push', { view: 'commonality' }, '/?view=commonality'],
    ['replace', { view: 'procedures' }, '/?view=procedures'],
  ]);
});
