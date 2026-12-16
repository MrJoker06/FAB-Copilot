(function (root, factory) { const api = factory(root); if (typeof module === "object" && module.exports) module.exports = api; root.FabKnowledgeController = api; })(globalThis, (root) => {
  function createKnowledgeController(deps = {}) {
    const {state, $, escapeHtml, api, renderMarkdown, showView, windowImpl = root, documentImpl = root.document} = deps;
    const window = windowImpl, document = documentImpl;
function renderKnowledgeDocuments(filter = '') {
  const query = filter.trim().toLowerCase();
  const documents = state.knowledgeDocuments.filter(doc => `${doc.title} ${doc.source} ${doc.sections}`.toLowerCase().includes(query));
  $('#knowledgeCount').textContent = `${documents.length} 份文档`;
  $('#knowledgeDocuments').innerHTML = documents.map(doc => `<button class="knowledge-document" data-knowledge-chunk="${escapeHtml(String(doc.first_chunk_id || doc.chunk_id))}" title="${escapeHtml(doc.sections || doc.section || '')}"><strong>${escapeHtml(doc.title)}</strong><span>${escapeHtml(doc.doc_type || 'SOP')} · v${escapeHtml(doc.version)} · ${escapeHtml(String(doc.section_count || 1))} 章</span></button>`).join('') || '<p class="empty">没有匹配的文档</p>';
}

async function loadKnowledgeIndex() {
  if (!state.knowledgeDocuments.length) {
    state.knowledgeIndexPromise ||= api('/api/knowledge/documents');
    state.knowledgeDocuments = await state.knowledgeIndexPromise;
  }
  renderKnowledgeDocuments($('#knowledgeFilter').value);
  return state.knowledgeDocuments;
}

async function openKnowledgeChunk(chunkId) {
  showView('knowledge');
  await loadKnowledgeIndex();
  const payload = await api(`/api/knowledge/chunks/${chunkId}`);
  $('#knowledgeTitle').textContent = payload.document.title;
  $('#knowledgeSource').textContent = `${payload.document.source} · v${payload.document.version} · ${payload.document.status}`;
  $('#knowledgeMeta').innerHTML = '';
  $('#knowledgeContent').innerHTML = payload.chunks.map(chunk => `<section id="knowledge-chunk-${chunk.chunk_id}" class="knowledge-chunk ${chunk.chunk_id === Number(chunkId) ? 'target-chunk' : ''}"><h3>${escapeHtml(chunk.section)}</h3><div class="markdown-content">${renderMarkdown(chunk.content || chunk.excerpt || '')}</div></section>`).join('');
  document.querySelectorAll('.knowledge-document').forEach(button => button.classList.toggle('active', Number(button.dataset.knowledgeChunk) === payload.chunks[0].chunk_id));
  window.setTimeout(() => document.querySelector(`#knowledge-chunk-${chunkId}`)?.scrollIntoView({behavior:'smooth', block:'start'}), 80);
}

    return { renderKnowledgeDocuments, loadKnowledgeIndex, openKnowledgeChunk };
  }
  return { createKnowledgeController };
});
