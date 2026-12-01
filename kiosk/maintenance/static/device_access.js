'use strict';

const access = { id: null, timer: 0, owner: null, revision: 0, review: 0 };
const accessPath = '/api/device-access/';

function accessButton(label, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = label;
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await action();
    } catch (error) {
      message(error.message);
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
  qr.alt = 'Scan this QR code from signed-in Kiosk on your phone';
  qr.width = qr.height = 220;
  const instruction = document.createElement('p');
  instruction.textContent = 'Scan in Kiosk on your phone, or enter ' +
    result.code.slice(0, 5) + ' ' + result.code.slice(5) + '.';
  const identity = document.createElement('p');
  identity.textContent = 'Device ' + result.device + ' · Group ' + result.group;
  panel.append(qr, instruction, identity, accessButton('Cancel', async () => {
    await api(accessPath + 'cancel', { id: result.id });
    clearAccessOffer();
  }));
  async function pollAccess() {
    if (access.id !== result.id) return;
    try {
      const current = await api(accessPath + 'poll', { id: result.id });
      if (access.id !== result.id) return;
      if (current.state === 'approved') {
        panel.replaceChildren(accessButton('Sign in as ' + current.name, async () => {
          await api(accessPath + 'choose', {
            id: result.id,
            remember: el('device-access-remember').checked,
          });
          el('device-access-remember').checked = false;
          clearAccessOffer();
          await refresh();
        }), accessButton('Cancel', async () => {
          await api(accessPath + 'cancel', { id: result.id });
          clearAccessOffer();
        }));
      } else {
        access.timer = setTimeout(pollAccess, 3000);
      }
    } catch (error) {
      if (access.id === result.id) {
        clearAccessOffer();
        message(error.message);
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
  const short = /^([0-9]{2}) ?([ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4})$/i.exec(code);
  if (short) code = short[1] + short[2].toUpperCase();
  const joining = Boolean(short) || /^[0-9]{14}$/.test(code);
  if (!joining && !/^[0-9]{10}$/.test(code)) throw new Error('Enter the code shown in Kiosk.');
  const prefix = accessPath + (joining ? 'onboarding/' : '');
  const selector = requestId ? { code, id: requestId } : { code };
  const result = await api(prefix + 'review', selector);
  const current = () => revision === access.revision && review === access.review;
  if (!current()) return;
  const summary = document.createElement('p');
  summary.textContent = joining
    ? 'Connect ' + result.label + ' (' + result.device_id + ') to ' + result.group +
      '. Display modes: ' + (result.modes.map(mode => mode.toUpperCase()).join(', ') || 'none') + '.'
    : 'Device ' + result.device + ' in group ' + result.group +
      ' requested your account. Approve only if this is the device in front of you.';
  const allowLogin = document.createElement('input');
  allowLogin.type = 'checkbox';
  const login = document.createElement('label');
  login.append(allowLogin, document.createTextNode(' Also allow one sign-in as me'));
  const approve = accessButton(joining ? 'Connect this device' : 'Allow one sign-in', async () => {
    if (!current()) return;
    const approval = { id: result.id, code };
    if (joining) approval.allow_login = allowLogin.checked;
    await api(prefix + 'approve', approval);
    if (current()) box.replaceChildren();
    message(joining ? 'Device approved. Continue on its setup screen.'
      : 'One sign-in approved. Choose your name on the requesting device.');
  });
  box.append(summary);
  if (joining) box.append(login);
  box.append(approve, accessButton('Cancel', () => box.replaceChildren()));
}

window.kioskDeviceAccessScan = value => {
  if (!access.owner) return;
  const short = /^KIOSK JOIN 2\n([0-9a-f]{32})\n([0-9]{2}[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4})$/.exec(value);
  const legacy = /^(?:kiosk-device-access:([0-9]{10})|kiosk-device-join:([0-9]{14}))$/.exec(value);
  if (short) reviewAccess(short[2], short[1]).catch(error => message(error.message));
  else if (legacy) reviewAccess(legacy[1] || legacy[2]).catch(error => message(error.message));
};

window.refreshDeviceAccess = async data => {
  const revision = ++access.revision;
  const owner = data.state === 'active' ? data.user?.id || null : null;
  if (owner !== access.owner) {
    clearAccessOffer();
    el('device-access-remember').checked = false;
    el('device-access-decision').replaceChildren();
    el('device-access-grants').replaceChildren();
  }
  access.owner = owner;
  setVisible('device-access-review', owner !== null && data.trusted === true);
  setVisible('device-access-scan', owner !== null && data.trusted === true &&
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
      box.appendChild(accessButton('Sign in as ' + grant.name, async () => {
        await api(accessPath + 'resume', { id: grant.id });
        clearAccessOffer();
        await refresh();
      }));
    }
  } catch (error) {
    message(error.message);
  }
};

el('device-access-review').addEventListener('submit', event => {
  event.preventDefault();
  const code = event.target.elements.code.value;
  event.target.reset();
  reviewAccess(code).catch(error => message(error.message));
});

el('device-access-start').addEventListener('click', async event => {
  event.target.disabled = true;
  try {
    await startAccess();
  } catch (error) {
    message(error.message);
  } finally {
    event.target.disabled = false;
  }
});

el('device-access-forget').addEventListener('click', async () => {
  try {
    await api(accessPath + 'forget', {});
    await refresh();
  } catch (error) {
    message(error.message);
  }
});

async function listAccessGrants() {
  const result = await api(accessPath + 'saved');
  const list = el('device-access-grants');
  list.replaceChildren();
  if (!result.grants.length) line(list, 'No saved sign-ins.');
  for (const grant of result.grants) {
    const item = line(list, grant.device + ' · ' + grant.group_id + ' ');
    item.appendChild(accessButton('Revoke saved sign-in', async () => {
      await api(accessPath + 'revoke', { id: grant.id });
      await listAccessGrants();
    }));
  }
}

el('device-access-show-grants').addEventListener('click', () =>
  listAccessGrants().catch(error => message(error.message)));
