const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const initData = tg.initData;
const myId = (tg.initDataUnsafe && tg.initDataUnsafe.user && tg.initDataUnsafe.user.id) || 0;
const PAGE = 200;

let currentChatId = null;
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

function switchView(name) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.getElementById('view-' + name).classList.add('active');
}

async function loadChats() {
  const list = document.getElementById('chats-list');
  list.innerHTML = '<div class="empty">Загрузка…</div>';
  try {
    const data = await api('/api/chats');
    if (!data.chats || data.chats.length === 0) {
      list.innerHTML = '<div class="empty">Пока нет чатов, где подключён бот.</div>';
      return;
    }
    list.innerHTML = '';
    data.chats.forEach(c => {
      const div = document.createElement('div');
      div.className = 'chat';
      div.innerHTML = `
        <div class="chat-name">${escapeHtml(c.partner_name)}</div>
        <div class="chat-last">${escapeHtml(c.last_text || '…')}</div>
        <div class="chat-meta">${c.count} сообщений · ${formatDate(c.last_seen)}</div>
      `;
      div.onclick = () => openChat(c);
      list.appendChild(div);
    });
  } catch (e) {
    list.innerHTML = '<div class="empty">Ошибка загрузки: ' + escapeHtml(e.message) + '</div>';
  }
}

async function openChat(chat) {
  currentChatId = chat.chat_id;
  currentOffset = 0;
  document.getElementById('chat-title').textContent = chat.partner_name;
  document.getElementById('messages-list').innerHTML = '';
  switchView('messages');
  await loadMessages(true);
}

async function loadMessages(firstTime) {
  const list = document.getElementById('messages-list');
  if (firstTime) list.innerHTML = '<div class="empty">Загрузка…</div>';
  try {
    const data = await api('/api/messages', { chat_id: currentChatId, limit: PAGE, offset: currentOffset });
    if (!data.messages) {
      list.innerHTML = '<div class="empty">Нет доступа</div>';
      return;
    }
    if (firstTime) list.innerHTML = '';
    if (data.messages.length === 0 && firstTime) {
      list.innerHTML = '<div class="empty">Сообщений нет</div>';
      return;
    }
    // API возвращает по убыванию даты — переворачиваем
    const msgs = [...data.messages].reverse();
    msgs.forEach(m => {
      const div = document.createElement('div');
      div.className = 'message ' + (m.from_id === myId ? 'mine' : 'theirs');
      const mediaLabel = (m.media_type && !['text', 'other'].includes(m.media_type))
        ? `<span class="media">[${escapeHtml(m.media_type)}]</span>` : '';
      div.innerHTML = `
        <div class="from">${escapeHtml(m.from_name || '')}</div>
        <div>${escapeHtml(m.text || '')}${mediaLabel ? ' ' + mediaLabel : ''}</div>
        <div class="time">${formatTime(m.date)}</div>
      `;
      if (firstTime) {
        list.appendChild(div);
      } else {
        // prepend старые сообщения в начало
        list.insertBefore(div, list.firstChild);
      }
    });
    currentOffset += data.messages.length;
    if (data.messages.length >= PAGE) {
      addLoadMore();
    }
    if (firstTime) {
      window.scrollTo(0, document.body.scrollHeight);
    }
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

document.getElementById('btn-back').onclick = () => {
  currentChatId = null;
  switchView('chats');
  loadChats();
};

loadChats();
