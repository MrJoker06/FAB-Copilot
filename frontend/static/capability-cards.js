(() => {
  let nextDetailId = 0;

  function node(tag, value, css) {
    const element = document.createElement(tag);
    if (value != null) element.textContent = value;
    if (css) element.className = css;
    return element;
  }
  function action(label, fn) {
    const button = node('button', label, 'cap-action');
    button.type = 'button';
    button.onclick = fn;
    return button;
  }
  function toolInterfaceButton(item) {
    const button = action('查看接口', () => {
      const dialog = node('dialog', null, 'cap-interface-dialog');
      const header = node('header', null, 'cap-interface-heading');
      const heading = node('h2', item.name);
      heading.id = 'cap-interface-' + ++nextDetailId;
      dialog.setAttribute('aria-labelledby', heading.id);
      header.append(heading, action('关闭', () => dialog.close()));

      // The directory includes registration and access data alongside the native MCP fields.
      const {name, title, description, inputSchema, outputSchema, annotations} = item;
      const definition = {name, title, description, inputSchema, outputSchema, annotations};
      const json = node('pre', JSON.stringify(definition, null, 2), 'cap-interface-json');
      json.tabIndex = 0;
      json.setAttribute('role', 'region');
      json.setAttribute('aria-label', 'Tool 接口 JSON');
      dialog.append(header, json);
      button.after(dialog);
      dialog.addEventListener('close', () => dialog.remove(), {once:true});
      dialog.showModal();
      json.focus({preventScroll:true});
    });
    button.setAttribute('aria-haspopup', 'dialog');
    return button;
  }
  function render(item, {configure, use, read, department} = {}) {
    const card = node('article', null, 'cap-card');
    card.dataset.capability = item.name;
    const tool = item.kind === 'tool';
    const ready = item.dependencies_ready ?? !item.missing?.length;
    const status = item.availability_issue ? '包不可用' : item.enabled === false ? '已停用' :
      !ready ? '依赖未就绪' : !tool && !item.workflow ? '可读指引' :
      !tool && !item.chat_executable ? '工作流未就绪' : '可使用';
    const top = node('div', null, 'cap-top');
    top.append(node('span', tool ? 'Tool · 工具' : 'Skill · 技能', 'cap-type'),
      node('span', status, status === '可使用' || status === '可读指引' ? 'cap-state' : 'cap-state muted'));
    const owner = item.owner ?? item.access?.owner;
    const heading = node('h3', item.title || item.name);
    const content = node('div', null, 'cap-content');
    content.tabIndex = 0;
    content.setAttribute('role', 'group');
    content.setAttribute('aria-label', heading.textContent + ' · 卡片内容');
    const info = node('div', null, 'cap-meta');
    info.append(node('span', owner ? '归属 ' + owner : '通用'),
      node('span', item.version ? 'v' + item.version : '说明文档'));
    const visible = item.visible_departments || item.access?.readers;
    if (visible?.length && owner) info.append(node('span', '可见 ' + visible.join('、')));
    if (item.groups?.length) info.append(node('span', item.groups.join('、')));
    const overview = node('div');
    overview.append(info);
    if (item.missing?.length) overview.append(node('p', '缺少工具：' + item.missing.join('、'), 'cap-warning'));
    overview.append(node('p', item.description, 'cap-description'));
    content.append(heading, overview);
    const footer = node('div', null, 'cap-actions');
    if (tool) {
      footer.append(toolInterfaceButton(item));
    } else {
      const details = node('div', null, 'cap-detail');
      details.id = 'cap-detail-' + ++nextDetailId;
      details.hidden = true;
      details.append(node('code', item.name));
      if (item.required_inputs?.length) details.append(node('p', '所需输入：' + item.required_inputs.join('、')));
      details.append(node('pre', item.instructions || (ready ? item.description : '当前范围的依赖未就绪。')));
      for (const path of item.resources || []) {
        if (!read) { details.append(node('div', path)); continue; }
        const output = node('pre');
        const button = action(path, async () => {
          try { output.textContent = (await read(item, path)).text; }
          catch (e) { output.textContent = e.message; }
        });
        details.append(button, output);
      }
      content.append(details);
      const toggle = action('查看指引', () => {
        const opening = details.hidden;
        overview.hidden = opening;
        details.hidden = !opening;
        toggle.setAttribute('aria-expanded', String(opening));
        toggle.textContent = opening ? '返回简介' : '查看指引';
        content.scrollTop = 0;
      });
      toggle.setAttribute('aria-controls', details.id);
      toggle.setAttribute('aria-expanded', 'false');
      footer.append(toggle);
    }
    if (configure) footer.append(action('查看 / 配置', () => configure(item.name)));
    if (use && !tool && item.chat_executable && ready) {
      footer.append(action(department ? '在 ' + department + ' 范围使用' : '在值班助手中使用', () => use(item, department)));
    }
    card.append(top, content, footer);
    return card;
  }

  function bindEmployee({api, use}) {
    const dialog = document.querySelector('[data-my-catalog]');
    const grid = dialog.querySelector('[data-my-catalog-body]');
    const select = dialog.querySelector('[data-catalog-scope]');
    const search = dialog.querySelector('[data-catalog-search]');
    const note = dialog.querySelector('[data-catalog-status]');
    let kind = 'skill', current, revision = 0, timer;
    function draw() {
      grid.replaceChildren();
      dialog.querySelectorAll('[data-catalog-kind]').forEach(button =>
        button.setAttribute('aria-pressed', String(button.dataset.catalogKind === kind)));
      if (!current) return;
      const selected = select.value === 'home' ? current.home : select.value === 'all' ? null : select.value;
      const term = search.value.trim().toLowerCase();
      const items = current.items.filter(i => i.kind === kind &&
        [i.name, i.title, i.description, i.owner, ...i.groups].join(' ').toLowerCase().includes(term));
      for (const item of items) grid.append(render(item, {department:selected, use:(skill, dept) => {
        dialog.close(); use(skill, dept);
      }, read:(skill, path) => api('/api/capabilities/skill/' + encodeURIComponent(skill.name) +
            '/resource?' + new URLSearchParams({department:select.value, path}))}));
      if (!items.length) grid.append(node('p', '当前范围没有匹配的' + (kind === 'skill' ? '技能' : '工具'), 'cap-empty'));
    }
    async function load() {
      const seq = ++revision, filter = select.value || 'home';
      clearTimeout(timer);
      grid.replaceChildren(); current = null;
      note.textContent = '正在读取目录…';
      try {
        const data = await api('/api/capabilities?' + new URLSearchParams({department:filter}));
        if (seq !== revision || !dialog.open) return;
        current = data;
        const options = [new Option(data.home ? '主部门 · ' + data.home : '通用', 'home')];
        for (const d of data.departments) if (d !== data.home) options.push(new Option(d, d));
        options.push(new Option('全部可用', 'all'));
        select.replaceChildren(...options); select.value = filter;
        const grants = data.support.filter(g => g.status === 'active' && (filter === 'all' || g.department === filter));
        note.textContent = grants.map(g => g.department + ' 支援 · ' + (g.ends_at ?
          '至 ' + new Date(g.ends_at * 1000).toLocaleString('zh-CN', {hour12:false}) : '无截止日期')).join('　');
        const due = data.support.filter(g => ['active', 'scheduled'].includes(g.status))
          .map(g => g.status === 'scheduled' ? g.starts_at : g.ends_at).filter(n => n != null && n > data.as_of);
        if (due.length) timer = setTimeout(load, Math.min(2147483647, Math.max(100, (Math.min(...due) - data.as_of) * 1000 + 50)));
        draw();
      } catch (error) {
        if (seq !== revision || !dialog.open) return;
        if (filter !== 'home' && error.code === 'QUERY_SCOPE_DENIED') {
          select.value = 'home'; load(); return;
        }
        note.textContent = error.message;
      }
    }
    select.onchange = load; search.oninput = draw;
    dialog.querySelectorAll('[data-catalog-kind]').forEach(b => { b.onclick = () => { kind = b.dataset.catalogKind; draw(); }; });
    dialog.querySelector('[data-close-catalog]').onclick = () => dialog.close();
    dialog.addEventListener('close', () => { ++revision; clearTimeout(timer); current = null; grid.replaceChildren(); });
    window.addEventListener('focus', () => { if (dialog.open) load(); });
    document.querySelector('[data-my-capabilities]').onclick = () => {
      select.replaceChildren(new Option('主部门', 'home')); search.value = ''; kind = 'skill';
      dialog.showModal(); load();
    };
  }
  window.FabCapabilityCards = {render, bindEmployee, toolInterfaceButton};
})();
