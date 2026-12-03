'use strict';

const access = { id: null, timer: 0, owner: null, trusted: false, revision: 0, review: 0 };
const accessPath = '/api/device-access/';
const shortAccessCode = /^[0-9]{2}[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4}$/;
const workspaceAreas = ['feed', 'screens', 'settings'];
const workspaceNav = el('mvp-workspace-nav');

function chooseWorkspaceArea(area) {
  if (!workspaceNav) return;
  el('workspace-grid').dataset.activeArea = area;
  for (const name of workspaceAreas) {
    el('mvp-area-' + name).setAttribute('aria-pressed', String(area === name));
  }
}

if (workspaceNav) {
  for (const area of workspaceAreas) {
    el('mvp-area-' + area).addEventListener('click', () => chooseWorkspaceArea(area));
  }
}

function compactAccessCode(value) {
  return value.replace(/[\s-]/g, '').toUpperCase();
}

function formatAccessCode(input) {
  const raw = input.value;
  const position = compactAccessCode(raw.slice(0, input.selectionStart)).length;
  const code = compactAccessCode(raw);
  const short = /^[0-9A-Z]{4,6}$/.test(code);
  const display = short ? code.slice(0, 3) + '-' + code.slice(3) : code;
  if (display === raw) return;
  input.value = display;
  const caret = position + (short && position > 3 ? 1 : 0);
  input.setSelectionRange(caret, caret);
}

const accessErrors = {
  device_access_code_refused: ['Code not found or expired. Request a new one on the other device.',
    'Код не найден или истёк. Запросите новый на другом устройстве.'],
  onboarding_code_refused: ['Code not found or expired. Request a new one on the other device.',
    'Код не найден или истёк. Запросите новый на другом устройстве.'],
  device_access_request_expired: ['The request expired. Start again on the other device.',
    'Запрос истёк. Начните заново на другом устройстве.'],
  onboarding_expired: ['The request expired. Start again on the other device.',
    'Запрос истёк. Начните заново на другом устройстве.'],
  device_access_group_refused: ['This request is for another group. Check the device and your account.',
    'Запрос относится к другой группе. Проверьте устройство и учётную запись.'],
  device_access_attempt_limit: ['Too many attempts. Wait and try again with a fresh code.',
    'Слишком много попыток. Подождите и повторите с новым кодом.'],
  device_access_code_used: ['This code was already approved. Continue on the other device.',
    'Этот код уже подтверждён. Продолжите на другом устройстве.'],
  permission_required: ['Ask an administrator for access to approve this request.',
    'Для подтверждения этого запроса обратитесь к администратору.'],
};

function accessMessage(error) {
  message(Object.hasOwn(accessErrors, error.message) ? uiText(...accessErrors[error.message]) : error.message);
}

function accessButton(label, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      accessMessage(error);
    } finally {
      button.disabled = false;
    }
  });
  return button;
}

function clearAccessOffer() {
  clearTimeout(access.timer);
  access.id = null;
  el('device-access-offer').replaceChildren();
}

async function startAccess() {
  const result = await api(accessPath + 'start', {});
  clearAccessOffer();
  access.id = result.id;
  const panel = el('device-access-offer');
  const qr = document.createElement('img');
  qr.src = accessPath + 'qr/' + result.id;
  qr.alt = uiText('Scan this QR code from signed-in Kiosk on your phone',
    'Отсканируйте этот QR в Kiosk после входа на телефоне');
  qr.width = qr.height = 220;
  const instruction = document.createElement('p');
  const code = result.code.slice(0, 5) + ' ' + result.code.slice(5);
  instruction.textContent = uiText(`Scan in Kiosk on your phone or enter ${code}.`,
    `Отсканируйте QR в Kiosk на телефоне или введите ${code}.`);
  const identity = document.createElement('p');
  identity.textContent = uiText(`Device ${result.device} · Group ${result.group}`,
    `Устройство ${result.device} · Группа ${result.group}`);
  panel.append(qr, instruction, identity, accessButton(uiText('Cancel', 'Отмена'), async () => {
    await api(accessPath + 'cancel', { id: result.id });
    clearAccessOffer();
  }));
  async function pollAccess() {
    if (access.id !== result.id) return;
    try {
      const current = await api(accessPath + 'poll', { id: result.id });
      if (access.id !== result.id) return;
      if (current.state === 'approved') {
        panel.replaceChildren(accessButton(uiText('Sign in as ' + current.name, 'Войти как ' + current.name), async () => {
          await api(accessPath + 'choose', {
            id: result.id,
            remember: el('device-access-remember').checked,
          });
          el('device-access-remember').checked = false;
          clearAccessOffer();
          await refresh();
        }), accessButton(uiText('Cancel', 'Отмена'), async () => {
          await api(accessPath + 'cancel', { id: result.id });
          clearAccessOffer();
        }));
      } else {
        access.timer = setTimeout(pollAccess, 3000);
      }
    } catch (error) {
      if (access.id === result.id) {
        clearAccessOffer();
        accessMessage(error);
      }
    }
  }
  access.timer = setTimeout(pollAccess, 3000);
}

async function reviewAccess(code, requestId) {
  const box = el('device-access-decision');
  const review = ++access.review;
  const revision = access.revision;
  box.replaceChildren();
  code = compactAccessCode(code);
  const joining = shortAccessCode.test(code) || /^[0-9]{14}$/.test(code);
  if (!joining && !/^[0-9]{10}$/.test(code)) {
    throw new Error(uiText('Enter the complete code shown on the other device.',
      'Введите полный код с другого устройства.'));
  }
  const prefix = accessPath + (joining ? 'onboarding/' : '');
  const selector = requestId ? { code, id: requestId } : { code };
  const result = await api(prefix + 'review', selector);
  const current = () => revision === access.revision && review === access.review;
  if (!current()) return;
  const summary = document.createElement('p');
  if (joining) {
    const modes = result.modes.map(mode => mode.toUpperCase()).join(', ');
    summary.textContent = uiText(
      `Connect ${result.label} (${result.device_id}) to ${result.group}. Modes: ${modes || 'none'}.`,
      `Подключить ${result.label} (${result.device_id}) к группе ${result.group}. Режимы: ${modes || 'нет'}.`);
  } else {
    summary.textContent = uiText(
      `Device ${result.device} in group ${result.group} requests a sign-in as you. Check the device before approving.`,
      `Устройство ${result.device} из группы ${result.group} запрашивает вход под вашей учётной записью. Проверьте устройство перед подтверждением.`);
  }
  const allowLogin = document.createElement('input');
  allowLogin.type = 'checkbox';
  const login = document.createElement('label');
  login.append(allowLogin, document.createTextNode(uiText(' Also allow one sign-in as me',
    ' Разрешить также один вход под моей учётной записью')));
  const approve = accessButton(joining ? uiText('Connect this device', 'Подключить устройство') :
    uiText('Allow one sign-in', 'Разрешить один вход'), async () => {
    if (!current()) return;
    const approval = { id: result.id, code };
    if (joining) approval.allow_login = allowLogin.checked;
    await api(prefix + 'approve', approval);
    if (!current()) return;
    box.replaceChildren();
    el('device-access-code').value = '';
    message(joining ? uiText('Device approved. Continue on its setup screen.',
      'Устройство подтверждено. Продолжите настройку на нём.') :
      uiText('One sign-in approved. Choose your name on the requesting device.',
        'Вход подтверждён. Выберите своё имя на другом устройстве.'));
  });
  box.append(summary);
  if (joining) box.append(login);
  box.append(approve, accessButton(uiText('Cancel', 'Отмена'), () => box.replaceChildren()));
}

window.kioskDeviceAccessScan = value => {
  if (!access.trusted) return;
  const short = /^KIOSK JOIN 2\n([0-9a-f]{32})\n([0-9]{2}[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4})$/.exec(value);
  const legacy = /^(?:kiosk-device-access:([0-9]{10})|kiosk-device-join:([0-9]{14}))$/.exec(value);
  if (!short && !legacy) return;
  chooseWorkspaceArea('screens');
  if (short) reviewAccess(short[2], short[1]).catch(accessMessage);
  else reviewAccess(legacy[1] || legacy[2]).catch(accessMessage);
};

window.refreshDeviceAccess = async data => {
  const revision = ++access.revision;
  const owner = data.state === 'active' ? data.user?.id || null : null;
  const trusted = owner !== null && data.trusted === true;
  const switchedOwner = owner !== access.owner;
  el('device-access-decision').replaceChildren();
  if (switchedOwner || trusted !== access.trusted) {
    clearAccessOffer();
    el('device-access-remember').checked = false;
    el('device-access-code').value = '';
    el('device-access-grants').replaceChildren();
  }
  access.owner = owner;
  access.trusted = trusted;
  if (workspaceNav) {
    const feed = data.pages_editor === true || data.page_publish === true;
    setVisible('mvp-area-feed', feed);
    setVisible('mvp-pages-panel', data.pages_editor === true);
    const active = el('workspace-grid').dataset.activeArea;
    if (switchedOwner || !active || (active === 'feed' && !feed)) chooseWorkspaceArea(feed ? 'feed' : 'screens');
  }
  setVisible('device-access-review', trusted);
  setVisible('device-access-trusted-note', Boolean(owner && !trusted));
  setVisible('device-access-scan', trusted &&
    document.body.dataset.kioskApp === 'publication-v1' && /Android/i.test(navigator.userAgent));
  setVisible('device-access-login', false);
  setVisible('device-access-forget', false);
  try {
    const current = await api(accessPath + 'state');
    if (revision !== access.revision) return;
    setVisible('device-access-login', !data.authenticated && current.connected);
    setVisible('device-access-forget', Boolean(owner && current.connected));
    const box = el('device-access-saved');
    box.replaceChildren();
    for (const grant of current.saved) {
      box.appendChild(accessButton(uiText('Sign in as ' + grant.name, 'Войти как ' + grant.name), async () => {
        await api(accessPath + 'resume', { id: grant.id });
        clearAccessOffer();
        await refresh();
      }));
    }
  } catch (error) {
    if (revision === access.revision) accessMessage(error);
  }
};

const accessCodeInput = el('device-access-code');
accessCodeInput.addEventListener('input', event => {
  if (!event.isComposing) formatAccessCode(accessCodeInput);
});
accessCodeInput.addEventListener('compositionend', () => formatAccessCode(accessCodeInput));

el('device-access-review').addEventListener('submit', event => {
  event.preventDefault();
  reviewAccess(accessCodeInput.value).catch(accessMessage);
});

el('device-access-start').addEventListener('click', async event => {
  const button = event.currentTarget;
  if (button.disabled) return;
  button.disabled = true;
  try {
    await startAccess();
  } catch (error) {
    accessMessage(error);
  } finally {
    button.disabled = false;
  }
});

el('device-access-forget').addEventListener('click', async () => {
  try {
    await api(accessPath + 'forget', {});
    await refresh();
  } catch (error) {
    accessMessage(error);
  }
});

async function listAccessGrants() {
  const result = await api(accessPath + 'saved');
  const list = el('device-access-grants');
  list.replaceChildren();
  if (!result.grants.length) line(list, uiText('No saved sign-ins.', 'Сохранённых входов нет.'));
  for (const grant of result.grants) {
    const item = line(list, grant.device + ' · ' + grant.group_id + ' ');
    item.appendChild(accessButton(uiText('Revoke saved sign-in', 'Отозвать сохранённый вход'), async () => {
      await api(accessPath + 'revoke', { id: grant.id });
      await listAccessGrants();
    }));
  }
}

el('device-access-show-grants').addEventListener('click', () =>
  listAccessGrants().catch(accessMessage));
