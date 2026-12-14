const { test, expect } = require('@playwright/test');
const { createServer } = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');

test.use({hasTouch:true});

test('a custom deployment reports the last model input and invalidates it on configuration changes', async ({page, context}) => {
  test.setTimeout(160_000);
  const modelId = 'local-context-review';
  const requests = [];
  let reportUsage = true;
  const provider = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = JSON.parse(Buffer.concat(chunks));
    requests.push({url:req.url, body, hasCredential:Boolean(req.headers.authorization || req.headers['x-api-key'])});
    if (req.url === '/api/show') {
      res.setHeader('Content-Type','application/json');
      res.end(JSON.stringify({thinking:{values:['low','medium','high'],default:'high'}}));
      return;
    }
    const probe = (body.tools || []).some(tool => (tool.function?.name || tool.name) === 'compatibility_probe');
    const structured = body.text?.format?.type === 'json_object' || body.format === 'json' ||
      (body.system || '').includes('exactly one valid JSON object');
    const reply = structured ? JSON.stringify({relation:'standalone', resolved_question:'如何交班', topic_anchor:'',
      target_message_ids:[], confidence:1, intent_hint:'general_knowledge'}) : '请提供需要比较的批次。';
    if (req.url === '/api/chat') {
      res.writeHead(200, {'Content-Type':'application/x-ndjson'});
      const msg = probe ? {tool_calls:[{function:{name:'compatibility_probe', arguments:{ok:true}}}]} : {content:reply};
      res.write(JSON.stringify({message:{role:'assistant', ...msg},done:false})+'\n');
      res.end(JSON.stringify({message:{role:'assistant',content:''},done:true,prompt_eval_count:1240,eval_count:17})+'\n');
      return;
    }
    res.writeHead(200, {'Content-Type':'text/event-stream'});
    const data = chunk => res.write('data: ' + JSON.stringify(chunk) + '\n\n');
    if (req.url === '/v1/responses') {
      if (!probe) data({type:'response.output_text.delta', delta:reply});
      const output = probe ? [{type:'function_call', id:'f1', call_id:'c1', name:'compatibility_probe',arguments:'{"ok":true}'}] : [];
      data({type:'response.completed',response:{id:'r',status:'completed',output,usage:{input_tokens:1240,output_tokens:17}}});
      res.end(); return;
    }
    if (req.url === '/v1/messages') {
      data({type:'message_start',message:{id:'m',usage:{input_tokens:1240}}});
      const block = probe ? {type:'tool_use',id:'t1',name:'compatibility_probe',input:{}} : {type:'text',text:''};
      const delta = probe ? {type:'input_json_delta',partial_json:'{"ok":true}'} : {type:'text_delta',text:reply};
      data({type:'content_block_start',index:0,content_block:block});
      data({type:'content_block_delta',index:0,delta});
      data({type:'content_block_stop',index:0});
      data({type:'message_delta',delta:{stop_reason:probe ? 'tool_use' : 'end_turn'},usage:{output_tokens:17}});
      data({type:'message_stop'}); res.end(); return;
    }
    data({choices:[{index:0,delta:{content:'请提供需要比较的批次。'},finish_reason:'stop'}]});
    if (reportUsage) data({choices:[],usage:{prompt_tokens:1240, completion_tokens:17,completion_tokens_details:{reasoning_tokens:5},total_tokens:1257}});
    res.end('data: [DONE]\n\n');
  });
  await new Promise(resolve => provider.listen(0, '127.0.0.1', resolve));
  const screenshots = process.env.FAB_CONTEXT_SCREENSHOTS;
  async function shot(target, name) {
    if (screenshots) {
      await fs.mkdir(screenshots, {recursive:true});
      await target.screenshot({path:path.join(screenshots,name+'.png'), animations:'disabled'});
    }
  }
  try {
    await page.goto('/admin');
    await page.locator('#adminToken').fill('browser-test-admin-token');
    await page.locator('#adminAuthForm button[type=submit]').click();
    await page.locator('[data-admin-view=models]').click();
    await page.locator('#openPublishModel').click();
    await expect(page.locator('#publishNativeReasoning')).toBeHidden();
    await expect(page.locator('#publishAdvanced')).toBeHidden();
    await expect(page.locator('#publishReasoningPreview')).toBeHidden();
    const aligned = await page.evaluate(() => ['#publishProvider','#publishApiFormat'].map(id => {
      const field = document.querySelector(id);
      return [field.previousElementSibling.getBoundingClientRect().top,field.getBoundingClientRect().top,field.offsetHeight];
    }));
    expect(aligned[0]).toEqual(aligned[1]);
    await shot(page,'publish-alignment');
    await page.locator('#publishDisplayName').fill('值班推理实例');
    await page.locator('#publishModelId').fill(modelId);
    await page.locator('#publishProvider').selectOption('openai-compatible');
    await page.locator('#publishProviderModel').fill('plant/example:Q4');
    await page.locator('#publishBaseUrl').fill('http://127.0.0.1:'+provider.address().port+'/v1');
    await page.locator('#publishModelTokens').fill('131072');
    await page.locator('#publishDeploymentTokens').fill('80000');
    await page.locator('#confirmPublishModel').click();
    const row = page.locator('#modelCatalogBody tr').filter({hasText:modelId});
    await row.locator('[data-action=credential]').click();
    await page.locator('#modelCredentialApiKey').fill('local-fixture');
    await page.locator('#modelCredentialForm button[type=submit]').click();
    await expect(page.locator('#modelCredentialDialog')).toBeHidden();
    const chat = await context.newPage();
    await chat.goto('/');
    await expect(chat.locator('html')).toHaveAttribute('data-app-ready', 'true');
    async function selectModel(id) {
      await chat.locator('#modelSettingsButton').click();
      await chat.locator('#modelSelect').selectOption(id);
      await chat.locator('#saveModelSettings').click();
      await expect(chat.locator('#modelDialog')).toBeHidden();
    }
    await selectModel(modelId);
    const reading = chat.locator('#contextReading');
    await expect(reading).toHaveText('等待输入 · 窗口 80k');
    await chat.locator('#chatInput').fill('合成输入'.repeat(1000));
    await expect(reading).toContainText('5.04k / 80k');
    await chat.locator('#chatInput').fill('');
    await expect(reading).toContainText('等待输入');
    const send = async text => {
      await chat.locator('#chatInput').fill(text);
      await chat.locator('#sendButton').click();
      await expect(chat.locator('#sendButton')).toBeEnabled({timeout:20000});
    };
    reportUsage = false;
    const streamRequest = chat.waitForRequest(req => req.url().endsWith('/api/chat/stream'));
    await send('查询这些 lot 的共同点');
    await expect(reading).toHaveText(/^≈ [\d.]+k? \/ 80k$/);
    const demoPopup = chat.locator('#contextPopup');
    await chat.locator('#contextTrigger').hover();
    await expect(demoPopup).toBeVisible();
    const backendReply = await (await streamRequest).response();
    const terminal = (await backendReply.text()).trim().split('\n').map(JSON.parse).find(event => event.type === 'result');
    expect(terminal.result.context_usage).toMatchObject({source:'estimated',output_tokens:null,reasoning_tokens:null});
    expect(terminal.result.context_usage.input_tokens).toBeGreaterThan(0);
    const estimatedInput = (await demoPopup.innerText()).match(/输入 ([\d.]+k?) · 输出/)[1];
    await expect(demoPopup).toContainText(`输入 ${estimatedInput} · 输出 未知 · 推理 未知`);
    await expect(demoPopup.locator('.context-category')).toHaveCount(4);
    await expect(demoPopup).not.toContainText(/发送前粗估|输出预留|余量约|估算 tokens|上次请求 · 估算/);
    if (screenshots) await demoPopup.screenshot({path:path.join(screenshots,'popup-desktop.png')});
    await shot(chat, 'chat-ring-hover-estimated');
    await chat.keyboard.press('Escape');
    reportUsage = true;
    expect(requests.some(r => r.url === '/v1/chat/completions' && r.body.model === 'plant/example:Q4')).toBeTruthy();
    const identity = Object.fromEntries(Object.entries((await streamRequest).headers()).filter(([key]) => key.startsWith('x-')));
    const sync = await chat.request.post('/api/chat', {headers:identity, data:{message:'查询这些 lot 的共同点'}});
    expect(sync.status()).toBe(200);
    expect((await sync.json()).context_usage).toMatchObject({model_id:modelId, input_tokens:1240, source:'reported', effective_tokens:80000});
    await send('查询这些 lot 的共同点');
    await expect(chat.locator('#contextDetail')).toContainText('输入 1.24k · 输出 17');
    await chat.reload();
    await expect(chat.locator('html')).toHaveAttribute('data-app-ready', 'true');
    await expect(chat.locator('#contextDetail')).toContainText('输入 1.24k · 输出 17');
    await chat.locator('[data-view=checklist]').click();
    const check = chat.locator('.duty-checklist-item').first();
    await check.locator('summary').click();
    await check.locator('[data-check-assistant]').click();
    await expect(chat.locator('#chatAttachment')).toBeVisible();
    const ring = chat.locator('#contextTrigger'), tip = chat.locator('#contextPopup');
    await expect(tip).toBeHidden();
    await shot(chat, 'chat-ring-desktop');
    await ring.hover();
    await expect(tip).toBeVisible();
    await expect(tip).toContainText('输入 1.24k · 输出 17 · 推理 5');
    await expect(tip).toContainText('工具定义（');
    // The fixed provider count above verifies report precedence independently of the demo.
    await chat.keyboard.press('Escape');
    await expect(tip).toBeHidden();
    await chat.locator('#sendButton').press('Shift+Tab');
    await expect(ring).toBeFocused();
    await expect(tip).toBeVisible();
    await chat.keyboard.press('Escape');
    await row.locator('[data-action=capabilities]').click();
    await expect(page.locator('#editDeploymentTokens')).toHaveValue('80000');
    await page.locator('#editThinking').check();
    await expect(page.locator('#editThinkingMedium')).toBeVisible();
    await page.locator('#editThinking').uncheck();
    await page.locator('#editApiFormat').selectOption('openai_responses');
    await expect(page.locator('#editThinkingEffort')).toBeHidden();
    await expect(page.locator('#editNativeReasoning')).toBeHidden();
    await expect(page.locator('#editReasoningPreview')).toBeHidden();
    await page.locator('#editThinking').check();
    await page.locator('#editThinkingMedium').check();
    await page.locator('#editReasoningPreview summary').click();
    await page.locator('#editThinkingEffort').selectOption('medium');
    await expect(page.locator('#editNativeReasoning')).toContainText('"effort": "medium"');
    await page.locator('#editThinkingMedium').uncheck();
    await expect(page.locator('#editThinkingEffort option')).toHaveCount(0);
    await page.locator('#editThinking').uncheck();
    await expect(page.locator('#editAdvanced')).toBeHidden();
    await shot(page, 'admin-desktop');
    for (const target of [page,chat]) await target.setViewportSize({width:390, height:844});
    await page.locator('#editDeploymentTokens').scrollIntoViewIfNeeded();
    await shot(page,'admin-narrow');
    await page.locator('#editApiFormat').selectOption('openai_chat');
    if (await chat.locator('#mobileAgentToggle').getAttribute('aria-expanded') === 'false') {
      await chat.locator('#mobileAgentToggle').click();
    }
    await chat.locator('#chatForm').scrollIntoViewIfNeeded();
    await expect(chat.locator('#chatInput')).toBeInViewport();
    await expect(chat.locator('#chatAttachment')).toBeInViewport();
    await expect(chat.locator('#sendButton')).toBeInViewport();
    const bounds = await chat.locator('#chatForm').evaluate(el => {
      const rect = selector => el.querySelector(selector).getBoundingClientRect();
      return [rect('#chatAttachment').bottom <= rect('#chatInput').top,
        rect('#chatInput').bottom <= rect('#chatContextMeter').top, rect('#sendButton').right <= innerWidth, rect('#contextTrigger').right <= rect('#sendButton').left,
        el.scrollWidth <= el.clientWidth + 1];
    });
    expect(bounds).toEqual([true,true,true,true,true]);
    await expect(tip).toBeHidden();
    await shot(chat, 'chat-ring-narrow');
    await ring.tap();
    await expect(tip).toBeVisible();
    const tipBox = await tip.boundingBox();
    expect(tipBox.x).toBeGreaterThanOrEqual(0);
    expect(tipBox.x + tipBox.width).toBeLessThanOrEqual(390);
    if (screenshots) await tip.screenshot({path:path.join(screenshots,'popup-mobile.png')});
    await shot(chat, 'chat-ring-tap');
    await ring.tap();
    await expect(tip).toBeHidden();
    await chat.locator('.chat-attachment-remove').click();
    await page.locator('#editDeploymentTokens').fill('32768');
    await page.locator('#confirmCapabilities').click();
    await expect(reading).toContainText('32.77k');
    reportUsage = false;
    await send('查询这组批次的共同机台');
    await expect(chat.locator('#contextDetail')).toContainText('输出 未知 · 推理 未知');
    await row.locator('[data-action=capabilities]').click();
    await page.locator('#editDeploymentTokens').fill('64');
    await page.locator('#confirmCapabilities').click();
    await expect(reading).toContainText('64');
    await chat.locator('#chatInput').fill('合成'.repeat(40));
    await expect(reading).toContainText('预计需裁剪');
    await chat.locator('#chatInput').fill('');
    const beforeRefusal = requests.length;
    const refused = await chat.request.post('/api/chat', {headers:identity, data:{message:'查询这些 lot 的共同点'}});
    expect(refused.status()).toBe(422);
    expect(await refused.text()).toContain('MODEL_CONTEXT_WINDOW');
    expect(requests.length).toBe(beforeRefusal);
    await row.locator('[data-action=capabilities]').click();
    await page.locator('#editDeploymentTokens').fill('');
    await page.locator('#confirmCapabilities').click();
    await expect(reading).toContainText('窗口未配置');
    await expect(chat.locator('#contextDetail')).not.toContainText('标称上限');
    for (const [format, path] of [['openai_responses','/v1/responses'], ['anthropic_messages','/v1/messages'], ['ollama_chat','/api/chat']]) {
      await row.locator('[data-action=capabilities]').click();
      await page.locator('#editApiFormat').selectOption(format);
      await page.locator('#editDeploymentTokens').fill('80000');
      await page.locator('#confirmCapabilities').click();
      await expect(page.locator('#editCapabilitiesDialog')).toBeHidden();
      if (format === 'ollama_chat') {
        await row.locator('[data-action=credential]').click();
        page.once('dialog', dialog => dialog.accept());
        await page.locator('#clearModelCredential').click();
        await expect(row).toContainText('无需凭据');
      }
      await expect(chat.locator('#contextDetail')).not.toContainText('上次请求 · 服务回报');
      await send('查询这些 lot 的共同点');
      await expect(chat.locator('#contextDetail')).toContainText('输入 1.24k · 输出 17');
      const last = requests.at(-1);
      expect(last.url).toBe(path);
      expect(last.hasCredential).toBe(format !== 'ollama_chat');
      expect(last.body.model).toBe('plant/example:Q4');
      if (format === 'openai_responses') expect(Array.isArray(last.body.input)).toBeTruthy();
      if (format === 'anthropic_messages') expect(last.body.system).toBeTruthy();
      if (format === 'ollama_chat') expect(last.body.options.num_predict).toBeGreaterThan(0);
      const checked = page.waitForResponse(resp => resp.url().endsWith('/compatibility-check') && resp.request().method() === 'POST');
      await row.locator('[data-action=compatibility]').click();
      const probe = await checked;
      expect(probe.status(), await probe.text()).toBe(200);
      const model = await probe.json();
      expect(model.compatibility.checks.map(item => item.name)).toContain('structured_context');
    }
    await row.locator('[data-action=capabilities]').click();
    await page.locator('#editDiscover').click();
    await expect(page.locator('#editReasoningHint')).toHaveText('来自服务声明');
    await page.locator('#editThinkingMedium').uncheck();
    await expect(page.locator('#editThinkingEffort')).toHaveValue('high');
    await page.locator('#editReasoningPreview summary').click();
    const previews = {};
    for (const level of ['low','high']) {
      await page.locator('#editSample').selectOption(level);
      await expect(page.locator('#editNativeReasoning')).toContainText('"think": "'+level+'"');
      previews[level] = JSON.parse(await page.locator('#editNativeReasoning').textContent());
    }
    expect(await page.locator('#editThinkingEffort').inputValue()).toBe('high');
    await page.setViewportSize({width:1440,height:900});
    await shot(page,'registration-engineer-preview');
    await page.locator('#confirmCapabilities').click();
    await expect(page.locator('#editCapabilitiesDialog')).toBeHidden();
    await selectModel(modelId);
    const effort = chat.locator('#thinkingEffort');
    await expect(effort).toHaveValue('high');
    expect(await effort.locator('option').evaluateAll(items=>items.map(x=>x.value))).toEqual(['low','high']);
    for (const level of ['low','high']) {
      await effort.selectOption(level);
      const before = requests.length;
      const posted = chat.waitForRequest(r=>r.url().endsWith('/api/chat/stream'));
      await send('请解释光刻工艺中焦距和曝光量的区别 '+level);
      expect((await posted).postDataJSON().thinking_effort).toBe(level);
      await expect.poll(()=>requests.slice(before).filter(r=>r.url==='/api/chat' && r.body.think===level).length).toBeGreaterThan(0);
      const outbound = requests.slice(before).find(r=>r.body.think===level).body;
      expect({think:outbound.think}).toEqual(previews[level]);
    }
    const forbidden = await chat.request.post('/api/chat',{headers:identity,data:{message:'解释曝光量',thinking_effort:'medium'}});
    expect(forbidden.status()).toBe(400);
    for (const [format, endpoint, expected] of [
      ['openai_chat','/v1/chat/completions',{reasoning_effort:'low'}],
      ['openai_responses','/v1/responses',{reasoning:{effort:'low'}}],
      ['anthropic_messages','/v1/messages',{thinking:{type:'adaptive'},output_config:{effort:'low'}}],
      ['ollama_chat','/api/chat',{think:true}],
    ]) {
      await row.locator('[data-action=capabilities]').click();
      await page.locator('#editApiFormat').selectOption(format);
      await page.locator('#editAdvanced summary').click();
      const values = format === 'ollama_chat' ? [false,true] : ['low','high'];
      await page.locator('#editJson').fill(JSON.stringify({values,default:values[0]}));
      await page.locator('#editImport').click();
      await expect(page.locator('#editReasoningHint')).toHaveText('来自 JSON 声明');
      const key = format === 'ollama_chat' ? 'on' : 'low';
      await page.locator('#editSample').selectOption(key);
      await page.locator('#editReasoningPreview summary').click();
      await expect.poll(async () => {
        try { return JSON.parse(await page.locator('#editNativeReasoning').textContent()); } catch { return null; }
      }).toEqual(expected);
      await page.locator('#confirmCapabilities').click();
      await expect(page.locator('#editCapabilitiesDialog')).toBeHidden();
      if (format === 'openai_chat') {
        await row.locator('[data-action=credential]').click();
        await page.locator('#modelCredentialApiKey').fill('local-fixture');
        await page.locator('#modelCredentialForm button[type=submit]').click();
        await expect(page.locator('#modelCredentialDialog')).toBeHidden();
      }
      await selectModel(modelId);
      await effort.selectOption(key);
      const before = requests.length;
      await send('请解释光刻胶的曝光量与制程窗口 '+format);
      await expect.poll(()=>requests.slice(before).filter(r=>r.url===endpoint).map(r=>{
        return Object.fromEntries(Object.keys(expected).map(k=>[k,r.body[k]]));
      })).toContainEqual(expected);
    }
    await selectModel('deepseekv4-flash');
    await expect(reading).toContainText('窗口未配置');
    await expect(chat.locator('#contextFill')).toBeHidden();
  } finally {
    await new Promise(resolve => provider.close(resolve));
  }
});

test('JSON capability editor fits both model dialogs and keeps the import action separate', async ({page}) => {
  await page.goto('/admin');
  await page.locator('#adminToken').fill('browser-test-admin-token');
  await page.locator('#adminAuthForm button[type=submit]').click();
  await page.locator('[data-admin-view=models]').click();
  for (const prefix of ['publish','edit']) {
    if (prefix === 'publish') await page.locator('#openPublishModel').click();
    else await page.locator('#modelCatalogBody [data-action=capabilities]').first().click();
    const field = key => page.locator('#'+prefix+key);
    await field('ApiFormat').selectOption('ollama_chat');
    await field('Thinking').check();
    await field('Advanced').locator('summary').click();
    const json = JSON.stringify({values:['low','medium','high'],default:'medium'},null,2);
    await field('Json').fill(json);
    for (const width of [1440,390]) {
      await page.setViewportSize({width,height:900});
      await field('Json').scrollIntoViewIfNeeded();
      const fits = await field('Advanced').evaluate(details => {
        const rect = el => el.getBoundingClientRect();
        const area = details.querySelector('textarea'), a = rect(area), b = rect(details.querySelector('button'));
        const preview = rect(details.parentElement.querySelector('aside'));
        const box = rect(details);
        return a.width >= box.width-2 && area.clientHeight >= 180 && area.scrollHeight <= area.clientHeight+1 &&
          b.top >= a.bottom+8 && box.top >= preview.bottom && a.left >= 0 && a.right <= innerWidth;
      });
      expect(fits).toBe(true);
      await expect(field('Import')).toBeEnabled();
      if (prefix === 'publish' && process.env.FAB_CONTEXT_SCREENSHOTS) {
        await fs.mkdir(process.env.FAB_CONTEXT_SCREENSHOTS,{recursive:true});
        await field('Advanced').screenshot({path:path.join(process.env.FAB_CONTEXT_SCREENSHOTS,'json-editor-'+width+'.png')});
      }
    }
    await field('Import').click();
    await expect(field('ReasoningHint')).toHaveText('来自 JSON 声明');
    await expect(field('ThinkingMedium')).toBeChecked();
    await page.keyboard.press('Escape');
    await page.setViewportSize({width:1440,height:900});
  }
});
