const test = require('node:test');
const assert = require('node:assert/strict');
const {createModelController} = require('../frontend/static/app/model/controller.js');

function render(counts, limit = 80000) {
  const profile = {model_id:'mock', revision:'1', effective_tokens:limit};
  const nodes = {};
  const $ = id => nodes[id] ||= {style:{setProperty() {}}, setAttribute() {}};
  const controller = createModelController({state:{history:[{role:'user',content:'合成问题'}],modelConfig:{context_profile:profile}}, $});
  controller.renderUsage({...profile, input_tokens:500, source:'estimated', input_breakdown:
    Object.fromEntries(['system','definitions','content','tool'].map((key,i) =>
      [key,{count:1,tokens:counts[i]}]))});
  return {html:$('#contextDetail').innerHTML, reading:$('#contextReading').textContent};
}

test('keeps the four categories in reading order for every distribution', () => {
  for (const counts of [[1,2,3,4],[4,3,2,1],[2,null,2,2]]) {
    const {html} = render(counts);
    const labels = [...html.matchAll(/<span>(系统提示|工具定义|内容消息|工具消息)/g)].map(match => match[1]);
    assert.deepEqual(labels,['系统提示','工具定义','内容消息','工具消息']);
    assert.equal((html.match(/aria-hidden="true"/g) || []).length,4);
    assert.ok(!html.includes('<strong'));
  }
});

test('missing window has no percent; missing usage stays unknown', () => {
  for (const counts of [[100,100,60,0],[100,null,60,0],[0,0,0,0]]) {
    const {html,reading} = render(counts,null);
    assert.ok(!html.includes('context-advice'));
    assert.ok(!html.includes('<strong'));
    assert.equal(reading,'窗口未配置');
    assert.ok(html.includes('输出 未知 · 推理 未知'));
  }
});

test('draft pressure includes ordinary output reserve and never carries prior tool counts into the forecast', () => {
  const profile = {model_id:'demo', revision:'1', effective_tokens:1000};
  const nodes = {};
  const $ = id => nodes[id] ||= {style:{setProperty() {}}, setAttribute() {}};
  const meter = createModelController({state:{history:[],modelConfig:{context_profile:profile}}, $});
  $('#chatInput').value = '文'.repeat(620);
  meter.renderUsage({...profile, source:'reported',input_tokens:12,input_breakdown:{definitions:{count:0,tokens:0}}});
  assert.match($('#contextReading').textContent,/接近窗口上限/);
  assert.doesNotMatch($('#contextDetail').innerHTML,/预留|余量/);
  assert.match($('#contextReading').textContent,/≈ \d+ \/ 1k$/);
  $('#chatInput').value = '文'.repeat(1000);
  meter.renderUsage();
  assert.match($('#contextReading').textContent,/预计需裁剪/);
  $('#chatInput').value = '';
  meter.renderUsage();
  assert.equal($('#contextFill').hidden,true);
});
