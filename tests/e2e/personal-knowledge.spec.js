const {test,expect} = require('./support/fixture');

test('E2E-KNOWLEDGE-001 factory browser does not start private polling',async ({page})=>{
  const retired=[];
  page.on('request', req=>{if(req.url().includes('/knowledge/personal/')) retired.push(req.url());});
  await page.goto('/?view=knowledge');
  await page.waitForSelector('html[data-app-ready=true]');
  await expect(page.locator('#knowledgeDocuments .knowledge-document').first()).toBeVisible();
  await expect(page.locator('#knowledgeUploadDialog,[data-knowledge-mode=personal]')).toHaveCount(0);
  expect(retired).toEqual([]);
});

test('E2E-KNOWLEDGE-002 retired documents and jobs return the terminal error',async ({request})=>{
  for (const path of ['personal/documents','personal/jobs/events','jobs/expired']){
    const response=await request.get('/api/knowledge/'+path);
    expect(response.status()).toBe(410);
    expect((await response.json()).error_code).toBe('PERSONAL_KNOWLEDGE_RETIRED');
  }
});
