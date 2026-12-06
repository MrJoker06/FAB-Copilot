const { test: base, expect } = require('@playwright/test');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { randomUUID } = require('node:crypto');
const { createInterface } = require('node:readline');
const { mkdtemp, rm, writeFile } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');

// Employee mode changes the authentication policy of the whole app. Give this
// worker its own real server and databases so ordinary demo tests can coexist.
const test = base.extend({
  employeeServer: [async ({}, use) => {
    const password = randomUUID();
    const root = await mkdtemp(path.join(tmpdir(), 'fab-employee-browser-'));
    const server = spawn('python', ['-u', 'tests/e2e/support/employee_server.py', root], {
      windowsHide: true, env: {...process.env, FAB_MOCK_EMPLOYEE_PASSWORD: password},
      stdio: ['ignore', 'pipe', 'inherit'],
    });
    const closed = once(server, 'close');
    try {
      const url = await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error('Employee server startup timed out')), 60_000);
        createInterface({input: server.stdout}).on('line', line => {
          if (/^http:\/\/127\.0\.0\.1:\d+$/.test(line)) { clearTimeout(timeout); resolve(line); }
        });
        server.once('error', error => { clearTimeout(timeout); reject(error); });
        server.once('exit', code => { clearTimeout(timeout); reject(new Error('Employee server exited: ' + code)); });
      });
      await use({url, password});
    } finally {
      await writeFile(path.join(root, 'stop'), '');
      const [code] = await closed;
      await rm(root, {recursive: true, force: true, maxRetries: 4, retryDelay: 100});
      expect(code).toBe(0);
    }
  }, {scope: 'worker', timeout: 90_000}],
});

test.use({trace: 'off'});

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
        await expect(page.getByRole('button', {name:'我的权限'})).toBeDisabled();
      } finally { releaseScript(); }
    }
    return page;
  }
  async function enterAdmin(page) {
    await page.getByRole('button', {name:'我的权限'}).click();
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
    await staff.getByRole('button', {name:'我的权限'}).click();
    await expect(staff.locator('#employeeRights')).toContainText('MOCK006 · 主部门 ET');
    await expect(staff.locator('#employeeRights')).toContainText('WET · 生效中');
    await expect(staff.locator('#employeeRights')).toContainText('无截止日期');
    await expect(staff.locator('#myAdminLink')).not.toBeVisible();
    await manager.getByRole('button', {name:'撤销 WET 支援'}).click();
    await expect(manager.locator('#personGrants')).toContainText('WET · 已撤销');
    await staff.getByRole('button', {name:'关闭', exact:true}).click();
    await staff.getByRole('button', {name:'我的权限'}).click();
    await expect(staff.locator('#employeeRights')).toContainText('WET · 已撤销');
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

async function submit(page, employee, password) {
  await page.getByLabel('工号', {exact: true}).fill(employee);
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
      await expect(page.locator('#employeeIdentity')).toHaveText(employee + ' · 主部门 ' + department);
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
  await expect(page.locator('#employeeIdentity')).toHaveText('000042 · 主部门 PH');
  await expect(page.locator('html')).toHaveAttribute('data-app-ready', 'true');
  await expect(page.locator('#chatInput')).toHaveValue('');
  await page.getByRole('button', {name:'退出登录'}).click();
  await expect(page).toHaveURL(url + '/login');
});
