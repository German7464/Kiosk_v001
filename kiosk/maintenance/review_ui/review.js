'use strict';
(() => {
  const MAX_PROJECTION_BYTES = 2 * 1024 * 1024;
  const MAX_MESSAGES_BYTES = 256 * 1024;
  const MAX_TARGETS = 100;
  const MAX_PARENTS = 32;
  const MAX_PACKAGE_FILES = 512;
  const MAX_OBJECTS = 2048;
  const MAX_TEXT = 512;
  const HASH = /^[0-9a-f]{64}$/;
  const STATES = ['review', 'submitting', 'pending_retry', 'approved', 'refused', 'expired', 'cancelled'];
  const REASONS = ['cancelled', 'expired', 'changed_plan', 'changed_session', 'changed_authority',
    'changed_package', 'approval_refused', 'unavailable'];
  const KINDS = ['event', 'dataset', 'block', 'layout', 'page', 'profile', 'assignment'];
  const POLL_LIMIT = 120;
  const POLL_DELAY = 1500;
  let attempts = 0;
  let refreshBudget = 0;
  let refreshTimer = 0;
  let loading = false;
  let submitted = false;
  let previousState = null;
  let messages = null;
  let locale = 'en';

  class ReviewError extends Error {
    constructor(code) {
      super(code);
      this.code = code;
    }
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function show(id, visible) {
    const node = byId(id);
    if (node) node.hidden = !visible;
  }

  function text(value) {
    return document.createTextNode(String(value));
  }

  function node(tag, className, value) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (value !== undefined) item.appendChild(text(value));
    return item;
  }

  function fact(parent, label, value) {
    parent.appendChild(node('dt', '', label));
    const detail = document.createElement('dd');
    if (Array.isArray(value)) {
      const list = node('ul', 'object-list');
      if (!value.length) list.appendChild(node('li', 'muted', table().none));
      for (const entry of value) list.appendChild(node('li', '', entry));
      detail.appendChild(list);
    } else {
      detail.appendChild(text(value));
    }
    parent.appendChild(detail);
  }

  function table() {
    if (!messages || !messages.locales || !messages.locales[locale]) {
      throw new ReviewError('messages_invalid');
    }
    return messages.locales[locale];
  }

  function format(template, values) {
    return String(template).replace(/\{([a-z_]+)\}/g, (match, key) =>
      Object.prototype.hasOwnProperty.call(values, key) ? String(values[key]) : match);
  }

  function fail(code) {
    throw new ReviewError(code);
  }

  function plainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function exactKeys(value, keys) {
    if (!plainObject(value)) fail('projection_invalid');
    const actual = Object.keys(value).sort();
    const expected = keys.slice().sort();
    if (actual.length !== expected.length) fail('projection_invalid');
    for (let index = 0; index < expected.length; index += 1) {
      if (actual[index] !== expected[index]) fail('projection_invalid');
    }
    return value;
  }

  function bounded(value, max) {
    if (typeof value !== 'string') fail('projection_invalid');
    if (!value.length || value.length > (max || MAX_TEXT)) fail('projection_invalid');
    if (/[\u0000-\u001f\u007f]/.test(value)) fail('projection_invalid');
    return value;
  }

  function nullable(value, check) {
    return value === null ? null : check(value);
  }

  function hash(value) {
    if (typeof value !== 'string' || !HASH.test(value)) fail('projection_invalid');
    return value;
  }

  function integer(value, minimum, maximum) {
    if (!Number.isInteger(value) || value < minimum || value > maximum) fail('projection_invalid');
    return value;
  }

  function list(value, maximum) {
    if (!Array.isArray(value) || value.length > maximum) fail('projection_invalid');
    return value;
  }

  function identifier(value) {
    if (typeof value !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value)) {
      fail('projection_invalid');
    }
    return value;
  }

  function safePath(value) {
    const path = bounded(value, 256);
    if (path.startsWith('/') || path.includes('\\') || path.split('/').includes('..')) {
      fail('projection_invalid');
    }
    return path;
  }

  function validateObject(item, excluded) {
    const keys = ['kind', 'id', 'version', 'author'];
    if (excluded) keys.push('reason');
    exactKeys(item, keys);
    if (!KINDS.includes(item.kind)) fail('projection_invalid');
    bounded(item.id, 128);
    integer(item.version, 0, 1000000);
    bounded(item.author, 256);
    if (excluded) {
      if (!['unready', 'unselected', 'invalid', 'dependency'].includes(item.reason)) {
        fail('projection_invalid');
      }
    }
  }

  function validate(values) {
    exactKeys(values, ['version', 'state', 'locale', 'plan', 'targets', 'included',
      'excluded', 'package_files', 'counts', 'result']);
    if (values.version !== 1) fail('projection_invalid');
    if (!STATES.includes(values.state)) fail('projection_invalid');
    if (values.locale !== 'en' && values.locale !== 'ru') fail('projection_invalid');

    const terminal = ['refused', 'expired', 'cancelled'].includes(values.state);
    if (values.plan === null) {
      if (!terminal) fail('projection_invalid');
    } else {
      const plan = exactKeys(values.plan, ['id', 'confirmation', 'user_id', 'device_id',
        'policy_version', 'expires', 'revision_sha256', 'dependencies_sha256', 'renderer', 'parents']);
      hash(plan.id);
      if (typeof plan.confirmation !== 'string' || !/^[A-Z0-9]{8}$/.test(plan.confirmation)) {
        fail('projection_invalid');
      }
      bounded(plan.user_id, 128);
      hash(plan.device_id);
      integer(plan.policy_version, 1, 1000000);
      integer(plan.expires, 0, 99999999999);
      hash(plan.revision_sha256);
      hash(plan.dependencies_sha256);
      const renderer = exactKeys(plan.renderer, ['build_id', 'js_sha256', 'css_sha256']);
      bounded(renderer.build_id, 128);
      hash(renderer.js_sha256);
      hash(renderer.css_sha256);
      list(plan.parents, MAX_PARENTS).forEach(hash);
    }

    const targets = list(values.targets, MAX_TARGETS);
    if (values.plan === null) {
      if (targets.length) fail('projection_invalid');
    } else if (!targets.length) {
      fail('projection_invalid');
    }
    const devices = new Set();
    targets.forEach((target) => {
      exactKeys(target, ['device_id', 'projection', 'destination', 'profile_id', 'profile_version',
        'mode', 'configuration_sha256', 'page_target', 'start_page', 'page_count', 'block_count',
        'dataset_count', 'event_count', 'revision_sha256', 'content_sha256', 'metadata_sha256',
        'package_id', 'raw_manifest_sha256', 'file_count']);
      identifier(target.device_id);
      if (devices.has(target.device_id)) fail('projection_invalid');
      devices.add(target.device_id);
      bounded(target.projection, 64);
      bounded(target.destination, 256);
      nullable(target.profile_id, (value) => identifier(value));
      integer(target.profile_version, 0, 1000000);
      nullable(target.mode, (value) => bounded(value, 64));
      nullable(target.configuration_sha256, hash);
      identifier(target.page_target);
      nullable(target.start_page, (value) => bounded(value, 128));
      integer(target.page_count, 0, 100000);
      integer(target.block_count, 0, 100000);
      integer(target.dataset_count, 0, 100000);
      integer(target.event_count, 0, 1000000);
      hash(target.revision_sha256);
      hash(target.content_sha256);
      hash(target.metadata_sha256);
      hash(target.package_id);
      hash(target.raw_manifest_sha256);
      integer(target.file_count, 0, MAX_PACKAGE_FILES * 100);
    });

    list(values.included, MAX_OBJECTS).forEach((item) => validateObject(item, false));
    list(values.excluded, MAX_OBJECTS).forEach((item) => validateObject(item, true));
    list(values.package_files, MAX_PACKAGE_FILES).forEach((file) => {
      exactKeys(file, ['device_id', 'path', 'size', 'sha256']);
      identifier(file.device_id);
      safePath(file.path);
      integer(file.size, 0, 512 * 1024 * 1024);
      hash(file.sha256);
    });

    const counts = exactKeys(values.counts,
      ['targets', 'included', 'excluded', 'package_files', 'settings_version']);
    integer(counts.targets, 0, MAX_TARGETS);
    integer(counts.included, 0, MAX_OBJECTS);
    integer(counts.excluded, 0, MAX_OBJECTS);
    integer(counts.package_files, 0, MAX_PACKAGE_FILES);
    integer(counts.settings_version, 0, 1000000);
    if (counts.targets !== targets.length
        || counts.included !== values.included.length
        || counts.excluded !== values.excluded.length
        || counts.package_files !== values.package_files.length) {
      fail('projection_invalid');
    }
    if (values.plan === null && (counts.targets || counts.included || counts.excluded
        || counts.package_files || counts.settings_version)) {
      fail('projection_invalid');
    }

    if (values.result !== null) {
      exactKeys(values.result, ['state', 'generation', 'target_count', 'reason'].filter((key) =>
        Object.prototype.hasOwnProperty.call(values.result, key)));
      if (values.result.state === 'approved') {
        exactKeys(values.result, ['state', 'generation', 'target_count']);
        integer(values.result.generation, 0, 1000000000);
        integer(values.result.target_count, 1, MAX_TARGETS);
        if (values.state !== 'approved') fail('projection_invalid');
      } else if (values.result.state === 'refused') {
        exactKeys(values.result, ['state', 'reason']);
        if (!REASONS.includes(values.result.reason)) fail('projection_invalid');
        if (!['refused', 'expired', 'cancelled'].includes(values.state)) fail('projection_invalid');
      } else {
        fail('projection_invalid');
      }
    } else if (['approved', 'refused', 'expired', 'cancelled'].includes(values.state)) {
      fail('projection_invalid');
    }
    if (values.state === 'approved' && values.result.state !== 'approved') fail('projection_invalid');
    if (['refused', 'expired', 'cancelled'].includes(values.state)
        && values.result.state !== 'refused') fail('projection_invalid');
    return values;
  }

  function validateMessages(value) {
    exactKeys(value, ['version', 'default', 'locales']);
    if (value.version !== 1 || value.default !== 'en') fail('messages_invalid');
    exactKeys(value.locales, ['en', 'ru']);
    const reference = keyPaths(value.locales.en);
    for (const code of ['en', 'ru']) {
      const actual = keyPaths(value.locales[code]);
      if (actual.length !== reference.length || actual.some((key, index) => key !== reference[index])) {
        fail('messages_invalid');
      }
    }
    return value;
  }

  function keyPaths(value, prefix) {
    if (!plainObject(value)) return [prefix || ''];
    const result = [];
    for (const key of Object.keys(value).sort()) {
      const path = prefix ? prefix + '.' + key : key;
      if (plainObject(value[key])) result.push(keyPaths(value[key], path).join('|'));
      else result.push(path);
    }
    return result.join('|').split('|');
  }

  async function fetchJson(path, limit) {
    const response = await fetch(path, {
      method: 'GET',
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) fail('projection_load_failed');
    const body = await response.text();
    if (body.length > limit) fail('projection_invalid');
    try {
      return JSON.parse(body);
    } catch (error) {
      fail('projection_invalid');
    }
  }

  function unavailable(code) {
    show('loading', false);
    show('review', false);
    show('result', false);
    const box = byId('unavailable');
    if (!box) return;
    box.hidden = false;
    const label = byId('unavailable-text');
    const messagesText = (messages && messages.locales && messages.locales[locale]
      && messages.locales[locale].errors && messages.locales[locale].errors[code])
      || 'The verified release facts could not be shown (' + code + ').';
    if (label) label.textContent = messagesText;
  }

  function renderPlan(plan) {
    const labels = table().planFields;
    const host = byId('plan-facts');
    host.replaceChildren();
    fact(host, labels.id, plan.id);
    fact(host, labels.confirmation, plan.confirmation);
    fact(host, labels.user, plan.user_id);
    fact(host, labels.device, plan.device_id);
    fact(host, labels.policy, plan.policy_version);
    fact(host, labels.expires, plan.expires ? new Date(plan.expires * 1000).toLocaleString(locale) : '—');
    fact(host, labels.revision, plan.revision_sha256);
    fact(host, labels.dependencies, plan.dependencies_sha256);
    fact(host, labels.renderer, plan.renderer.build_id);
    fact(host, labels.rendererJs, plan.renderer.js_sha256);
    fact(host, labels.rendererCss, plan.renderer.css_sha256);
    fact(host, labels.parents, plan.parents.slice());
  }

  function renderTargets(targets) {
    const labels = table().targetFields;
    const host = byId('targets');
    host.replaceChildren();
    for (const target of targets) {
      const card = node('article', 'target');
      card.appendChild(node('h4', '', labels.target + ' ' + target.device_id));
      const facts = node('dl', 'facts');
      if (target.profile_id !== null) {
        fact(facts, labels.profile, target.profile_id + ' v' + target.profile_version);
      }
      if (target.mode !== null) fact(facts, labels.mode, target.mode);
      fact(facts, labels.projection, target.projection);
      fact(facts, labels.destination, target.destination);
      if (target.configuration_sha256 !== null) {
        fact(facts, labels.configuration, target.configuration_sha256);
      }
      fact(facts, labels.pageTarget, target.page_target);
      if (target.start_page !== null) fact(facts, labels.startPage, target.start_page);
      fact(facts, labels.pages, target.page_count);
      fact(facts, labels.blocks, target.block_count);
      fact(facts, labels.datasets, target.dataset_count);
      fact(facts, labels.events, target.event_count);
      fact(facts, labels.revision, target.revision_sha256);
      fact(facts, labels.content, target.content_sha256);
      fact(facts, labels.metadata, target.metadata_sha256);
      fact(facts, labels.package, target.package_id);
      fact(facts, labels.manifest, target.raw_manifest_sha256);
      fact(facts, labels.files, target.file_count);
      card.appendChild(facts);
      host.appendChild(card);
    }
  }

  function renderObjects(hostId, title, items, excluded) {
    const labels = table();
    const host = byId(hostId);
    host.replaceChildren();
    host.appendChild(node('h4', '', title + ' (' + items.length + ')'));
    if (!items.length) {
      host.appendChild(node('p', 'muted', labels.none));
      return;
    }
    const list = node('ul', 'object-list');
    for (const item of items) {
      let line = item.kind + ' \u00b7 ' + item.id + ' \u00b7 v' + item.version + ' \u00b7 ' + item.author;
      if (excluded) line += ' \u2014 ' + (labels.reasons[item.reason] || item.reason);
      list.appendChild(node('li', '', line));
    }
    host.appendChild(list);
  }

  function renderInventory(files) {
    const labels = table();
    const box = byId('inventory-box');
    const host = byId('inventory');
    host.replaceChildren();
    if (!files.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    byId('inventory-summary').textContent =
      labels.inventory + ' (' + format(labels.files, { count: files.length }) + ')';
    for (const file of files) {
      host.appendChild(node('li', '', file.device_id + ' \u2014 ' + file.path + ' \u2014 ' +
        file.size + ' bytes \u2014 ' + file.sha256));
    }
  }

  function setConsent(enabled) {
    const checkbox = byId('consent');
    const link = byId('confirm-button');
    checkbox.disabled = !enabled;
    if (!enabled) checkbox.checked = false;
    const ready = enabled && checkbox.checked && !submitted;
    if (ready) {
      link.setAttribute('href', '/confirm');
      link.removeAttribute('aria-disabled');
      link.removeAttribute('tabindex');
    } else {
      link.removeAttribute('href');
      link.setAttribute('aria-disabled', 'true');
      link.setAttribute('tabindex', '-1');
    }
  }

  function showPending(state) {
    const labels = table();
    setConsent(false);
    show('review', true);
    show('confirm-box', false);
    show('pending', true);
    byId('pending-text').textContent = state === 'pending_retry'
      ? labels.pendingRetry : labels.submitting;
    show('retry-button', state === 'pending_retry');
    byId('pending').focus();
  }

  function showResult(values) {
    const labels = table();
    const title = byId('result-title');
    const note = byId('result-text');
    setConsent(false);
    show('review', false);
    show('pending', false);
    show('result', true);
    const reason = values.result && values.result.reason;
    if (values.state === 'approved') {
      title.textContent = labels.approvedTitle;
      note.textContent = format(labels.approved, {
        generation: values.result.generation,
        targets: values.result.target_count,
      });
    } else if (values.state === 'expired') {
      title.textContent = labels.expiredTitle;
      note.textContent = labels.expired;
    } else if (values.state === 'cancelled') {
      title.textContent = labels.cancelledTitle;
      note.textContent = labels.cancelled;
    } else {
      title.textContent = labels.refusedTitle;
      note.textContent = format(labels.refused, {
        reason: labels.reasons[reason] || labels.reasons.unavailable,
      });
    }
    byId('result').focus();
  }

  function localize() {
    const labels = table();
    document.title = labels.title;
    byId('page-title').textContent = labels.title;
    byId('page-subtitle').textContent = labels.subtitle;
    byId('loading-text').textContent = labels.loading;
    byId('review-title').textContent = labels.review;
    byId('review-summary').textContent = labels.summary;
    byId('plan-title').textContent = labels.plan;
    byId('targets-title').textContent = labels.targets;
    byId('content-title').textContent = labels.content;
    byId('confirm-title').textContent = labels.confirm;
    byId('consent-label').textContent = labels.consent;
    byId('confirm-button').textContent = labels.publish;
    byId('cancel-button').textContent = labels.cancel;
    byId('return-unavailable-button').textContent = labels.return;
    byId('return-button').textContent = labels.return;
    byId('cancel-pending-button').textContent = labels.return;
    byId('pending-title').textContent = labels.pendingTitle;
    byId('retry-button').textContent = labels.retry;
    byId('unavailable-title').textContent = labels.unavailableTitle;
  }

  function apply(values) {
    locale = values.locale;
    document.documentElement.lang = locale;
    localize();
    show('loading', false);
    byId('confirm-note').textContent = table().confirmNote;
    if (values.plan !== null) {
      renderPlan(values.plan);
      renderTargets(values.targets);
      renderObjects('included', table().included, values.included, false);
      renderObjects('excluded', table().excluded, values.excluded, true);
      renderInventory(values.package_files);
    } else {
      byId('plan-facts').replaceChildren();
      byId('targets').replaceChildren();
      byId('included').replaceChildren();
      byId('excluded').replaceChildren();
      byId('inventory').replaceChildren();
      byId('inventory-box').hidden = true;
    }

    if (values.state === 'review') {
      show('result', false);
      show('pending', false);
      show('review', true);
      show('confirm-box', true);
      setConsent(!submitted);
      byId('review-title').focus();
    } else if (values.state === 'submitting' || values.state === 'pending_retry') {
      show('review', true);
      showPending(values.state);
    } else {
      showResult(values);
    }
    const changed = previousState !== null && previousState !== values.state;
    previousState = values.state;
    return changed;
  }

  function armStatusRefresh() {
    refreshBudget = Math.max(refreshBudget, 40);
    if (refreshTimer) return;
    refreshTimer = window.setTimeout(() => {
      refreshTimer = 0;
      load();
    }, 250);
  }

  function wireLinks() {
    const confirm = byId('confirm-button');
    if (confirm) {
      confirm.addEventListener('click', (event) => {
        if (confirm.getAttribute('aria-disabled') === 'true' || !confirm.hasAttribute('href')) {
          event.preventDefault();
          return;
        }
        submitted = true;
        // Keep the href for this click's default navigation; disable only after
        // the browser has handed the exact /confirm navigation to the host.
        window.setTimeout(() => setConsent(false), 0);
        armStatusRefresh();
      });
    }
    for (const id of ['cancel-button', 'retry-button', 'cancel-pending-button',
      'return-button', 'return-unavailable-button']) {
      const node = byId(id);
      if (!node) continue;
      node.addEventListener('click', () => {
        if (node.getAttribute('aria-disabled') === 'true' || !node.hasAttribute('href')) return;
        armStatusRefresh();
      });
    }
  }

  async function load() {
    if (loading) {
      if (refreshBudget > 0 && !refreshTimer) {
        refreshBudget -= 1;
        refreshTimer = window.setTimeout(() => {
          refreshTimer = 0;
          load();
        }, 400);
      }
      return;
    }
    loading = true;
    try {
      if (!messages) {
        messages = validateMessages(await fetchJson('/messages.json', MAX_MESSAGES_BYTES));
      }
      const values = validate(await fetchJson('/projection.json', MAX_PROJECTION_BYTES));
      apply(values);
      if (values.state === 'submitting' || values.state === 'pending_retry') {
        attempts += 1;
        if (attempts <= POLL_LIMIT) window.setTimeout(load, POLL_DELAY);
        else unavailable('projection_load_failed');
      } else if (refreshBudget > 0 && values.state === 'review') {
        refreshBudget -= 1;
        if (refreshTimer) window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(() => {
          refreshTimer = 0;
          load();
        }, 500);
      }
    } catch (error) {
      unavailable(error instanceof ReviewError ? error.code : 'projection_load_failed');
    } finally {
      loading = false;
    }
  }

  function init() {
    const checkbox = byId('consent');
    if (!checkbox) return;
    checkbox.checked = false;
    setConsent(false);
    checkbox.addEventListener('change', () => {
      setConsent(previousState === 'review' && !submitted);
    });
    wireLinks();
    load();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
