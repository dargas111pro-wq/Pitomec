async function loadChats(ownerId) {
  const list = document.getElementById('chats-list');
  list.innerHTML = '<div class="empty">Загрузка…</div>';
  try {
    const data = await api('/api/chats', { owner_id: ownerId });
    if (data.error) {
      list.innerHTML = `<div class="empty">${escapeHtml(errorText(data.error))}</div>`;
      return;
    }
    if (!data.chats || data.chats.length === 0) {
      list.innerHTML = '<div class="empty">У этого пользователя пока нет переписок.</div>';
      return;
    }
    list.innerHTML = '';
    data.chats.forEach(c => {
      const div = document.createElement('div');
      div.className = 'card';
      const initial = (c.partner_name || '?').trim().charAt(0) || '?';
      const uname = c.partner_username ? '@' + c.partner_username : 'ID ' + c.chat_id;
      let sub = c.last_text || '…';
      if (c.last_from_name) {
        sub = c.last_from_name + (c.last_from_username ? ' @' + c.last_from_username : '') + ': ' + sub;
      }
      div.innerHTML = `
        <div class="avatar" data-uid="${c.chat_id}">${escapeHtml(initial)}</div>
        <div class="card-info">
          <div class="card-title">${escapeHtml(c.partner_name)} <span class="username">${escapeHtml(uname)}</span></div>
          <div class="card-sub">${escapeHtml(sub)}</div>
          <div class="card-meta">${c.count} сообщений · ${formatDate(c.last_seen)}</div>
        </div>
      `;
      div.onclick = () => openChat(c);
      list.appendChild(div);
    });
    hydrateAvatars(list);
  } catch (e) {
    list.innerHTML = '<div class="empty">Ошибка: ' + escapeHtml(e.message) + '</div>';
  }
}
