// Disposable, script-free export. Never read the checkout's .env, credentials or databases.
const { chromium, expect } = require('@playwright/test');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const net = require('node:net');
const assert = require('node:assert/strict');
const sleep = n => new Promise(r => setTimeout(r, n));
const isWin = process.platform === 'win32';

async function check(){
  const socket = net.createServer();
  await new Promise(resolve => socket.listen(0,'127.0.0.1',resolve));
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const base = 'http://127.0.0.1:' + port;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(),'fab-quick-'));
  const root = path.join(dir,'a','release');
  fs.mkdirSync(root,{recursive:true});
  const home = path.join(root,'runtime','quick_start','kept-' + port);
  const link = path.join(home,'login-url.txt');
  const browser = await chromium.launch();
  let stage = 'export';
  try {
    for (const name of ['app','knowledge','frontend','display_mock_data','cases','run.py','fab_isolated.py','quick_start.py','quick_start.bat','quick_start.sh']){
      fs.cpSync(name,path.join(root,name),{recursive:true,filter:f=>!f.includes('__pycache__')});
    }
    for (const d of [root,dir]) fs.writeFileSync(path.join(d,'.env'),'FAB_INITIAL_SUPER_ADMIN_ID_NO=OTHER\nFAB_MANUFACTURING_DIRECTORY=off\nFAB_DUTY_CHECKLIST_SOURCE=off\n');
    const page = await browser.newPage({viewport:{width:1440,height:920}});
    page.setDefaultTimeout(16000);
    await page.route('**/*',r=>new URL(r.request().url()).origin === base ? r.continue() : r.abort());
    for(let n=0;n<2;n++){
      stage='launch ' + n;
      const env = {...process.env, FAB_AGENT_DATABASE_PATH:path.join(dir,'sentinel.db'), FAB_EMPLOYEE_LOGIN_MODE:'off',FAB_MODEL_API_KEY:'never-inherit',FAB_SHIFT_BOARD_DEPARTMENTS:'ET'};
      const child = spawn(isWin ? 'cmd.exe' : 'bash', [...(isWin?['/d','/c','quick_start.bat']:['quick_start.sh']),'--port',String(port),'--no-browser','--keep-data'], {cwd:root,env,windowsHide:true,stdio:['ignore','ignore','pipe'],detached:!isWin});
      let failure = '';
      child.stderr.on('data', chunk => { failure = (failure + chunk).slice(-1400); });
      try {
        for (let i=0;i<450&&!fs.existsSync(link)&&child.exitCode===null;i++) await sleep(200);
        assert.ok(fs.existsSync(link), 'No handoff file, exit=' + child.exitCode + ' ' + failure.slice(-280));
        const entry=fs.readFileSync(link,'utf8').trim();
        fs.unlinkSync(link);
        stage='anonymous and old cookie ' + n;
        assert.equal((await page.request.get(base + '/api/auth/me')).status(),401);
        assert.equal((await page.request.get(base + '/admin',{maxRedirects:0})).status(),303);
        const ticket = entry.split('#')[1];
        stage='one time login ' + n;
        await page.goto(entry);
        await expect(page.locator('#employeeIdentity')).toHaveText('小满（MOCK014）',{timeout:15000});
        await expect(page.locator('#boardView')).toBeVisible();
        await expect(page.locator('#boardNew')).toBeEnabled();
        const me = await (await page.request.get(base + '/api/auth/permissions')).json();
        assert.equal(me.management.role,'super_admin');
        assert.equal(me.main_department,'MFG');
        assert.equal((await (await page.request.get(base + '/api/shift-board')).json()).current,'PH');
        const retry=await page.request.post(base + '/api/auth/login',{headers:{Origin:base},data:{id_no:'MOCK014',password:ticket}});
        assert.equal(retry.status(),401);
        stage='PH message ' + n;
        if (!n) {
          await page.locator('#boardNew').click();
          await page.locator('#boardDialog [name=title]').fill('PH 合成验收');
          await page.locator('#boardDialog [name=body]').fill('检查交接班留言保留。');
          const saved = page.waitForResponse(r => r.request().method()==='POST' && r.url().endsWith('/api/shift-board/PH/messages'));
          await page.locator('#boardDialog button[type=submit]').click();
          assert.equal((await saved).status(),200);
          await expect(page.locator('#boardAction')).toBeVisible();
          await page.locator('#boardClose').click();
        }
        await expect(page.locator('#boardList')).toContainText('PH 合成验收',{timeout:10000});
        await page.screenshot({path:'runtime/quality/preview-board-'+process.platform+'.png'});
        stage='employee card ' + n;
        await page.locator('#myPermissions').click();
        await expect(page.locator('#permissionHome')).toHaveText('MFG');
        await expect(page.locator('#permissionRole')).toContainText('超级管理员');
        await page.locator('#employeePermissions [aria-label="关闭"]').click();
        stage='duty ' + n;
        await page.getByRole('button',{name:'开班检查'}).click();
        await expect(page.locator('#dutyChecklistRole option')).toHaveText(['PE','EE']);
        await expect(page.locator('.duty-checklist-item').first()).toBeVisible();
        stage='admin ' + n;
        await page.goto(base+'/admin');
        await page.locator('[data-admin-view="people"]').click();
        await expect(page.locator('#operatorScope')).toContainText('超级管理员');
        await page.locator('#lookupId').fill('MOCK003');
        await page.locator('#employeeSearch button').click();
        await expect(page.locator('#peopleView')).toContainText('MOCK003');
        assert.ok(!fs.existsSync(path.join(dir,'sentinel.db')));
        console.log('PASS', n?'retained, old cookie rejected':'first launch', 'PH board / MFG / super / PE+EE / people');
        await page.goto('about:blank');
      } finally {
        if (child.exitCode===null){
          if(isWin) spawnSync('taskkill',['/t','/f','/pid',String(child.pid)],{windowsHide:true,stdio:'ignore'});
          else process.kill(-child.pid,'SIGINT');
          for(let i=0;i<100&&child.exitCode===null&&child.signalCode===null;i++)await sleep(100);
        }
      }
    }
  } catch(e){
    console.error('FAIL at',stage, e.name, (e.message||'').split('Call log:')[0].replace(/#[\w-]{25,}/g,'#…').slice(0,400));
    process.exitCode=1;
  } finally {
    await browser.close();
    fs.rmSync(dir,{recursive:true,force:true,maxRetries:4});
  }
}
check().catch(()=>{console.error('Preview acceptance failed');process.exitCode=1;});
