// The public template contains no shift records. The API checks identity on every read.
(async () => {
  const summary = document.getElementById('summary');
  const ref = new URLSearchParams(location.search).get('ref');
  if (!ref) { summary.textContent = '请从开班检查选择一项记录。'; return; }
  try {
    const response = await fetch('/api/reports/duty-check?' + new URLSearchParams({reference: ref}),
      {cache: 'no-store', credentials: 'same-origin'});
    if (!response.ok) throw new Error(response.status === 403 ? '当前没有查看这项记录的权限。' : '班次记录不可读取。');
    const row = await response.json();
    const localTime = stamp => stamp.replace('T', ' ').replace(/\+08:00$/, '');
    document.getElementById('title').textContent = row.title;
    const statuses = {exception:'有记录需复核', resolved:'事项已处理', clear:'已检查，无异常', unavailable:'数据不足', error:'来源失败'};
    summary.textContent = [row.source, statuses[row.status], row.count === null ? '数量未知' : row.count+' 条',
      row.coverage_end && '可核对至 '+localTime(row.coverage_end)+'（UTC+8）'].filter(Boolean).join(' · ');
    document.getElementById('caption').textContent = localTime(row.window.start)+' 至 '+localTime(row.window.end)+'（UTC+8）';
    const body = document.querySelector('tbody');
    const labels = Array.from(document.querySelectorAll('thead th'), cell => cell.textContent);
    for (const item of row.records) {
      const tr = body.insertRow();
      [localTime(item.observed_at), item.object, item.detail, item.follow_up || '—'].forEach((value, i) => {
        const cell = tr.insertCell(); cell.dataset.label = labels[i]; cell.textContent = value;
      });
    }
    document.getElementById('records').hidden = false;
  } catch (error) { summary.textContent = error.message; }
})();
