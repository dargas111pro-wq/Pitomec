const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const initData = tg.initData;
const PAGE = 200;

let currentOwner = null;
let currentChat = null;
let currentOffset = 0;

function api(path, params = {}) {
  const url = new URL(path, location.origin);
  Object.entries(params).forEach(([k, v]) => url.searchParams.set(k, v));
  return fetch(url, { headers: { 'X-Telegram-Init-Data': initData } })
    .then(r => r.json());
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text == null ? '' : String(text);
  return div.innerHTML;
}

function formatDate(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const today = new Date();
  const yesterday = new Date(today.getTime() - 86400000);
  if (d.toDateString() === today.toDateString()) return 'сегодня';
  if (d.toDateString() === yesterday.toDateString()) return 'вчера';
  return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: '2-digit' });
}

function formatTime(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

function setAvatarNode(node, uid, name) {
  if (!node) return;
  const initial = (name || '?').trim().charAt(0) || '?';
  node.textContent = initial;
  node.removeAttribute('data-loaded');
  if (uid) node.setAttribute('data-uid', String(uid));
  else node.removeAttribute('data-uid');
}

async function hydrateAvatars(root = document) {
  const nodes = root.querySelectorAll('.avatar[data-uid]:not([data-loaded])');
  for (const node of nodes) {
    node.setAttribute('data-loaded', '1');
    const uid = node.getAttribute('data-uid');
    if (!uid || uid === '0') continue;
    try {
      const res = await fetch('/api/avatar?user_id=' + encodeURIComponent(uid), {
        headers: { 'X-Telegram-Init-Data': initData }
      });
      if (!res.ok) continue;
      const blob = await res.blob();
      if (!node.isConnected) continue;
      const img = document.createElement('img');
      img.src = URL.createObjectURL(blob);
      img.alt = '';
      node.textContent = '';
      node.appendChild(img);
    } catch (e) {}
  }
}

async function hydrateMedia(root = document) {
  const slots = root.querySelectorAll('.media-slot:not([data-loaded])');
  for (const slot of slots) {
    slot.setAttribute('data-loaded', '1');
    const chatId = slot.getAttribute('data-chat');
    const msgId = slot.getAttribute('data-msg');
    const type = slot.getAttribute('data-type');
    try {
      const res = await fetch(`/api/media?chat_id=${chatId}&message_id=${msgId}`, {
        headers: { 'X-Telegram-Init-Data': initData }
      });
      if (!res.ok) {
        slot.innerHTML = `<span class="media">[${escapeHtml(type)}]</span>`;
        continue;
      }
      const blob = await res.blob();
      if (!slot.isConnected) continue;
      const url = URL.createObjectURL(blob);
      if (type === 'photo') {
        const img = document.createElement('img');
        img.src = url; img.className = 'msg-media';
        slot.appendChild(img);
      } else if (type === 'sticker' && (blob.type === 'image/webp' || blob.type === 'image/png' || blob.type === 'image/jpeg')) {
        const img = document.createElement('img');
        img.src = url; img.className = 'msg-media';
        slot.appendChild(img);
      } else if (type === 'video' || type === 'video_note' || type === 'animation') {
        const v = document.createElement('video');
        v.src = url;
        v.controls = true;
        v.playsInline = true;
        v.className = 'msg-media' + (type === 'video_note' ? ' video-note' : '');
        if (type === 'video_note') v.loop = true;
        slot.appendChild(v);
      } else {
        const a = document.createElement('a');
        a.href = url;
        a.download = `media_${msgId}`;
        a.textContent = '📎 Скачать ' + type;
        slot.appendChild(a);
      }
    } catch (e) {
      slot.innerHTML = `<span class="media">[${escapeHtml(type)}]</span>`;
    }
  }
}

function currentView() {
  if (document.getElementById('view-messages').classList.contains('active')) return 'messages';
  if (document.getElementById('view-chats').classList.contains('active')) return 'chats';
  return 'owners';
}

function switchView(name) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.getElementById('view-' + name).classList.add('active');
  if (tg.BackButton) {
    if (name === 'owners') tg.BackButton.hide();
    else tg.BackButton.show();
  }
}

function goBack() {
  const v = currentView();
  if (v === 'messages') {
    switchView('chats');
  } else if (v === 'chats') {
    currentOwner = null;
    switchView('owners');
    loadOwners();
  } else {
    if (tg.BackButton) tg.BackButton.hide();
  }
}

function errorText(err) {
  if (err === 'forbidden') return '⛔ Доступ только для владельца бота';
  if (err === 'invalid initData' || err === 'unauthorized') return 'Ошибка авторизации';
  return 'Ошибка: ' + err;
}

async function loadOwners() {
  const list = document.getElementById('owners-list');
  list.innerHTML = '<div class="empty">Загрузка…</div>';
  try {
    const data = await api('/api/owners');
    if (data.error) {
      list.innerHTML = `<div class="empty">${escapeHtml(errorText(data.error))}</div>`;
      return;
    }
    if (!data.owners || data.owners.length === 0) {
      list.innerHTML = '<div class="empty">Пока никто не подключил бота.</div>';
      return;
    }
    list.innerHTML = '';
    data.owners.forEach(o => {
      const div = document.createElement('div');
      div.className = 'card';
      const initial = (o.name || '?').trim().charAt(0) || '?';
      const uname = o.username ? '@' + o.username : 'ID ' + o.owner_id;
      div.innerHTML = `
        <div class="avatar" data-uid="${o.owner_id}">${escapeHtml(initial)}</div>
        <div class="card-info">
          <div class="card-title">${escapeHtml(o.name)} <span class="username">${escapeHtml(uname)}</span></div>
          <div class="card-meta">${o.chats} чатов · ${o.messages} сообщений · ${formatDate(o.last_seen)}</div>
        </div>
      `;
      div.onclick = () => openOwner(o);
      list.appendChild(div);
    });
    hydrateAvatars(list);
  } catch (e) {
    list.innerHTML = '<div class="empty">Ошибка: ' + escapeHtml(e.message) + '</div>';
  }
}

async function openOwner(owner) {
  currentOwner = owner;
  const uname = owner.username ? ' @' + owner.username : ' · ID ' + owner.owner_id;
  document.getElementById('owner-title').textContent = owner.name + uname;
  setAvatarNode(document.getElementById('owner-avatar'), owner.owner_id, owner.name);
  hydrateAvatars(document.getElementById('view-chats'));
  switchView('chats');
  await loadChats(owner.owner_id);
}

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

async function openChat(chat) {
  currentChat = chat;
  currentOffset = 0;
  const uname = chat.partner_username ? ' @' + chat.partner_username : ' · ID ' + chat.chat_id;
  document.getElementById('chat-title').textContent = chat.partner_name + uname;
  setAvatarNode(document.getElementById('chat-avatar'), chat.chat_id, chat.partner_name);
  hydrateAvatars(document.getElementById('view-messages'));
  document.getElementById('messages-list').innerHTML = '';
  switchView('messages');
  await loadMessages(true);
}

async function loadMessages(firstTime) {
  const list = document.getElementById('messages-list');
  if (firstTime) list.innerHTML = '<div class="empty">Загрузка…</div>';
  try {
    const data = await api('/api/messages', {
      chat_id: currentChat.chat_id, limit: PAGE, offset: currentOffset
    });
    if (data.error) {
      list.innerHTML = `<div class="empty">${escapeHtml(errorText(data.error))}</div>`;
      return;
    }
    if (!data.messages) {
      list.innerHTML = '<div class="empty">Нет доступа</div>';
      return;
    }
    if (firstTime) list.innerHTML = '';
    if (data.messages.length === 0 && firstTime) {
      list.innerHTML = '<div class="empty">Сообщений нет</div>';
      return;
    }
    const msgs = [...data.messages].reverse();
    const ownerId = currentOwner ? currentOwner.owner_id : 0;
    msgs.forEach(m => {
      const div = document.createElement('div');
      div.className = 'message ' + (m.from_id === ownerId ? 'mine' : 'theirs');
      const isMedia = m.media_type && !['text', 'other'].includes(m.media_type);
      const fromUser = m.from_username ? ' @' + m.from_username : ' · ID ' + m.from_id;
      const deleted = m.deleted ? '<div class="badge deleted">🗑 Удалено</div>' : '';
      const edited = (m.edited && m.original_text)
        ? `<div class="original">Было: ${escapeHtml(m.original_text)}</div>` : '';
      const mediaHtml = isMedia
        ? `<div class="media-slot" data-chat="${currentChat.chat_id}" data-msg="${m.message_id}" data-type="${escapeHtml(m.media_type)}"></div>`
        : '';
      div.innerHTML = `
        ${deleted}
        <div class="from">${escapeHtml(m.from_name || '')}${escapeHtml(fromUser)}</div>
        ${edited}
        <div>${escapeHtml(m.text || '')}</div>
        ${mediaHtml}
        <div class="time">${formatTime(m.date)}</div>
      `;
      if (firstTime) list.appendChild(div);
      else list.insertBefore(div, list.firstChild);
    });
    currentOffset += data.messages.length;
    if (data.messages.length >= PAGE) addLoadMore();
    if (firstTime) window.scrollTo(0, document.body.scrollHeight);
    hydrateMedia(list);
  } catch (e) {
    list.innerHTML = '<div class="empty">Ошибка: ' + escapeHtml(e.message) + '</div>';
  }
}

function addLoadMore() {
  let btn = document.getElementById('btn-load-more');
  if (!btn) {
    btn = document.createElement('div');
    btn.id = 'btn-load-more';
    btn.className = 'load-more';
    btn.textContent = 'Загрузить ещё';
    btn.onclick = async () => {
      btn.remove();
      await loadMessages(false);
    };
    document.getElementById('messages-list').prepend(btn);
  }
}

document.getElementById('btn-back-chats').onclick = goBack;
document.getElementById('btn-back-messages').onclick = goBack;
if (tg.BackButton) tg.BackButton.onClick(goBack);

loadOwners();
