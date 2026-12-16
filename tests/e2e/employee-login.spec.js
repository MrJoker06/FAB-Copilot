const { test: base, expect } = require('@playwright/test');
const { spawn, execFileSync } = require('node:child_process');
const { once } = require('node:events');
const { randomUUID } = require('node:crypto');
const { createInterface } = require('node:readline');
const { mkdtemp, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');

// Each case changes persistent grants or skill visibility. Isolate the database
// per test, retaining it only across explicit restarts inside the same case.
const test = base.extend({
  dutyFixture: [false, {scope:'worker', option:true}],
  employeeServer: [async ({dutyFixture}, use) => {
    const password = randomUUID();
    const root = await mkdtemp(path.join(tmpdir(), 'fab-employee-browser-'));
    let closed;
    async function start(port = '0') {
      const server = spawn('python', ['-u', 'tests/e2e/support/employee_server.py', root, port, ...(dutyFixture ? ['--duty'] : [])], {
        windowsHide: true, env: {...process.env, FAB_MOCK_EMPLOYEE_PASSWORD: password},
        stdio: ['ignore', 'pipe', 'inherit'],
      });
      closed = once(server, 'close');
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error('Employee server startup timed out')), 60_000);
        createInterface({input: server.stdout}).on('line', line => {
          if (/^http:\/\/127\.0\.0\.1:\d+$/.test(line)) { clearTimeout(timeout); resolve(line); }
        });
        server.once('error', error => { clearTimeout(timeout); reject(error); });
        server.once('exit', code => { clearTimeout(timeout); reject(new Error('Employee server exited: ' + code)); });
      });
    }
    async function stop() {
      await writeFile(path.join(root, 'stop'), '');
      const [code] = await closed;
      expect(code).toBe(0);
    }
    try {
      const url = await start();
      await use({url, password, duty: path.join(root, 'duty.db'), restart: async () => {
        await stop(); await rm(path.join(root, 'stop'));
        expect(await start(new URL(url).port)).toBe(url);
      }});
    } finally {
      await stop();
      await rm(root, {recursive: true, force: true, maxRetries: 4, retryDelay: 100});
    }
  }, {scope: 'test', timeout: 90_000}],
});

test.use({trace: 'off'});

async function p4Login(context, server, employee) {
  const response = await context.request.post(server.url + '/api/auth/login', {
    headers:{Origin:server.url}, data:{id_no:employee, password:server.password},
  });
  expect(response.status()).toBe(200);
}

async function expectAlignedRow(controls, count) {
  const bounds = await controls.evaluateAll(items => items.map(item => {
    const {top, bottom} = item.getBoundingClientRect();
    return [top, bottom];
  }));
  expect(bounds).toHaveLength(count);
  expect(bounds[0][1]).toBeGreaterThan(bounds[0][0]);
  for (const item of bounds.slice(1)) expect(item).toEqual(bounds[0]);
}

test('catalog cards keep their size while browsing long descriptions and references', async ({page, employeeServer}) => {
  const {url} = employeeServer;
  await p4Login(page.context(), employeeServer, 'MOCK001');
  const headers = {Origin:url};
  const id = 'long-shift-card';
  const doc = '---\nname: ' + id + '\ndescription: ' + '核对交接班时间和设备状态。'.repeat(65) +
    '说明末尾\n---\n\n' + '本班记录需逐项核对。\n'.repeat(70) + '指引末尾';
  const staged = await page.request.post(url + '/api/admin/skill-imports?filename=SKILL.md', {headers, data:Buffer.from(doc)});
  expect(staged.status()).toBe(200);
  const published = await page.request.post(url + '/api/admin/skill-imports/' + (await staged.json()).draft_id + '/publish',
    {headers, data:{access:null, enabled:true}});
  expect(published.status()).toBe(200);
  const dimensions = element => {
    const rect = element.getBoundingClientRect();
    return [rect.width, rect.height];
  };
  async function checkGrid(grid, size) {
    const cards = grid.locator('[data-capability]');
    await expect(cards.first()).toBeVisible();
    for (const card of await cards.all()) expect(await card.evaluate(dimensions)).toEqual(size);
  }
  const nativeTools = JSON.parse(execFileSync('python', ['-c', [
    'import json',
    'from app.agent_runtime.tools.projection import mcp_tool_view',
    'from app.tools.equipment_health.binding import EQUIPMENT_HEALTH_DEFINITION',
    'from app.tools.lot_commonality.binding import LOT_COMMONALITY_DEFINITIONS',
    'tools = [EQUIPMENT_HEALTH_DEFINITION, LOT_COMMONALITY_DEFINITIONS["read_lot_commonality_members"]]',
    'print(json.dumps({t.name: mcp_tool_view(t) for t in tools}))',
  ].join('\n')], {encoding:'utf8', windowsHide:true}));
  async function inspectTool(grid, name) {
    const card = grid.locator(`[data-capability="${name}"]`);
    const trigger = card.getByRole('button', {name:'查看接口'});
    const originalSize = await card.evaluate(dimensions);
    await trigger.click();
    const viewer = page.getByRole('dialog', {name, exact:true});
    await expect(viewer).toBeVisible();
    const code = viewer.locator('pre');
    expect(JSON.parse(await code.textContent())).toEqual(nativeTools[name]);
    const rect = await viewer.boundingBox(), viewport = page.viewportSize();
    expect(rect.x).toBeGreaterThan(0);
    expect(rect.y).toBeGreaterThan(0);
    expect(rect.x + rect.width).toBeLessThan(viewport.width);
    expect(rect.y + rect.height).toBeLessThan(viewport.height);
    if (viewport.width > 600) expect(rect.width).toBeGreaterThan(originalSize[0]);
    if (name === 'get_equipment_health') {
      await expect(code).toBeFocused();
      await code.press('End');
      await expect.poll(() => code.evaluate(el => el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 2)).toBe(true);
    }
    await page.keyboard.press('Escape');
    await expect(viewer).toHaveCount(0);
    await expect(trigger).toBeFocused();
    expect(await card.evaluate(dimensions)).toEqual(originalSize);
  }
  await page.goto(url + '/admin');
  await page.locator('[data-admin-view=abilities]').click();
  const admin = page.locator('[data-ability-rows]');
  const tool = admin.locator('[data-capability=get_process_capability]');
  await expect(tool).toBeVisible();
  const size = await tool.evaluate(dimensions);
  await checkGrid(admin, size);
  await inspectTool(admin, 'get_equipment_health');
  await page.locator('[data-open-preview]').click();
  await inspectTool(page.locator('[data-preview-items]'), 'read_lot_commonality_members');
  await page.locator('[data-close-preview]').click();
  await page.locator('[data-ability-kind=skill]').click();
  const card = admin.locator('[data-capability=' + id + ']');
  await page.locator('[data-ability-search]').fill(id);
  await expect(admin.locator('[data-capability]')).toHaveCount(1);
  expect(await card.evaluate(dimensions)).toEqual(size);
  const content = card.locator('.cap-content');
  const footer = card.locator('.cap-actions');
  const initialFooter = await footer.boundingBox();
  async function readToEnd() {
    await content.focus();
    await content.press('End');
    await expect.poll(() => content.evaluate(el => el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 2)).toBe(true);
    expect(await footer.boundingBox()).toEqual(initialFooter);
    expect(await card.evaluate(dimensions)).toEqual(size);
  }
  await readToEnd();
  await card.getByRole('button', {name:'查看指引'}).click();
  await expect(card.getByRole('button', {name:'返回简介'})).toHaveAttribute('aria-expanded','true');
  await expect(content).toContainText('指引末尾');
  await readToEnd();
  await page.locator('[data-open-preview]').click();
  const preview = page.locator('[data-preview-items]');
  await expect(preview.locator('[data-capability=' + id + ']')).toBeVisible();
  await checkGrid(preview, size);
  await page.locator('[data-close-preview]').click();
  await page.goto(url);
  await expect(page.locator('html')).toHaveAttribute('data-app-ready','true');
  await page.locator('#allFunctions summary').click();
  await page.locator('[data-my-capabilities]').click();
  const employee = page.locator('[data-my-catalog-body]');
  await expect(employee.locator('[data-capability=' + id + ']')).toBeVisible();
  await checkGrid(employee, size);
  await page.locator('[data-catalog-kind=tool]').click();
  await expect(employee.locator('[data-capability=get_process_capability]')).toBeVisible();
  await checkGrid(employee, size);
  await page.setViewportSize({width:320,height:760});
  const narrow = await employee.locator('[data-capability]').first().evaluate(dimensions);
  expect(narrow[1]).toBe(size[1]);
  expect(narrow[0]).toBeLessThanOrEqual(await employee.evaluate(el => el.clientWidth));
  await checkGrid(employee, narrow);
  expect(await employee.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await inspectTool(employee, 'get_equipment_health');
  await expect(page.locator('[data-my-catalog]')).toBeVisible();
});

test('employee catalog aligns the filters and fills rows when the window narrows', async ({page, employeeServer}) => {
  await p4Login(page.context(), employeeServer, 'MOCK006');
  await page.goto(employeeServer.url);
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  await page.locator('#allFunctions summary').click();
  await page.locator('[data-my-capabilities]').click();
  const dialog = page.locator('[data-my-catalog]');
  await dialog.getByRole('button', {name:'工具', exact:true}).click();
  const grid = dialog.locator('[data-my-catalog-body]');
  const health = grid.locator('[data-capability="get_equipment_health"]');
  await expect(health).toBeVisible();

  await expectAlignedRow(dialog.locator('.cap-toolbar :is(button,select,input)'), 4);

  for (const [width, columns] of [[1440, 3], [960, 3], [800, 2], [390, 1]]) {
    await page.setViewportSize({width, height:900});
    const row = await grid.evaluate(element => {
      const cards = Array.from(element.children, card => card.getBoundingClientRect());
      const firstRow = cards.filter(card => card.top === cards[0].top);
      return {
        count: firstRow.length,
        unused: element.getBoundingClientRect().left + element.clientWidth - firstRow.at(-1).right,
        overflow: element.scrollWidth - element.clientWidth,
      };
    });
    expect(row.count).toBe(columns);
    expect(Math.abs(row.unused)).toBeLessThanOrEqual(1);
    expect(row.overflow).toBeLessThanOrEqual(1);
  }
  await page.setViewportSize({width:960, height:900});
  const fullCatalogWidth = (await health.boundingBox()).width;
  await dialog.getByRole('searchbox').fill('get_equipment_health');
  await expect(grid.locator('.cap-card')).toHaveCount(1);
  expect((await health.boundingBox()).width).toBeCloseTo(fullCatalogWidth, 1);
});

test('admin personnel search and directory controls align and fit narrow panels', async ({page, employeeServer}) => {
  await p4Login(page.context(), employeeServer, 'MOCK001');
  await page.goto(employeeServer.url + '/admin');
  await page.locator('[data-admin-view=people]').click();
  const search = page.locator('#employeeSearch');
  const lookup = search.getByLabel('员工工号');
  await expectAlignedRow(search.locator('input,button'), 2);
  const label = await search.locator('label').boundingBox();
  const field = await lookup.boundingBox();
  expect(Math.abs(label.y + label.height / 2 - field.y - field.height / 2)).toBeLessThanOrEqual(1);
  await lookup.fill('MOCK006');
  await lookup.press('Enter');
  await expect(page.locator('#personIdentity')).toContainText('主部门 ET');
  await expectAlignedRow(page.locator('#grantSupport :is(select,input,button)'), 4);
  await page.setViewportSize({width:320, height:800});
  for (const form of [search, page.locator('#grantSupport')]) {
    expect(await form.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }

  await page.setViewportSize({width:1440, height:900});
  await page.locator('[data-admin-view=abilities]').click();
  await expectAlignedRow(page.locator('#abilitiesView > .cap-toolbar :is(button,select,input)'), 4);
  const importer = page.locator('[data-import-skill]');
  await expect(importer).toBeHidden();
  await page.locator('[data-ability-kind=skill]').click();
  await importer.click();
  await page.setViewportSize({width:320, height:800});
  const file = page.locator('[data-import-dialog] input[type=file]');
  await expect(file).toBeVisible();
  expect((await file.boundingBox()).width).toBeLessThanOrEqual((await file.locator('..').boundingBox()).width);
  await page.locator('[data-cancel-import]').click();

  await page.setViewportSize({width:1440, height:900});
  await page.locator('[data-admin-view=reports]').click();
  await expectAlignedRow(page.locator('.report-preview-controls :is(input,button)'), 2);
  await page.locator('#addReportFolder').click();
  await expect(page.locator('#reportFolderDialog')).toBeVisible();
  await expect(page.locator('#removeReportFolder')).toBeHidden();
});

test('engineer lot controls align and mobile history filters stay readable', async ({page, employeeServer}) => {
  await p4Login(page.context(), employeeServer, 'MOCK006');
  await page.goto(employeeServer.url + '/?view=commonality');
  await expect(page.locator('html')).toHaveAttribute('data-commonality-ready', 'true');
  await page.locator('#addCommonalityGroup').click();
  await expectAlignedRow(page.locator('.lc-add-group :is(select,button)'), 2);
  await expectAlignedRow(page.locator('.lc-group-head').last().locator('input,select,button'), 3);
  await page.locator('#loadCommonalitySample').click();
  await page.locator('[data-candidate-row] [data-group-id=main][data-status=hit]').first().click();
  const members = page.locator('.lc-member-controls');
  await expect(members).toBeVisible();
  await expectAlignedRow(members.locator(':scope > .lc-check, :scope > .lc-field > select'), 3);

  await page.goto(employeeServer.url + '/?view=sessions');
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  const filter = page.locator('#sessionLibraryFilter');
  await expect(filter).toBeVisible();
  for (const width of [390, 320]) {
    await page.setViewportSize({width, height:800});
    const group = await filter.boundingBox();
    expect(group.y + group.height).toBeLessThanOrEqual((await page.locator('#sessionBatchManage').boundingBox()).y);
    const lines = await filter.locator('button').evaluateAll(buttons => buttons.map(button => {
      const range = document.createRange();
      range.selectNodeContents(button);
      return range.getClientRects().length;
    }));
    expect(lines).toEqual([1, 1, 1]);
  }
});

test('local Qwen registration retains the baseline capabilities and engineer choices across restart', async ({page, employeeServer}) => {
  test.setTimeout(60000);
  const {url} = employeeServer;
  const id = 'qwen38-27b-q4km';
  const capabilities = {streaming:true, tool_calls:true, thinking:true, native_multimodal:false,
    reasoning_dialect:'qwen', thinking_effort:'xhigh', thinking_effort_options:['low','medium','xhigh']};
  await p4Login(page.context(), employeeServer, 'MOCK001');
  const endpoint = url + '/api/admin/models';
  const existing = await (await page.request.get(endpoint)).json();
  const definition = {model_id:id, display_name:'Local Qwen3.8-27B', provider:'openai-compatible',
    provider_model:'Qwen3.8-27B-Q4_K_M', base_url:'http://127.0.0.1:8080/v1', capabilities};
  expect((await page.request.post(endpoint, {headers:{Origin:url}, data:definition})).status()).toBe(201);
  await employeeServer.restart();
  const models = await (await page.request.get(endpoint)).json();
  expect(models.filter(model => model.model_id !== id)).toEqual(existing);
  const qwen = models.find(model => model.model_id === id);
  expect(qwen).toMatchObject({...definition, status:'published', config_source:'local_file'});
  expect(qwen.capabilities).toEqual(capabilities);
  await page.goto(url+'/admin');
  await page.locator('[data-admin-view=models]').click();
  await page.locator('#modelCatalogBody [data-action=capabilities][data-model-id="' + id + '"]').click();
  for (const key of ['Streaming','ToolCalls','Thinking','ThinkingLow','ThinkingMedium','ThinkingXhigh']) {
    await expect(page.locator('#edit' + key)).toBeChecked();
  }
  await expect(page.locator('#editNativeMultimodal')).not.toBeChecked();
  await expect(page.locator('#editThinkingHigh')).toHaveCount(0);
  await expect(page.locator('#editThinkingEffort')).toHaveValue('xhigh');
  await expect(page.locator('#editReasoningDialect')).toHaveValue('qwen');
  await p4Login(page.context(), employeeServer, 'MOCK010');
  await page.goto(url);
  await expect(page.locator('html')).toHaveAttribute('data-app-ready','true');
  await page.locator('#modelSettingsButton').click();
  await page.locator('#modelSelect').selectOption(id);
  await page.locator('#saveModelSettings').click();
  await expect(page.locator('#modelDialog')).toBeHidden();
  const effort = page.locator('#thinkingEffort');
  await expect(effort).toBeEnabled();
  await expect(effort).toHaveValue('xhigh');
  expect(await effort.locator('option').evaluateAll(items => items.map(i => i.value))).toEqual(['off','low','medium','xhigh']);
  for (const value of ['low','medium','xhigh','off']) {
    await effort.selectOption(value);
    await expect(effort).toHaveValue(value);
  }
});

test('P4 administrator reviews MD and ZIP, registers a tool and previews the actual department catalog', async ({page, browser, employeeServer}) => {
  const {url} = employeeServer;
  await p4Login(page.context(), employeeServer, 'MOCK001');
  await page.goto(url + '/admin');
  await page.locator('[data-admin-view="abilities"]').click();
  await page.locator('[data-ability-kind="skill"]').click();
  const importer = page.locator('[data-import-dialog]');
  const stage = async (name, buffer) => {
    await page.locator('[data-import-skill]').click();
    await importer.locator('[type=file]').setInputFiles({name, mimeType:'application/octet-stream', buffer});
  };
  const guide = Buffer.from('---\nname: p4-shift-guide\ndescription: 开班设备清点\n---\n\n核对当班设备。\n');
  const card = name => page.locator('[data-ability-rows] [data-capability="' + name + '"]');
  await stage('SKILL.md', guide);
  await expect(importer.locator('[data-import-preview]')).toContainText('核对当班设备');
  await importer.locator('[data-cancel-import]').click();
  await expect(card('p4-shift-guide')).toHaveCount(0);
  await stage('SKILL.md', guide);
  await expect(importer.locator('[data-import-preview]')).toContainText('说明型技能');
  await importer.locator('[name=scope]').selectOption('common');
  await importer.getByRole('button',{name:'发布技能'}).click();
  await expect(card('p4-shift-guide')).toContainText('可读指引');
  await stage('invalid.zip', Buffer.from('incomplete example'));
  await expect(importer.locator('[data-import-status]')).toContainText('校验失败');
  await expect(importer.getByRole('button',{name:'发布技能'})).toBeDisabled();
  await importer.locator('[data-cancel-import]').click();
  const pack = execFileSync('python', ['-c', [
    'import io,sys,zipfile', 'from pathlib import Path', 'root=Path("app/skills/litho-cpk-diagnostic")',
    'out=io.BytesIO()', 'with zipfile.ZipFile(out,"w") as z:',
    ' for p in sorted(root.rglob("*")):', '  if p.is_file(): z.write(p,p.relative_to(root))',
    'sys.stdout.buffer.write(out.getvalue())',
  ].join('\n')], {windowsHide:true});
  await stage('lithography.zip', pack);
  await expect(importer.locator('[data-import-preview]')).toContainText('references/cpk_context.md');
  await expect(importer.locator('[data-import-preview]')).toContainText('未就绪：get_capability_trend');
  await importer.locator('[name=scope]').selectOption('module');
  await importer.locator('[name=owner]').fill('PH');
  await expect(importer.locator('[data-import-status]')).toContainText('PH 缺少 get_capability_trend');
  await importer.getByRole('button',{name:'发布技能'}).click();
  await expect(card('litho-cpk-diagnostic')).toContainText('依赖未就绪');
  const preview = page.locator('[data-preview-dialog]');
  await page.locator('[data-open-preview]').click();
  await preview.locator('select').selectOption('PH');
  const cpk = preview.locator('[data-capability="litho-cpk-diagnostic"]');
  await expect(cpk).toContainText('缺少工具：get_capability_trend');
  await preview.locator('[data-close-preview]').click();
  await page.locator('[data-ability-kind="tool"]').click();
  await page.locator('[data-register-ability]').click();
  const tool = page.locator('[data-ability-form]');
  await tool.locator('[name=candidate]').selectOption('get_capability_trend');
  await expect(tool.locator('[data-ability-details]')).toContainText('Lithography Cpk diagnostic');
  const interfaceButton = tool.getByRole('button', {name:'查看接口'});
  await interfaceButton.click();
  const viewer = page.getByRole('dialog', {name:'get_capability_trend', exact:true});
  const definition = JSON.parse(await viewer.locator('pre').textContent());
  expect(definition).toMatchObject({name:'get_capability_trend', inputSchema:{type:'object'}, outputSchema:{type:'object'}});
  expect(definition).not.toHaveProperty('依赖此工具的技能');
  await viewer.getByRole('button', {name:'关闭'}).click();
  await expect(interfaceButton).toBeFocused();
  await expect(tool.locator('[name=candidate]')).toHaveValue('get_capability_trend');
  await tool.locator('[name=scope]').selectOption('module');
  await tool.locator('[name=owner]').fill('PH');
  await tool.getByRole('button',{name:'保存'}).click();
  await expect(card('get_capability_trend')).toBeVisible();
  await page.locator('[data-ability-kind="skill"]').click();
  await page.locator('[data-open-preview]').click();
  await preview.locator('select').selectOption('PH');
  await expect(cpk.locator('.cap-state')).toHaveText('可使用');
  await preview.locator('select').selectOption('ET');
  await expect(preview.locator('[data-capability=p4-shift-guide]')).toBeVisible();
  await expect(cpk).toHaveCount(0);
  const engineer = await browser.newContext();
  try {
    await p4Login(engineer, employeeServer, 'MOCK004');
    const desk = await engineer.newPage();
    await desk.goto(url);
    await desk.locator('#allFunctions summary').click();
    await desk.locator('[data-my-capabilities]').click();
    const directory = desk.locator('[data-my-catalog]');
    const readable = directory.locator('[data-capability=p4-shift-guide]');
    await readable.getByRole('button', {name:'查看指引'}).click();
    await expect(readable).toContainText('核对当班设备');
    await expect(readable.getByRole('button', {name:/范围使用/})).toHaveCount(0);
    const skill = directory.locator('[data-capability=litho-cpk-diagnostic]');
    await skill.getByRole('button', {name:'查看指引'}).click();
    await skill.getByRole('button', {name:'references/cpk_context.md'}).click();
    await expect(skill).toContainText('specification limits');
    await expect(skill.getByRole('button', {name:'在 PH 范围使用'})).toBeVisible();
  } finally { await engineer.close(); }
});

test('P4 support engineer browses cards independently, chooses scope, then loses only expired access', async ({browser, employeeServer}) => {
  test.setTimeout(85_000);
  const {url} = employeeServer;
  const admin = await browser.newContext(), staff = await browser.newContext();
  const headers = {Origin:url};
  try {
    await p4Login(admin, employeeServer, 'MOCK001');
    await p4Login(staff, employeeServer, 'MOCK006');
    const assign = async (kind, name, owner, readers=[]) => {
      expect((await admin.request.put(url + '/api/admin/capabilities/' + kind + '/' + name, {
        headers, data:{enabled:true, access:{owner,readers}},
      })).ok()).toBe(true);
    };
    const support = url + '/api/admin/employees/MOCK006/support';
    const grant = async seconds => {
      const r = await admin.request.post(support, {headers,data:{department:'WET',ends_at:new Date(Date.now()+seconds*1000).toISOString()}});
      expect(r.ok()).toBe(true); return (await r.json()).grant_id;
    };
    const original = await grant(180);
    const alarm = 'get_equipment_event_timeline', et = 'et-equipment-diagnostic', wet = 'wet-equipment-diagnostic';
    await assign('tool', alarm, 'WET',['ET']);
    await assign('skill',et,'ET'); await assign('skill',wet,'WET');
    await assign('skill','litho-cpk-diagnostic','PH');
    const etConversation = await staff.request.post(url+'/api/chat', {headers,data:{message:'查 ET 昨晚的设备报警'}});
    expect(etConversation.ok()).toBe(true);
    const etSession = (await etConversation.json()).session_id;
    const page = await staff.newPage();
    page.setDefaultTimeout(8000);
    await page.goto(url);
    await expect(page.locator('html')).toHaveAttribute('data-app-ready','true');
    const dialog = page.locator('[data-my-catalog]'), select = dialog.locator('[data-catalog-scope]');
    const item = name => dialog.locator('[data-capability="' + name + '"]');
    async function open() {
      if (await page.locator('#allFunctions').getAttribute('open') === null) await page.locator('#allFunctions summary').click();
      await page.locator('[data-my-capabilities]').click(); await expect(item(et)).toBeVisible();
    }
    await open();
    await expect(select).toHaveValue('home'); await expect(item(wet)).toHaveCount(0);
    await select.selectOption('all');
    await expect(dialog.getByRole('heading',{name:'设备异常排查'})).toHaveCount(2);
    await expect(item('litho-cpk-diagnostic')).toHaveCount(0);
    await dialog.locator('[data-catalog-kind=tool]').click();
    await expect(item(alarm)).toHaveCount(1); await expect(item(alarm)).toContainText('归属 WET');
    await select.selectOption('WET'); await expect(dialog.locator('[data-catalog-status]')).toContainText('支援 · 至');
    await dialog.locator('[data-close-catalog]').click();
    if (!await page.locator('#chatInput').isVisible()) await page.locator('#focusAgent').click();
    async function send(text) {
      await expect(page.locator('#sendButton')).toBeEnabled();
      await page.locator('#chatInput').fill(text);
      const request = page.waitForRequest(r => r.url().endsWith('/api/chat/stream'), {timeout:8000});
      await page.locator('#sendButton').click();
      return (await request).postDataJSON();
    }
    expect((await send('查昨晚的设备报警')).query_departments).toBeUndefined();
    const choices = page.locator('#chatScopeChoices');
    await expect(choices.getByRole('button',{name:'ET',exact:true})).toBeVisible();
    await choices.getByRole('button',{name:'WET',exact:true}).click();
    await expect(choices).toContainText('当前范围：WET');
    await send('同批报警明细');
    await expect(page.locator('#chatMessages')).toContainText('WET-B2');
    await expect(page.locator('#chatMessages')).not.toContainText('ET-A1');
    await expect(page.locator('#sendButton')).toBeEnabled();
    await open(); await select.selectOption('WET');
    await item(wet).getByRole('button',{name:'在 WET 范围使用'}).click();
    await expect(choices).toContainText('本次查询：WET');
    await page.locator('[data-chat-skill]').click();
    const picker = page.locator('[data-chat-skill-dialog]');
    await picker.locator('select').selectOption(et);
    await picker.getByRole('button',{name:'应用'}).click();
    await expect(choices).toBeHidden();
    await open(); await select.selectOption('WET');
    await item(wet).getByRole('button',{name:'在 WET 范围使用'}).click();
    await expect(choices).toContainText('本次查询：WET');
    const selected = await send('昨晚设备异常排查');
    expect([selected.query_departments,selected.skill_id,selected.skill_version]).toEqual([['WET'],wet,'1.0.0']);
    await expect(page.locator('#chatMessages')).toContainText('WET-B1');
    const saved = await (await staff.request.get(url+'/api/sessions/'+selected.session_id)).json();
    expect(saved.messages.at(-1).metadata.skill_execution.id).toBe(wet);
    await assign('skill',et,'ET',['WET']);
    await expect(page.locator('#sendButton')).toBeEnabled();
    await send('WET 昨晚设备异常排查');
    await expect(choices.getByRole('button')).toHaveCount(2);
    await choices.getByRole('button',{name:/wet-equipment-diagnostic/}).click();
    await expect(choices).toContainText('当前范围：WET');
    expect((await admin.request.delete(support+'/'+original,{headers})).ok()).toBe(true);
    await grant(7);
    await open(); await select.selectOption('WET'); await expect(item(wet)).toBeVisible();
    await expect(select).toHaveValue('home', {timeout:16000}); await expect(item(wet)).toHaveCount(0);
    await dialog.locator('[data-catalog-kind=tool]').click(); await expect(item(alarm)).toBeVisible();
    await dialog.locator('[data-close-catalog]').click();
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page.locator('#chatAccessNotice')).toBeVisible();
    await page.evaluate(id => localStorage.setItem('fabInsightSessionId', id), etSession);
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-app-ready','true');
    if (!await page.locator('#chatInput').isVisible()) await page.locator('#focusAgent').click();
    await expect(page.locator('#chatMessages')).toContainText('ET-A1');
    await expect(page.locator('#chatAccessNotice')).toBeHidden();
    await send('同批报警明细');
    await expect(page.locator('#chatScopeChoices')).toContainText('当前范围：ET');
  } finally { await staff.close(); await admin.close(); }
});

test('P3 keeps a revoked conversation read-only across restart and restores the same open session', async ({browser, employeeServer}) => {
  const {url, password} = employeeServer;
  const admin = await browser.newContext();
  const staff = await browser.newContext({viewport:{width:1450,height:900}});
  const headers = {Origin:url};
  try {
    for (const [context, id_no] of [[admin,'MOCK001'],[staff,'MOCK006']]) {
      expect((await context.request.post(url + '/api/auth/login', {headers, data:{id_no,password}})).status()).toBe(200);
    }
    const support = url + '/api/admin/employees/MOCK006/support';
    const grant = await (await admin.request.post(support, {headers, data:{department:'WET'}})).json();
    const initial = await staff.request.post(url + '/api/chat', {headers, data:{message:'查 WET 昨晚的报警'}});
    expect(initial.ok()).toBe(true);
    const { session_id: id } = await initial.json();
    const page = await staff.newPage();
    await page.addInitScript(sid => localStorage.setItem('fabInsightSessionId', sid), id);
    await page.goto(url);
    await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
    if (!await page.locator('#chatInput').isVisible()) await page.locator('#focusAgent').click();
    await expect(page.locator('#chatMessages')).toContainText('WET-B2');
    expect((await admin.request.delete(support + '/' + grant.grant_id, {headers})).ok()).toBe(true);
    // Send from the still-open composer, before any focus refresh.
    await page.locator('#chatInput').fill('继续查询');
    await page.locator('#sendButton').click();
    await expect(page.locator('#chatAccessNotice')).toBeVisible();
    await expect(page.locator('#chatInput')).toBeHidden();
    await expect(page.locator('#chatAccessReason')).toContainText('WET');
    await expect(page.locator('#chatMessages')).not.toContainText('WET-B2');
    await page.locator('#chatAccessProfile').click();
    await expect(page.locator('#employeeRights')).toContainText('已撤销');
    await page.getByRole('button', {name:'关闭',exact:true}).click();
    await employeeServer.restart();
    await page.reload();
    await expect(page.locator('#chatAccessNotice')).toBeVisible();
    expect((await admin.request.post(support, {headers, data:{department:'WET'}})).ok()).toBe(true);
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await expect(page.locator('#chatInput')).toBeVisible();
    await expect(page.locator('#chatMessages')).toContainText('WET-B2');
    expect(await page.evaluate(() => localStorage.getItem('fabInsightSessionId'))).toBe(id);
    await page.locator('#chatInput').fill('同批报警明细');
    await page.locator('#sendButton').click();
    await expect(page.locator('#sendButton')).toBeEnabled();
    const view = await (await staff.request.get(url + '/api/sessions/' + id)).json();
    expect(view.messages).toHaveLength(4);
    expect(view.messages.at(-2).content).toBe('同批报警明细');
    expect(view.messages.at(-1).metadata.department_query.groups[0].count).toBe(2);
    const profile = await (await staff.request.get(url + '/api/auth/permissions')).json();
    const active = profile.support.find(g => g.department === 'WET' && g.status === 'active');
    expect((await admin.request.delete(support + '/' + active.grant_id, {headers})).ok()).toBe(true);
  } finally { await staff.close(); await admin.close(); }
});

test('P3 switches the open composer at grant expiry and starts a clean conversation', async ({browser, employeeServer}) => {
  const {url, password} = employeeServer;
  const admin = await browser.newContext();
  const staff = await browser.newContext({viewport:{width:1450,height:900}});
  const headers = {Origin:url};
  try {
    for (const [context, id_no] of [[admin,'MOCK001'],[staff,'MOCK005']]) {
      expect((await context.request.post(url + '/api/auth/login', {headers,data:{id_no,password}})).ok()).toBe(true);
    }
    const support = url + '/api/admin/employees/MOCK005/support';
    const grant = await (await admin.request.post(support, {headers,data:{department:'WET'}})).json();
    const result = await (await staff.request.post(url + '/api/chat', {headers,data:{message:'查 WET 昨晚的报警'}})).json();
    const id = result.session_id;
    const page = await staff.newPage();
    await page.addInitScript(sid => localStorage.setItem('fabInsightSessionId', sid), id);
    await page.goto(url);
    await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
    if (!await page.locator('#chatInput').isVisible()) await page.locator('#focusAgent').click();
    await expect(page.locator('#chatMessages')).toContainText('WET-B2');
    expect((await admin.request.delete(support + '/' + grant.grant_id, {headers})).ok()).toBe(true);
    const ends_at = new Date(Date.now() + 6500).toISOString();
    expect((await admin.request.post(support, {headers, data:{department:'WET',ends_at}})).ok()).toBe(true);
    const refreshed = page.waitForResponse(r => r.url().endsWith('/api/auth/permissions') && r.ok());
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await refreshed;
    await expect(page.locator('#chatAccessNotice')).toBeVisible({timeout:12000});
    await page.locator('#chatAccessNew').click();
    await expect(page.locator('#chatInput')).toBeVisible();
    await expect(page.locator('#chatMessages')).not.toContainText('WET-B2');
    expect(await page.evaluate(() => localStorage.getItem('fabInsightSessionId'))).not.toBe(id);
  } finally { await staff.close(); await admin.close(); }
});

test('personal administrator narrows a live session, grants and revokes WET for an ET engineer', async ({browser, employeeServer}) => {
  const {url, password} = employeeServer;
  const contexts = [];
  async function workbench(employee, destination) {
    const context = await browser.newContext();
    contexts.push(context);
    const page = await context.newPage();
    if (destination) {
      const signed = await context.request.post(url + '/api/auth/login', {
        headers: {Origin:url}, data: {id_no:employee, password},
      });
      expect(signed.status()).toBe(200);
      await page.goto(url + destination, {waitUntil:'domcontentloaded'});
    } else {
      await page.goto(url + '/login');
      let releaseScript;
      const ready = new Promise(resolve => { releaseScript = resolve; });
      await page.route('**/static/employee-permissions.js*', async route => {
        await ready;
        await route.continue();
      }, {times:1});
      try {
        await submit(page, employee, password);
        await expect(page.locator('#employeeIdentity')).toContainText(employee);
        await expect(page.getByTitle('查看部门与权限')).toBeDisabled();
      } finally { releaseScript(); }
    }
    return page;
  }
  async function enterAdmin(page) {
    await page.getByTitle('查看部门与权限').click();
    await page.getByRole('link', {name:'进入管理后台'}).click();
    await expect(page.getByRole('heading', {name:'人员与权限'})).toBeVisible();
    await expect(page.locator('#adminAuthDialog')).not.toBeVisible();
  }
  async function lookup(page, id) {
    await page.getByLabel('员工工号').fill(id);
    await page.getByRole('button', {name:'查询人员'}).click();
    await expect(page.locator('#personIdentity')).toContainText(id);
  }
  try {
    const chief = await workbench('MOCK001');
    await enterAdmin(chief);
    await lookup(chief, 'MOCK003');
    await chief.getByLabel('平台角色').selectOption('admin');
    await expect(chief.locator('#departmentChoices input:checked')).toHaveCount(7);
    async function saveRole() {
      const saved = chief.waitForResponse(r => r.request().method() === 'PUT' && r.url().endsWith('/role'));
      const refreshed = chief.waitForResponse(r => r.request().method() === 'GET' && r.url().endsWith('/employees/MOCK003'));
      await chief.getByRole('button', {name:'保存管理权限'}).click();
      expect((await saved).status()).toBe(200);
      expect((await refreshed).status()).toBe(200);
      await expect(chief.locator('#personDetails')).toBeVisible();
    }
    await saveRole();
    const manager = await workbench('MOCK003', '/admin');
    await expect(manager.locator('#operatorScope')).toContainText('普通管理员');
    await expect(manager.getByRole('button', {name:'模型目录'})).not.toBeVisible();
    await expect(manager.getByRole('button', {name:'工具与技能'})).toBeVisible();
    for (const dept of ['CP','DF','EPI','ET','PH','TF']) await chief.getByLabel(dept, {exact:true}).uncheck();
    await saveRole();
    await manager.reload();
    await expect(manager.locator('#operatorScope')).toContainText('管辖部门 WET');
    await lookup(manager, 'MOCK006');
    await expect(manager.locator('#manageRole')).not.toBeVisible();
    await manager.getByRole('button', {name:'授予支援'}).click();
    await expect(manager.getByRole('button', {name:'撤销 WET 支援'})).toBeVisible();
    const staff = await workbench('MOCK006', '/');
    await staff.getByRole('button', {name:'周宁（MOCK006）'}).click();
    await expect(staff.locator('#permissionName')).toHaveText('周宁');
    await expect(staff.locator('#permissionId')).toHaveText('工号 MOCK006');
    await expect(staff.locator('#permissionHome')).toHaveText('ET');
    await expect(staff.locator('#permissionRole')).toHaveText('工程师');
    await expect(staff.locator('#permissionManagement')).toBeHidden();
    const wet = staff.locator('#permissionSupport li').filter({hasText:'WET'});
    await expect(wet.locator('[data-grant-status]')).toHaveText('生效中');
    await expect(staff.locator('#employeeRights')).toContainText('无截止日期');
    await expect(staff.locator('#myAdminLink')).not.toBeVisible();
    await manager.getByRole('button', {name:'撤销 WET 支援'}).click();
    await expect(manager.locator('#personGrants')).toContainText('WET · 已撤销');
    await staff.getByRole('button', {name:'关闭', exact:true}).click();
    await staff.getByRole('button', {name:'周宁（MOCK006）'}).click();
    await expect(wet).toHaveCount(0);
    await expect(staff.locator('#permissionHistory li').filter({hasText:'WET'}).locator('[data-grant-status]').first()).toHaveText('已撤销');
    await chief.getByLabel('WET', {exact:true}).uncheck();
    await saveRole();
    await manager.getByRole('button', {name:'授予支援'}).click();
    await expect(manager.locator('#peopleNotice')).toContainText('管辖范围以外');
    await manager.reload();
    await expect(manager.locator('#operatorScope')).toContainText('管辖部门 无');
    await expect(manager.getByRole('button', {name:'查询人员'})).not.toBeVisible();
  } finally {
    await Promise.allSettled(contexts.map(context => context.close()));
  }
});

test('account badge opens a responsive permission card and clears stale rights on a refresh error', async ({page, employeeServer}) => {
  await p4Login(page.context(), employeeServer, 'MOCK001');
  await page.goto(employeeServer.url);
  const account = page.getByRole('button', {name:'林知远（MOCK001）', exact:true});
  const card = page.getByRole('dialog', {name:'部门与权限'});
  await expect(account).toBeEnabled();
  for (const size of [{width:1440, height:900}, {width:320, height:420}]) {
    await page.setViewportSize(size);
    await account.focus();
    await account.press('Enter');
    await expect(card.locator('#permissionRole')).toHaveText('超级管理员');
    await expect(card.locator('#permissionHome')).toHaveText('EPI');
    await expect(card.locator('#permissionDepartments span')).toHaveText(['CP', 'DF', 'EPI', 'ET', 'PH', 'TF', 'WET']);
    await expect(card.getByRole('link', {name:'进入管理后台'})).toBeVisible();
    const box = await card.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(size.width);
    expect(box.y + box.height).toBeLessThanOrEqual(size.height);
    const body = card.locator('.permissions-body');
    expect(await body.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (size.width === 320) {
      const heading = await card.locator('.dialog-heading').boundingBox();
      expect(await body.evaluate(el => { el.scrollTop = el.scrollHeight; return el.scrollTop; })).toBeGreaterThan(0);
      expect(await card.locator('.dialog-heading').boundingBox()).toEqual(heading);
    }
    await card.press('Escape');
    await expect(card).toBeHidden();
    await expect(account).toBeFocused();
  }
  await account.click();
  await expect(card.locator('#permissionRole')).toBeVisible();
  await page.route('**/api/auth/permissions', route => route.fulfill({status:503, json:{detail:'权限查询暂不可用'}}));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(card.getByRole('status')).toHaveText('权限查询暂不可用');
  await expect(card.locator('#employeeRights')).toBeEmpty();
  await expect(card.locator('#myAdminLink')).toBeHidden();
});

test('company-wide platform administrator nomination and removal work from the people page', async ({page, browser, employeeServer}) => {
  const {url, password} = employeeServer;
  await p4Login(page.context(), employeeServer, 'MOCK001');
  await page.goto(url + '/admin');
  const lookup = page.getByLabel('员工工号');
  await lookup.fill('MOCK014');
  await page.getByRole('button', {name:'查询人员'}).click();
  await expect(page.locator('#personIdentity')).toContainText('主部门 MFG');
  await expect(page.locator('#grantSupport')).toBeHidden();
  await expect(page.locator('#personRole option[value=admin]')).toHaveJSProperty('disabled', true);

  async function assign(role) {
    await page.getByLabel('平台角色').selectOption(role);
    const saved = page.waitForResponse(r => r.request().method() === 'PUT' &&
      r.url() === url + '/api/admin/employees/MOCK014/role');
    await page.getByRole('button', {name:'保存管理权限'}).click();
    expect((await saved).status()).toBe(200);
    await expect(page.locator('#personDetails')).toBeVisible();
    await expect(page.getByLabel('平台角色')).toHaveValue(role);
  }
  const context = await browser.newContext();
  try {
    await assign('super_admin');
    const owner = await context.newPage();
    await owner.goto(url + '/login');
    await submit(owner, 'MOCK014', password);
    await expect(owner.locator('#employeeIdentity')).toHaveText('小满（MOCK014）');
    await owner.goto(url + '/admin');
    await expect(owner.locator('#operatorScope')).toContainText('超级管理员');
    await expect(owner.getByRole('button', {name:'模型目录'})).toBeVisible();
    await owner.getByLabel('员工工号').fill('MOCK018');
    await owner.getByRole('button', {name:'查询人员'}).click();
    await expect(owner.locator('#personIdentity')).toContainText('主部门 IT');
    await assign('engineer');
    const denied = await context.request.get(url + '/api/auth/permissions');
    expect(denied.status()).toBe(403);
    expect((await denied.json()).error_code).toBe('EMPLOYEE_DEPARTMENT_CLOSED');
    await owner.goto(url + '/admin');
    await expect(owner).toHaveURL(url + '/login');
    await submit(owner, 'MOCK014', password);
    await expect(owner.getByRole('alert')).toHaveText('该主部门尚未开放值班工作台');
  } finally {
    await context.close();
    await page.request.put(url + '/api/admin/employees/MOCK014/role',
      {headers:{Origin:url}, data:{role:'engineer'}});
  }
});

async function submit(page, employee, password) {
  await page.getByLabel('账号或工号', {exact: true}).fill(employee);
  await page.locator('#employeePassword').fill(password);
  await page.getByRole('button', {name: '登录', exact: true}).click();
}

for (const [department, pe, ee] of [
  ['EPI', 'MOCK001', 'MOCK002'], ['PH', 'MOCK003', 'MOCK004'], ['ET', 'MOCK005', 'MOCK006'],
  ['TF', 'MOCK007', 'MOCK008'], ['DF', 'MOCK009', 'MOCK010'], ['WET', 'MOCK011', 'MOCK012'],
  ['CP', 'MOCK015', 'MOCK016'],
]) {
  test(department + ' PE and EE reach their own workbench and can sign out', async ({page, employeeServer}) => {
    const {url, password} = employeeServer;
    await page.goto(url + '/');
    const external = [];
    page.on('request', req => { if (new URL(req.url()).origin !== url) external.push(req.url()); });
    for (const employee of [pe, ee]) {
      await expect(page).toHaveURL(url + '/login');
      await submit(page, employee, password);
      await expect(page.locator('#employeeIdentity')).toHaveText(new RegExp('^.+（' + employee + '）$'));
      await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
      expect(await (await page.request.get(url + '/api/auth/me')).json()).toEqual({id_no: employee, main_department: department});
      await page.reload();
      await expect(page.locator('#employeeIdentity')).toContainText(employee);
      await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
      await page.getByRole('button', {name: '退出登录'}).click();
      await expect(page).toHaveURL(url + '/login');
      expect((await page.request.get(url + '/api/reports/directory')).status()).toBe(401);
    }
    expect(external).toEqual([]);
  });
}

test('sign-in errors stay on the form; mobile preserves the leading zero and clears prior drafts', async ({page, employeeServer}) => {
  const {url, password} = employeeServer;
  await page.setViewportSize({width: 375, height: 760});
  await page.goto(url + '/');
  await page.evaluate(() => localStorage.setItem('fabInsightChatDraft', 'previous-owner-draft'));
  await page.getByRole('button', {name:'显示密码'}).click();
  await expect(page.locator('#employeePassword')).toHaveAttribute('type', 'text');
  await page.getByRole('button', {name:'隐藏密码'}).click();
  await submit(page, 'MOCK006', 'incorrect');
  await expect(page.getByRole('alert')).toHaveText('工号或密码不正确');
  await submit(page, 'MOCK014', password);
  await expect(page.getByRole('alert')).toHaveText('该主部门尚未开放值班工作台');
  await expect(page).toHaveURL(url + '/login');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await submit(page, '000042', password);
  await expect(page.locator('#employeeIdentity')).toHaveText('黎安（000042）');
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  await expect(page.locator('#chatInput')).toHaveValue('');
  await page.getByRole('button', {name:'退出登录'}).click();
  await expect(page).toHaveURL(url + '/login');
});

test('active sign-out clears another workbench and admin tab before a different employee signs in', async ({page, context, employeeServer}) => {
  const {url, password} = employeeServer;
  await page.goto(url + '/');
  await submit(page, 'MOCK001', password);
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  await page.locator('#chatInput').fill('MOCK001 only draft');
  const previousSession = await page.evaluate(() => localStorage.getItem('fabInsightSessionId'));
  const imageUpload = page.waitForResponse(response => response.url() === url + '/api/chat/attachments' && response.request().method() === 'POST');
  await page.locator('#chatImageFiles').setInputFiles({
    name: 'mock001-handoff.png',
    mimeType: 'image/png',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGMUVDJmYGBgYgADAATQAGoNqSJLAAAAAElFTkSuQmCC', 'base64'),
  });
  const attachment = await (await imageUpload).json();
  await expect(page.locator('#chatImages img')).toHaveCount(1);
  const admin = await context.newPage();
  await admin.goto(url + '/admin');
  await expect(admin.locator('#adminWorkspace')).toBeVisible();
  await admin.getByRole('button', {name: '退出管理端'}).click();
  await expect(page).toHaveURL(url + '/login');
  await expect(admin).toHaveURL(url + '/login');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('fabInsightSessionId'))).toBeNull();
  await submit(page, 'MOCK002', password);
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  await expect(page.locator('#employeeIdentity')).toContainText('MOCK002');
  await expect(page.locator('#chatInput')).toHaveValue('');
  await expect(page.locator('#chatImages img')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => localStorage.getItem('fabInsightChatDraft'))).toBeNull();
  expect(await page.evaluate(() => localStorage.getItem('fabInsightSessionId'))).not.toBe(previousSession);
  expect((await page.request.get(url + '/api/chat/attachments/' + attachment.id)).status()).toBe(404);
});

const dutyTest = test.extend({dutyFixture:[true, {scope:'worker'}]});
dutyTest.describe('Local mock employees and independent duty view', () => {

  async function openShift(page, server, employee, home, role, day, at) {
    const {url, password} = server;
    await page.goto(url + '/');
    const accepted = page.waitForResponse(r => r.url() === url + '/api/auth/login');
    await submit(page, employee, password);
    expect((await accepted).status()).toBe(200);
    await expect(page.locator('html')).toHaveAttribute('data-app-ready','true');
    const identity = await (await page.request.get(url + '/api/auth/permissions')).json();
    expect(identity).toMatchObject({id_no:employee, main_department:home, duty_roles:[role], display_name:expect.any(String)});
    await expect(page.locator('#employeeIdentity')).toHaveText(identity.display_name + '（' + employee + '）');
    await page.locator('#myPermissions').click();
    await expect(page.locator('#permissionHome')).toHaveText(home);
    await expect(page.locator('#permissionDuty')).toHaveText(role);
    await expect(page.locator('#permissionRole')).toHaveText('工程师');
    await page.locator('#employeePermissions [aria-label="关闭"]').click();
    await page.getByRole('button', {name:'开班检查'}).click();
    await expect(page.locator('#dutyChecklistRole option')).toHaveText([role]);
    await page.locator('#dutyChecklistDate').fill(day);
    await page.locator('#dutyChecklistShift').selectOption('night');
    await page.locator('#dutyReplayAt').fill(day + 'T' + at);
    const response = page.waitForResponse(r => r.url().includes('/api/reports/duty-checklist?'));
    await page.getByRole('button', {name:'查看班次'}).click();
    const result = await (await response).json();
    expect(result.available_roles).toEqual([role]);
    for (const item of result.checks) expect(item.reference.endsWith('/' + home)).toBe(true);
    await expect(page.locator('#dutyChecklistStatus')).toContainText(day);
    return result.checks;
  }

  dutyTest('PH PE sees only PH, loses old details in the same session, distinguishes source failure', async ({page, employeeServer}) => {
    const {url, duty} = employeeServer;
    const checks = await openShift(page, employeeServer, 'MOCK003', 'PH', 'PE', '2026-12-11', '22:00');
    const ref = checks.find(item => item.id === 'lots').reference;
    const get = reference => page.request.get(url + '/api/reports/duty-check', {params:{reference}});
    const held = 'GN-261211-04';
    const item = page.locator('.duty-checklist-item').filter({hasText:'暂挂 / 重点 Lot'});
    await item.locator('summary').click();
    await expect(item).toContainText(held);
    const tab = page.waitForEvent('popup');
    await item.getByRole('link', {name:'打开对应报表'}).click();
    const detail = await tab;
    await expect(detail.locator('#records')).toContainText(held);
    await item.locator('summary').click();
    await expect(item.locator('[data-duty-detail]')).toBeEmpty();
    expect((await page.request.get(url + '/api/reports/duty-checklist?role=EE')).status()).toBe(403);
    for (const denied of [ref.replace('/PH','/ET'), ref.replace('PE/', 'EE/')]) {
      const response = await get(denied);
      expect(response.status()).toBe(403);
      expect(await response.text()).not.toContain(held);
    }
    const changeFixture = sql => execFileSync('python', ['-I','-c',
      'import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute(sys.argv[2]); db.commit(); db.close()', duty, sql]);
    changeFixture("DELETE FROM jobs WHERE ID_NO='MOCK003' AND DEPARTMENT='PH'");
    try {
      const old = await get(ref);
      expect(old.status()).toBe(403);
      expect((await old.json()).error_code).toBe('DUTY_ROLE_UNASSIGNED');
      await detail.reload();
      await expect(detail.locator('#summary')).toContainText('没有查看');
      await expect(detail.locator('#records')).not.toContainText(held);
      await item.locator('summary').click();
      await expect(item).toContainText('尚未分配');
      await expect(item).not.toContainText(held);
      await expect(item.locator('[data-check-assistant]')).toHaveCount(0);
      await page.getByRole('button', {name:'查看班次'}).click();
      await expect(page.locator('#dutyChecklistStatus')).toContainText('尚未分配');
      await expect(page.locator('#dutyChecklistItems')).toBeEmpty();
      changeFixture('DROP VIEW DUTY_ROLES');
      try {
        const failure = await get(ref);
        expect(failure.status()).toBe(503);
        expect((await failure.json()).error_code).toBe('DUTY_ROLE_UNAVAILABLE');
        await page.getByRole('button', {name:'查看班次'}).click();
        await expect(page.locator('#dutyChecklistStatus')).toContainText('岗位查询暂不可用');
        await page.locator('#myPermissions').click();
        await expect(page.locator('#permissionDuty')).toHaveText('岗位查询暂不可用');
        await expect(page.locator('#permissionHome')).toHaveText('PH');
      } finally { changeFixture('CREATE VIEW DUTY_ROLES AS SELECT * FROM jobs'); }
    } finally { changeFixture("INSERT INTO jobs VALUES ('MOCK003','PH','PE')"); }
    expect((await (await get(ref)).json()).records[0].object).toBe(held);
  });

  dutyTest('TF EE sees the equipment work order, no PE or PH access', async ({page, employeeServer}) => {
    const checks = await openShift(page, employeeServer, 'MOCK008', 'TF', 'EE', '2026-11-14', '20:08');
    const item = page.locator('.duty-checklist-item').filter({hasText:'设备处置记录'});
    await item.locator('summary').click();
    await expect(item).toContainText('EE-CVD02-261114-WO');
    const ref = checks.find(row => row.id === 'equipment').reference;
    const url = employeeServer.url;
    expect((await page.request.get(url + '/api/reports/duty-checklist?role=PE')).status()).toBe(403);
    const other = await page.request.get(url + '/api/reports/duty-check', {params:{reference:ref.replace('/TF','/PH')}});
    expect(other.status()).toBe(403);
    expect(await other.text()).not.toContain('EE-CVD02-261114-WO');
  });
});
