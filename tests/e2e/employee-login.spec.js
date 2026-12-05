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
