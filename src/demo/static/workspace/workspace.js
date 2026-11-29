(() => {
  const $ = (selector) => document.querySelector(selector);
  const api = async (path, options = {}) => {
    const response = await fetch(path, { credentials: 'same-origin', ...options });
    if (response.status === 401) { location.assign('/app/account/'); throw new Error('برای ادامه وارد حساب خود شوید.'); }
    if (!response.ok) {
      let detail = 'درخواست انجام نشد.';
      try { detail = (await response.json()).detail || detail; } catch { /* Keep generic message. */ }
      throw new Error(detail);
    }
    return response.status === 204 ? null : response.json();
  };
  const labels = { queued: 'در صف پردازش', processing: 'در حال پردازش', ready: 'آماده', failed: 'ناموفق', deleting: 'در حال حذف' };
  let cursor = null;
  let conversationId = null;
  let loadingQuestion = false;
  let historyGeneration = 0;
  let pendingPollTimer = null;
  let pendingPollPromise = null;
  const loadedDocumentIds = new Set();

  function showStatus(node, message, error = false) {
    node.textContent = message;
    node.classList.toggle('error', error);
  }
  function renderDocuments(rows, append = false) {
    const list = $('#document-list');
    if (!append) { list.replaceChildren(); loadedDocumentIds.clear(); }
    for (const document of rows) {
      if (loadedDocumentIds.has(document.document_id)) continue;
      loadedDocumentIds.add(document.document_id);
      const row = $('#document-row-template').content.cloneNode(true);
      row.querySelector('tr').dataset.documentId = document.document_id;
      row.querySelector('.doc-name').textContent = document.filename;
      const status = row.querySelector('.status-pill');
      status.textContent = labels[document.status] || document.status;
      status.classList.add(`status-${document.status}`);
      const remove = row.querySelector('.delete-document');
      remove.setAttribute('aria-label', `حذف ${document.filename}`);
      remove.addEventListener('click', async () => {
        if (!confirm(`سند «${document.filename}» حذف شود؟`)) return;
        remove.disabled = true;
        try { await api(`/documents/${encodeURIComponent(document.document_id)}`, { method: 'DELETE' }); await loadDocuments(); }
        catch (error) { showStatus($('#document-status'), error.message, true); remove.disabled = false; }
      });
      list.append(row);
    }
    const count = list.children.length;
    $('#document-count').textContent = `${count.toLocaleString('fa-IR')} سند`;
    $('#documents-empty').hidden = count !== 0;
  }
  async function loadDocuments(next = false) {
    const query = new URLSearchParams({ limit: '20' });
    if (next && cursor) query.set('cursor', cursor);
    const data = await api(`/documents?${query}`);
    renderDocuments(data.documents, next);
    cursor = data.next_cursor;
    $('#more-documents').hidden = !cursor;
    pollPendingDocuments();
  }
  function pollPendingDocuments() {
    if (pendingPollPromise) return pendingPollPromise;
    pendingPollPromise = refreshPendingDocuments().finally(() => { pendingPollPromise = null; });
    return pendingPollPromise;
  }
  async function refreshPendingDocuments() {
    const pending = [...loadedDocumentIds].filter((id) => {
      const row = document.querySelector(`tr[data-document-id="${CSS.escape(id)}"]`);
      return row && ['status-queued', 'status-processing'].some((name) => row.querySelector('.status-pill').classList.contains(name));
    });
    if (!pending.length) return;
    await Promise.all(pending.map(async (id) => {
      try {
        const doc = await api(`/documents/${encodeURIComponent(id)}`);
        const row = document.querySelector(`tr[data-document-id="${CSS.escape(id)}"]`);
        const pill = row?.querySelector('.status-pill');
        if (!pill) return;
        for (const state of Object.keys(labels)) pill.classList.remove(`status-${state}`);
        pill.classList.add(`status-${doc.status}`);
        pill.textContent = labels[doc.status] || doc.status;
      } catch { /* A later refresh can retry transient status failures. */ }
    }));
    if ([...document.querySelectorAll('#document-list .status-pill')].some((pill) => pill.classList.contains('status-queued') || pill.classList.contains('status-processing')) && pendingPollTimer === null) {
      pendingPollTimer = window.setTimeout(() => {
        pendingPollTimer = null;
        pollPendingDocuments().catch(() => {});
      }, 4000);
    }
  }
  function clearMessages() {
    $('#messages').replaceChildren();
  }
  function renderMessages(messages) {
    clearMessages();
    if (!messages.length) {
      const empty = document.createElement('div');
      empty.className = 'chat-empty';
      empty.innerHTML = '<span aria-hidden="true">✳</span><b>چه چیزی می‌خواهید بدانید؟</b><p>پرسش خود را بنویسید تا پاسخ همراه با ارجاع به منبع نمایش داده شود.</p>';
      $('#messages').append(empty);
      return;
    }
    for (const message of messages) {
      const bubble = document.createElement('article');
      bubble.className = `message ${message.role === 'user' ? 'user' : 'assistant'}`;
      bubble.dir = 'auto';
      bubble.textContent = message.content;
      const messageStatus = ({ complete: 'پاسخ کامل', insufficient_evidence: 'شواهد کافی پیدا نشد', failed: 'پاسخ ناموفق' })[message.status];
      if (messageStatus && message.role !== 'user') {
        const state = document.createElement('div');
        state.className = 'message-state';
        state.textContent = messageStatus;
        bubble.append(state);
      }
      if (message.role !== 'user' && message.citations?.length) {
        const citations = document.createElement('section');
        citations.className = 'citations';
        citations.setAttribute('aria-label', 'منابع پاسخ');
        for (const citation of message.citations) {
          const item = document.createElement('div');
          item.className = 'citation';
          const title = document.createElement('strong');
          title.textContent = citation.document_name;
          const meta = document.createElement('div');
          meta.className = 'cite-meta';
          meta.textContent = `شناسهٔ سند ${citation.document_id} · صفحهٔ ${Number(citation.page_number).toLocaleString('fa-IR')} · ${citation.provenance}${citation.available ? '' : ' · متن منبع در دسترس نیست'}`;
          item.append(title, meta);
          if (citation.excerpt) {
            const excerpt = document.createElement('p');
            excerpt.textContent = `«${citation.excerpt}»`;
            excerpt.dir = 'auto';
            item.append(excerpt);
          }
          citations.append(item);
        }
        bubble.append(citations);
      }
      $('#messages').append(bubble);
    }
    $('#messages').scrollTop = $('#messages').scrollHeight;
  }
  async function loadThreads(selectId = null) {
    const threads = await api('/conversations?limit=100');
    const selectedId = conversationId || selectId;
    const list = $('#thread-list');
    list.replaceChildren();
    $('#threads-empty').hidden = threads.length > 0;
    for (const thread of threads) {
      const item = $('#thread-template').content.cloneNode(true);
      const button = item.querySelector('button');
      button.querySelector('.thread-title').textContent = thread.title || 'گفتگوی بدون عنوان';
      button.classList.toggle('selected', thread.id === selectedId);
      button.addEventListener('click', () => selectConversation(thread));
      list.append(item);
    }
  }
  async function selectConversation(thread) {
    const generation = ++historyGeneration;
    conversationId = thread.id;
    $('#conversation-title').textContent = thread.title || 'گفتگو';
    showStatus($('#chat-status'), '');
    try {
      const data = await api(`/conversations/${encodeURIComponent(thread.id)}/messages?limit=200`);
      if (generation !== historyGeneration || conversationId !== thread.id) return;
      renderMessages(data.messages);
      await loadThreads(thread.id);
    } catch (error) { showStatus($('#chat-status'), error.message, true); }
  }
  async function newConversation() {
    try {
      const thread = await api('/conversations', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ title: 'گفتگوی تازه' }) });
      historyGeneration++;
      conversationId = thread.id;
      $('#conversation-title').textContent = thread.title;
      renderMessages([]);
      $('#question').focus();
      await loadThreads(thread.id);
    } catch (error) { showStatus($('#chat-status'), error.message, true); }
  }
  $('#upload-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = $('#pdf-file');
    const file = input.files[0];
    if (!file) return;
    const button = event.currentTarget.querySelector('button');
    button.disabled = true;
    showStatus($('#document-status'), 'فایل در حال بارگذاری است…');
    try {
      const body = new FormData();
      body.append('upload', file, file.name);
      await api('/documents', { method: 'POST', body });
      input.value = '';
      showStatus($('#document-status'), 'فایل دریافت شد و در صف پردازش قرار گرفت.');
      cursor = null;
      await loadDocuments();
    } catch (error) { showStatus($('#document-status'), error.message, true); }
    finally { button.disabled = false; }
  });
  $('#more-documents').addEventListener('click', async () => {
    const button = $('#more-documents');
    if (button.disabled || !cursor) return;
    button.disabled = true;
    try { await loadDocuments(true); }
    catch (error) { showStatus($('#document-status'), error.message, true); }
    finally { button.disabled = false; }
  });
  $('#new-conversation').addEventListener('click', newConversation);
  $('#new-conversation-side').addEventListener('click', newConversation);
  $('#question-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = $('#question');
    const content = input.value.trim();
    if (!content || loadingQuestion) return;
    loadingQuestion = true;
    $('#ask').disabled = true;
    showStatus($('#chat-status'), 'در حال دریافت پاسخ…');
    try {
      if (!conversationId) {
        const thread = await api('/conversations', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ title: content.slice(0, 70) }) });
        conversationId = thread.id;
        historyGeneration++;
        $('#conversation-title').textContent = thread.title;
      }
      const targetConversation = conversationId;
      const generation = historyGeneration;
      await api(`/conversations/${encodeURIComponent(targetConversation)}/messages`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ content }) });
      input.value = '';
      const data = await api(`/conversations/${encodeURIComponent(targetConversation)}/messages?limit=200`);
      if (conversationId === targetConversation && generation === historyGeneration) {
        renderMessages(data.messages);
        showStatus($('#chat-status'), '');
        await loadThreads(targetConversation);
      }
    } catch (error) {
      showStatus($('#chat-status'), error.message === 'Account answer quota reached' ? 'سهمیهٔ پاسخ حساب شما به پایان رسیده است.' : error.message === 'Account model access is unavailable' ? 'دسترسی پاسخ‌گویی برای حساب شما فعال نیست.' : error.message, true);
    } finally { loadingQuestion = false; $('#ask').disabled = false; }
  });
  $('#logout').addEventListener('click', async () => {
    const button = $('#logout');
    button.disabled = true;
    try { await api('/auth/logout', { method: 'POST' }); location.assign('/app/account/'); }
    catch (error) { showStatus($('#chat-status'), error.message, true); button.disabled = false; }
  });
  api('/auth/session').then((session) => {
    if (!session.authenticated) { location.assign('/app/account/'); return; }
    $('#account-id').textContent = `شناسه ${session.account_id}`;
    $('#account-id').title = session.account_id;
  }).catch((error) => showStatus($('#document-status'), error.message, true));
  Promise.all([loadDocuments(), loadThreads()]).catch((error) => showStatus($('#document-status'), error.message, true));
})();
