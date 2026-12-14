let abilityItems = [], abilityKind = 'tool';
let abilityRequest = 0, previewDepartments = [], configureAbility;
const abilityLabel = () => abilityKind === 'tool' ? '工具' : '技能';
function renderAbilities() {
  const search = $('[data-ability-search]').value.trim().toLowerCase(), scope = $('[data-ability-filter]').value;
  const entries = abilityItems.filter(x => x.kind === abilityKind && x.registered &&
    (!scope || (x.access ? 'module' : 'common') === scope) &&
    [x.name, x.title, x.access?.owner, ...(x.access?.readers || []), ...x.groups].join(' ').toLowerCase().includes(search));
  $('[data-register-label]').textContent = abilityKind === 'tool' ? '注册工具' : '登记已部署技能';
  $('[data-import-skill]').hidden = abilityKind !== 'skill';
  document.querySelectorAll('[data-ability-kind]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.abilityKind === abilityKind)));
  const grid = $('[data-ability-rows]');
  grid.replaceChildren(...entries.map(item => window.FabCapabilityCards.render(item, {configure:configureAbility})));
  if (!entries.length) grid.textContent = '没有符合条件的能力';
}
async function loadAbilities() {
  const current = ++abilityRequest;
  const register = $('[data-register-ability]');
  const notice = $('[data-ability-notice]');
  register.disabled = true;
  notice.textContent = '正在读取能力目录…';
  abilityItems = []; previewDepartments = [];
  renderAbilities();
  try {
    const result = await adminApi('/api/admin/capabilities');
    if (current !== abilityRequest) return;
    abilityItems = result.items; previewDepartments = result.departments;
    register.disabled = false;
    notice.textContent = '';
  } catch (error) {
    if (current !== abilityRequest) return;
    notice.textContent = error.message;
  }
  renderAbilities();
}
function bindAbilities() {
  const form = $('[data-ability-form]'), f = form.elements, dialog = $('[data-ability-dialog]');
  const syncScope = () => {
    f.owner.required = f.scope.value === 'module'; f.owner.disabled = f.readers.disabled = !f.owner.required;
    const departments = [f.owner.value.trim(), ...moduleList(f.readers.value)].filter(Boolean);
    $('[data-ability-impact]').textContent = !f.enabled.checked ? '保存后停用此能力。' :
      f.scope.value === 'common' ? '保存后所有部门可见。' :
      f.scope.value === 'module' && departments.length ? '保存后可见：' + departments.join('、') : '';
  };
  const fill = () => {
    const x = abilityItems.find(a => a.kind === abilityKind && a.name === f.candidate.value);
    f.scope.value = x.registered ? (x.access ? 'module' : 'common') : '';
    f.owner.value = x.access?.owner || ''; f.readers.value = (x.access?.readers || []).join('，');
    f.groups.value = x.groups.join('，'); f.enabled.checked = x.registered ? x.enabled : true; syncScope();
    const info = $('[data-ability-details]'), viewer = $('[data-ability-interface]');
    viewer.hidden = x.kind !== 'tool';
    if (x.kind === 'tool') {
      const users = abilityItems.filter(a => a.requires && Object.hasOwn(a.requires, x.name)).map(a => a.title || a.name);
      info.textContent = x.description + '\n\n依赖此工具的技能：' + (users.join('、') || '无');
      viewer.replaceChildren(window.FabCapabilityCards.toolInterfaceButton(x));
    } else {
      const detail = {包状态:x.availability_issue || '可注册',所需工具:x.requires,缺少的依赖:x.missing,说明:x.instructions};
      info.textContent = x.description + '\n\n' + JSON.stringify(detail, null, 2);
      viewer.replaceChildren();
    }
    $('[data-ability-error]').textContent = '';
  };
  function open(name) {
    const entries = abilityItems.filter(x => x.kind === abilityKind && (name ? x.name === name : !x.registered));
    if (!entries.length) { $('[data-ability-notice]').textContent = '没有待注册的能力，请先部署对应的业务包。'; return; }
    f.candidate.replaceChildren(...entries.map(x => new Option(x.title || x.name, x.name)));
    $('[data-ability-heading]').textContent = (name ? '配置' : '注册') + abilityLabel();
    fill(); dialog.showModal();
  }
  document.querySelectorAll('[data-ability-kind]').forEach(b => b.onclick = () => { abilityKind = b.dataset.abilityKind; renderAbilities(); });
  $('[data-ability-search]').oninput = renderAbilities; $('[data-ability-filter]').onchange = renderAbilities;
  configureAbility = open;
  bindDepartmentPreview(); bindSkillImports();
  $('[data-register-ability]').onclick = () => open(); $('[data-close-ability]').onclick = () => dialog.close();
  f.scope.onchange = f.owner.oninput = f.readers.oninput = f.enabled.onchange = syncScope; f.candidate.onchange = fill;
  form.onsubmit = async event => {
    event.preventDefault();
    const access = f.scope.value === 'module' ? {owner:f.owner.value.trim(), readers:moduleList(f.readers.value)} : null;
    const groups = [...new Set(f.groups.value.split(/[,，、]/).map(s => s.trim()).filter(Boolean))];
    try {
      await adminApi('/api/admin/capabilities/'+abilityKind+'/'+encodeURIComponent(f.candidate.value),
        {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({access,groups,enabled:f.enabled.checked})});
      dialog.close(); await loadAbilities();
    } catch (error) { $('[data-ability-error]').textContent = error.message; }
  };
}

function bindDepartmentPreview() {
  const dialog = $('[data-preview-dialog]'), select = $('[data-preview-department]');
  const items = $('[data-preview-items]'), status = $('[data-preview-status]');
  let revision = 0;
  async function load() {
    const seq = ++revision;
    items.replaceChildren();
    if (!select.value) { status.textContent = '当前没有可预览的部门'; return; }
    status.textContent = '正在核对该部门的能力与依赖…';
    try {
      const data = await adminApi('/api/admin/capabilities/preview?' + new URLSearchParams({department:select.value}));
      if (seq !== revision || !dialog.open) return;
      const visible = data.items.filter(i => i.kind === abilityKind);
      status.textContent = data.department + ' · ' + visible.length + ' 项' + abilityLabel();
      items.replaceChildren(...visible.map(i => window.FabCapabilityCards.render(i)));
    } catch (error) { if (seq === revision) status.textContent = error.message; }
  }
  $('[data-open-preview]').onclick = () => {
    select.replaceChildren(...previewDepartments.map(d => new Option(d, d))); dialog.showModal(); load();
  };
  select.onchange = load;
  $('[data-close-preview]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { ++revision; items.replaceChildren(); });
}

function bindSkillImports() {
  const dialog = $('[data-import-dialog]'), form = $('[data-import-form]'), f = form.elements;
  const preview = $('[data-import-preview]'), note = $('[data-import-status]'), publish = form.querySelector('[type=submit]');
  let draft = null, revision = 0, publishing = false;
  const endpoint = '/api/admin/skill-imports';
  async function discard(id) {
    if (id) await adminApi(endpoint + '/' + id, {method:'DELETE'}).catch(() => {});
  }
  function reset() {
    ++revision;
    const id = draft?.draft_id;
    draft = null; publish.disabled = true;
    preview.replaceChildren(); note.textContent = '';
    return discard(id);
  }
  function scope() {
    f.owner.required = f.scope.value === 'module';
    f.owner.disabled = f.readers.disabled = !f.owner.required;
    if (!draft) return;
    const scope = f.scope.value;
    const depts = scope === 'common' ? Object.keys(draft.department_missing) :
      [f.owner.value.trim(), ...moduleList(f.readers.value)].filter(Boolean);
    if (!scope || !depts.length) { note.textContent = '请选择开放范围。'; return; }
    const unavailable = depts.filter(d => draft.department_missing[d]?.length)
      .map(d => d + ' 缺少 ' + draft.department_missing[d].join('、'));
    note.textContent = [scope === 'common' ? '发布后所有部门可见。' : '发布后可见：' + depts.join('、'), ...unavailable].join('　');
  }
  $('[data-import-skill]').onclick = () => { form.reset(); reset(); scope(); dialog.showModal(); };
  $('[data-cancel-import]').onclick = () => { if (!publishing) dialog.close(); };
  dialog.addEventListener('cancel', e => { if (publishing) e.preventDefault(); });
  dialog.addEventListener('close', reset);
  f.scope.onchange = f.owner.oninput = f.readers.oninput = scope;
  f.file.onchange = async () => {
    const pending = reset(), seq = revision;
    await pending;
    if (seq !== revision) return;
    const file = f.file.files[0];
    if (!file) return;
    note.textContent = '正在校验技能文件…';
    try {
      const item = await adminApi(endpoint + '?' + new URLSearchParams({filename:file.name}),
        {method:'POST', headers:{'Content-Type':'application/octet-stream'}, body:file});
      if (seq !== revision || !dialog.open) { await discard(item.draft_id); return; }
      draft = item;
      const heading = document.createElement('strong'), detail = document.createElement('pre');
      heading.textContent = (item.title || item.name) + ' · ' + (item.version || '说明型技能');
      detail.textContent = [item.description, '标识：' + item.name, '文件：' + item.files.join('、'),
        '工作流：' + (item.chat_executable ? '已部署' : item.workflow ? '未就绪' : '指引'),
        '依赖：' + (Object.entries(item.requires).map(([k,v]) => k+' '+v).join('、') || '无'),
        ...(item.missing.length ? ['未就绪：' + item.missing.join('、')] : []), item.instructions].join('\n');
      preview.replaceChildren(heading, detail);
      f.scope.value = item.previously_registered ? (item.access ? 'module' : 'common') : '';
      f.owner.value = item.access?.owner || ''; f.readers.value = (item.access?.readers || []).join('、');
      scope(); publish.disabled = false;
    } catch (error) { if (seq === revision) note.textContent = error.message; }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (!draft || publishing) return;
    const access = f.scope.value === 'module' ? {owner:f.owner.value.trim(), readers:moduleList(f.readers.value)} : null;
    publishing = true; publish.disabled = f.file.disabled = true;
    try {
      await adminApi(endpoint + '/' + draft.draft_id + '/publish', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({access, enabled:true, groups:draft.groups || []})});
      draft = null; dialog.close(); await loadAbilities();
    } catch (error) { note.textContent = error.message; }
    finally { publishing = false; f.file.disabled = false; publish.disabled = !draft; }
  };
}
