let csrf = document.body.dataset.csrf;
const state = {
  drafts: [], settings: null, review: null, user: null, permissions: [], selections: {},
  connection: null, pollTimer: 0, authenticated: false, pagePublish: false,
  accountFeedPublish: false,
  pagesEditor: false, pageReview: null, pageTicket: null, pagesTicket: null,
};

const el = (id) => document.getElementById(id);
const setVisible = (node, visible) => {
  const target = typeof node === 'string' ? el(node) : node;
  if (target) target.classList.toggle('hidden', !visible);
};
const text = (value) => document.createTextNode(String(value == null ? '' : value));
const uiText = (en, ru) => window.mvpText?.(en, ru) ?? en;

function message(value) {
  const box = el('message');
  const errors = {
    invalid_credentials: ['Check your account and password.', 'Проверьте учётную запись и пароль.'],
    auth_rate_limited: ['Too many attempts. Wait and try again.', 'Слишком много попыток. Подождите и повторите.'],
    invalid_response: ['The server returned an unexpected response.', 'Сервер вернул неожиданный ответ.'],
    session_expired: ['Your session expired. Sign in again.', 'Срок сеанса истёк. Войдите снова.'],
    request_limit: ['The server is busy. Try again shortly.', 'Сервер занят. Повторите чуть позже.'],
  };
  box.textContent = window.mvpText && Object.hasOwn(errors, value) ? uiText(...errors[value]) : value || '';
  box.classList.toggle('hidden', !value);
}

function lines(parent, values) {
  parent.replaceChildren();
  for (const value of values) line(parent, value);
}

function line(parent, value) {
  const item = document.createElement('li');
  item.appendChild(text(value));
  parent.appendChild(item);
  return item;
}

function detail(parent, label, value) {
  const row = document.createElement('p');
  const strong = document.createElement('strong');
  strong.appendChild(text(label + ': '));
  row.appendChild(strong);
  row.appendChild(text(value == null ? '' : value));
  parent.appendChild(row);
  return row;
}

async function api(path, payload, method, offset, onThrottled) {
  const options = {
    method: payload === undefined ? 'GET' : (method || 'POST'),
    credentials: 'same-origin',
    headers: { 'Accept': 'application/json' },
  };
  if (payload !== undefined) {
    const binary = offset !== undefined;
    options.headers['Content-Type'] = binary ? 'application/octet-stream' : 'application/json';
    options.headers['X-CSRF-Token'] = csrf;
    if (binary) options.headers['X-Kiosk-Offset'] = String(offset);
    options.body = binary ? payload : JSON.stringify(payload);
  }
  for (let retries = 0; ; retries += 1) {
    const response = await fetch(path, options);
    let value = {};
    try { value = await response.json(); } catch (error) { value = { error: 'invalid_response' }; }
    if (value && typeof value.csrf === 'string') csrf = value.csrf;
    if (response.ok) return value;
    if (response.status !== 429 || !onThrottled || retries >= 3) {
      throw new Error(value.error || ('http_' + response.status));
    }
    const seconds = Number(response.headers.get('Retry-After'));
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 60) throw new Error('request_limit');
    onThrottled(seconds);
    await new Promise(resolve => setTimeout(resolve, seconds * 1000));
  }
}

function date(value) {
  return value ? new Date(value * 1000).toLocaleString(window.mvpText ? document.documentElement.lang : undefined) : '';
}

function has(permission) {
  return (state.permissions || []).includes(permission);
}

let softwarePlan = null;
let softwareOperation = null;

function showSoftwareOperation(operation) {
  softwareOperation = operation;
  const progress = operation?.progress || {};
  const plan = operation?.plan;
  if (!plan) return;
  el('software-plan-state').textContent = 'Rollout: ' + operation.state;
  lines(el('software-plan-targets'), plan.participants.map((target) => {
    const status = progress[target.id];
    return `${target.id} (${target.profile}): ${target.reason || status?.state || 'waiting'}`;
  }));
  setVisible('software-cancel', ['scheduled', 'running', 'halted', 'deferred'].includes(operation.state));
}

function softwareOptions(input, options) {
  const selected = [...input.selectedOptions].map((option) => option.value);
  input.replaceChildren(...options.map(([value, name]) => {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = name;
    option.selected = selected.includes(value);
    return option;
  }));
}

async function showSoftwareRelease() {
  const result = await api('/api/updates');
  const status = el('software-release-state');
  const catalog = result.catalog;
  status.textContent = catalog
    ? `Verified release ${catalog.sequence}, valid until ${date(catalog.expires)}`
    : result.reason || 'No signed release imported.';
  lines(el('software-release-targets'), catalog ? Object.entries(catalog.targets).map(
    ([platform, target]) => `${platform} ${target.from_version} → ${target.version}`) : []);
  showSoftwareOperation(result.operation);
  const form = el('software-plan-form');
  setVisible(form, false);
  if (!catalog || !result.rollout) return;
  const {devices} = await api('/api/updates/devices');
  softwareOptions(form.elements.profiles, [...new Set(devices.filter(d => d.profile).map(d => d.profile))]
    .map(profile => [profile, profile]));
  const named = devices.map(device => [device.id, `${device.id} — ${device.profile || 'no profile'}`]);
  softwareOptions(form.elements.pilot, [['', 'Choose the pilot device'],
    ...named.filter(([id]) => devices.some(d => d.id === id && d.installed))]);
  softwareOptions(form.elements.exclude, named);
  setVisible(form, true);
}

function softwareFailure(error) {
  el('software-plan-state').textContent = error.message;
}

el('software-refresh')?.addEventListener('click', () => showSoftwareRelease().catch(softwareFailure));
el('software-plan-form')?.addEventListener('input', () => {
  softwarePlan = null;
  setVisible('software-confirm', false);
});
el('software-plan-form')?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const controls = event.currentTarget.elements;
  const selected = (list) => [...list.selectedOptions].map(option => option.value);
  const epoch = (input) => Math.floor(new Date(input.value).getTime() / 1000);
  const policy = {
    mode: controls.mode.value, profiles: selected(controls.profiles),
    pilot: controls.pilot.value || null, wave_size: Number(controls.wave.value),
    exceptions: Object.fromEntries(selected(controls.exclude).map(id => [id, 'exclude'])),
  };
  if (policy.mode === 'schedule' && controls.start.value) policy.start = epoch(controls.start);
  if (controls.end.value) policy.end = epoch(controls.end);
  try {
    const {plan} = await api('/api/updates/preview', policy);
    softwarePlan = {plan, policy};
    lines(el('software-plan-targets'), plan.participants.map(
      target => `${target.id} (${target.profile}): ${target.reason || `phase ${target.phase}, ${target.expected.version}`}`));
    el('software-plan-state').textContent = plan.blocker || `Review release ${plan.sequence} for this group.`;
    setVisible('software-confirm', !plan.blocker);
  } catch (error) {
    softwareFailure(error);
  }
});
el('software-confirm')?.addEventListener('click', async () => {
  const selected = softwarePlan;
  softwarePlan = null;
  setVisible('software-confirm', false);
  if (!selected) return;
  try {
    const result = await api('/api/updates/start', {
      policy: selected.policy, reviewed_id: selected.plan.id, confirm: true,
    });
    showSoftwareOperation(result.operation);
  } catch (error) {
    softwareFailure(error);
  }
});
el('software-cancel')?.addEventListener('click', async () => {
  if (!softwareOperation || !window.confirm('Stop offering this release?')) return;
  try {
    const path = `/api/updates/operation/${encodeURIComponent(softwareOperation.operation_id)}/cancel`;
    showSoftwareOperation((await api(path, {})).operation);
  } catch (error) {
    softwareFailure(error);
  }
});

el('software-release-form')?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = form.elements.release.files[0];
  if (!file) return;
  const status = el('software-release-state');
  const button = form.querySelector('button');
  button.disabled = true;
  let endpoint = null;
  try {
    const upload = await api('/api/updates/import', {size: file.size});
    endpoint = '/api/updates/import/' + encodeURIComponent(upload.id);
    for (let offset = 0; offset < file.size;) {
      const next = Math.min(file.size, offset + upload.chunk_bytes);
      const result = await api(endpoint, file.slice(offset, next), 'PUT', offset, (seconds) => {
        status.textContent = `Import paused. Retrying in ${seconds} s…`;
      });
      if (result.received !== next) throw new Error('Unexpected upload position.');
      offset = next;
      status.textContent = `Importing ${Math.floor(100 * offset / file.size)}%`;
    }
    status.textContent = 'Verifying signature and files…';
    await api(endpoint, {});
    endpoint = null;
    form.reset();
    await showSoftwareRelease();
  } catch (error) {
    if (endpoint) await api(endpoint, {}, 'DELETE').catch(() => {});
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

// -- rendering -------------------------------------------------------------

function renderSuspended(suspended) {
  const box = el('suspended');
  box.replaceChildren();
  setVisible('suspended-box', Boolean(suspended && suspended.length));
  for (const item of suspended || []) {
    const row = line(box, `${item.user_id} — suspended, expires ${date(item.expires)}`);
    const button = document.createElement('button');
    button.textContent = 'Return as ' + item.user_id;
    button.addEventListener('click', () => {
      el('return-form').user.value = item.user_id;
      el('return-form').password.focus();
      setVisible('return-form', true);
    });
    row.appendChild(button);
  }
}

function renderMaintenance(data) {
  const box = el('maintenance');
  box.replaceChildren();
  const value = data.maintenance || {};
  detail(box, 'State', value.state || 'unknown');
  if (value.due) detail(box, 'Next due', date(value.due));
  if (value.last_maintenance) detail(box, 'Last recorded', date(value.last_maintenance));
  if (value.warnings && value.warnings.length) {
    detail(box, 'Warnings', value.warnings.map((item) => item.days + 'd').join(', '));
  }
  const authority = data.authority_lifecycle;
  if (authority) {
    if (authority.effective_due) detail(box, 'Earliest known maintenance deadline', date(authority.effective_due));
    for (const item of authority.deadlines || []) {
      detail(box, item.name, `${item.state}: ${date(item.expires)}`);
    }
    if ((authority.unavailable || []).length) detail(box, 'Unavailable local checks', authority.unavailable.join(', '));
    detail(box, 'Coverage', 'Local Maintenance only; remote trust and automatic renewal are not verified here.');
    detail(box, 'Calendar acknowledgement', 'Recording maintenance does not renew certificates or publication permissions.');
  }
  const recovery = data.recovery || {};
  detail(box, 'Recovery', `${recovery.state || 'none'} (generation ${recovery.generation || 0})`);
  setVisible('record-maintenance', has('service.relocate'));
  setVisible('recover-authority-form', has('service.relocate'));
  setVisible('export-authority-request', has('service.relocate'));
  const placement = data.placement || {};
  const box2 = el('relocation');
  box2.replaceChildren();
  detail(box2, 'Mode', placement.mode || 'not configured');
  detail(box2, 'Side', placement.side || '');
  detail(box2, 'Origin', placement.origin || '');
  detail(box2, 'Generation', placement.generation);
  detail(box2, 'Active', placement.active ? 'yes' : 'no');
  detail(box2, 'Handoff completed', placement.handoff ? 'yes' : 'no');
}

function renderSessions(data) {
  const list = el('sessions');
  list.replaceChildren();
  for (const item of data.sessions || []) {
    const label = `${item.user_id} ${item.state}${item.temporary ? ' temporary' : ''} ` +
      `${item.trusted ? 'trusted' : 'untrusted'} last ${date(item.last_contact)}`;
    const row = line(list, label);
    if (item.state !== 'ended') {
      const button = document.createElement('button');
      button.textContent = 'Terminate';
      button.addEventListener('click', async () => {
        try {
          await api('/api/sessions/terminate', { id: item.id });
          message('Session terminated.');
          await refresh();
        } catch (error) { message(error.message); }
      });
      row.appendChild(button);
    }
  }
}

function renderPending(connections) {
  const list = el('pending');
  list.replaceChildren();
  const visible = (connections || []).filter((item) => {
    if (item.approved) return false;
    if (item.kind === 'login') return item.requested_user === (state.user && state.user.id);
    return has('device.enroll');
  });
  setVisible('pending-box', visible.length > 0);
  for (const item of visible) {
    const row = line(list, `${item.kind} request from ${item.summary} — code ${item.code} — ` +
      `expires ${date(item.expires)}`);
    const button = document.createElement('button');
    button.textContent = 'Review';
    button.addEventListener('click', () => reviewConnection(item.code));
    row.appendChild(button);
  }
}

function renderUsers(users) {
  const list = el('users');
  list.replaceChildren();
  for (const user of users) {
    const row = line(list, `${user.id} — ${user.role}${user.blocked ? ' — blocked' : ''}`);
    const block = document.createElement('button');
    block.textContent = user.blocked ? 'Unblock' : 'Block';
    block.addEventListener('click', async () => {
      try {
        await api(user.blocked ? '/api/users/unblock' : '/api/users/block', { user: user.id });
        message(user.blocked ? 'Account unblocked.' : 'Account blocked; drafts and committed publication retained.');
        await refresh();
      } catch (error) { message(error.message); }
    });
    row.appendChild(block);
  }
}

function renderGrants(grants, subject, subjectType) {
  const list = el('grants');
  list.replaceChildren();
  if (!grants.length) line(list, `No grants for ${subjectType} ${subject}.`);
  for (const grant of grants) {
    const row = line(list, `${grant.bundle} in ${grant.groups.join(', ')}`);
    const button = document.createElement('button');
    button.textContent = 'Revoke';
    button.addEventListener('click', async () => {
      try {
        await api('/api/grants/revoke', {
          subject_type: subjectType, subject, bundle: grant.bundle, groups: grant.groups,
        });
        message('Grant revoked.');
        await showGrants(subject, subjectType);
      } catch (error) { message(error.message); }
    });
    row.appendChild(button);
  }
}

async function showGrants(subject, subjectType) {
  const result = await api(`/api/grants?subject=${encodeURIComponent(subject)}` +
    `&subject_type=${encodeURIComponent(subjectType)}`);
  renderGrants(result.grants || [], subject, subjectType);
}

function renderDrafts() {
  const box = el('drafts');
  box.replaceChildren();
  for (const draft of state.drafts) {
    const row = document.createElement('li');
    const label = document.createElement('label');
    const check = document.createElement('input');
    check.type = 'checkbox';
    check.checked = Boolean(state.selections[draft.id]);
    check.disabled = !draft.ready;
    check.addEventListener('change', () => {
      if (check.checked) state.selections[draft.id] = draft.version;
      else delete state.selections[draft.id];
      updateReviewButton();
    });
    label.appendChild(check);
    label.appendChild(text(` ${draft.payload.title || draft.id} — revision ${draft.version} ` +
      `${draft.ready ? 'ready' : 'not ready'}`));
    row.appendChild(label);
    const edit = document.createElement('button');
    edit.textContent = 'Edit';
    edit.addEventListener('click', () => loadDraft(draft));
    row.appendChild(edit);
    box.appendChild(row);
  }
  updateReviewButton();
}

function loadDraft(draft) {
  const form = el('draft-form');
  form.identity.value = draft.id;
  form.title.value = draft.payload.title || '';
  form.short_description.value = draft.payload.short_description || '';
  form.full_description.value = draft.payload.full_description || '';
  form.event_date.value = draft.payload.event_date || '';
  form.place.value = draft.payload.place || '';
  form.sort_order.value = draft.payload.sort_order || 0;
  form.status.value = draft.payload.status || 'hidden';
}

function updateReviewButton() {
  el('review').disabled = Object.keys(state.selections).length === 0 ||
    !has('content.publish');
}

function renderReview(review) {
  const box = el('review-view');
  box.replaceChildren();
  state.review = review;
  detail(box, 'Confirmation', review.confirmation);
  detail(box, 'Package', review.package_id);
  detail(box, 'Revision', review.revision);
  detail(box, 'Policy version', review.policy_version);
  detail(box, 'Signed by', `${review.user_id} (${review.device_id})`);
  detail(box, 'Expires', date(review.expires));
  detail(box, 'Publication SHA-256', review.publication_sha256);
  detail(box, 'Dependencies SHA-256', review.dependencies_sha256);

  const targets = document.createElement('ul');
  for (const target of review.targets) {
    line(targets, `Display ${target.device_id} — profile ${target.profile_id} v` +
      `${target.profile_version} — ${target.mode} mode`);
  }
  detail(box, 'Intended displays', `${review.targets.length}`);
  box.appendChild(targets);

  const settings = document.createElement('dl');
  for (const [name, value] of Object.entries(review.settings || {})) {
    const term = document.createElement('dt');
    term.appendChild(text(name));
    const def = document.createElement('dd');
    def.appendChild(text(value));
    settings.appendChild(term);
    settings.appendChild(def);
  }
  detail(box, 'Settings', '');
  box.appendChild(settings);

  detail(box, 'Events', review.event_count);
  const events = document.createElement('div');
  events.className = 'events';
  for (const event of review.events) {
    const card = document.createElement('article');
    card.className = 'card';
    const title = document.createElement('h3');
    title.appendChild(text(event.title));
    card.appendChild(title);
    detail(card, 'Date', event.event_date);
    detail(card, 'Place', event.place);
    detail(card, 'Status', event.status || 'default');
    detail(card, 'Order', event.sort_order);
    detail(card, 'Short description', event.short_description);
    detail(card, 'Full description', event.full_description);
    detail(card, 'Tags', (event.tags || []).join(', '));
    const media = document.createElement('ul');
    for (const image of event.images || []) line(media, image);
    detail(card, 'Media', (event.images || []).length ? '' : 'none');
    card.appendChild(media);
    events.appendChild(card);
  }
  box.appendChild(events);

  detail(box, 'Package files', (review.package_files || []).length);
  const publish = document.createElement('button');
  publish.textContent = 'Publish exactly this candidate';
  publish.addEventListener('click', async () => {
    publish.disabled = true;
    try {
      const done = await api('/api/publish', { id: state.reviewId, confirm: true });
      if (done.pending) {
        message('The exact candidate is signed and preserved, but distribution needs a retry: ' +
          done.error);
      } else {
        message(`Published generation ${done.distribution.generation}, package ` +
          `${done.distribution.package_id}.`);
      }
      await refresh();
    } catch (error) {
      message(error.message);
      publish.disabled = false;
    }
  });
  box.appendChild(publish);
}

function updatePageControls() {
  const review = el('page-review');
  const native = el('page-native-ticket');
  if (!review || !native) return;
  const profile = document.body.dataset.kioskApp === 'publication-v1';
  review.disabled = state.pagePublish !== true || pagePreviewLoading;
  native.disabled = state.pagePublish !== true || !profile || pageNativePreparing;
  const status = el('page-release-status');
  if (state.pagePublish !== true) {
    status.textContent = uiText('Sign in as a publisher on a trusted device in this group.',
      'Войдите как издатель этой группы на доверенном устройстве.');
  } else if (state.accountFeedPublish) {
    status.textContent = '';
  } else if (!profile) {
    status.textContent = uiText('Open Publication in the installed app to sign a release.',
      'Откройте раздел публикации в установленном приложении, чтобы подписать выпуск.');
  } else if (pageNativePreparing) {
    status.textContent = uiText('Preparing the release for review…', 'Готовим выпуск к проверке…');
  } else if (state.pageTicket) {
    status.textContent = uiText('Review link ready. Open it to check the plan.',
      'Ссылка готова. Откройте её и проверьте план.');
  } else {
    status.textContent = '';
  }
  setVisible('page-native-intro', !state.accountFeedPublish);
  setVisible('page-preview-panel', !state.accountFeedPublish);
  setVisible('account-feed-box', state.accountFeedPublish);
  setVisible('page-native-box', state.pagePublish === true && profile && !state.accountFeedPublish);
  setVisible('page-distribution', state.pagePublish === true);
  if (state.pagePublish !== true) clearPageRelease();
}

function updatePagesControls() {
  const open = el('pages-open');
  const status = el('pages-status');
  const device = el('pages-device-ticket');
  if (!open || !status) return;
  const profile = document.body.dataset.kioskApp === 'publication-v1';
  if (state.pagesEditor === true) {
    open.setAttribute('href', '/pages');
    open.removeAttribute('aria-disabled');
    open.removeAttribute('tabindex');
    if (device) device.disabled = !profile;
    setVisible('pages-device-box', profile);
    status.textContent = profile
      ? 'Use the direct link for an existing editor session, or prepare a one-use link for a device-only enrollment.'
      : 'Open the exact publication profile /?kiosk_app=publication-v1 for device-only editor access.';
    return;
  }
  open.removeAttribute('href');
  open.setAttribute('aria-disabled', 'true');
  open.setAttribute('tabindex', '-1');
  if (device) device.disabled = true;
  setVisible('pages-device-box', false);
  clearPagesDevice();
  status.textContent = state.authenticated
    ? 'The shared Pages editor is not available in this build.'
    : 'Sign in with an account that can edit pages to use the shared Pages editor.';
}

let pagesStatusTimer = 0;

function exactEditorHandoff(value) {
  const prefix = 'kiosk://roaming/editor#';
  if (typeof value !== 'string' || !value.startsWith(prefix)) return false;
  const fields = value.slice(prefix.length).split('&');
  if (fields.length !== 5 || fields.some((field) => field.indexOf('=') < 1)) return false;
  const keys = fields.map((field) => field.split('=', 1)[0]);
  const expected = ['version', 'token', 'expires', 'content_origin', 'maintenance_origin'];
  return keys.every((key, index) => key === expected[index]);
}

function renderEditorTicket(ticket) {
  if (!ticket || !exactEditorHandoff(ticket.handoff)) throw new Error('pages_editor_link_refused');
  state.pagesTicket = ticket;
  const box = el('pages-device-view');
  box.replaceChildren();
  detail(box, 'Content origin', ticket.content_origin);
  detail(box, 'Maintenance origin', ticket.maintenance_origin);
  detail(box, 'Expires', date(ticket.expires));
  const link = document.createElement('a');
  link.id = 'pages-device-open';
  link.className = 'button-link';
  link.href = ticket.handoff;
  link.rel = 'noopener noreferrer';
  link.referrerPolicy = 'no-referrer';
  link.textContent = 'Open Pages editor on this device';
  link.addEventListener('click', () => { watchEditorAdmission(); });
  box.appendChild(link);
  const note = document.createElement('p');
  note.className = 'muted';
  note.textContent = 'Your click is required. The in-app host verifies this exact link and opens ' +
    'the same Pages editor; this page never opens it automatically.';
  box.appendChild(note);
}

function clearPagesDevice() {
  clearTimeout(pagesStatusTimer);
  pagesStatusTimer = 0;
  state.pagesTicket = null;
  const view = el('pages-device-view');
  if (view) view.replaceChildren();
}

function watchEditorAdmission() {
  clearTimeout(pagesStatusTimer);
  let polls = 0;
  const status = el('pages-status');
  const poll = async () => {
    polls += 1;
    try {
      const result = await api('/api/page/editor/status');
      if (result.state === 'opened') {
        clearPagesDevice();
        if (status) status.textContent = 'Device editor access opened. Continue to the shared Pages editor.';
        const open = el('pages-open');
        if (open) {
          open.setAttribute('href', '/pages');
          open.removeAttribute('aria-disabled');
          open.removeAttribute('tabindex');
        }
        return;
      }
      if (result.state === 'missing' || result.state === 'expired' || result.state === 'revoked') {
        clearPagesDevice();
        if (status) {
          status.textContent = 'Device editor link ' + result.state +
            (result.reason ? ' (' + result.reason + ')' : '') + '. Prepare a new link.';
        }
        const device = el('pages-device-ticket');
        if (device) device.disabled = false;
        return;
      }
    } catch (error) {
      if (status) status.textContent = 'Device editor status unavailable: ' + error.message;
    }
    if (polls < 12) {
      pagesStatusTimer = setTimeout(poll, 1000);
    } else {
      clearPagesDevice();
      if (status) status.textContent = 'Device editor link was not confirmed. Prepare a new link.';
      const device = el('pages-device-ticket');
      if (device) device.disabled = false;
    }
  };
  poll();
}

const pageTransferLabels = {
  waiting: ['Waiting for download', 'Ожидает загрузки'],
  downloading: ['Release downloading', 'Выпуск загружается'],
  downloaded: ['Downloaded; verification pending', 'Загружен, ожидает проверки'],
  verified: ['Verified; activation pending', 'Проверен, ожидает активации'],
  error: ['Transfer failed', 'Сбой передачи'],
  incompatible: ['Client update required', 'Требуется обновить клиент'],
};
const pageTransferReasons = {
  connection: ['Connection lost', 'Связь прервалась'],
  storage: ['Check free space and storage access', 'Проверьте свободное место и доступ к хранилищу'],
  integrity: ['Package integrity check failed', 'Пакет не прошёл проверку целостности'],
  assignment_changed: ['A different release was assigned', 'Назначен другой выпуск'],
  candidate_refused: ['The screen rejected this package', 'Экран отклонил пакет'],
};
const pageDistributionSessionErrors = new Set([
  'session_required', 'session_ended', 'session_expired', 'session_locked', 'trusted_session_required',
  'permission_required', 'http_401', 'http_403',
]);
let pageDistributionRequest = 0;
let pageDistributionTimeout = 0;
let pageDistributionLoading = false;
let pageReleaseEpoch = 0;
let pageNativePreparing = false;
let pagePreviewLoading = false;

function clearPageDistribution() {
  ++pageDistributionRequest;
  clearTimeout(pageDistributionTimeout);
  pageDistributionTimeout = 0;
  el('page-distribution-status').textContent = '';
  el('page-distribution-targets').replaceChildren();
}

function schedulePageDistribution(delay) {
  if (!state.pagePublish || document.hidden || pageDistributionTimeout || pageDistributionLoading) return;
  pageDistributionTimeout = setTimeout(() => {
    pageDistributionTimeout = 0;
    void loadPageDistribution();
  }, delay);
}

async function loadPageDistribution() {
  if (!state.pagePublish || document.hidden || pageDistributionLoading) return;
  clearTimeout(pageDistributionTimeout);
  pageDistributionTimeout = 0;
  pageDistributionLoading = true;
  const request = pageDistributionRequest;
  let delay = 15_000;
  try {
    const result = await api('/api/page/distribution');
    if (request !== pageDistributionRequest || !state.pagePublish) return;
    const activation = result.activation;
    const status = el('page-distribution-status');
    const targets = el('page-distribution-targets');
    targets.replaceChildren();
    if (!activation) {
      status.textContent = uiText('Your signed release will appear here.', 'Здесь появится ваш подписанный выпуск.');
      return;
    }
    status.textContent = uiText(
      `Release ${activation.generation} · Activated on ${activation.activated} of ${activation.targets} screens`,
      `Выпуск ${activation.generation} · Активирован на ${activation.activated} из ${activation.targets} экранов`);
    for (const target of activation.target_status) {
      const transfer = target.transfer;
      const contact = target.last_contact == null ? uiText('No contact recorded', 'Связь ещё не зарегистрирована') :
        target.offline ? uiText('Screen offline', 'Экран не на связи') : uiText('Screen online', 'Экран на связи');
      const phase = target.activated ? uiText('Release activated', 'Выпуск активирован') :
        uiText(...(pageTransferLabels[transfer?.state] || pageTransferLabels.waiting));
      const states = [contact, phase];
      if (!target.activated && transfer?.state === 'downloading') {
        states[1] += ` (${transfer.completed_bytes} / ${transfer.total_bytes} ${uiText('bytes', 'байт')})`;
      }
      if (!target.activated && Object.hasOwn(pageTransferReasons, transfer?.error)) {
        states.push(uiText(...pageTransferReasons[transfer.error]));
      }
      line(targets, `${target.device_id} — ${states.join(' · ')}`);
    }
  } catch (error) {
    if (request !== pageDistributionRequest || !state.pagePublish) return;
    el('page-distribution-targets').replaceChildren();
    if (pageDistributionSessionErrors.has(error.message)) {
      delay = null;
      el('page-distribution-status').textContent = uiText(
        'Delivery status requires an active publisher session. Sign in again.',
        'Для проверки доставки нужен активный сеанс издателя. Войдите снова.');
    } else if (error.message === 'native_chain_refused') {
      delay = null;
      el('page-distribution-status').textContent = uiText(
        'The publisher authorization is no longer valid. Ask your administrator to check it.',
        'Допуск издателя недействителен. Обратитесь к администратору.');
    } else {
      delay = 30_000;
      el('page-distribution-status').textContent = uiText(
        'Delivery status unavailable. Check the connection or refresh now.',
        'Состояние доставки недоступно. Проверьте связь или обновите статус.');
    }
  } finally {
    pageDistributionLoading = false;
    if (request !== pageDistributionRequest) schedulePageDistribution(0);
    else if (delay !== null) schedulePageDistribution(delay);
  }
}

function clearPageRelease() {
  clearPageDistribution();
  ++pageReleaseEpoch;
  pageNativePreparing = false;
  pagePreviewLoading = false;
  state.pageReview = null;
  state.pageTicket = null;
  el('page-review-view').replaceChildren();
  el('account-feed-plan').replaceChildren();
  el('account-feed-review').disabled = false;
  el('native-ticket-view').replaceChildren();
  setVisible('page-native-box', false);
}

function renderPageObjects(parent, label, values) {
  const objects = Array.isArray(values) ? values : [];
  detail(parent, label, objects.length);
  if (!objects.length) return;
  const list = document.createElement('ul');
  for (const item of objects) {
    const suffix = item.reason ? ` — ${item.reason}` : '';
    line(list, `${item.kind || 'object'} ${item.id || 'unknown'} — version ${item.version || 0}` +
      ` — author ${item.author || 'unknown'}${suffix}`);
  }
  parent.appendChild(list);
}

function renderPageReview(review) {
  if (!review || review.version !== 2) throw new Error('page_review_refused');
  if (!Array.isArray(review.targets) || review.targets.length === 0) {
    throw new Error('page_review_targets_missing');
  }
  state.pageReview = review;
  state.pageTicket = null;
  el('native-ticket-view').replaceChildren();
  const box = el('page-review-view');
  box.replaceChildren();
  detail(box, 'Plan id', review.plan_id);
  detail(box, 'Confirmation', review.confirmation);
  detail(box, 'Author account', review.user_id);
  detail(box, 'Signer device', review.device_id);
  detail(box, 'Policy version', review.policy_version);
  detail(box, 'Expires', date(review.expires));
  detail(box, 'Revision SHA-256', review.revision_sha256);
  detail(box, 'Dependencies SHA-256', review.dependencies_sha256);
  if (review.renderer && typeof review.renderer === 'object') {
    detail(box, 'Renderer build', review.renderer.build_id);
    detail(box, 'Renderer JS SHA-256', review.renderer.js_sha256);
    detail(box, 'Renderer CSS SHA-256', review.renderer.css_sha256);
  }
  detail(box, 'Parent plans', (review.parents || []).join(', ') || 'none');

  const targets = document.createElement('div');
  targets.className = 'release-targets';
  detail(box, 'Targets', review.targets.length);
  for (const target of review.targets) {
    const card = document.createElement('section');
    card.className = 'release-target';
    const heading = document.createElement('h4');
    heading.appendChild(text('Display ' + (target.device_id || 'unknown')));
    card.appendChild(heading);
    if (target.profile_id != null) {
      detail(card, 'Profile', `${target.profile_id} v${target.profile_version || 0}`);
    }
    if (target.mode != null) detail(card, 'Mode', target.mode);
    detail(card, 'Projection', target.projection);
    detail(card, 'Destination', target.destination);
    if (target.configuration_sha256 != null) {
      detail(card, 'Configuration SHA-256', target.configuration_sha256);
    }
    detail(card, 'Page target', target.page_target);
    detail(card, 'Start page', target.start_page || 'none');
    detail(card, 'Pages', target.page_count);
    detail(card, 'Blocks', target.block_count);
    detail(card, 'Datasets', target.dataset_count);
    detail(card, 'Events', target.event_count);
    detail(card, 'Revision SHA-256', target.revision_sha256);
    detail(card, 'Content SHA-256', target.content_sha256);
    detail(card, 'Metadata SHA-256', target.metadata_sha256);
    detail(card, 'Package', target.package_id);
    detail(card, 'Manifest SHA-256', target.raw_manifest_sha256);
    detail(card, 'Package files', target.file_count);
    targets.appendChild(card);
  }
  box.appendChild(targets);

  renderPageObjects(box, 'Included objects', review.included);
  renderPageObjects(box, 'Excluded objects', review.excluded);
  const files = Array.isArray(review.package_files) ? review.package_files : [];
  detail(box, 'Settings version', review.settings_version);
  if (files.length) {
    const inventory = document.createElement('details');
    const summary = document.createElement('summary');
    summary.appendChild(text(`Package inventory (${files.length} files)`));
    inventory.appendChild(summary);
    const list = document.createElement('ul');
    for (const file of files) {
      line(list, `${file.device_id} — ${file.path} — ${file.size} bytes — ${file.sha256}`);
    }
    inventory.appendChild(list);
    box.appendChild(inventory);
  } else {
    detail(box, 'Package inventory', 'empty or unavailable');
  }
  setVisible('page-native-box', true);
  updatePageControls();
}

function exactPageHandoff(value) {
  const prefix = 'kiosk://roaming/page#';
  if (typeof value !== 'string' || !value.startsWith(prefix)) return false;
  const fields = value.slice(prefix.length).split('&');
  if (fields.length !== 5 || fields.some((field) => field.indexOf('=') < 1)) return false;
  const keys = fields.map((field) => field.split('=', 1)[0]);
  const expected = ['version', 'token', 'expires', 'content_origin', 'maintenance_origin'];
  return keys.every((key, index) => key === expected[index]);
}

function renderNativeTicket(ticket) {
  if (!ticket || !exactPageHandoff(ticket.handoff)) throw new Error('native_review_link_refused');
  state.pageTicket = ticket;
  const box = el('native-ticket-view');
  box.replaceChildren();
  detail(box, uiText('Expires', 'Действует до'), date(ticket.expires));
  const link = document.createElement('a');
  link.id = 'page-native-open';
  link.href = ticket.handoff;
  link.rel = 'noopener noreferrer';
  link.referrerPolicy = 'no-referrer';
  link.textContent = uiText('Open exact native review', 'Открыть проверку точного выпуска');
  box.appendChild(link);
  if (document.activeElement === el('page-native-ticket') || document.activeElement === document.body) {
    link.focus();
  }
}

// -- API-driven flows ------------------------------------------------------

let refreshSequence = 0;

function clearAdminData() {
  for (const id of ['users', 'grants', 'teams', 'terminals', 'enroll-review']) {
    el(id).replaceChildren();
  }
}

function renderAdminAccess(admin) {
  setVisible('admin-controls', admin);
  setVisible('admin-disabled', !admin);
  if (!admin) clearAdminData();
}

async function refresh() {
  const sequence = ++refreshSequence;
  const data = await api('/api/state');
  if (sequence !== refreshSequence) return;
  if (state.user && data.user && state.user.id !== data.user.id) {
    clearPageRelease();
    clearPagesDevice();
  }
  const placement = data.placement || {};
  el('placement').textContent = placement.mode ?
    `Placement: ${placement.mode}, ${placement.side} side, generation ${placement.generation}` +
    (placement.handoff ? ' (handoff completed)' : '') : 'Placement not configured';
  state.user = data.user || null;
  state.permissions = data.permissions || [];
  state.authenticated = data.authenticated === true;
  if (state.accountFeedPublish !== (data.account_feed_publish === true)) clearPageRelease();
  state.accountFeedPublish = data.account_feed_publish === true;
  state.pagePublish = data.page_publish === true || state.accountFeedPublish;
  state.pagesEditor = data.pages_editor === true;
  setVisible('diagnostics-link', data.diagnostics === true);
  if (typeof window.refreshDeviceAccess === 'function') window.refreshDeviceAccess(data);
  if (typeof window.refreshMvpFeed === 'function') window.refreshMvpFeed(data);
  setVisible('software-updates', data.software_update === true);
  if (!data.software_update) {
    softwarePlan = null;
    softwareOperation = null;
    el('software-release-targets')?.replaceChildren();
    if (el('software-release-state')) el('software-release-state').textContent = '';
    el('software-plan-targets')?.replaceChildren();
    setVisible('software-confirm', false);
    setVisible('software-cancel', false);
  }
  renderMaintenance(data);
  renderSuspended(data.suspended);
  if (!data.authenticated) {
    state.authenticated = false;
    state.pagePublish = false;
    state.pagesEditor = false;
    clearPageRelease();
    clearPagesDevice();
    updatePagesControls();
    setVisible('login-panel', true);
    setVisible('workspace', false);
    setVisible('lock-panel', false);
    return;
  }
  if (data.state === 'locked') {
    state.authenticated = false;
    state.pagePublish = false;
    state.pagesEditor = false;
    clearPageRelease();
    clearPagesDevice();
    updatePagesControls();
    setVisible('login-panel', false);
    setVisible('workspace', false);
    setVisible('lock-panel', true);
    el('resume-form').user.value = data.user.id;
    return;
  }
  setVisible('login-panel', false);
  setVisible('lock-panel', false);
  setVisible('workspace', true);
  renderAdminAccess(Boolean(data.admin));
  setVisible('feed-publishers', Boolean(data.trusted && data.admin));
  if (data.software_update) {
    showSoftwareRelease().catch((error) => {
      el('software-release-state').textContent = error.message;
    });
  }
  el('who').textContent = `${data.user.id} (${data.user.role})`;
  el('trust').textContent = state.accountFeedPublish && !data.trusted ?
    uiText('You can edit posts and publish the feed.', 'Вы можете готовить посты и публиковать ленту.') : data.trusted ?
    uiText('Trusted session: exact review, Publish and retained enrollment are available.',
      'Доверенный сеанс. Доступные действия зависят от прав вашей учётной записи.') :
    uiText('Temporary session: publish and retained enrollment need approval from a trusted session.',
      'Временный сеанс. Для публикации и регистрации нужно доверенное устройство.');
  el('rights').textContent = 'Permissions: ' + (state.permissions.join(', ') || 'none') +
    ' — groups: ' + ((data.groups || []).join(', ') || 'none') +
    ' — terminal admin scope: ' + ((data.admin_scope || []).join(', ') || 'none');
  renderSessions(data);
  renderPending(data.connections);
  if (data.admin) {
    const users = await api('/api/users');
    renderUsers(users.users);
    const teams = await api('/api/teams');
    const box = el('teams');
    box.replaceChildren();
    for (const team of teams.teams) line(box, `${team.id} — ${team.name}`);
    const terminals = await api('/api/terminals');
    const list = el('terminals');
    list.replaceChildren();
    for (const item of terminals.terminals) {
      line(list, `${item.name || item.id} — ${item.approved ? 'approved' : 'pending'}` +
        `${item.retained ? ' retained' : ''} — policy ${item.id}`);
    }
    el('terminal-form').users.value = data.user.id;
    el('terminal-form').groups.value = (data.admin_scope || []).join(',');
  } else {
    clearAdminData();
  }
  updateReviewButton();
  updatePageControls();
  updatePagesControls();
  schedulePageDistribution(0);
}

async function loadDrafts() {
  const result = await api('/api/drafts');
  state.drafts = result.objects || [];
  state.settings = result.settings || null;
  state.selections = {};
  for (const draft of state.drafts) if (draft.ready) state.selections[draft.id] = draft.version;
  renderDrafts();
  if (state.settings) {
    const form = el('settings-form');
    for (const name of ['site_title', 'tv_slide_duration', 'kiosk_heading', 'kiosk_label',
      'kiosk_description']) {
      if (form[name]) form[name].value = state.settings[name] || '';
    }
  }
  return result;
}

function reviewConnection(code) {
  api('/api/connection/review', { code }).then((result) => {
    const box = el('connection-review');
    box.replaceChildren();
    const item = result.connection;
    detail(box, 'Request', `${item.kind} — ${item.summary}`);
    detail(box, 'Requesting terminal', item.terminal);
    if (item.requested_user) detail(box, 'Requested account', item.requested_user);
    if (item.target_user) detail(box, 'Target account', item.target_user);
    detail(box, 'Origin', item.origin);
    detail(box, 'Code', item.code);
    detail(box, 'Expires', date(item.expires));
    if (item.document) {
      if (item.document.name) detail(box, 'Terminal name', item.document.name);
      detail(box, 'Allowed accounts', (item.document.users || []).join(', ') || 'requested account');
      detail(box, 'Groups', (item.document.groups || []).join(', ') || 'none');
      if ((item.document.targets || []).length) {
        detail(box, 'Display targets', item.document.targets.join(', '));
      }
    }
    const approve = document.createElement('button');
    approve.textContent = 'Approve this exact request';
    approve.addEventListener('click', async () => {
      approve.disabled = true;
      try {
        const done = await api('/api/connection/approve', { code: item.code });
        message(done.kind === 'device' ? 'Device enrolled with signed scope.' :
          'Request approved once.');
        await refresh();
      } catch (error) {
        message(error.message);
        approve.disabled = false;
      }
    });
    const reject = document.createElement('button');
    reject.textContent = 'Reject';
    reject.addEventListener('click', async () => {
      try {
        await api('/api/connection/reject', { code: item.code });
        message('Request rejected.');
        await refresh();
      } catch (error) { message(error.message); }
    });
    box.appendChild(approve);
    box.appendChild(reject);
  }).catch((error) => message(error.message));
}

function startConnection(kind, document) {
  return api('/api/connection/start', {
    kind, summary: navigator.userAgent.slice(0, 100),
    requested_user: kind === 'login' && state.user ? state.user.id : '',
    target_user: kind === 'login' ? '' : (state.user ? state.user.id : ''),
    document,
  });
}

function showConnection(result, note) {
  const box = el('connection');
  box.replaceChildren();
  const img = document.createElement('img');
  img.src = result.qr;
  img.alt = 'Connection QR';
  box.appendChild(img);
  detail(box, 'Manual code', result.code);
  detail(box, 'Expires', date(result.expires));
  detail(box, note, '');
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const value = await api('/api/connection/poll', { code: result.code });
      if (value.state === 'accepted' || value.state === 'approved') {
        clearInterval(state.pollTimer);
        await refresh();
        message(value.state === 'accepted' ? 'This browser is now connected.' :
          'Device request approved.');
      }
    } catch (error) {
      clearInterval(state.pollTimer);
      message(error.message);
    }
  }, 2000);
}

// -- event wiring ----------------------------------------------------------

el('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const submit = event.currentTarget.querySelector('button[type="submit"]');
  if (submit.disabled) return;
  const form = new FormData(event.currentTarget);
  const remember = el('device-access-remember');
  const selected = remember.checked && !el('device-access-login').classList.contains('hidden');
  submit.disabled = true;
  try {
    await api('/api/login', { user: form.get('user'), password: form.get('password') });
    el('login-form').elements.password.value = '';
    remember.checked = false;
    message('');
    if (selected) {
      try {
        await api('/api/device-access/remember', {});
      } catch (error) {
        message(error.message);
      }
    }
    await refresh();
    if (!state.authenticated) {
      message(uiText('This window could not open the signed-in workspace. Refresh and check your connection.',
        'В этом окне не удалось открыть рабочую область. Обновите страницу и проверьте подключение.'));
    }
  } catch (error) { message(error.message); }
  finally { submit.disabled = false; }
});

el('return-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api('/api/resume', { user: form.get('user'), password: form.get('password') });
    message('Workspace resumed with the account password.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('resume-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api('/api/resume', { user: form.get('user'), password: form.get('password') });
    message('Workspace unlocked.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('lock').addEventListener('click', async () => {
  try {
    await api('/api/lock', {});
    message('Workspace locked; content is hidden until the password is entered.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('switch').addEventListener('click', async () => {
  try {
    await api('/api/suspend', {});
    window.location.reload();
  } catch (error) { message(error.message); }
});

el('lock-switch').addEventListener('click', async () => {
  try {
    await api('/api/suspend', {});
    window.location.reload();
  } catch (error) { message(error.message); }
});

el('lock-logout').addEventListener('click', async () => {
  try {
    await api('/api/logout', {});
    window.location.reload();
  } catch (error) { message(error.message); }
});

el('logout').addEventListener('click', async () => {
  try {
    await api('/api/logout', {});
    window.location.reload();
  } catch (error) { message(error.message); }
});

el('terminate-all').addEventListener('click', async () => {
  try {
    await api('/api/sessions/terminate-terminal', {});
    window.location.reload();
  } catch (error) { message(error.message); }
});

el('rotate').addEventListener('click', async () => {
  try {
    await api('/api/rotate', {});
    message('Session secret rotated; old copies of this cookie no longer work.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('start-login').addEventListener('click', async () => {
  try {
    const result = await startConnection('login');
    showConnection(result, 'Ask a trusted session of this account to approve this code.');
  } catch (error) { message(error.message); }
});

el('review-connection-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  reviewConnection(String(form.get('code') || '').trim().toUpperCase());
});

el('load-drafts').addEventListener('click', async () => {
  try {
    await loadDrafts();
    message('Drafts loaded; ready revisions are selected for review.');
  } catch (error) { message(error.message); }
});

el('draft-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.target;
  const values = new FormData(form);
  const identity = String(values.get('identity'));
  const draft = state.drafts.find((item) => item.id === identity);
  try {
    const result = await api('/api/draft', {
      identity, expected_version: draft ? draft.version : 0,
      dependencies: draft ? draft.dependencies : {},
      payload: {
        title: values.get('title'), short_description: values.get('short_description') || '',
        full_description: values.get('full_description') || '',
        event_date: values.get('event_date') || '', place: values.get('place') || '',
        sort_order: Number(values.get('sort_order') || 0), status: values.get('status') || 'hidden',
        images: draft ? (draft.payload.images || []) : [],
        tags: draft ? (draft.payload.tags || []) : [],
      },
    });
    await api('/api/draft/ready', { identity, version: result.version_number });
    message('Draft saved and marked ready as revision ' + result.version_number + '.');
    await loadDrafts();
  } catch (error) { message(error.message); }
});

el('settings-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const values = new FormData(event.target);
  try {
    const payload = {};
    for (const name of ['site_title', 'tv_slide_duration', 'kiosk_heading', 'kiosk_label',
      'kiosk_description']) payload[name] = values.get(name) || '';
    const expected = state.settings ? Number(state.settings.version || 0) : 0;
    const result = await api('/api/settings', { expected_version: expected, values: payload });
    state.settings = Object.assign({}, state.settings, payload, { version: result.version_number });
    message('Settings saved as revision ' + result.version_number + '.');
  } catch (error) { message(error.message); }
});

el('review').addEventListener('click', async () => {
  try {
    const selected = {};
    for (const draft of state.drafts) {
      if (state.selections[draft.id]) selected[draft.id] = state.selections[draft.id];
    }
    const result = await api('/api/review', { selected, parents: [] });
    message('Exact frozen candidate reviewed. Publish signs only this candidate.');
    state.reviewId = result.id;
    renderReview(result.review);
  } catch (error) { message(error.message); }
});

el('page-review').addEventListener('click', async () => {
  if (state.pagePublish !== true) {
    message(uiText('Sign in as a publisher in this group.', 'Войдите как издатель этой группы.'));
    return;
  }
  if (pagePreviewLoading) return;
  pagePreviewLoading = true;
  el('page-review-view').replaceChildren();
  const request = pageReleaseEpoch;
  const button = el('page-review');
  button.disabled = true;
  try {
    const result = await api('/api/page/review', { parents: [] });
    if (request !== pageReleaseEpoch || !state.pagePublish) return;
    renderPageReview(result.review);
    message(uiText('Review the plan in the installed app before signing.',
      'Перед подписью сверьте план в установленном приложении.'));
  } catch (error) {
    if (request === pageReleaseEpoch && state.pagePublish) message(error.message);
  } finally {
    if (request === pageReleaseEpoch) {
      pagePreviewLoading = false;
      updatePageControls();
    }
  }
});

el('page-distribution-refresh').addEventListener('click', loadPageDistribution);

const accountFeedErrors = {
  review_expired: ['Review the release again. The previous review expired.', 'Проверьте выпуск снова. Время подтверждения истекло.'],
  review_changed: ['The release changed. Review it again.', 'Выпуск изменился. Проверьте его снова.'],
  prepared_revision_changed: ['The feed changed. Review the current release.', 'Лента изменилась. Проверьте текущий выпуск.'],
  prepared_targets_changed: ['The screens changed. Review the current release.', 'Список экранов изменился. Проверьте текущий выпуск.'],
  publisher_parent_conflict: ['Another release was published. Review the current feed.', 'Уже опубликован другой выпуск. Проверьте текущую ленту.'],
  feed_release_required: ['Connect feed screens before publishing.', 'Перед публикацией подключите экраны к ленте.'],
  feed_release_includes_unrelated_pages: ['There are ready changes outside the feed. Review them in the installed publication window.', 'Есть готовые изменения вне ленты. Проверьте их в установленном окне публикации.'],
  publication_targets_outside_scope: ['Ask an administrator to check access to the selected screens.', 'Попросите администратора проверить доступ к выбранным экранам.'],
  permission_required: ['Ask an administrator to allow publishing.', 'Попросите администратора разрешить публикацию.'],
};

function accountFeedError(error) {
  if (Object.hasOwn(accountFeedErrors, error.message)) return uiText(...accountFeedErrors[error.message]);
  return `${uiText('Could not complete the action. Try again.', 'Не удалось выполнить действие. Повторите попытку.')} (${error.message})`;
}

el('account-feed-review').addEventListener('click', async event => {
  if (!state.accountFeedPublish) return;
  const epoch = pageReleaseEpoch;
  const review = event.currentTarget;
  const plan = el('account-feed-plan');
  review.disabled = true;
  plan.textContent = uiText('Preparing the release…', 'Готовим выпуск…');
  try {
    const result = await api('/api/page/review', {parents: []});
    if (epoch !== pageReleaseEpoch) return;
    plan.replaceChildren();
    detail(plan, uiText('Posts in this release', 'Посты в выпуске'), result.review.feed_titles.length);
    const posts = document.createElement('ul');
    for (const title of result.review.feed_titles) line(posts, title);
    plan.appendChild(posts);
    detail(plan, uiText('Screens', 'Экраны'), result.review.targets.length);
    const targets = document.createElement('ul');
    for (const target of result.review.targets) {
      const mode = target.mode === 'tv' ? uiText('TV', 'ТВ') : uiText('Kiosk', 'Киоск');
      line(targets, `${mode} · ${target.profile_id} · ${target.device_id}`);
    }
    plan.appendChild(targets);
    const publish = document.createElement('button');
    publish.type = 'button';
    publish.textContent = uiText('Publish', 'Опубликовать');
    const feedback = document.createElement('p');
    feedback.setAttribute('role', 'status');
    plan.append(publish, feedback);
    publish.addEventListener('click', async () => {
      if (epoch !== pageReleaseEpoch || review.disabled || publish.disabled) return;
      publish.disabled = true;
      review.disabled = true;
      feedback.textContent = uiText('Signing and sending the release…', 'Подписываем и отправляем выпуск…');
      try {
        const done = await api('/api/page/publish', {id: result.id, confirm: true});
        if (epoch !== pageReleaseEpoch) return;
        publish.remove();
        feedback.textContent = uiText(`Release ${done.distribution.generation} signed and sent.`,
          `Выпуск ${done.distribution.generation} подписан и отправлен.`);
        void loadPageDistribution();
      } catch (error) {
        if (epoch !== pageReleaseEpoch) return;
        feedback.textContent = accountFeedError(error);
        publish.disabled = false;
      } finally {
        if (epoch === pageReleaseEpoch) review.disabled = false;
      }
    });
  } catch (error) {
    if (epoch === pageReleaseEpoch) plan.textContent = accountFeedError(error);
  } finally {
    if (epoch === pageReleaseEpoch) review.disabled = false;
  }
});

el('feed-publisher-form')?.addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const result = await api('/api/feed/publishers', {user: form.elements.user.value.trim(), confirm: true});
    message(uiText(`${result.user} can now publish after signing in.`,
      `${result.user} теперь может публиковать после входа.`));
    form.reset();
  } catch (error) {
    message(accountFeedError(error));
  } finally {
    submit.disabled = false;
  }
});

document.addEventListener('visibilitychange', () => {
  clearTimeout(pageDistributionTimeout);
  pageDistributionTimeout = 0;
  schedulePageDistribution(0);
});

el('page-native-ticket').addEventListener('click', async () => {
  if (state.pagePublish !== true
      || document.body.dataset.kioskApp !== 'publication-v1') {
    message(uiText('Open the installed publication window to review a release.',
      'Откройте окно публикации в установленном приложении.'));
    return;
  }
  if (pageNativePreparing) return;
  pageNativePreparing = true;
  state.pageTicket = null;
  el('native-ticket-view').replaceChildren();
  const request = pageReleaseEpoch;
  updatePageControls();
  try {
    const result = await api('/api/page/native-ticket', { parents: [] });
    if (request !== pageReleaseEpoch || !state.pagePublish) return;
    renderNativeTicket(result);
  } catch (error) {
    if (request === pageReleaseEpoch && state.pagePublish) {
      message(uiText('Could not prepare review. Check the connection and try again.',
        'Не удалось подготовить проверку. Проверьте связь и повторите.') + ` (${error.message})`);
    }
  } finally {
    if (request === pageReleaseEpoch) {
      pageNativePreparing = false;
      updatePageControls();
    }
  }
});

el('pages-device-ticket').addEventListener('click', async () => {
  if (state.pagesEditor !== true
      || document.body.dataset.kioskApp !== 'publication-v1') {
    message('Prepare device editor access from the exact publication profile.');
    return;
  }
  const button = el('pages-device-ticket');
  button.disabled = true;
  clearPagesDevice();
  try {
    const result = await api('/api/page/editor/ticket', {});
    renderEditorTicket(result);
    message('Pages editor link ready. Click the link yourself; the in-app host opens the same editor after verification.');
  } catch (error) {
    message(error.message);
    clearPagesDevice();
  } finally {
    updatePagesControls();
    if (state.pagesTicket) {
      const status = el('pages-status');
      if (status) status.textContent = 'One-use editor link ready. Click it yourself; it expires shortly.';
    }
  }
});

el('record-maintenance').addEventListener('click', async () => {
  try {
    const result = await api('/api/maintenance/record', { confirm: true });
    message('Calendar acknowledgement recorded; next calendar due ' + date(result.maintenance.due) + '. Authority deadlines are unchanged.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('recover-authority-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const file = form.elements.package.files[0];
    if (!file || file.size > 131072) throw new Error('Select a public recovery package up to 128 KiB.');
    const bundle = JSON.parse(await file.text());
    const result = await api('/api/maintenance/authority', {
      user: state.user.id, chain: bundle.chain, policy: bundle.policy,
      ...(bundle.lan ? {lan: bundle.lan} : {}),
      root_pin: form.elements.root_pin.value.trim(), confirm: form.elements.confirm.checked
    });
    form.reset();
    message('Existing Maintenance key recovered; policy ' + result.recovered.policy_version +
      (result.delivery_pending ? '. Content delivery pending; retry this import when the service is available.' : '.'));
    await refresh();
  } catch (error) { message(error.message); }
});

el('export-authority-request').addEventListener('click', async () => {
  try {
    const value = await api('/api/maintenance/authority/request');
    const {version, ...bundle} = value;
    const url = URL.createObjectURL(new Blob([JSON.stringify(bundle)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'maintenance-recovery-request.json';
    link.click();
    URL.revokeObjectURL(url);
    message('Public request exported; compare its device fingerprint with the offline administrator. Request expires in 90 seconds.');
  } catch (error) { message(error.message); }
});

el('refresh-state').addEventListener('click', () => refresh().catch((error) => message(error.message)));

el('grant-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const subject = String(form.get('subject'));
  const subjectType = String(form.get('subject_type'));
  try {
    await api('/api/grants', {
      subject_type: subjectType, subject,
      bundle: form.get('bundle'),
      groups: String(form.get('groups')).split(',').map((item) => item.trim()).filter(Boolean),
    });
    message('Grant assigned.');
    await showGrants(subject, subjectType);
  } catch (error) { message(error.message); }
});

el('grant-view-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await showGrants(String(form.get('subject')), String(form.get('subject_type')));
  } catch (error) { message(error.message); }
});

el('user-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api('/api/users', {
      user: form.get('user'), password: form.get('password'), role: form.get('role'),
    });
    message('Account created.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('team-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api('/api/teams', { team: form.get('team'), name: form.get('name') });
    message('Team created.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('membership-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const remove = event.submitter && event.submitter.id === 'membership-remove';
  try {
    await api(remove ? '/api/memberships/remove' : '/api/memberships', {
      team: form.get('team'), user: form.get('user'),
    });
    message(remove ? 'Member removed.' : 'Member added.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('terminal-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api('/api/terminal/approve', {
      name: form.get('name'),
      users: String(form.get('users')).split(',').map((item) => item.trim()).filter(Boolean),
      groups: String(form.get('groups')).split(',').map((item) => item.trim()).filter(Boolean),
    });
    message('This terminal is now retained for the listed accounts.');
    await refresh();
  } catch (error) { message(error.message); }
});

el('enroll-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const user = String(form.get('user')).trim();
  try {
    const result = await api('/api/connection/start', {
      kind: 'device', summary: 'enroll ' + user, target_user: user,
      document: {
        name: 'Signing device for ' + user,
        groups: String(form.get('groups')).split(',').map((item) => item.trim()).filter(Boolean),
        targets: String(form.get('targets')).split(',').map((item) => item.trim()).filter(Boolean),
        permissions: ['publish'], role: form.get('role'),
      },
    });
    const box = el('enroll-review');
    box.replaceChildren();
    detail(box, 'Enrollment request', user);
    detail(box, 'Code', result.code);
    const button = document.createElement('button');
    button.textContent = 'Approve enrollment for ' + user;
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        await api('/api/connection/approve', { code: result.code });
        message('Signing device enrolled with signed scope for ' + user + '.');
        await refresh();
      } catch (error) { message(error.message); button.disabled = false; }
    });
    box.appendChild(button);
  } catch (error) { message(error.message); }
});

document.addEventListener('DOMContentLoaded', () => {
  refresh().catch((error) => message(error.message));
}, { once: true });
document.body.dataset.scriptReady = '1';
