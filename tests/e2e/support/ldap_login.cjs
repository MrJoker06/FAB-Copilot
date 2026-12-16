// Run only with scripts.ldap_test's disposable directory and loopback instance.
const { chromium, expect } = require('@playwright/test');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

async function check() {
  const [folder, port, scenario = 'normal'] = process.argv.slice(2);
  assert.match(port, /^\d+$/);
  const base = 'http://127.0.0.1:' + port;
  const accounts = JSON.parse(readFileSync(path.join(folder, 'directory', 'accounts.json'), 'utf8'));
  assert.equal(new Set(Object.values(accounts)).size, 5);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport:{width:1440,height:920}});
    page.setDefaultTimeout(15000);
    await page.route('**/*', r => new URL(r.request().url()).origin === base ? r.continue() : r.abort());
    await page.goto(base + '/');
    await expect(page).toHaveURL(base + '/login');
    await expect(page.locator('body')).toContainText('本机 LDAPS');
    const submit = async (name, password, status) => {
      await page.locator('#employeeNumber').fill(name);
      await page.locator('#employeePassword').fill(password);
      const login = page.waitForResponse(r => r.url() === base + '/api/auth/login');
      await page.locator('#employeeLoginForm [type=submit]').click();
      const response = await login;
      assert.equal(response.status(), status);
      if (status !== 200) {
        assert.equal((await page.request.get(base + '/api/auth/me')).status(), 401);
        return;
      }
      await expect(page.locator('html')).toHaveAttribute('data-app-ready','true',{timeout:30000});
      return (await page.request.get(base + '/api/auth/permissions')).json();
    };
    if (scenario === 'offline') {
      await submit('ph.pe', accounts['ph.pe'], 503);
      console.log('PASS offline directory 503, no session');
      return;
    }
    await submit('ph.pe', accounts['ph.ee'], 401);
    console.log('PASS other user password rejected');
    let phReference;
    for (const [name, number, home, job] of [['ph.pe','000042','PH','PE'],['ph.ee','000043','PH','EE'],['et.pe','000044','ET','PE']]) {
      const result = await submit(name, accounts[name], 200);
      assert.equal(result.id_no, number);
      assert.equal(result.main_department, home);
      assert.equal(result.display_name, 'Mock ' + home + ' ' + job);
      await expect(page.locator('#employeeIdentity')).toHaveText(result.display_name + '（' + number + '）', {timeout:15000});
      await page.locator('#myPermissions').click();
      await expect(page.locator('#permissionHome')).toHaveText(home);
      await expect(page.locator('#permissionDuty')).toHaveText(job);
      assert.equal((await page.request.get(base + '/api/admin/employees/' + number)).status(), 403);
      if (name === 'ph.pe') await page.screenshot({path:path.join(folder,'..','ldap-permissions-' + process.platform + '.png')});
      console.log('PASS', name, number, home, job, 'engineer, admin denied');
      await page.locator('#employeePermissions [aria-label="关闭"]').click();
      await page.getByRole('button', {name:'开班检查'}).click();
      await expect(page.locator('#dutyChecklistRole option')).toHaveText([job]);
      const query = base + '/api/reports/duty-checklist?role=';
      const list = await page.request.get(query + job);
      assert.equal(list.status(), 200, 'checklist: ' + list.status());
      const {checks, available_roles} = await list.json();
      assert.deepEqual(available_roles, [job]);
      assert.ok(checks.length && checks.every(item => item.reference.endsWith('/' + home)));
      const detail = base + '/api/reports/duty-check?reference=';
      if (!phReference) phReference = checks[0].reference;
      assert.equal((await page.request.get(detail + encodeURIComponent(checks[0].reference))).status(), 200);
      if (name !== 'ph.pe') assert.equal((await page.request.get(detail + encodeURIComponent(phReference))).status(), 403);
      assert.equal((await page.request.get(query + (job === 'PE' ? 'EE' : 'PE'))).status(), 403);
      console.log('PASS checklist and scoped detail', home, job);
      await page.locator('#employeeLogout').click({timeout:4000});
      await expect(page).toHaveURL(base + '/login');
      assert.equal((await page.request.get(base + '/api/auth/me')).status(), 401);
    }
    if (scenario === 'roles') {
      const owner = await submit('mfg.super', accounts['mfg.super'], 200);
      assert.equal(owner.management.role, 'super_admin');
      const headers = {Origin:base};
      const target = base + '/api/admin/employees/000045/role';
      const grant = await page.request.put(target, {headers,data:{role:'admin',departments:['WET']}});
      assert.equal(grant.status(),200);
      await page.locator('#employeeLogout').click();
      await expect(page).toHaveURL(base + '/login');
      const manager = await submit('wet.admin', accounts['wet.admin'], 200);
      assert.equal(manager.management.role, 'admin');
      assert.deepEqual(manager.management.departments,['WET']);
      await page.goto(base + '/admin');
      await expect(page.locator('#adminWorkspace')).toBeVisible();
      await expect(page.locator('[data-admin-view="models"]')).toBeHidden();
      assert.equal((await page.request.get(base + '/api/admin/models')).status(),403);
      assert.equal((await page.request.put(target,{headers,data:{role:'super_admin'}})).status(),403);
      const support = base + '/api/admin/employees/000042/support';
      const ends_at = new Date(Date.now() + 3600000).toISOString();
      assert.equal((await page.request.post(support,{headers,data:{department:'ET',ends_at}})).status(),403);
      assert.equal((await page.request.post(support,{headers,data:{department:'WET',ends_at}})).status(),200);
      console.log('PASS role assignment, WET admin scope, ET and platform actions denied');
    }
  } finally {
    await browser.close();
  }
}
check().catch(err => { console.error(err.message.split('Call log:')[0]); process.exitCode = 1; });
