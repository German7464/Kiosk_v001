'use strict';

async function openDeviceProfile() {
  const fragment = window.location.hash;
  history.replaceState(null, '', location.pathname);
  const match = /^#voucher=([0-9a-f]{64})$/.exec(fragment);
  if (!match) throw new Error('Open the profile directly from the Kiosk application.');
  const result = await fetch('/api/device-access/attach', {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': document.body.dataset.csrf,
    },
    body: JSON.stringify({ voucher: match[1] }),
  });
  if (!result.ok) throw new Error('Device confirmation failed. Reopen the profile in Kiosk.');
  location.replace('/?kiosk_app=publication-v1');
}

openDeviceProfile().catch(error => {
  document.getElementById('device-access-status').textContent = error.message;
});
