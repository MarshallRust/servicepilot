  // Everything lives on the server now (backend/api/). The browser only keeps what's on screen.
  // The old localStorage keys are only read to offer importing what was saved before accounts.
  const OLD_WO_KEY = 'servicepilot_work_orders';
  const OLD_INV_KEY = 'servicepilot_invoices';
  const STATUSES = [
    { id: 'new', label: 'New' },
    { id: 'scheduled', label: 'Scheduled' },
    { id: 'progress', label: 'In Progress' },
    { id: 'done', label: 'Done' },
  ];
  const PRIORITY_IDS = ['low', 'normal', 'high', 'urgent'];
  const DRAG_MAX = 130;
  const ACTION_THRESHOLD = 84;

  let me = null;              // { id, name, email, role, isOwner }
  let org = null;             // { id, name }
  let csrfToken = '';         // sent with everything that changes data, see security.py
  let members = [];
  let workOrders = [];
  let invoices = [];
  let editingId = null;
  let panelAssignees = new Set();
  let panelCanStatus = true;
  let activeFilter = 'active';
  let dragState = null;
  let selectMode = false;
  let selectedIds = new Set();
  let currentPage = 'orders';
  let selectedDay = dateKey(new Date());     // the calendar's day, in every view
  let calView = (() => {                     // day, week or month, remembered in this browser
    try { const v = localStorage.getItem('servicepilot_calendar_view'); return ['day', 'week', 'month'].includes(v) ? v : 'month'; }
    catch (e) { return 'month'; }
  })();
  let invoiceItemCounter = 0;
  let lastGeneratedInvoice = null;
  let linkedWorkOrder = null;
  let editingInvoiceId = null;
  let inviteToken = null;
  let importDismissed = false;

  const isDesk = () => !!me && me.role === 'service_desk';
  const memberById = id => members.find(m => m.id === id);
  const woById = id => workOrders.find(w => w.id === Number(id));
  const assignedToMe = w => !!w && !!me && w.assignees.includes(me.id);

  function pad2(n) { return String(n).padStart(2, '0'); }
  function dateKey(d) { return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`; }
  function todayKey() { return dateKey(new Date()); }

  // ---------- Talking to the server ----------

  class ApiError extends Error {
    constructor(status, message) { super(message); this.status = status; }
  }

  // Every request goes through here. It sends the CSRF token on anything that isn't a GET,
  // and turns whatever comes back into either the data or an ApiError with a message
  // that's safe to show. A 401 in the middle of using the app means the session ran out.
  async function api(method, url, body) {
    const opts = { method, headers: {}, credentials: 'same-origin', cache: 'no-store' };
    if (method !== 'GET') opts.headers['X-CSRF-Token'] = csrfToken;
    if (body instanceof FormData) {
      opts.body = body;
    } else if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, opts);
    } catch (e) {
      throw new ApiError(0, "Couldn't reach the server. Check your connection and try again");
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (res.status === 401 && me && !url.startsWith('/api/auth/')) {
      sessionEnded();
      throw new ApiError(401, 'Your session ended. Sign in again');
    }
    if (!res.ok) {
      const detail = data && data.detail;
      throw new ApiError(res.status, typeof detail === 'string' ? detail : `Something went wrong (${res.status})`);
    }
    return data;
  }

  let toastTimer = null;
  // action is an optional button: { label, action } where action is a data-action name
  function toast(msg, kind, action) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    if (action) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'toast-btn';
      b.dataset.action = action.action;
      b.textContent = action.label;
      el.appendChild(b);
    }
    el.className = 'toast' + (kind === 'error' ? ' error' : '');
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, action ? 20000 : kind === 'error' ? 6000 : 3000);
  }

  // Disables a button while something's saving so a double tap doesn't send it twice
  async function withBusy(btn, fn) {
    if (btn) btn.disabled = true;
    try { await fn(); } finally { if (btn) btn.disabled = false; }
  }

  function val(id) { return document.getElementById(id).value.trim(); }

  function showError(id, msg) {
    const el = document.getElementById(id);
    el.textContent = msg;
    el.hidden = !msg;
  }

  // ---------- Signing in ----------

  function showAuth(mode, notice) {
    document.getElementById('app').hidden = true;
    document.getElementById('panel').classList.remove('open');
    document.getElementById('invoicePanel').classList.remove('open');
    document.getElementById('authScreen').hidden = false;
    ['signin', 'signup', 'invite'].forEach(m => { document.getElementById(m + 'Form').hidden = m !== mode; });
    const n = document.getElementById('signinNotice');
    n.textContent = notice || '';
    n.hidden = !notice;
    ['signinError', 'signupError', 'inviteError'].forEach(id => showError(id, ''));
    updateLegacyNote();
    focusIfIdle(document.getElementById({ signin: 'si-email', signup: 'su-org', invite: 'iv-password' }[mode]));
  }

  // Only moves the cursor if it isn't already in a box, so typing never ends up in the wrong field
  function focusIfIdle(el) {
    const a = document.activeElement;
    if (!a || a === document.body || !a.matches('input, textarea, select')) el.focus();
  }

  async function signedIn(data) {
    me = data.user;
    org = data.org;
    csrfToken = data.csrfToken;
    await startApp();
  }

  async function startApp() {
    document.getElementById('authScreen').hidden = true;
    document.getElementById('app').hidden = false;
    document.body.classList.toggle('is-contractor', !isDesk());
    activeFilter = isDesk() ? 'active' : 'mine';
    selectMode = false;
    selectedIds.clear();
    await refreshData();
    switchPage('orders');
    updateImportBanner();
  }

  async function refreshData() {
    const [wos, people, invs] = await Promise.all([
      api('GET', '/api/work-orders'), api('GET', '/api/members'), api('GET', '/api/invoices'),
    ]);
    workOrders = wos;
    members = people;
    invoices = invs;
  }

  function clearState() {
    pdfJob = null; readyUpload = null;
    me = null; org = null; csrfToken = '';
    workOrders = []; members = []; invoices = [];
    editingId = null; editingInvoiceId = null;
  }

  function sessionEnded() {
    clearState();
    showAuth('signin', 'Your session ended. Sign in again.');
  }

  async function signOut() {
    try { await api('POST', '/api/auth/logout'); } catch (e) { /* signing out locally either way */ }
    clearState();
    showAuth('signin', 'Signed out.');
  }

  document.getElementById('signinForm').addEventListener('submit', e => {
    e.preventDefault();
    const pw = document.getElementById('si-password');
    withBusy(e.target.querySelector('button[type=submit]'), async () => {
      try {
        const data = await api('POST', '/api/auth/login', { email: val('si-email'), password: pw.value });
        pw.value = '';
        await signedIn(data);
      } catch (err) {
        showError('signinError', err.message);
      }
    });
  });

  document.getElementById('signupForm').addEventListener('submit', e => {
    e.preventDefault();
    const pw = document.getElementById('su-password');
    withBusy(e.target.querySelector('button[type=submit]'), async () => {
      try {
        const data = await api('POST', '/api/auth/signup', {
          orgName: val('su-org'), name: val('su-name'), email: val('su-email'), password: pw.value,
        });
        pw.value = '';
        await signedIn(data);
      } catch (err) {
        showError('signupError', err.message);
      }
    });
  });

  // Invite links look like https://server/#invite=TOKEN. It's after the # so it never gets
  // sent to the server in the URL (or end up in a log), and it's wiped from the address bar right away
  async function openInvite() {
    showAuth('invite');
    document.getElementById('inviteSubmit').disabled = true;
    try {
      const info = await api('POST', '/api/auth/invite/check', { token: inviteToken });
      document.getElementById('inviteTitle').textContent = info.reset ? 'Reset your password' : `Join ${info.orgName}`;
      document.getElementById('inviteWho').textContent = info.reset
        ? `Pick a new password for ${info.email}.`
        : `${info.name}, pick a password to finish setting up your account (${info.email}).`;
      document.getElementById('iv-email').value = info.email;
      document.getElementById('inviteSubmit').disabled = false;
    } catch (err) {
      inviteToken = null;
      showAuth('signin', err.message);
    }
  }

  document.getElementById('inviteForm').addEventListener('submit', e => {
    e.preventDefault();
    const pw = document.getElementById('iv-password');
    const pw2 = document.getElementById('iv-password2');
    if (pw.value !== pw2.value) { showError('inviteError', "Those two passwords don't match"); return; }
    withBusy(document.getElementById('inviteSubmit'), async () => {
      try {
        const data = await api('POST', '/api/auth/invite/accept', { token: inviteToken, password: pw.value });
        pw.value = ''; pw2.value = '';
        inviteToken = null;
        await signedIn(data);
      } catch (err) {
        showError('inviteError', err.message);
      }
    });
  });

  // ---------- Work order list ----------

  function nextTicketNum() {
    // Only count my own WO- numbers. Work orders from PDFs keep their company's number
    // (like 20053) and shouldn't make mine jump to WO-20054. The server picks the real one
    const max = workOrders.reduce((m, w) => {
      if (!(w.num || '').startsWith('WO-')) return m;
      const n = parseInt(w.num.replace('WO-', ''), 10);
      return isNaN(n) ? m : Math.max(m, n);
    }, 0);
    return 'WO-' + String(max + 1).padStart(4, '0');
  }

  function statusLabel(id) {
    return (STATUSES.find(s => s.id === id) || {}).label || id;
  }

  function formatDate(str) {
    if (!str) return '—';
    const d = new Date(str + 'T00:00:00');
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  }

  // "14:30" -> "2:30 PM", or "2:30p" short. On-the-hour short ones drop the :00 ("9a")
  function formatTime(t, short) {
    if (!t) return '';
    const [h, m] = t.split(':').map(Number);
    const h12 = h % 12 || 12;
    if (short) return h12 + (m ? ':' + pad2(m) : '') + (h < 12 ? 'a' : 'p');
    return `${h12}:${pad2(m)} ${h < 12 ? 'AM' : 'PM'}`;
  }

  function formatCreated(ts) {
    const d = new Date(ts);
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
  }

  // Anything from the server that goes into innerHTML goes through here first, quotes
  // included, so a customer name with a " in it can't break out of an HTML attribute
  function escapeHtml(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // Status and priority end up in class names, so only ones I know about get through
  function safeStatus(s) { return STATUSES.some(x => x.id === s) ? s : 'new'; }
  function safePriority(p) { return PRIORITY_IDS.includes(p) ? p : 'normal'; }

  function initials(name) {
    const parts = String(name || '?').trim().split(/\s+/);
    return ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  }

  function assigneeStack(w) {
    const people = w.assignees.map(memberById).filter(Boolean);
    if (!people.length) return '';
    const shown = people.slice(0, 3).map(p =>
      `<span class="avatar avatar-sm" title="${escapeHtml(p.name)}">${escapeHtml(initials(p.name))}</span>`).join('');
    const more = people.length > 3 ? `<span class="avatar avatar-sm avatar-more">+${people.length - 3}</span>` : '';
    return `<div class="assignee-stack">${shown}${more}</div>`;
  }

  function filterTabs() {
    const tabs = [{ id: 'active', label: 'Active' }];
    if (!isDesk()) tabs.unshift({ id: 'mine', label: 'My jobs' });
    if (isDesk()) tabs.push({ id: 'unassigned', label: 'Unassigned' });
    return tabs.concat([
      { id: 'new', label: 'New' },
      { id: 'scheduled', label: 'Scheduled' },
      { id: 'progress', label: 'In Progress' },
      { id: 'done', label: 'Done' },
      { id: 'all', label: 'All' },
    ]);
  }

  function matchesFilter(w, f) {
    if (f === 'all') return true;
    if (f === 'active') return w.status !== 'done';
    if (f === 'mine') return assignedToMe(w) && w.status !== 'done';
    if (f === 'unassigned') return w.assignees.length === 0 && w.status !== 'done';
    return w.status === f;
  }

  function renderFilters() {
    const row = document.getElementById('filterRow');
    const tabs = filterTabs();
    if (!tabs.some(t => t.id === activeFilter)) activeFilter = tabs[0].id;
    row.innerHTML = tabs.map(t => `
      <button class="filter-tab ${activeFilter === t.id ? 'active' : ''}" data-action="set-filter" data-filter="${t.id}">
        ${t.label}<span class="count">${workOrders.filter(w => matchesFilter(w, t.id)).length}</span>
      </button>
    `).join('');

    const active = workOrders.filter(w => w.status !== 'done').length;
    document.getElementById('navCount').textContent = active;
    document.getElementById('topCount').textContent = active + ' active';
  }

  function setFilter(id) {
    activeFilter = id;
    render();
  }

  function filteredOrders() {
    return workOrders.filter(w => matchesFilter(w, activeFilter)).sort((a, b) => {
      const order = { urgent: 0, high: 1, normal: 2, low: 3 };
      if (order[a.priority] !== order[b.priority]) return order[a.priority] - order[b.priority];
      const ad = (a.appointmentDate || '9999') + (a.appointmentTime || '99:99');
      const bd = (b.appointmentDate || '9999') + (b.appointmentTime || '99:99');
      return ad.localeCompare(bd);
    });
  }

  const ICON_CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
  const ICON_FLAG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 22V4"/><path d="M4 4h14l-3 5 3 5H4"/></svg>';
  const ICON_CAL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="17" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="16" y1="2" x2="16" y2="6"/></svg>';

  function ticketMain(w) {
    return `
      <div class="ticket-main">
        <div class="ticket-customer">${w.seen === false ? '<span class="unseen-dot"></span>' : ''}${escapeHtml(w.customer || 'Unnamed customer')}</div>
        <div class="ticket-desc">${escapeHtml(w.description || 'No description')}</div>
        <div class="ticket-address">${escapeHtml(w.address || '')}${w.company ? `<span class="ticket-company">${escapeHtml(w.company)}</span>` : ''}</div>
      </div>`;
  }

  function renderList() {
    const list = document.getElementById('ticketList');
    const orders = filteredOrders();

    if (orders.length === 0) {
      const msg = activeFilter === 'mine'
        ? '<h3>Nothing assigned to you</h3><p>Jobs the service desk puts you on show up here. "All" has every job in the organization.</p>'
        : isDesk()
          ? '<h3>No work orders here</h3><p>Click "New Work Order" to create your first ticket.</p>'
          : '<h3>No work orders here</h3><p>The service desk hasn\'t added any yet.</p>';
      list.innerHTML = `<div class="empty"><div class="icon">🗂</div>${msg}</div>`;
      return;
    }

    list.innerHTML = orders.map(w => {
      const hasAppt = !!w.appointmentDate;
      const dateHtml = hasAppt
        ? `<div class="ticket-date scheduled" title="Appointment: ${formatDate(w.appointmentDate)}${w.appointmentTime ? ' at ' + formatTime(w.appointmentTime) : ''}">${ICON_CAL}${formatDate(w.appointmentDate)}${w.appointmentTime ? ' · ' + formatTime(w.appointmentTime, true) : ''}</div>`
        : `<div class="ticket-date" title="Created ${formatCreated(w.created)}">${formatDate(w.created ? dateKey(new Date(w.created)) : '')}</div>`;

      const isSelected = selectedIds.has(w.id);
      const status = safeStatus(w.status), priority = safePriority(w.priority);
      return `
      <div class="ticket-swipe" data-id="${w.id}">
        <div class="swipe-bg swipe-bg-left">${ICON_CHECK}<span>Done</span></div>
        <div class="swipe-bg swipe-bg-right"><span>Unseen</span>${ICON_FLAG}</div>
        <div class="ticket ${isSelected ? 'row-selected' : ''}" data-id="${w.id}">
          ${selectMode ? `<div class="select-box ${isSelected ? 'checked' : ''}">${isSelected ? ICON_CHECK : ''}</div>` : ''}
          <div class="ticket-num">${escapeHtml(w.num)}</div>
          <div class="priority-flag ${priority}" title="${priority} priority"></div>
          ${ticketMain(w)}
          <div class="ticket-meta">
            ${assigneeStack(w)}
            <span class="badge status-${status}">${statusLabel(status)}</span>
          </div>
          ${dateHtml}
        </div>
      </div>
    `;
    }).join('');
  }

  function render() {
    if (!me) return;
    renderFilters();
    renderList();
    renderBulkBar();
    const btn = document.getElementById('selectToggleBtn');
    btn.classList.toggle('active', selectMode);
    btn.innerHTML = selectMode
      ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg> Cancel`
      : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="3"/><polyline points="8 12 11 15 16 9"/></svg> Select`;
    document.getElementById('navCalCount').textContent = workOrders.filter(w => w.appointmentDate).length;
    document.getElementById('navInvoiceCount').textContent = invoices.length;
    document.getElementById('navTeamCount').textContent = members.filter(m => m.active).length;
    document.getElementById('navAccountName').textContent = me.name;
    document.getElementById('sideFooter').textContent = org.name + ' · v0.3';
    if (currentPage === 'calendar') renderCalendar();
    if (currentPage === 'invoices') renderInvoiceList();
    if (currentPage === 'team') renderTeam();
    if (currentPage === 'account') renderAccount();
  }

  function switchPage(page) {
    if (page === 'team' && !isDesk()) page = 'orders';
    currentPage = page;
    ['orders', 'calendar', 'invoices', 'team', 'account'].forEach(p => {
      document.getElementById(p + 'Page').classList.toggle('hidden', p !== page);
    });
    document.querySelectorAll('.nav-item[data-page]').forEach(el => {
      el.classList.toggle('active', el.dataset.page === page);
    });
    render();
  }

  // ---------- Calendar ----------
  // Three views: month (the grid plus that day's list underneath), week and day (hours down
  // the side, each job sitting at its time). selectedDay is the day every view is built around,
  // so switching views stays on the same day. Jobs with no time go in the "Any time" row.
  // Every job is drawn an hour long, since work orders don't have an end time.

  const CAL_VIEWS = ['day', 'week', 'month'];
  const CAL_VIEW_KEY = 'servicepilot_calendar_view';
  const HOUR_PX = 48;                    // how tall an hour is in week and day view
  const DAY_START = 7, DAY_END = 19;      // 7 AM to 7 PM shows, wider if a job's outside that
  const SLOT_MIN = 30;                   // clicking an empty spot books it on the half hour

  function parseKey(key) { return new Date(key + 'T00:00:00'); }
  function addDays(key, n) { const d = parseKey(key); d.setDate(d.getDate() + n); return dateKey(d); }
  function addMonths(key, n) {
    const d = parseKey(key);
    const target = new Date(d.getFullYear(), d.getMonth() + n, 1);
    const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
    target.setDate(Math.min(d.getDate(), lastDay));          // Jan 31 back a month is Dec 31, forward is Feb 28
    return dateKey(target);
  }
  function weekStart(key) { const d = parseKey(key); d.setDate(d.getDate() - d.getDay()); return dateKey(d); }
  function minutesOf(t) { const [h, m] = t.split(':').map(Number); return h * 60 + m; }
  function hhmm(minutes) { return pad2(Math.floor(minutes / 60)) + ':' + pad2(minutes % 60); }

  function calSetView(view) {
    if (!CAL_VIEWS.includes(view)) return;
    calView = view;
    try { localStorage.setItem(CAL_VIEW_KEY, view); } catch (e) { /* remembering it is just nice to have */ }
    renderCalendar();
  }

  function calStep(dir) {
    selectedDay = calView === 'month' ? addMonths(selectedDay, dir) : addDays(selectedDay, dir * (calView === 'week' ? 7 : 1));
    renderCalendar();
  }

  function calGoToday() {
    selectedDay = todayKey();
    renderCalendar();
  }

  function ordersByDate() {
    const map = {};
    workOrders.forEach(w => {
      if (!w.appointmentDate) return;
      (map[w.appointmentDate] = map[w.appointmentDate] || []).push(w);
    });
    return map;
  }

  // Jobs with a time first, earliest first. Then the any-time ones, most urgent first
  function sortByTime(list) {
    const order = { urgent: 0, high: 1, normal: 2, low: 3 };
    return [...list].sort((a, b) => {
      const ta = a.appointmentTime || '99:99', tb = b.appointmentTime || '99:99';
      return ta !== tb ? ta.localeCompare(tb) : order[a.priority] - order[b.priority];
    });
  }

  function calLabel() {
    const d = parseKey(selectedDay);
    if (calView === 'month') return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
    if (calView === 'day') return d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
    const start = parseKey(weekStart(selectedDay)), end = parseKey(addDays(weekStart(selectedDay), 6));
    const sameMonth = start.getMonth() === end.getMonth();
    return start.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + ' – ' +
      end.toLocaleDateString('en-US', sameMonth ? { day: 'numeric' } : { month: 'short', day: 'numeric' }) + ', ' + end.getFullYear();
  }

  function calChip(w) {
    const time = w.appointmentTime ? formatTime(w.appointmentTime, true) : '';
    return `<div class="cal-chip status-${safeStatus(w.status)} ${assignedToMe(w) ? 'mine' : ''}" data-id="${w.id}" title="${escapeHtml((time ? time + ' ' : '') + (w.customer || ''))}">${time ? `<span class="cal-chip-time">${time}</span>` : ''}${escapeHtml(w.customer || 'Untitled')}</div>`;
  }

  function renderCalendar() {
    const month = calView === 'month';
    document.querySelectorAll('.cal-view-btn').forEach(b => {
      b.classList.toggle('active', b.dataset.view === calView);
      b.setAttribute('aria-pressed', b.dataset.view === calView ? 'true' : 'false');
    });
    document.getElementById('calMonthLabel').textContent = calLabel();
    document.getElementById('calPrevBtn').setAttribute('aria-label', 'Previous ' + calView);
    document.getElementById('calNextBtn').setAttribute('aria-label', 'Next ' + calView);
    ['calWeekdayRow', 'calGrid', 'calAgenda'].forEach(id => { document.getElementById(id).hidden = !month; });
    document.getElementById('calTimeGrid').hidden = month;
    if (month) {
      renderMonth();
      renderAgenda();
    } else {
      const start = weekStart(selectedDay);
      renderTimeGrid(calView === 'week' ? [0, 1, 2, 3, 4, 5, 6].map(i => addDays(start, i)) : [selectedDay]);
    }
  }

  function renderMonth() {
    const sel = parseKey(selectedDay);
    const year = sel.getFullYear(), month = sel.getMonth();
    const map = ordersByDate();
    const startOffset = new Date(year, month, 1).getDay();
    const daysInThisMonth = new Date(year, month + 1, 0).getDate();
    const daysInPrevMonth = new Date(year, month, 0).getDate();

    const cells = [];
    for (let i = 0; i < startOffset; i++) {
      cells.push({ date: new Date(year, month - 1, daysInPrevMonth - startOffset + 1 + i), outside: true });
    }
    for (let d = 1; d <= daysInThisMonth; d++) cells.push({ date: new Date(year, month, d), outside: false });
    while (cells.length < 42) {
      const next = new Date(cells[cells.length - 1].date);
      next.setDate(next.getDate() + 1);
      cells.push({ date: next, outside: true });
    }

    const today = todayKey();
    const maxShow = 2;
    document.getElementById('calGrid').innerHTML = cells.map(c => {
      const key = dateKey(c.date);
      const dayOrders = sortByTime(map[key] || []);
      const extra = dayOrders.length - maxShow;
      const classes = ['cal-cell'];
      if (c.outside) classes.push('outside');
      if (key === today) classes.push('today');
      if (key === selectedDay) classes.push('selected');
      return `
        <div class="${classes.join(' ')}" data-date="${key}">
          <div class="cal-daynum" data-goto-day="${key}" title="Open this day">${c.date.getDate()}</div>
          ${dayOrders.slice(0, maxShow).map(calChip).join('')}
          ${extra > 0 ? `<div class="cal-more">+${extra} more</div>` : ''}
        </div>
      `;
    }).join('');
  }

  function renderAgenda() {
    const list = sortByTime(ordersByDate()[selectedDay] || []);
    const label = parseKey(selectedDay).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' });
    const isToday = selectedDay === todayKey();
    document.getElementById('calAgenda').innerHTML = `
      <div class="cal-agenda-header">
        <div class="cal-agenda-title">${label}${isToday ? '<span class="cal-agenda-today-tag">TODAY</span>' : ''}</div>
        ${isDesk() ? '<button class="cal-agenda-add">+ Add for this day</button>' : ''}
      </div>
      ${list.length === 0 ? `<div class="cal-agenda-empty">No appointments scheduled this day.</div>` : `
      <div class="cal-agenda-list">
        ${list.map(w => `
          <div class="ticket" data-id="${w.id}">
            <div class="ticket-num">${escapeHtml(w.num)}</div>
            <div class="priority-flag ${safePriority(w.priority)}"></div>
            ${ticketMain(w)}
            <div class="ticket-meta">${assigneeStack(w)}<span class="badge status-${safeStatus(w.status)}">${statusLabel(safeStatus(w.status))}</span></div>
            <div class="ticket-date ${w.appointmentTime ? 'scheduled' : ''}">${w.appointmentTime ? formatTime(w.appointmentTime) : 'Any time'}</div>
          </div>
        `).join('')}
      </div>`}
    `;
  }

  // Lays out one day's timed jobs. Jobs that overlap share the width side by side
  function layoutDay(list) {
    const order = { urgent: 0, high: 1, normal: 2, low: 3 };
    const evs = list.map(w => ({ w, s: minutesOf(w.appointmentTime), e: minutesOf(w.appointmentTime) + 60 }))
      .sort((a, b) => a.s - b.s || order[a.w.priority] - order[b.w.priority]);
    const out = [];
    let group = [], groupEnd = -1;
    const finish = () => {
      const lanes = [];               // when each lane frees up
      group.forEach(ev => {
        let lane = lanes.findIndex(end => end <= ev.s);
        if (lane === -1) { lane = lanes.length; lanes.push(ev.e); } else lanes[lane] = ev.e;
        ev.lane = lane;
      });
      group.forEach(ev => { ev.lanes = lanes.length; out.push(ev); });
      group = [];
      groupEnd = -1;
    };
    evs.forEach(ev => {
      if (group.length && ev.s >= groupEnd) finish();
      group.push(ev);
      groupEnd = Math.max(groupEnd, ev.e);
    });
    if (group.length) finish();
    return out;
  }

  function renderTimeGrid(days) {
    const map = ordersByDate();
    const timed = days.flatMap(k => (map[k] || []).filter(w => w.appointmentTime));
    const mins = timed.map(w => minutesOf(w.appointmentTime));
    const start = Math.min(DAY_START, ...mins.map(m => Math.floor(m / 60)));
    const end = Math.min(24, Math.max(DAY_END, ...mins.map(m => Math.ceil((m + 60) / 60))));
    const today = todayKey();
    const week = days.length > 1;
    const hours = [];
    for (let h = start; h < end; h++) hours.push(h);

    const head = days.map(k => {
      const d = parseKey(k);
      return `<div class="tg-dayhead ${k === today ? 'today' : ''}" ${week ? `data-goto-day="${k}" title="Open this day"` : ''}>
        <span class="tg-dow">${d.toLocaleDateString('en-US', { weekday: 'short' })}</span><span class="tg-dnum">${d.getDate()}</span></div>`;
    }).join('');

    const anyTime = days.map(k => `<div class="tg-anytime-cell" data-date="${k}">${sortByTime((map[k] || []).filter(w => !w.appointmentTime)).map(calChip).join('')}</div>`).join('');

    const cols = days.map(k => {
      const evs = layoutDay((map[k] || []).filter(w => w.appointmentTime)).map(ev => {
        const w = ev.w;
        return `<div class="tg-event status-${safeStatus(w.status)} ${assignedToMe(w) ? 'mine' : ''}" data-id="${w.id}"
            data-top="${(ev.s - start * 60) / 60 * HOUR_PX}" data-lane="${ev.lane}" data-lanes="${ev.lanes}"
            title="${escapeHtml(formatTime(w.appointmentTime) + ' ' + (w.customer || ''))}">
          <div class="tg-ev-time">${formatTime(w.appointmentTime, true)}</div>
          <div class="tg-ev-name">${escapeHtml(w.customer || 'Untitled')}</div>
          ${week ? '' : `<div class="tg-ev-detail">${escapeHtml([w.address, w.description].filter(Boolean).join(' · '))}</div>`}
        </div>`;
      }).join('');
      let now = '';
      if (k === today) {
        const n = new Date(), m = n.getHours() * 60 + n.getMinutes();
        if (m >= start * 60 && m < end * 60) now = `<div class="tg-now" data-top="${(m - start * 60) / 60 * HOUR_PX}"></div>`;
      }
      return `<div class="tg-col ${k === today ? 'today' : ''}" data-date="${k}">${evs}${now}</div>`;
    }).join('');

    const box = document.getElementById('calTimeGrid');
    box.innerHTML = `
      <div class="tg ${week ? 'tg-week' : 'tg-day'}" data-start="${start}">
        <div class="tg-row tg-head"><div class="tg-gutter"></div>${head}</div>
        <div class="tg-row tg-anytime"><div class="tg-gutter tg-anytime-label">Any<br>time</div>${anyTime}</div>
        <div class="tg-row tg-body">
          <div class="tg-gutter tg-hours">${hours.map(h => `<div class="tg-hour-label">${formatTime(pad2(h) + ':00', true)}</div>`).join('')}</div>
          ${cols}
        </div>
      </div>`;

    // Positions get set here rather than in an inline style attribute, because the page's security policy
    // doesn't allow inline styles (security.py)
    const tg = box.querySelector('.tg');
    tg.style.setProperty('--cols', days.length);
    tg.style.setProperty('--hour', HOUR_PX + 'px');
    tg.style.setProperty('--hours', end - start);
    box.querySelectorAll('.tg-event').forEach(el => {
      const lanes = Number(el.dataset.lanes), lane = Number(el.dataset.lane);
      el.style.top = el.dataset.top + 'px';
      el.style.height = (HOUR_PX - 3) + 'px';
      el.style.left = `calc(${lane * 100 / lanes}% + 2px)`;
      el.style.width = `calc(${100 / lanes}% - 4px)`;
    });
    box.querySelectorAll('.tg-now').forEach(el => { el.style.top = el.dataset.top + 'px'; });
  }

  document.getElementById('calendarPage').addEventListener('click', e => {
    const goto = e.target.closest('[data-goto-day]');
    if (goto) { selectedDay = goto.dataset.gotoDay; calSetView('day'); return; }
    const job = e.target.closest('.cal-chip, .tg-event');
    if (job) { openPanel(Number(job.dataset.id)); return; }
    const addBtn = e.target.closest('.cal-agenda-add');
    if (addBtn) { if (isDesk()) openPanel(null, selectedDay); return; }
    const ticket = e.target.closest('.ticket');
    if (ticket) { openPanel(Number(ticket.dataset.id)); return; }
    const cell = e.target.closest('.cal-cell');
    if (cell) { selectedDay = cell.dataset.date; renderCalendar(); return; }
    // An empty spot in week or day view: the service desk books a job right there
    const col = e.target.closest('.tg-col');
    if (col && isDesk()) {
      const start = Number(col.closest('.tg').dataset.start);
      const y = e.clientY - col.getBoundingClientRect().top;
      const minutes = Math.min(23 * 60 + 30, start * 60 + Math.floor(y / HOUR_PX * 60 / SLOT_MIN) * SLOT_MIN);
      openPanel(null, col.dataset.date, hhmm(minutes));
      return;
    }
    const anyTime = e.target.closest('.tg-anytime-cell');
    if (anyTime && isDesk()) openPanel(null, anyTime.dataset.date);
  });

  // Keeps the red "now" line in the right place while the page sits open
  setInterval(() => { if (me && currentPage === 'calendar' && calView !== 'month') renderCalendar(); }, 60 * 1000);

  // ---------- Select mode and bulk actions (service desk only) ----------

  function renderBulkBar() {
    const bar = document.getElementById('bulkBar');
    if (!selectMode) { bar.style.display = 'none'; return; }
    bar.style.display = 'flex';
    const visible = filteredOrders().map(w => w.id);
    const allSelected = visible.length > 0 && visible.every(id => selectedIds.has(id));
    bar.innerHTML = `
      <div class="bulk-left">
        <div class="select-box select-all-box ${allSelected ? 'checked' : ''}" data-action="toggle-select-all">${allSelected ? ICON_CHECK : ''}</div>
        <span class="bulk-count">${selectedIds.size} selected</span>
      </div>
      <div class="bulk-actions">
        <span class="bulk-label">Mark as:</span>
        ${STATUSES.map(s => `<button class="bulk-status-btn" data-action="bulk-status" data-status="${s.id}" ${selectedIds.size === 0 ? 'disabled' : ''}>${s.label}</button>`).join('')}
        <button class="bulk-cancel" data-action="toggle-select">Cancel</button>
      </div>
    `;
  }

  function toggleSelectMode() {
    if (!isDesk()) return;
    selectMode = !selectMode;
    selectedIds.clear();
    render();
  }

  function toggleSelect(id) {
    if (selectedIds.has(id)) selectedIds.delete(id);
    else selectedIds.add(id);
    render();
  }

  function toggleSelectAll() {
    const visible = filteredOrders().map(w => w.id);
    const allSelected = visible.length > 0 && visible.every(id => selectedIds.has(id));
    if (allSelected) visible.forEach(id => selectedIds.delete(id));
    else visible.forEach(id => selectedIds.add(id));
    render();
  }

  async function bulkSetStatus(status) {
    if (selectedIds.size === 0) return;
    const ids = [...selectedIds];
    try {
      await api('POST', '/api/work-orders/bulk-status', { ids, status });
      workOrders.forEach(w => { if (selectedIds.has(w.id)) w.status = status; });
      selectedIds.clear();
      render();
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  // ---------- Swipe gestures ----------
  const ticketListEl = document.getElementById('ticketList');

  ticketListEl.addEventListener('pointerdown', e => {
    if (selectMode) return;
    const card = e.target.closest('.ticket');
    if (!card) return;
    dragState = { id: Number(card.dataset.id), el: card, wrap: card.closest('.ticket-swipe'), startX: e.clientX, dx: 0, moved: false };
    card.style.transition = 'none';
  });

  document.addEventListener('pointermove', e => {
    if (!dragState) return;
    const dx = e.clientX - dragState.startX;
    if (Math.abs(dx) > 4) dragState.moved = true;
    dragState.dx = Math.max(-DRAG_MAX, Math.min(DRAG_MAX, dx));
    applyDragVisual(dragState);
  });

  document.addEventListener('pointerup', endDrag);
  document.addEventListener('pointercancel', endDrag);

  function endDrag() {
    if (!dragState) return;
    const { id, dx, moved, el } = dragState;
    if (moved && Math.abs(dx) > ACTION_THRESHOLD) {
      if (dx > 0) markDone(id);
      else markUnseen(id);
    }
    resetDragVisual(dragState);
    if (moved) {
      el.dataset.suppressClick = '1';
      setTimeout(() => { delete el.dataset.suppressClick; }, 0);
    }
    dragState = null;
  }

  function applyDragVisual(state) {
    state.el.style.transform = `translateX(${state.dx}px)`;
    const leftBg = state.wrap.querySelector('.swipe-bg-left');
    const rightBg = state.wrap.querySelector('.swipe-bg-right');
    if (state.dx > 0) {
      leftBg.style.opacity = Math.min(state.dx / ACTION_THRESHOLD, 1);
      rightBg.style.opacity = 0;
    } else if (state.dx < 0) {
      rightBg.style.opacity = Math.min(-state.dx / ACTION_THRESHOLD, 1);
      leftBg.style.opacity = 0;
    } else {
      leftBg.style.opacity = 0;
      rightBg.style.opacity = 0;
    }
  }

  function resetDragVisual(state) {
    state.el.style.transition = 'transform 0.2s ease';
    state.el.style.transform = 'translateX(0)';
    const leftBg = state.wrap.querySelector('.swipe-bg-left');
    const rightBg = state.wrap.querySelector('.swipe-bg-right');
    leftBg.style.transition = 'opacity 0.2s ease';
    rightBg.style.transition = 'opacity 0.2s ease';
    leftBg.style.opacity = 0;
    rightBg.style.opacity = 0;
  }

  ticketListEl.addEventListener('click', e => {
    const card = e.target.closest('.ticket');
    if (!card) return;
    const id = Number(card.dataset.id);
    if (selectMode) { toggleSelect(id); return; }
    if (card.dataset.suppressClick) return;
    openPanel(id);
  });

  // Swiping saves right away and puts it back if the server says no
  async function markDone(id) {
    const w = woById(id);
    if (!w) return;
    if (!isDesk() && !assignedToMe(w)) {
      toast("Only the people on this job can mark it done", 'error');
      return;
    }
    const before = w.status;
    w.status = 'done';
    render();
    try {
      Object.assign(w, await api('PATCH', `/api/work-orders/${id}`, { status: 'done' }));
    } catch (e) {
      w.status = before;
      toast(e.message, 'error');
    }
    render();
  }

  async function markUnseen(id) {
    const w = woById(id);
    if (!w) return;
    w.seen = false;
    render();
    try {
      await api('PUT', `/api/work-orders/${id}/seen`, { seen: false });
    } catch (e) {
      w.seen = true;
      toast(e.message, 'error');
      render();
    }
  }

  // ---------- Panel ----------
  function renderStatusRow(selected) {
    const row = document.getElementById('statusRow');
    row.classList.toggle('locked', !panelCanStatus);
    row.innerHTML = STATUSES.map(s => `
      <div class="status-pill status-${s.id} ${selected === s.id ? 'selected' : ''}" data-status="${s.id}" data-action="select-status">
        ${s.label}
      </div>
    `).join('');
  }

  function selectStatus(id) {
    if (!panelCanStatus) return;
    document.querySelectorAll('.status-pill').forEach(el => {
      el.classList.toggle('selected', el.dataset.status === id);
    });
  }

  function getSelectedStatus() {
    const el = document.querySelector('.status-pill.selected');
    return el ? el.dataset.status : 'new';
  }

  function renderAssigneePicker() {
    const picker = document.getElementById('assigneePicker');
    const hint = document.getElementById('assigneeHint');
    if (isDesk()) {
      const contractors = members.filter(m => m.role === 'contractor' && (m.active || panelAssignees.has(m.id)));
      if (!contractors.length) {
        picker.innerHTML = '';
        hint.textContent = 'No contractors yet. Add them on the Team page.';
        return;
      }
      hint.textContent = panelAssignees.size ? '' : 'Tap everyone who should work this job.';
      picker.innerHTML = contractors.map(m => `
        <button type="button" class="assignee-chip ${panelAssignees.has(m.id) ? 'selected' : ''}" data-action="toggle-assignee" data-id="${m.id}" ${m.active ? '' : 'disabled'}>
          <span class="avatar avatar-sm">${escapeHtml(initials(m.name))}</span>${escapeHtml(m.name)}${m.pending ? '<span class="chip-note">invite pending</span>' : ''}${m.active ? '' : '<span class="chip-note">deactivated</span>'}
        </button>`).join('');
    } else {
      const people = [...panelAssignees].map(memberById).filter(Boolean);
      hint.textContent = people.length ? '' : 'Nobody yet';
      picker.innerHTML = people.map(m => `
        <span class="assignee-chip static ${m.id === me.id ? 'selected' : ''}">
          <span class="avatar avatar-sm">${escapeHtml(initials(m.name))}</span>${escapeHtml(m.name)}${m.id === me.id ? '<span class="chip-note">you</span>' : ''}
        </span>`).join('');
    }
  }

  function toggleAssignee(id) {
    if (!isDesk()) return;
    if (panelAssignees.has(id)) panelAssignees.delete(id);
    else panelAssignees.add(id);
    renderAssigneePicker();
  }

  const EDIT_FIELDS = ['f-customer', 'f-company', 'f-num', 'f-phone', 'f-priority', 'f-address', 'f-description', 'f-appointment'];

  function openPanel(id, prefillAppointment, prefillTime) {
    if (!id && !isDesk()) return;
    const w = id ? woById(id) : null;
    if (id && !w) return;
    editingId = w ? w.id : null;
    const desk = isDesk();
    const mine = assignedToMe(w);
    panelCanStatus = desk || mine;
    panelAssignees = new Set(w ? w.assignees : []);
    const panel = document.getElementById('panel');

    document.getElementById('f-customer').style.borderColor = '';
    if (w) {
      document.getElementById('panelLabel').textContent = w.num;
      document.getElementById('panelTitle').textContent = desk ? 'Edit Work Order' : 'Work Order';
      document.getElementById('f-customer').value = w.customer || '';
      document.getElementById('f-company').value = w.company || '';
      document.getElementById('f-num').value = w.num || '';
      document.getElementById('f-phone').value = w.phone || '';
      document.getElementById('f-address').value = w.address || '';
      document.getElementById('f-description').value = w.description || '';
      document.getElementById('f-priority').value = safePriority(w.priority);
      document.getElementById('f-created').value = formatCreated(w.created);
      document.getElementById('f-appointment').value = w.appointmentDate || '';
      document.getElementById('f-appt-time').value = w.appointmentTime || '';
      renderStatusRow(w.status);
      document.getElementById('uploadNote').hidden = true;

      if (w.seen === false) {
        w.seen = true;
        api('PUT', `/api/work-orders/${w.id}/seen`, { seen: true }).catch(() => {});
        render();
      }
    } else {
      document.getElementById('panelLabel').textContent = nextTicketNum();
      document.getElementById('panelTitle').textContent = 'Create Work Order';
      ['f-customer', 'f-company', 'f-num', 'f-phone', 'f-address', 'f-description'].forEach(f => { document.getElementById(f).value = ''; });
      document.getElementById('f-priority').value = 'normal';
      document.getElementById('f-created').value = formatCreated(Date.now());
      document.getElementById('f-appointment').value = prefillAppointment || '';
      document.getElementById('f-appt-time').value = prefillTime || '';
      renderStatusRow('new');
      resetUpload();
      if (pdfJob) setUploadBox('loading', 'Reading ' + pdfJob.name, 'Checking on it');
      if (readyUpload) { applyUploadResult(readyUpload.result, readyUpload.name); readyUpload = null; }
    }

    // Contractors can look at every job but only change the status of their own (see work_orders.py)
    EDIT_FIELDS.forEach(f => { document.getElementById(f).disabled = !desk; });
    closeTimePicker();
    renderTimeField();             // the time button: only the service desk, and only once there's a date
    const note = document.getElementById('readonlyNote');
    note.hidden = desk;
    note.textContent = mine
      ? "You're on this job. You can change its status and bill it. Everything else is up to the service desk."
      : `You can see every job in ${org.name}, but only the people on this one can change it.`;
    document.getElementById('saveBtn').hidden = !panelCanStatus;
    document.getElementById('saveBtn').textContent = desk ? 'Save Work Order' : 'Save status';
    document.getElementById('deleteBtn').style.display = desk && w ? 'block' : 'none';
    document.getElementById('pdfUploadSection').style.display = desk && !w ? 'flex' : 'none';
    document.getElementById('formDivider').style.display = desk && !w ? 'flex' : 'none';
    document.getElementById('billJobBtn').style.display = w && panelCanStatus ? 'flex' : 'none';
    renderAssigneePicker();

    panel.classList.add('open');
    if (!w) setTimeout(() => focusIfIdle(document.getElementById('f-customer')), 220);
  }

  function closePanel() {
    document.getElementById('panel').classList.remove('open');
    editingId = null;
    render();
  }

  function replaceWo(updated) {
    const i = workOrders.findIndex(x => x.id === updated.id);
    if (i >= 0) workOrders[i] = updated;
    else workOrders.unshift(updated);
  }

  async function saveTicket() {
    const desk = isDesk();
    const appointmentDate = document.getElementById('f-appointment').value;
    const appointmentTime = appointmentDate ? document.getElementById('f-appt-time').value : '';
    let status = getSelectedStatus();
    if (desk && appointmentDate && status === 'new') status = 'scheduled';
    const btn = document.getElementById('saveBtn');

    if (!desk) {
      if (!editingId) return;
      await withBusy(btn, async () => {
        try {
          replaceWo(await api('PATCH', `/api/work-orders/${editingId}`, { status }));
          closePanel();
        } catch (e) {
          toast(e.message, 'error');
        }
      });
      return;
    }

    const customer = val('f-customer');
    if (!customer) {
      document.getElementById('f-customer').focus();
      document.getElementById('f-customer').style.borderColor = 'var(--red)';
      return;
    }
    const data = {
      customer,
      company: val('f-company'),
      // Blank on a new one gets the next WO number. Blank on an existing one keeps its number
      num: val('f-num'),
      phone: val('f-phone'),
      address: val('f-address'),
      description: document.getElementById('f-description').value.trim(),
      priority: document.getElementById('f-priority').value,
      status,
      appointmentDate,
      appointmentTime,
      // Deactivated people can't be on a job anymore, so they drop off when it's saved
      assigneeIds: [...panelAssignees].filter(id => (memberById(id) || {}).active),
    };

    await withBusy(btn, async () => {
      try {
        if (editingId) {
          replaceWo(await api('PATCH', `/api/work-orders/${editingId}`, data));
        } else {
          workOrders.unshift(await api('POST', '/api/work-orders', {
            ...data,
            source: uploaded ? uploaded.method : 'manual',
            // Which PDF read it came from, so the reader learns from whatever got fixed (backend/reads.py)
            readId: uploaded && uploaded.readId ? uploaded.readId : undefined,
          }));
        }
        closePanel();
      } catch (e) {
        toast(e.message, 'error');
      }
    });
  }

  async function deleteTicket() {
    if (!editingId) return;
    if (!confirm('Delete this work order? This cannot be undone.')) return;
    try {
      await api('DELETE', `/api/work-orders/${editingId}`);
      workOrders = workOrders.filter(x => x.id !== editingId);
      closePanel();
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  // ---------- Appointment time picker ----------
  // Hour buttons and minute buttons instead of the browser's own time box, which looks
  // different on every device. The time itself lives in the hidden #f-appt-time as HH:MM
  // (24 hour), which is what the server takes. Blank means any time that day.

  const TP_HOURS = [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21];   // 6 AM to 9 PM
  const TP_MINS = [0, 15, 30, 45];

  function apptTime() { return document.getElementById('f-appt-time').value; }

  function hourLabel(h) { return `${h % 12 || 12} ${h < 12 ? 'AM' : 'PM'}`; }

  function setApptTime(t) {
    document.getElementById('f-appt-time').value = t || '';
    renderTimeField();
  }

  function renderTimeField() {
    const t = apptTime();
    const hasDate = !!document.getElementById('f-appointment').value;
    const btn = document.getElementById('timeField');
    btn.textContent = !hasDate ? 'Pick a date first' : (t ? formatTime(t) : 'Any time');
    btn.classList.toggle('empty', !t || !hasDate);
    btn.disabled = !hasDate || !isDesk();
    if (btn.disabled) closeTimePicker();
    const [h, m] = t ? t.split(':').map(Number) : [null, null];
    // A time from before that isn't on the buttons (like 10:48 PM) gets a button of its own
    const hours = h === null || TP_HOURS.includes(h) ? TP_HOURS : [...TP_HOURS, h].sort((a, b) => a - b);
    const mins = m === null || TP_MINS.includes(m) ? TP_MINS : [...TP_MINS, m].sort((a, b) => a - b);
    document.getElementById('tpHours').innerHTML = hours.map(x =>
      `<button type="button" class="tp-chip ${x === h ? 'on' : ''}" data-action="time-hour" data-hour="${x}">${hourLabel(x)}</button>`).join('');
    document.getElementById('tpMins').innerHTML = mins.map(x =>
      `<button type="button" class="tp-chip ${x === m ? 'on' : ''}" data-action="time-min" data-min="${x}" ${h === null ? 'disabled' : ''}>:${pad2(x)}</button>`).join('');
  }

  function toggleTimePicker() {
    const picker = document.getElementById('timePicker');
    if (!picker.hidden) { closeTimePicker(); return; }
    renderTimeField();
    picker.hidden = false;
    document.getElementById('timeField').classList.add('open');
    document.getElementById('timeField').setAttribute('aria-expanded', 'true');
  }

  function closeTimePicker() {
    document.getElementById('timePicker').hidden = true;
    document.getElementById('timeField').classList.remove('open');
    document.getElementById('timeField').setAttribute('aria-expanded', 'false');
    const other = document.getElementById('tpOther');
    other.value = '';
    other.classList.remove('bad');
  }

  // Picking an hour keeps the minutes you had (or :00) and leaves it open to pick minutes.
  // Picking minutes finishes it
  function pickHour(h) {
    const t = apptTime();
    setApptTime(pad2(h) + ':' + (t ? t.split(':')[1] : '00'));
  }

  function pickMinute(m) {
    const t = apptTime();
    if (!t) return;
    setApptTime(t.split(':')[0] + ':' + pad2(m));
    closeTimePicker();
  }

  function anyTime() {
    setApptTime('');
    closeTimePicker();
  }

  // "10:30 pm", "1030p", "22:30" or just "7" -> HH:MM. With no AM or PM, 1 to 5 is taken as
  // the afternoon and 6 to 11 as the morning, since that's when jobs happen
  function parseTime(text) {
    const m = String(text).trim().toLowerCase().match(/^(\d{1,2})(?::?(\d{2}))?\s*([ap])?\.?\s*m?\.?$/);
    if (!m) return null;
    let h = Number(m[1]);
    const min = Number(m[2] || 0);
    if (min > 59) return null;
    if (m[3]) {
      if (h < 1 || h > 12) return null;
      h = (h % 12) + (m[3] === 'p' ? 12 : 0);
    } else if (h > 23) {
      return null;
    } else if (h >= 1 && h <= 5) {
      h += 12;
    }
    return pad2(h) + ':' + pad2(min);
  }

  function applyOtherTime() {
    const el = document.getElementById('tpOther');
    if (!el.value.trim()) return;
    const t = parseTime(el.value);
    el.classList.toggle('bad', !t);
    if (t) { setApptTime(t); closeTimePicker(); }
  }

  document.getElementById('tpOther').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); applyOtherTime(); }
  });
  document.getElementById('tpOther').addEventListener('change', applyOtherTime);
  document.getElementById('f-appointment').addEventListener('input', renderTimeField);
  document.getElementById('f-appointment').addEventListener('change', renderTimeField);

  // Clicking anywhere else closes it. composedPath, because picking an hour redraws the
  // buttons before this runs, and the one that was clicked isn't on the page anymore
  document.addEventListener('click', e => {
    if (document.getElementById('timePicker').hidden) return;
    if (e.composedPath().some(n => n.id === 'timePicker' || n.id === 'timeField')) return;
    closeTimePicker();
  });

  // ---------- PDF upload ----------
  // Sends the PDF to the server (backend/parsers/), which reads it and sends back
  // a work order to fill the form with. Nothing gets saved until you hit Save.

  let uploaded = null;   // { num, method, readId } from the last PDF. readId goes back with Save

  function resetUpload() {
    uploaded = null;
    const box = document.getElementById('pdfUploadSection');
    box.classList.remove('loading', 'error', 'done');
    document.getElementById('pdfUploadTitle').textContent = 'Upload a work order PDF';
    document.getElementById('pdfUploadSubtitle').textContent = "Auto-fill this form from any company's PDF, emailed or scanned";
    document.getElementById('pdfInput').value = '';
    document.getElementById('uploadNote').hidden = true;
  }

  function pickPdf() {
    document.getElementById('pdfInput').click();
  }

  function setUploadBox(state, title, subtitle) {
    const box = document.getElementById('pdfUploadSection');
    box.classList.remove('loading', 'error', 'done');
    if (state) box.classList.add(state);
    document.getElementById('pdfUploadTitle').textContent = title;
    document.getElementById('pdfUploadSubtitle').textContent = subtitle;
  }

  const READ_BY = {
    catalyst: 'Read with the Catalyst reader',
    keywords: 'Read from the labels on the form',
    model: 'Read by the AI model',
  };

  // The server reads PDFs in the background (backend/jobs.py). Uploading gets a job id back right
  // away, then this asks how it's going every couple seconds. You can close the form and keep
  // working. When it's done it fills the form in, or if the form's closed it pops up a message
  // with a button to open it.
  let pdfJob = null;        // { id, name } of the PDF being read
  let readyUpload = null;   // { result, name } finished while the form was closed
  const POLL_MS = 1500;
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  async function uploadPdf(file) {
    if (!file) return;
    resetUpload();
    readyUpload = null;
    setUploadBox('loading', 'Sending ' + file.name + '...', '');

    const form = new FormData();
    form.append('file', file);
    let res;
    try {
      res = await api('POST', '/api/parse-work-order', form);
    } catch (e) {
      setUploadBox('error', "Couldn't read that PDF", e.message);
      return;
    }
    pdfJob = { id: res.jobId, name: file.name };
    showJobStatus({ status: 'waiting', ahead: 0 });
    pollJob(res.jobId);
  }

  async function pollJob(id) {
    while (pdfJob && pdfJob.id === id && me) {
      let s;
      try {
        s = await api('GET', `/api/parse-work-order/${encodeURIComponent(id)}`);
      } catch (e) {
        if (e.status === 401) return;
        if (e.status === 0) { await sleep(POLL_MS * 2); continue; }   // lost connection for a second, keep trying
        jobFinished(id, { status: 'failed', error: e.message });
        return;
      }
      if (s.status === 'done' || s.status === 'failed') { jobFinished(id, s); return; }
      showJobStatus(s);
      await sleep(POLL_MS);
    }
  }

  function jobMessage(s) {
    if (s.status === 'waiting') return s.ahead ? `Waiting behind ${s.ahead} other PDF${s.ahead === 1 ? '' : 's'}` : 'Starting';
    if (s.status === 'waiting_for_ai') return s.aiAhead ? `It needs the AI reader, which is busy with ${s.aiAhead} other PDF${s.aiAhead === 1 ? '' : 's'}` : 'It needs the AI reader';
    if (s.status === 'ai') return 'The AI reader has it. That can take up to a minute';
    return 'Reading it now';
  }

  // True when the New Work Order form is open, which is the only place the upload box shows
  function uploadFormOpen() {
    return isDesk() && editingId === null && document.getElementById('panel').classList.contains('open');
  }

  function showJobStatus(s) {
    if (pdfJob && uploadFormOpen()) {
      setUploadBox('loading', 'Reading ' + pdfJob.name, jobMessage(s) + '. You can close this and keep working');
    }
  }

  function jobFinished(id, s) {
    if (!pdfJob || pdfJob.id !== id) return;
    const name = pdfJob.name;
    pdfJob = null;
    if (s.status === 'done') {
      if (uploadFormOpen()) applyUploadResult(s.result, name);
      else {
        readyUpload = { result: s.result, name };
        toast(`Finished reading ${name}`, '', { label: 'Open it', action: 'open-ready-upload' });
      }
    } else if (uploadFormOpen()) {
      setUploadBox('error', "Couldn't read " + name, s.error || 'Something went wrong');
      // Filled in by hand from this PDF, it's still the right answer for it
      if (s.readId) uploaded = { num: '', method: 'manual', readId: s.readId };
    } else {
      toast(`Couldn't read ${name}: ${s.error || 'something went wrong'}`, 'error');
    }
  }

  function applyUploadResult(body, name) {
    const w = body.workOrder;
    uploaded = { num: w.num, method: body.method, readId: body.readId || null };
    document.getElementById('panelLabel').textContent = w.num || nextTicketNum();
    document.getElementById('f-customer').value = w.customer || '';
    document.getElementById('f-company').value = w.company || '';
    document.getElementById('f-num').value = w.num || '';
    document.getElementById('f-phone').value = w.phone || '';
    document.getElementById('f-address').value = w.address || '';
    document.getElementById('f-description').value = w.description || '';
    document.getElementById('f-priority').value = safePriority(w.priority);
    document.getElementById('f-customer').style.borderColor = '';

    const how = READ_BY[body.method] || 'Read';
    setUploadBox('done', 'Filled in from ' + name, how + (body.source === 'ocr' ? ', from a scan' : '') + '. Check it over, then hit Save');

    const notes = [...body.warnings];
    if (w.num && workOrders.some(x => x.num === w.num && (x.company || '') === (w.company || ''))) {
      notes.unshift('Work order ' + w.num + ' is already in the app. Saving this makes a second copy');
    }
    if (body.source === 'ocr') notes.push('This was a scan, so look over the spelling and numbers');
    showUploadNote(notes);
  }

  function showUploadNote(notes) {
    const el = document.getElementById('uploadNote');
    if (!notes.length) { el.hidden = true; return; }
    el.innerHTML = '<strong>Double check</strong><ul>' + notes.map(n => '<li>' + escapeHtml(n) + '</li>').join('') + '</ul>';
    el.hidden = false;
  }

  document.getElementById('pdfInput').addEventListener('change', e => uploadPdf(e.target.files[0]));

  // Dragging a PDF onto the box works too
  (function () {
    const box = document.getElementById('pdfUploadSection');
    box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('dragover'); });
    box.addEventListener('dragleave', () => box.classList.remove('dragover'));
    box.addEventListener('drop', e => {
      e.preventDefault();
      box.classList.remove('dragover');
      if (isDesk()) uploadPdf(e.dataTransfer.files[0]);
    });
  })();

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (document.getElementById('panel').classList.contains('open')) closePanel();
      else if (document.getElementById('invoicePanel').classList.contains('open')) closeInvoicePanel();
      else if (selectMode) toggleSelectMode();
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n' && me && isDesk()) {
      e.preventDefault();
      openPanel();
    }
  });

  // ---------- Invoices ----------
  function nextInvoiceNum() {
    return invoices.reduce((m, i) => Math.max(m, i.num || 0), 100) + 1;
  }

  function invFmtMoney(n) {
    if (isNaN(n)) n = 0;
    return '$' + Number(n).toFixed(2);
  }

  function invFmtDateDisplay(iso) {
    if (!iso) return '—';
    const d = new Date(iso + 'T00:00:00');
    return d.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' });
  }

  function invLabel(num) {
    return 'INV-' + String(num).padStart(4, '0');
  }

  function updateInvLinkedTag() {
    const tag = document.getElementById('invLinkedTag');
    if (linkedWorkOrder && linkedWorkOrder.num) {
      tag.style.display = 'flex';
      tag.textContent = `Linked to work order ${linkedWorkOrder.num}`;
    } else {
      tag.style.display = 'none';
    }
  }

  function makeInvoiceItemRow(prefill) {
    invoiceItemCounter++;
    const id = 'inv-item-' + invoiceItemCounter;
    const wrap = document.createElement('div');
    wrap.className = 'item-card';
    wrap.id = id;
    wrap.innerHTML = `
      <div class="item-row">
        <div class="field">
          <label>What you bought</label>
          <input type="text" class="itemDesc" maxlength="200" placeholder="2.4 gallon toilet fill valve" value="${prefill ? escapeHtml(prefill.desc || '') : ''}">
        </div>
        <div class="field-row-2">
          <div class="field"><label>Qty</label><input type="number" class="itemQty" min="0" step="1" value="${prefill ? Number(prefill.qty) || 0 : 1}"></div>
          <div class="field"><label>Cost each</label><input type="number" class="itemCost" min="0" step="0.01" value="${prefill ? (Number(prefill.cost) || 0).toFixed(2) : '0.00'}"></div>
        </div>
        <div class="field">
          <label>Type</label>
          <select class="itemType">
            <option value="Part">Part</option>
            <option value="Labor">Labor</option>
            <option value="Labor billed to tenant">Billed to tenant</option>
          </select>
        </div>
        <div class="item-amount-row">
          <span class="item-amount-display">$0.00</span>
          <button class="remove-item-btn" type="button">Remove</button>
        </div>
      </div>
    `;
    document.getElementById('invItemsContainer').appendChild(wrap);
    if (prefill) wrap.querySelector('.itemType').value = prefill.type || 'Part';

    const qtyEl = wrap.querySelector('.itemQty');
    const costEl = wrap.querySelector('.itemCost');
    const amountEl = wrap.querySelector('.item-amount-display');
    const removeBtn = wrap.querySelector('.remove-item-btn');

    function recalc() {
      const qty = parseFloat(qtyEl.value) || 0;
      const cost = parseFloat(costEl.value) || 0;
      amountEl.textContent = invFmtMoney(qty * cost);
    }
    qtyEl.addEventListener('input', recalc);
    costEl.addEventListener('input', recalc);
    removeBtn.addEventListener('click', () => wrap.remove());
    recalc();
    return wrap;
  }

  function invCollectItems() {
    return Array.from(document.getElementById('invItemsContainer').querySelectorAll('.item-card')).map(card => {
      const desc = card.querySelector('.itemDesc').value.trim();
      const qty = parseFloat(card.querySelector('.itemQty').value) || 0;
      const cost = parseFloat(card.querySelector('.itemCost').value) || 0;
      const type = card.querySelector('.itemType').value;
      return { desc, qty, cost, type };
    }).filter(i => i.desc || i.qty * i.cost > 0);
  }

  function renderInvoiceReceipt(data) {
    const rows = [];
    rows.push(`
      <tr>
        <td><strong>Labor</strong><span class="desc-sub">${escapeHtml(data.labor.desc || 'No description provided')}</span></td>
        <td class="num">${Number(data.labor.hours)}</td>
        <td class="num">${invFmtMoney(data.labor.rate)}</td>
        <td class="num">${invFmtMoney(data.labor.amount)}</td>
      </tr>
    `);
    data.items.forEach(item => {
      rows.push(`
        <tr>
          <td><strong>${escapeHtml(item.desc || 'Untitled item')}</strong><span class="type-badge">${escapeHtml(item.type)}</span></td>
          <td class="num">${Number(item.qty)}</td>
          <td class="num">${invFmtMoney(item.cost)}</td>
          <td class="num">${invFmtMoney(item.amount)}</td>
        </tr>
      `);
    });

    document.getElementById('invReceipt').innerHTML = `
      <div class="eyebrow">Invoice</div>
      <h3>${invLabel(Number(data.num))}${data.workOrderNum ? ` <span class="inv-wo-ref">· ${escapeHtml(data.workOrderNum)}</span>` : ''}</h3>
      <div class="inv-meta">
        <span>Bill to</span><strong>${escapeHtml(data.custName || '—')}</strong>
        <span>Email</span><span>${escapeHtml(data.custEmail || '—')}</span>
        <span>Job location</span><span>${escapeHtml(data.jobAddress || '—')}</span>
        <span>Date</span><span>${invFmtDateDisplay(data.woDate)}</span>
        <span>Payment due</span><span>${invFmtDateDisplay(data.dueDate)}</span>
      </div>
      <table>
        <thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th></tr></thead>
        <tbody>${rows.join('')}</tbody>
      </table>
      <div class="totals">
        <div class="totals-row grand"><span>Total due</span><span>${invFmtMoney(data.total)}</span></div>
      </div>
      ${data.notes ? `<div class="inv-notes"><strong>Notes / Terms</strong><br>${escapeHtml(data.notes)}</div>` : ''}
    `;
  }

  function openInvoicePanel(existingInvoiceId, fromWorkOrder) {
    editingInvoiceId = existingInvoiceId || null;
    linkedWorkOrder = fromWorkOrder || null;

    const itemsContainer = document.getElementById('invItemsContainer');
    itemsContainer.innerHTML = '';
    invoiceItemCounter = 0;
    lastGeneratedInvoice = null;
    document.getElementById('invReceiptWrap').style.display = 'none';
    document.getElementById('inv-laborDesc').style.borderColor = '';

    if (existingInvoiceId) {
      const inv = invoices.find(x => x.id === Number(existingInvoiceId));
      if (!inv) return;
      if (inv.workOrderId) linkedWorkOrder = { id: inv.workOrderId, num: inv.workOrderNum };
      document.getElementById('invoicePanelLabel').textContent = invLabel(inv.num);
      document.getElementById('inv-custName').value = inv.custName || '';
      document.getElementById('inv-custEmail').value = inv.custEmail || '';
      document.getElementById('inv-jobAddress').value = inv.jobAddress || '';
      document.getElementById('inv-woDate').value = inv.woDate || '';
      document.getElementById('inv-dueDate').value = inv.dueDate || '';
      document.getElementById('inv-laborDesc').value = inv.labor.desc || '';
      document.getElementById('inv-laborHours').value = inv.labor.hours;
      document.getElementById('inv-laborRate').value = inv.labor.rate;
      document.getElementById('inv-notes').value = inv.notes || '';
      inv.items.forEach(it => makeInvoiceItemRow(it));
      if (inv.items.length === 0) makeInvoiceItemRow();
      lastGeneratedInvoice = inv;
      renderInvoiceReceipt(inv);
      document.getElementById('invReceiptWrap').style.display = 'block';
    } else {
      const today = new Date();
      const due = new Date(today);
      due.setDate(due.getDate() + 30);
      // A contractor only sees their own invoices, so they can't know the next number. The server picks it
      document.getElementById('invoicePanelLabel').textContent = isDesk() ? invLabel(nextInvoiceNum()) : 'New invoice';
      document.getElementById('inv-custName').value = fromWorkOrder ? (fromWorkOrder.customer || '') : '';
      document.getElementById('inv-custEmail').value = '';
      document.getElementById('inv-jobAddress').value = fromWorkOrder ? (fromWorkOrder.address || '') : '';
      document.getElementById('inv-woDate').value = dateKey(today);
      document.getElementById('inv-dueDate').value = dateKey(due);
      document.getElementById('inv-laborDesc').value = '';
      document.getElementById('inv-laborHours').value = 1;
      document.getElementById('inv-laborRate').value = 25.00;
      document.getElementById('inv-notes').value = '';
      makeInvoiceItemRow();
    }

    updateInvLinkedTag();
    document.getElementById('invoicePanel').classList.add('open');
  }

  function closeInvoicePanel() {
    document.getElementById('invoicePanel').classList.remove('open');
    editingInvoiceId = null;
    linkedWorkOrder = null;
    render();
  }

  function billThisJob() {
    if (!editingId) return;
    const w = woById(editingId);
    if (!w) return;
    closePanel();
    openInvoicePanel(null, { id: w.id, num: w.num, customer: w.customer, address: w.address });
  }

  // The server works out the line amounts and the total itself (see invoices.py),
  // so this only sends what was typed in
  async function invGenerate() {
    const laborDesc = document.getElementById('inv-laborDesc').value.trim();
    if (!laborDesc) {
      document.getElementById('inv-laborDesc').focus();
      document.getElementById('inv-laborDesc').style.borderColor = 'var(--red)';
      return null;
    }
    document.getElementById('inv-laborDesc').style.borderColor = '';

    const payload = {
      workOrderId: linkedWorkOrder ? linkedWorkOrder.id : null,
      custName: val('inv-custName'),
      custEmail: val('inv-custEmail'),
      jobAddress: val('inv-jobAddress'),
      woDate: document.getElementById('inv-woDate').value,
      dueDate: document.getElementById('inv-dueDate').value,
      notes: document.getElementById('inv-notes').value.trim(),
      labor: {
        desc: laborDesc,
        hours: parseFloat(document.getElementById('inv-laborHours').value) || 0,
        rate: parseFloat(document.getElementById('inv-laborRate').value) || 0,
      },
      items: invCollectItems(),
    };

    let saved = null;
    await withBusy(document.getElementById('invGenerateBtn'), async () => {
      try {
        saved = editingInvoiceId
          ? await api('PUT', `/api/invoices/${editingInvoiceId}`, payload)
          : await api('POST', '/api/invoices', payload);
      } catch (e) {
        toast(e.message, 'error');
      }
    });
    if (!saved) return null;

    const i = invoices.findIndex(x => x.id === saved.id);
    if (i >= 0) invoices[i] = saved;
    else invoices.unshift(saved);
    editingInvoiceId = saved.id;
    lastGeneratedInvoice = saved;
    renderInvoiceReceipt(saved);
    document.getElementById('invReceiptWrap').style.display = 'block';
    document.getElementById('invoicePanelLabel').textContent = invLabel(saved.num);
    render();
    return saved;
  }

  function flashInvCopy() {
    const el = document.getElementById('invCopyFlash');
    el.style.display = 'block';
    setTimeout(() => { el.style.display = 'none'; }, 2500);
  }

  document.getElementById('invAddItemBtn').addEventListener('click', () => makeInvoiceItemRow());
  document.getElementById('invGenerateBtn').addEventListener('click', invGenerate);

  document.getElementById('invCopyBtn').addEventListener('click', async () => {
    if (!lastGeneratedInvoice && !(await invGenerate())) return;
    const d = lastGeneratedInvoice;
    const lines = [];
    lines.push(['Invoice Number', invLabel(d.num)].join('\t'));
    if (d.workOrderNum) lines.push(['Linked Work Order', d.workOrderNum].join('\t'));
    lines.push(['Invoice Date', invFmtDateDisplay(d.woDate)].join('\t'));
    lines.push(['Payment Due', invFmtDateDisplay(d.dueDate)].join('\t'));
    lines.push(['Bill To', d.custName].join('\t'));
    lines.push(['Email', d.custEmail].join('\t'));
    lines.push(['Job Location', d.jobAddress].join('\t'));
    lines.push('');
    lines.push(['Item', 'Type', 'Quantity', 'Price', 'Amount'].join('\t'));
    lines.push(['Labor', 'Labor', d.labor.hours, Number(d.labor.rate).toFixed(2), Number(d.labor.amount).toFixed(2)].join('\t'));
    d.items.forEach(item => {
      lines.push([item.desc, item.type, item.qty, Number(item.cost).toFixed(2), Number(item.amount).toFixed(2)].join('\t'));
    });
    lines.push('');
    lines.push(['', '', '', 'Total', Number(d.total).toFixed(2)].join('\t'));
    if (d.notes) { lines.push(''); lines.push(['Notes/Terms', d.notes].join('\t')); }

    const text = lines.join('\n');
    try {
      await navigator.clipboard.writeText(text);
      flashInvCopy();
    } catch (e) {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      flashInvCopy();
    }
  });

  document.getElementById('invPrintBtn').addEventListener('click', async () => {
    if (!lastGeneratedInvoice && !(await invGenerate())) return;
    window.print();
  });

  function renderInvoiceList() {
    const list = document.getElementById('invoiceList');
    document.getElementById('invoiceTopCount').textContent = invoices.length + (invoices.length === 1 ? ' invoice' : ' invoices');

    if (invoices.length === 0) {
      list.innerHTML = `
        <div class="empty">
          <div class="icon">🧾</div>
          <h3>No invoices yet</h3>
          <p>Click "New Invoice", or open a work order and bill the job.</p>
        </div>`;
      return;
    }

    const sorted = [...invoices].sort((a, b) => b.created - a.created);
    list.innerHTML = sorted.map(inv => `
      <div class="ticket" data-invoice-id="${inv.id}">
        <div class="ticket-num">${invLabel(Number(inv.num))}</div>
        <div class="ticket-main">
          <div class="ticket-customer">${escapeHtml(inv.custName || 'Unnamed customer')}</div>
          <div class="ticket-desc">${escapeHtml(inv.labor.desc || 'No description')}</div>
          <div class="ticket-address">${escapeHtml(inv.jobAddress || '')}${inv.workOrderNum ? ` · linked to ${escapeHtml(inv.workOrderNum)}` : ''}</div>
        </div>
        <div class="ticket-meta">
          <span class="badge status-done">${invFmtMoney(inv.total)}</span>
        </div>
        <div class="ticket-date">${formatDate(dateKey(new Date(inv.created)))}</div>
      </div>
    `).join('');
  }

  document.getElementById('invoiceList').addEventListener('click', e => {
    const card = e.target.closest('.ticket');
    if (!card) return;
    openInvoicePanel(Number(card.dataset.invoiceId));
  });

  // ---------- Team (service desk only) ----------
  // Works like Jira's user list. Adding someone makes an invite link to send them.
  // People get deactivated, not deleted, so their name stays on the jobs they did.

  function renderTeam() {
    const active = members.filter(m => m.active);
    document.getElementById('teamCount').textContent = active.length + (active.length === 1 ? ' person' : ' people');
    const sorted = [...members].sort((a, b) => (a.active === b.active ? a.name.localeCompare(b.name) : a.active ? -1 : 1));
    document.getElementById('memberList').innerHTML = sorted.map(m => {
      const isMe = m.id === me.id;
      const locked = isMe || m.isOwner;
      const status = !m.active ? 'Deactivated' : m.pending ? 'Invite pending' : 'Active';
      const statusCls = !m.active ? 'off' : m.pending ? 'pending' : 'on';
      return `
      <div class="member-row ${m.active ? '' : 'inactive'}">
        <span class="avatar">${escapeHtml(initials(m.name))}</span>
        <div class="member-main">
          <div class="member-name">${escapeHtml(m.name)}${isMe ? '<span class="tag">You</span>' : ''}${m.isOwner ? '<span class="tag">Owner</span>' : ''}</div>
          <div class="member-sub">${escapeHtml(m.email || '')}</div>
        </div>
        <span class="member-status ${statusCls}">${status}</span>
        <select class="member-role" data-id="${m.id}" ${locked || !m.active ? 'disabled' : ''} aria-label="Role for ${escapeHtml(m.name)}">
          <option value="contractor" ${m.role === 'contractor' ? 'selected' : ''}>Contractor</option>
          <option value="service_desk" ${m.role === 'service_desk' ? 'selected' : ''}>Service desk</option>
        </select>
        <div class="member-actions">
          ${m.active ? `<button class="select-btn" data-action="member-invite" data-id="${m.id}" type="button">${m.pending ? 'New invite link' : 'Password reset link'}</button>` : ''}
          ${locked ? '' : `<button class="select-btn" data-action="member-toggle" data-id="${m.id}" type="button">${m.active ? 'Deactivate' : 'Reactivate'}</button>`}
        </div>
      </div>`;
    }).join('');
  }

  function showInviteBox(name, token, days, reset) {
    document.getElementById('inviteBoxTitle').textContent = (reset ? 'Password reset link for ' : 'Invite link for ') + name;
    document.getElementById('inviteLink').value = `${location.origin}/#invite=${token}`;
    document.getElementById('inviteBoxHint').textContent =
      `Send it to them by text or email. It works once and expires in ${days} days. ` +
      'Whoever opens it can set the password for this account, so only send it to them.';
    document.getElementById('inviteBox').hidden = false;
    document.getElementById('inviteLink').select();
  }

  async function copyInvite() {
    const input = document.getElementById('inviteLink');
    try {
      await navigator.clipboard.writeText(input.value);
    } catch (e) {
      input.select();
      document.execCommand('copy');
    }
    toast('Copied the link');
  }

  document.getElementById('addMemberForm').addEventListener('submit', e => {
    e.preventDefault();
    withBusy(e.target.querySelector('button[type=submit]'), async () => {
      try {
        const res = await api('POST', '/api/members', { name: val('am-name'), email: val('am-email'), role: document.getElementById('am-role').value });
        members.push(res.member);
        e.target.reset();
        showError('addMemberError', '');
        showInviteBox(res.member.name, res.inviteToken, res.expiresDays, false);
        render();
      } catch (err) {
        showError('addMemberError', err.message);
      }
    });
  });

  async function memberInvite(id) {
    const m = memberById(id);
    if (!m) return;
    if (!m.pending && !confirm(`Make a password reset link for ${m.name}? Any link you made for them before stops working.`)) return;
    try {
      const res = await api('POST', `/api/members/${id}/invite`);
      showInviteBox(m.name, res.inviteToken, res.expiresDays, !m.pending);
      document.getElementById('inviteBox').scrollIntoView({ behavior: 'smooth', block: 'center' });
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  async function memberToggle(id) {
    const m = memberById(id);
    if (!m) return;
    if (m.active && !confirm(`Deactivate ${m.name}? They get signed out right away and can't sign in until you reactivate them. Their name stays on the jobs they were on.`)) return;
    try {
      Object.assign(m, await api('PATCH', `/api/members/${id}`, { active: !m.active }));
      render();
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  document.getElementById('memberList').addEventListener('change', async e => {
    const sel = e.target.closest('select.member-role');
    if (!sel) return;
    const m = memberById(Number(sel.dataset.id));
    if (!m) return;
    const role = sel.value;
    if (role === 'service_desk' && !confirm(`Make ${m.name} service desk? They'll be able to add and remove people and change every work order.`)) {
      sel.value = m.role;
      return;
    }
    try {
      Object.assign(m, await api('PATCH', `/api/members/${m.id}`, { role }));
      toast(`${m.name} is ${role === 'service_desk' ? 'service desk' : 'a contractor'} now`);
      render();
    } catch (err) {
      sel.value = m.role;
      toast(err.message, 'error');
    }
  });

  // ---------- Account ----------

  function renderAccount() {
    document.getElementById('acctAvatar').textContent = initials(me.name);
    document.getElementById('acctName').textContent = me.name;
    document.getElementById('acctEmail').textContent = me.email;
    document.getElementById('acctRole').textContent = (isDesk() ? 'Service desk' : 'Contractor') + ' at ' + org.name + (me.isOwner ? ' (owner)' : '');
    document.getElementById('pw-username').value = me.email;
    const local = readLocal();
    document.getElementById('importLocalBtn').hidden = !(local.workOrders.length || local.invoices.length);
  }

  document.getElementById('passwordForm').addEventListener('submit', e => {
    e.preventDefault();
    const cur = document.getElementById('pw-current');
    const next = document.getElementById('pw-new');
    document.getElementById('passwordOk').hidden = true;
    withBusy(e.target.querySelector('button[type=submit]'), async () => {
      try {
        await api('POST', '/api/auth/password', { current: cur.value, new: next.value });
        cur.value = ''; next.value = '';
        showError('passwordError', '');
        document.getElementById('passwordOk').hidden = false;
      } catch (err) {
        showError('passwordError', err.message);
      }
    });
  });

  // ---------- Work orders saved in the browser from before accounts ----------
  // localStorage is per address, so whatever was saved at http://localhost:8000 only shows up
  // there. The sign-in page offers a download of it, and the Account page can import that file
  // on any server. Or a service desk person can import it straight from the browser it's in.

  function readLocal() {
    const out = { workOrders: [], invoices: [] };
    try {
      const wos = JSON.parse(localStorage.getItem(OLD_WO_KEY) || '[]');
      const invs = JSON.parse(localStorage.getItem(OLD_INV_KEY) || '[]');
      if (Array.isArray(wos)) out.workOrders = wos.filter(w => w && typeof w === 'object');
      if (Array.isArray(invs)) out.invoices = invs.filter(i => i && typeof i === 'object' && i.labor);
    } catch (e) { /* no localStorage, or junk in it */ }
    return out;
  }

  function countText(d) {
    const w = d.workOrders.length, i = d.invoices.length;
    return `${w} work order${w === 1 ? '' : 's'}` + (i ? ` and ${i} invoice${i === 1 ? '' : 's'}` : '');
  }

  function updateLegacyNote() {
    const d = readLocal();
    const has = d.workOrders.length || d.invoices.length;
    document.getElementById('legacyNote').hidden = !has;
    if (has) document.getElementById('legacyText').textContent = `This browser has ${countText(d)} saved from before accounts. Sign in on the service desk to import them, or`;
  }

  function updateImportBanner() {
    const d = readLocal();
    const show = isDesk() && !importDismissed && (d.workOrders.length || d.invoices.length);
    document.getElementById('importBanner').hidden = !show;
    if (show) document.getElementById('importText').textContent = `This browser has ${countText(d)} saved from before accounts. Bring them into ${org.name}?`;
  }

  function downloadLocal() {
    const d = readLocal();
    const blob = new Blob([JSON.stringify({ exportedAt: new Date().toISOString(), from: location.origin, ...d }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'servicepilot-browser-backup.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  const cut = (v, n) => String(v ?? '').slice(0, n);
  const num = (v, max) => Math.min(max, Math.max(0, Number(v) || 0));
  const date = v => (DATE_RE.test(v || '') ? v : '');

  // The old records go through the same limits the server checks, so one weird
  // old record doesn't make the whole import fail
  function toImport(d) {
    return {
      workOrders: d.workOrders.slice(0, 5000).map((w, i) => ({
        id: cut(w.id, 60) || 'old-' + i, num: cut(w.num, 40), company: cut(w.company, 100), customer: cut(w.customer, 120),
        phone: cut(w.phone, 40), address: cut(w.address, 250), description: cut(w.description, 5000),
        priority: cut(w.priority, 10) || 'normal', status: cut(w.status, 12) || 'new',
        appointmentDate: date(w.appointmentDate), created: typeof w.created === 'number' ? w.created : null,
      })),
      invoices: d.invoices.slice(0, 5000).map(i => ({
        workOrderId: i.workOrderId ? cut(i.workOrderId, 60) : null,
        custName: cut(i.custName, 120), custEmail: cut(i.custEmail, 254), jobAddress: cut(i.jobAddress, 250),
        woDate: date(i.woDate), dueDate: date(i.dueDate), notes: cut(i.notes, 2000),
        labor: { desc: cut(i.labor.desc, 2000) || 'Work done', hours: num(i.labor.hours, 10000), rate: num(i.labor.rate, 100000) },
        items: (Array.isArray(i.items) ? i.items : []).slice(0, 100).map(it => ({
          desc: cut(it.desc, 200), qty: num(it.qty, 100000), cost: num(it.cost, 1000000),
          type: ['Part', 'Labor', 'Labor billed to tenant'].includes(it.type) ? it.type : 'Part',
        })),
        created: typeof i.created === 'number' ? i.created : null,
      })),
    };
  }

  async function importLocal(d, fromThisBrowser) {
    if (!d.workOrders.length && !d.invoices.length) { toast('Nothing to import', 'error'); return; }
    if (!confirm(`Import ${countText(d)} into ${org.name}? Everyone in the organization will see them.`)) return;
    try {
      const res = await api('POST', '/api/import', toImport(d));
      if (fromThisBrowser) {
        // Kept under a different name instead of deleted, just in case
        try {
          localStorage.setItem(OLD_WO_KEY + '_imported', localStorage.getItem(OLD_WO_KEY) || '[]');
          localStorage.setItem(OLD_INV_KEY + '_imported', localStorage.getItem(OLD_INV_KEY) || '[]');
          localStorage.removeItem(OLD_WO_KEY);
          localStorage.removeItem(OLD_INV_KEY);
        } catch (e) { /* fine either way */ }
      }
      await refreshData();
      updateImportBanner();
      render();
      toast(`Imported ${res.workOrders} work orders and ${res.invoices} invoices`);
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  document.getElementById('importFile').addEventListener('change', async e => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    let d;
    try {
      d = JSON.parse(await file.text());
    } catch (err) {
      toast("That file isn't a ServicePilot backup", 'error');
      return;
    }
    const data = {
      workOrders: Array.isArray(d.workOrders) ? d.workOrders.filter(w => w && typeof w === 'object') : [],
      invoices: Array.isArray(d.invoices) ? d.invoices.filter(i => i && typeof i === 'object' && i.labor) : [],
    };
    importLocal(data, false);
  });

  // ---------- Buttons ----------
  // Every button and link says what it does with data-action="..." and this runs it.
  // That's instead of inline onclick handlers, which the Content-Security-Policy blocks.

  const ACTIONS = {
    'switch-page': el => switchPage(el.dataset.page),
    'show-signin': () => showAuth('signin'),
    'show-signup': () => showAuth('signup'),
    'new-work-order': () => openPanel(),
    'toggle-select': toggleSelectMode,
    'toggle-select-all': toggleSelectAll,
    'bulk-status': el => bulkSetStatus(el.dataset.status),
    'set-filter': el => setFilter(el.dataset.filter),
    'select-status': el => selectStatus(el.dataset.status),
    'toggle-assignee': el => toggleAssignee(Number(el.dataset.id)),
    'cal-prev': () => calStep(-1),
    'cal-next': () => calStep(1),
    'cal-today': calGoToday,
    'cal-view': el => calSetView(el.dataset.view),
    'new-invoice': () => openInvoicePanel(),
    'close-panel': closePanel,
    'close-invoice': closeInvoicePanel,
    'pick-pdf': pickPdf,
    'bill-job': billThisJob,
    'delete-ticket': deleteTicket,
    'save-ticket': saveTicket,
    'toggle-time-picker': toggleTimePicker,
    'time-hour': el => pickHour(Number(el.dataset.hour)),
    'time-min': el => pickMinute(Number(el.dataset.min)),
    'time-any': anyTime,
    'member-invite': el => memberInvite(Number(el.dataset.id)),
    'member-toggle': el => memberToggle(Number(el.dataset.id)),
    'copy-invite': copyInvite,
    'sign-out': signOut,
    'import-local': () => importLocal(readLocal(), true),
    'dismiss-import': () => { importDismissed = true; updateImportBanner(); },
    'pick-import-file': () => document.getElementById('importFile').click(),
    'download-local': downloadLocal,
    'open-ready-upload': () => { document.getElementById('toast').hidden = true; openPanel(); },
  };

  document.addEventListener('click', e => {
    if (e.target.matches('input[type=file]')) return;     // the hidden file pickers sit inside clickable boxes
    const el = e.target.closest('[data-action]');
    if (!el || el.disabled) return;
    const fn = ACTIONS[el.dataset.action];
    if (!fn) return;
    if (el.tagName === 'A') e.preventDefault();
    fn(el, e);
  });

  // ---------- Starting up ----------

  async function boot() {
    const m = location.hash.match(/^#invite=([A-Za-z0-9_-]{10,100})$/);
    if (m) {
      inviteToken = m[1];
      history.replaceState(null, '', location.pathname + location.search);
      openInvite();
      return;
    }
    try {
      await signedIn(await api('GET', '/api/auth/me'));
    } catch (e) {
      showAuth('signin', e.status === 401 ? '' : e.message);
    }
  }

  boot();
