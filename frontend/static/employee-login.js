(() => {
  const form = document.getElementById('employeeLoginForm');
  const logout = document.getElementById('employeeLogout');
  const employeePage = document.body.dataset.employeeLogin === 'on';
  if (!form && !employeePage) return;

  function clearPreviousAccount() {
    for (const key of ['fabInsightChatDraft', 'fabInsightSessionId', 'fabInsightTenantId', 'fabInsightUserId']) {
      localStorage.removeItem(key);
    }
    sessionStorage.removeItem('fabInsightAdminToken');
    localStorage.setItem('fabEmployeeLoginChanged', String(Date.now()));
  }
  window.addEventListener('fab:employee-signed-out', clearPreviousAccount);
  window.addEventListener('pageshow', event => {
    if (event.persisted) window.location.reload();
  });
  window.addEventListener('storage', event => {
    if (event.key === 'fabEmployeeLoginChanged' && employeePage) window.location.reload();
  });

  if (form) {
    if (document.body.dataset.loginMode === 'preview') {
      form.hidden = true;
      const ticket = location.hash.slice(1);
      history.replaceState(null, '', '/login');
      if (!ticket) return;
      const hint = document.getElementById('loginHint');
      hint.textContent = '正在进入本机演示工作台…';
      fetch('/api/auth/login', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id_no: 'MOCK014', password: ticket}),
      }).then(response => {
        if (!response.ok) throw new Error();
        clearPreviousAccount();
        location.replace('/?view=board');
      }).catch(() => { hint.textContent = '演示登录失败，请重新启动快速体验。'; });
      return;
    }
    const password = document.getElementById('employeePassword');
    const error = document.getElementById('loginError');
    const toggle = document.getElementById('togglePassword');
    toggle.addEventListener('click', () => {
      const show = password.type === 'password';
      password.type = show ? 'text' : 'password';
      toggle.textContent = show ? '隐藏密码' : '显示密码';
      toggle.setAttribute('aria-pressed', String(show));
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const submit = form.querySelector('[type=submit]');
      submit.disabled = true;
      error.hidden = true;
      try {
        const response = await fetch('/api/auth/login', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({id_no: document.getElementById('employeeNumber').value.trim(), password: password.value}),
        });
        if (!response.ok) {
          const problem = await response.json();
          error.textContent = problem.detail || '登录失败，请重试';
          error.hidden = false;
          password.select();
          return;
        }
        password.value = '';
        clearPreviousAccount();
        window.location.replace('/');
      } catch {
        error.textContent = '无法连接登录服务，请重试';
        error.hidden = false;
      } finally { submit.disabled = false; }
    });
  } else if (logout) {
    logout.addEventListener('click', async () => {
      logout.disabled = true;
      try {
        const response = await fetch('/api/auth/logout', {method: 'POST'});
        if (!response.ok) throw new Error();
        clearPreviousAccount();
        window.location.replace('/login');
      } catch {
        logout.textContent = '退出失败，重试';
        logout.disabled = false;
      }
    });
  }
})();
