const employeeRoleNames = {engineer: '工程师', admin: '普通管理员', super_admin: '超级管理员'};

function employeeGrantDetails(grant) {
  const localTime = time => new Date(time * 1000).toLocaleString('zh-CN', {hour12: false});
  const status = {active: '生效中', scheduled: '待生效', expired: '已到期', revoked: '已撤销'}[grant.status];
  const period = localTime(grant.starts_at) + ' 起 · ' + (grant.ends_at === null ? '无截止日期' : localTime(grant.ends_at) + ' 截止');
  const revoked = grant.revoked_at === null ? '' : ' · ' + localTime(grant.revoked_at) + ' 由 ' + grant.revoked_by + ' 撤销';
  return {status, period, actors: '授权人 ' + grant.granted_by + revoked};
}

function showGrantLists(container, profile, revoke) {
  container.replaceChildren();
  for (const [title, records] of [['有效及待生效支援', profile.support], ['近期失效支援', profile.recent]]) {
    const heading = document.createElement('h3');
    heading.textContent = title;
    const list = document.createElement('ul');
    for (const grant of records) {
      const row = document.createElement('li');
      const {status, period, actors} = employeeGrantDetails(grant);
      row.textContent = [grant.department, status, period, actors].join(' · ');
      if (revoke && ['active', 'scheduled'].includes(grant.status)) {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'quiet-button'; button.textContent = '撤销 ' + grant.department + ' 支援';
        button.onclick = () => revoke(grant.grant_id);
        row.append(button);
      }
      list.append(row);
    }
    if (!records.length) { const row = document.createElement('li'); row.textContent = '无'; list.append(row); }
    container.append(heading, list);
  }
}

function managementLabel(management) {
  return employeeRoleNames[management.role] + ' · 管辖部门 ' + (management.departments.join('、') || '无');
}

function personalGrantRows(records, emptyText) {
  if (!records.length) {
    const empty = document.createElement('li');
    empty.className = 'permission-empty';
    empty.textContent = emptyText;
    return [empty];
  }
  const template = document.getElementById('permissionGrantRow');
  return records.map(grant => {
    const row = template.content.cloneNode(true);
    const {status, period, actors} = employeeGrantDetails(grant);
    row.querySelector('[data-grant-department]').textContent = grant.department;
    const badge = row.querySelector('[data-grant-status]');
    badge.dataset.grantStatus = grant.status;
    badge.textContent = status;
    row.querySelector('[data-grant-period]').textContent = period;
    row.querySelector('[data-grant-actors]').textContent = actors;
    return row;
  });
}

function renderEmployeeProfile(profile) {
  const card = document.getElementById('employeeProfile').content.cloneNode(true);
  card.getElementById('permissionName').textContent = profile.display_name || profile.id_no;
  const id = card.getElementById('permissionId');
  id.hidden = !profile.display_name;
  id.textContent = '工号 ' + profile.id_no;
  card.getElementById('permissionRole').textContent = employeeRoleNames[profile.management.role];
  card.getElementById('permissionHome').textContent = profile.main_department;
  card.getElementById('permissionDuty').textContent = profile.duty_roles == null
    ? '岗位查询暂不可用' : profile.duty_roles.join('、') || '未分配';
  if (profile.management.role !== 'engineer') {
    card.getElementById('permissionManagement').hidden = false;
    const departments = card.getElementById('permissionDepartments');
    for (const department of profile.management.departments) {
      const tag = document.createElement('span');
      tag.textContent = department;
      departments.append(tag);
    }
    if (!departments.childElementCount) departments.textContent = '暂无管辖部门';
  }
  card.getElementById('permissionSupport').append(...personalGrantRows(profile.support, '暂无生效或待生效的支援'));
  card.getElementById('permissionHistory').append(...personalGrantRows(profile.recent, '暂无到期或撤销的支援'));
  return card;
}

function bindMyPermissions() {
  const open = document.getElementById('myPermissions');
  if (!open || document.body.dataset.employeeLogin !== 'on') return;
  const dialog = document.getElementById('employeePermissions');
  const content = document.getElementById('employeeRights');
  const status = document.getElementById('employeeRightsStatus');
  const admin = document.getElementById('myAdminLink');
  let timer;
  let sequence = 0;
  function showStatus(message) {
    content.replaceChildren();
    admin.hidden = true;
    status.hidden = false;
    status.textContent = message;
  }
  async function refresh() {
    const current = ++sequence;
    clearTimeout(timer);
    try {
      const response = await fetch('/api/auth/permissions', {cache: 'no-store'});
      const profile = await response.json();
      if (!response.ok) throw new Error(profile.detail || '权限查询失败');
      if (current !== sequence || !dialog.open) return;
      content.replaceChildren(renderEmployeeProfile(profile));
      status.hidden = true;
      document.getElementById('employeeIdentity').textContent = profile.display_name
        ? profile.display_name + '（' + profile.id_no + '）' : profile.id_no;
      admin.hidden = profile.management.role === 'engineer';
      const deadlines = profile.support.map(g => g.status === 'scheduled' ? g.starts_at : g.ends_at).filter(t => t !== null);
      if (deadlines.length) {
        const remaining = (Math.min(...deadlines) - profile.as_of) * 1000;
        timer = setTimeout(refresh, Math.min(2147483647, Math.max(250, remaining + 50)));
      }
    } catch (error) {
      if (current === sequence && dialog.open) showStatus(error.message);
    }
  }
  open.onclick = () => { showStatus('正在读取权限…'); dialog.showModal(); refresh(); };
  open.disabled = false;
  dialog.addEventListener('close', () => { if (!dialog.open) { ++sequence; clearTimeout(timer); } });
  window.addEventListener('focus', () => { if (dialog.open) refresh(); });
}

async function initPeopleAdmin() {
  const self = await adminApi('/api/auth/permissions');
  if (self.management.role === 'engineer') { window.location.replace('/'); return; }
  const superAdmin = self.management.role === 'super_admin';
  const managed = self.management.departments;
  for (const nav of document.querySelectorAll('[data-admin-view]')) {
    const name = nav.dataset.adminView;
    nav.hidden = ['runtime', 'models'].includes(name) ? !superAdmin : name !== 'people' && !managed.length;
  }
  $('#operatorScope').textContent = self.id_no + ' · ' + managementLabel(self.management);
  if (superAdmin) $('#lookupId').placeholder = '输入任一在职员工工号';
  const notice = $('#peopleNotice');
  let selected;
  let sequence = 0;
  const path = id => '/api/admin/employees/' + encodeURIComponent(id);
  function selectRole() {
    $('#managedDepartments').hidden = $('#personRole').value !== 'admin';
    const chosen = selected.management?.role === 'admin' ? selected.management.departments : self.open_departments;
    $('#departmentChoices').replaceChildren(...self.open_departments.map(dept => {
      const input = document.createElement('input'); input.type = 'checkbox'; input.value = dept;
      input.checked = chosen.includes(dept);
      const label = document.createElement('label'); label.append(input, dept); return label;
    }));
  }
  async function lookup(id) {
    const current = ++sequence;
    selected = null;
    $('#personDetails').hidden = true;
    const profile = await adminApi(path(id));
    if (current !== sequence) return;
    selected = profile;
    const openDepartment = self.open_departments.includes(profile.main_department);
    $('#personIdentity').textContent = profile.id_no + ' · 主部门 ' + profile.main_department +
      (openDepartment ? '' : ' · 该部门尚未开放业务，可按工号任命超级管理员');
    showGrantLists($('#personGrants'), profile, grantId => change('/support/' + grantId, 'DELETE'));
    const departments = managed.filter(d => d !== profile.main_department);
    $('#supportDepartment').replaceChildren(...departments.map(d => new Option(d, d)));
    $('#grantSupport').reset();
    $('#grantSupport').hidden = !openDepartment || !departments.length;
    $('#manageRole').hidden = !superAdmin;
    if (superAdmin) {
      $('#personRole option[value=admin]').disabled = !openDepartment;
      $('#personRole').value = profile.management.role;
      selectRole();
      const history = profile.role_history;
      $('#roleHistory').hidden = !history.length;
      $('#roleHistory ul').replaceChildren(...history.map(entry => {
        const row = document.createElement('li');
        const before = entry.before ? managementLabel(entry.before) : '首次初始化';
        row.textContent = new Date(entry.at * 1000).toLocaleString('zh-CN') + ' · ' + entry.actor + ' · ' + before + ' → ' + managementLabel(entry.after);
        return row;
      }));
    }
    $('#personDetails').hidden = false;
  }
  async function change(suffix, method, body) {
    if (!selected) return;
    const id = selected.id_no;
    try {
      await adminApi(path(id) + suffix, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      if (selected?.id_no === id) { await lookup(id); notice.textContent = '已保存'; }
    } catch (error) { notice.textContent = error.message; }
  }
  $('#personRole').onchange = selectRole;
  $('#employeeSearch').onsubmit = async event => {
    event.preventDefault(); notice.textContent = '';
    try { await lookup($('#lookupId').value.trim()); } catch (error) { notice.textContent = error.message; }
  };
  $('#grantSupport').onsubmit = event => {
    event.preventDefault();
    const iso = input => input.value ? new Date(input.value).toISOString() : null;
    change('/support', 'POST', {department: $('#supportDepartment').value, starts_at: iso($('#supportStart')), ends_at: iso($('#supportEnd'))});
  };
  $('#manageRole').onsubmit = event => {
    event.preventDefault();
    const role = $('#personRole').value;
    const body = {role};
    if (role === 'admin') body.departments = Array.from(document.querySelectorAll('#departmentChoices input:checked'), input => input.value);
    change('/role', 'PUT', body);
  };
  $('#employeeSearch').hidden = !managed.length;
}

bindMyPermissions();
