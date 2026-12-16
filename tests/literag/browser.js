// Run with Node, Playwright and the chosen Python. No production app, data or credentials.
const { chromium, expect } = require('@playwright/test');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { randomUUID } = require('node:crypto');
const { createInterface } = require('node:readline');
const { mkdtemp, rm, writeFile, mkdir, unlink } = require('node:fs/promises');
const { tmpdir } = require('node:os');
const path = require('node:path');

async function check(browser, url, origins, password, knowledgePassword) {
  const failures = [];
  const open = async (employee, viewport = {width:1440,height:900}) => {
    const page = await browser.newPage({viewport,locale:'zh-CN'});
    page.on('pageerror', err => failures.push(err.message.slice(0,120)));
    await page.goto(url + '/login');
    await page.fill('#employeeNumber',employee);
    await page.fill('#employeePassword',password);
    await page.click('#employeeLoginForm button[type=submit]');
    await page.waitForSelector('html[data-app-ready=true]');
    return page;
  };
  const manager = await open('MOCK001');
  await manager.goto(url+'/admin');
  await manager.click('[data-admin-view=documents]');
  await manager.click('#portalSettings summary');
  await manager.fill('#portalForm input[name=url]', 'https://unapproved.invalid/rag');
  await manager.check('#portalForm input[name=enabled]');
  for (const d of ['PH','ET']) await manager.check('#portalDepartments [value='+d+']');
  await manager.click('#portalForm button[type=submit]');
  await expect(manager.locator('#portalNotice')).toBeVisible();
  async function setPortal(origin) {
    await manager.fill('#portalForm input[name=url]',origin+'/');
    const saved = manager.waitForResponse(r=>r.url().endsWith('/api/admin/knowledge-portal') && r.request().method()==='PUT');
    await manager.click('#portalForm button[type=submit]');
    expect((await saved).status()).toBe(200);
    await expect(manager.locator('#portalSummary')).toHaveText('已启用');
    await expect(manager.locator('#portalNotice')).toBeHidden();
  }
  await setPortal(origins[0]);
  const other = await open('MOCK007');
  await other.click('[data-view=procedures]');
  await expect(other.locator('#localDocuments')).toBeVisible();
  await expect(other.locator('#portalFrame iframe')).toHaveCount(0);
  expect(await (await other.request.get(url+'/api/knowledge/portal')).json()).toEqual({enabled:false});
  for (const [id,width,target,hidden] of [['MOCK003',1440,'KB-101','KB-102'],['MOCK005',390,'KB-102','KB-101']]) {
    const page = await open(id,{width,height:900});
    await page.click('[data-view=procedures]');
    const frame = page.frameLocator('#portalFrame iframe');
    await frame.locator('[name=employee]').fill(id);
    await frame.locator('[name=password]').fill(knowledgePassword);
    await frame.locator('#login button').click();
    await frame.locator('input[type=search]').fill('对准复核');
    await frame.locator('#search button').click();
    await expect(frame.locator('#results')).toContainText(target);
    await expect(frame.locator('#results')).not.toContainText(hidden);
    await frame.locator('summary').first().click();
    await expect(frame.locator('details p').first()).toContainText(id === 'MOCK003' ? '量测时间' : '转入时间');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.DK_CAPTURE) {
      await mkdir(process.env.DK_CAPTURE,{recursive:true});
      await page.screenshot({path:path.join(process.env.DK_CAPTURE, 'knowledge-'+width+'.png')});
    }
    await page.click('#toggleLocalDocuments');
    await expect(page.locator('#portalFrame iframe')).toHaveCount(0);
    await expect(page.locator('#openSharedUpload')).toBeVisible();
    await page.click('#toggleLocalDocuments');
    await expect(frame.locator('#login')).toBeVisible();
    await page.click('[data-view=reports]');
    await expect(page.locator('#portalFrame iframe')).toHaveCount(0);
    await page.goBack();
    await expect(frame.locator('#login')).toBeVisible();
    await page.click('[data-view=board]');
    await page.click('#boardNew');
    await page.selectOption('#boardPost [name=kind]', 'handover');
    await page.fill('#boardPost [name=title]', 'EXP-07 对准复核');
    await page.fill('#boardPost [name=body]', '夜班已核对设备记录，等待复测。');
    await page.fill('#boardPost [name=observed]', '2025-10-08T01:30');
    await page.fill('#boardPost [name=next_step]', '早班复测，记录结果。');
    await page.click('#boardPost button[type=submit]');
    await expect(page.locator('#boardHistory')).toContainText(id);
    await page.selectOption('#boardAction select','take');
    await page.click('#boardAction button[type=submit]');
    await expect(page.locator('#boardHistory')).toContainText('接手');
    await page.click('#boardClose');
    await expect(page.locator('.board-row')).toContainText('跟进中');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if(process.env.DK_CAPTURE) await page.screenshot({path:path.join(process.env.DK_CAPTURE,'board-'+width+'.png')});
    await page.click('[data-view=checklist]');
    await expect(page.locator('#boardHighlights')).toContainText('EXP-07');
    await page.click('#boardHighlights [data-id]');
    await expect(page.locator('#boardHistory')).toContainText('接手');
    await page.click('#boardClose');
    await page.close();
  }
  const visual = await open('MOCK004');
  const picture = async (color, operation) => visual.evaluate(async ({color,operation})=>{
    const canvas = document.createElement('canvas');
    canvas.width=24; canvas.height=24;
    const g = canvas.getContext('2d'); g.fillStyle=color; g.fillRect(0,0,24,24);
    const blob = await new Promise(resolve=>canvas.toBlob(resolve));
    const transfer = new DataTransfer();
    transfer.items.add(new File([blob], 'square.png', {type:'image/png'}));
    if (operation === 'pick') {
      const input = document.querySelector('#chatImageFiles');
      input.files=transfer.files; input.dispatchEvent(new Event('change'));
    } else {
      document.querySelector('#chatInput').dispatchEvent(operation === 'paste'
        ? new ClipboardEvent('paste',{clipboardData:transfer})
        : new DragEvent('drop',{dataTransfer:transfer}));
    }
  },{operation,color});
  await picture('blue','drop');
  await expect(visual.locator('#chatImages img')).toHaveCount(1);
  await visual.click('#chatImages button');
  await picture('red','paste');
  await expect(visual.locator('#chatImages img')).toHaveCount(1);
  await picture('blue','pick');
  await expect(visual.locator('#chatImages img')).toHaveCount(2);
  await visual.fill('#chatInput','图中主要颜色分别是什么？');
  await visual.click('#sendButton');
  await expect(visual.locator('#chatMessages')).toContainText('图片颜色为红色、蓝色',{timeout:15000});
  await expect(visual.locator('[data-reuse-image]')).toHaveCount(2);
  await visual.reload();
  await visual.waitForSelector('html[data-app-ready=true]');
  await visual.locator('[data-reuse-image]').last().click();
  await expect(visual.locator('#chatImages img')).toHaveCount(1);
  await visual.fill('#chatInput','单独看这一张是什么颜色？');
  await visual.click('#sendButton');
  await expect(visual.locator('#chatMessages')).toContainText('图片颜色为蓝色',{timeout:15000});
  await visual.setViewportSize({width:390,height:840});
  expect(await visual.evaluate(()=>document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await visual.close();
  for (const name of ['list_shift_messages','get_shift_message']) {
    const grant = await manager.request.put(url+'/api/admin/capabilities/tool/'+name, {
      headers:{Origin:url}, data:{enabled:true,access:{owner:'PH',readers:[]}}});
    expect(grant.status()).toBe(200);
  }
  const lookup=await open('MOCK004');
  await lookup.fill('#chatInput','上一班有哪些待跟进留言？');
  await lookup.press('#chatInput','Enter');
  await expect(lookup.locator('#chatMessages')).toContainText('EXP-07',{timeout:15000});
  await expect(lookup.locator('#boardBadge')).toHaveText('1');
  await lookup.close();
  const chat = await open('MOCK003');
  await chat.fill('#chatInput', '查一下光刻对准复核的 SOP 和历史案例');
  await chat.press('#chatInput', 'Enter');
  const cite = chat.locator('.citation-link[data-reference="KB-101"]').first();
  await expect(cite).toBeVisible({timeout:15000});
  await cite.click();
  await expect(chat.locator('.source-preview')).toContainText('量测时间和复核人');
  await expect(chat.locator('[data-reference="KB-102"]')).toHaveCount(0);
  await chat.close();
  await setPortal(origins[1]);
  const page = await open('MOCK003');
  await page.click('[data-view=procedures]');
  await expect(page.locator('#portalOpen')).toHaveAttribute('href',origins[1]+'/');
  await page.evaluate(() => window.postMessage({type:'fab.knowledge.ready',version:1},location.origin));
  await expect(page.locator('#portalStatus')).toContainText('独立打开',{timeout:12000});
  const nextTab = page.waitForEvent('popup');
  await page.click('#portalOpen');
  const popup = await nextTab;
  await expect(popup.locator('#login')).toBeVisible();
  expect(failures).toEqual([]);
  console.log('PASS board, checklist, chat and unread, image paste/drop/picker, follow-up, references, admin, portal, role isolation, two identities, 1440/390, back, frame refusal, independent page');
}

async function restartCheck(browser, url, password) {
  const page = await browser.newPage();
  await page.goto(url+'/login');
  await page.fill('#employeeNumber','MOCK004');
  await page.fill('#employeePassword',password);
  await page.click('#employeeLoginForm button[type=submit]');
  await page.waitForSelector('html[data-app-ready=true]');
  await page.click('[data-view=board]');
  await expect(page.locator('.board-row')).toHaveCount(1);
  await expect(page.locator('#boardBadge')).toHaveText('1');
  for (const width of [701,980,1280]) {
    await page.setViewportSize({width,height:720});
    await expect(page.locator('#boardNav > span').last()).toBeHidden();
    const box = await page.locator('#boardBadge').boundingBox();
    const nav = await page.locator('#boardNav').boundingBox();
    expect(box.y).toBeGreaterThanOrEqual(nav.y);
    expect(box.y + box.height).toBeLessThanOrEqual(nav.y + nav.height);
    await page.locator('[data-view=checklist]').click({trial:true,timeout:3000});
  }
  await expect(page.locator('.board-row')).toContainText('EXP-07');
  await expect(page.locator('.board-row')).toContainText('跟进中');
  await page.click('[data-view=checklist]');
  await expect(page.locator('#boardHighlights')).toContainText('EXP-07');
  const history = await (await page.request.get(url+'/api/sessions')).json();
  let seen = false;
  for (const session of history) {
    const data = await (await page.request.get(url+'/api/sessions/'+session.session_id)).json();
    const pair = data.messages.find(m=>m.metadata?.attachment_ids?.length === 2);
    if (!pair) continue;
    const image = await page.request.get(url+'/api/chat/attachments/'+pair.metadata.attachment_ids[0]+'?session_id='+session.session_id);
    expect(image.headers()['content-type']).toBe('image/png');
    expect((await image.body()).length).toBeGreaterThan(30);
    seen = true;
  }
  expect(seen).toBe(true);
  await page.close();
  console.log('PASS independent restart without liteRAG or vision service: login, board, checklist and private images');
}

async function runInstance(root, password, knowledgePassword, mode) {
  const proc = spawn(process.argv[2] || 'python',['-B','-u','tests/e2e/support/employee_server.py',root,'0',mode],{
    windowsHide:true,stdio:['ignore','pipe','inherit'],env:{...process.env,
      FAB_MOCK_EMPLOYEE_PASSWORD:password,LITERAG_TEST_PASSWORD:knowledgePassword}});
  const finished = once(proc,'close');
  const timeout = setTimeout(()=>proc.kill(),120000);
  let browser;
  try {
    let origins;
    for await (const line of createInterface({input:proc.stdout})) {
      if (line.startsWith('portals ')) origins = line.split(' ').slice(1);
      if (!line.startsWith('http://127.0.0.1:')) continue;
      clearTimeout(timeout);
      browser = await chromium.launch();
      if (mode === '--literag') await check(browser,line,origins,password,knowledgePassword);
      else await restartCheck(browser,line,password);
      return;
    }
    throw Error('Isolated server failed to start');
  } finally {
    clearTimeout(timeout);
    await browser?.close();
    await writeFile(path.join(root,'stop'),'');
    await finished;
  }
}

async function main() {
  const root = await mkdtemp(path.join(tmpdir(),'fab-dk-'));
  const password = randomUUID(), knowledgePassword = randomUUID();
  try {
    await runInstance(root,password,knowledgePassword,'--literag');
    await unlink(path.join(root,'stop'));
    await runInstance(root,password,knowledgePassword,'--board-only');
  } finally {
    await rm(root,{recursive:true,force:true,maxRetries:4});
  }
}
main().catch(err=>{ console.error(err); process.exitCode=1; });
