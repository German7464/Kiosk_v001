"use strict";

(() => {
  const t = (ru, en) => window.mvpText?.(en, ru) ?? ru;
  const form = el("feed-draft");
  if (!form) return;
  const status = el("feed-state");
  const media = el("feed-media");
  const ready = el("feed-ready");
  const list = el("feed-posts");
  const configure = el("feed-configure");
  const confirmation = el("feed-configure-confirmation");
  let editing = null, mediaPaths = [], busy = false, dirty = true, account = null, epoch = 0;
  let pendingDraft = null;
  const errors = {
    draft_version_conflict: () => t("Черновик изменился. Текст в форме сохранён. Откройте свежую версию в списке.", "The draft changed. Your text remains in the form. Open the latest version in the list."),
    native_session_required: () => t("Войдите на доверенном устройстве.", "Sign in on a trusted device."),
    feed_targets_not_configured: () => t("Подключите экраны к ленте из профиля администратора.", "Connect screens to the feed using an administrator account."),
    video_tools_unavailable: () => t("Инструменты подготовки видео не настроены на сервере.", "Video tools are not configured on the server."),
    media_queue_full: () => t("Очередь подготовки медиа заполнена. Повторите позже.", "The media queue is full. Try again later."),
  };
  const note = value => { status.textContent = value; };
  const checkSession = owner => { if (owner !== epoch) throw new Error("session_changed"); };
  const refused = error => note(Object.hasOwn(errors, error.message) ? errors[error.message]() : `${t("Операция не выполнена", "Action failed")} (${error.message}).`);
  const video = path => path.endsWith(".mp4");
  form.addEventListener("invalid", event => {
    const options = event.target.closest("details");
    if (options) options.open = true;
  }, true);
  function updateControls() {
    for (const control of form.elements) {
      control.disabled = busy || (control === ready && Boolean(editing?.ready) && !dirty);
    }
    for (const control of list.querySelectorAll("button")) control.disabled = busy;
    for (const id of ["feed-configure", "feed-configure-apply", "feed-configure-cancel",
      "feed-load", "feed-preview-targets"]) el(id).disabled = busy;
  }
  function setBusy(value) {
    busy = value;
    updateControls();
  }
  function setDirty(value) {
    dirty = value;
    updateControls();
  }
  const button = (label, action) => {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = label;
    element.addEventListener("click", action);
    return element;
  };

  function showMedia() {
    media.replaceChildren();
    mediaPaths.forEach((path, index) => {
      const row = document.createElement("div");
      row.className = "feed-preview";
      const view = document.createElement(video(path) ? "video" : "img");
      view.src = "/api/feed/preview/" + encodeURIComponent(path.split("/").pop());
      if (video(path)) { view.controls = true; view.preload = "metadata"; }
      else view.alt = `${t("Изображение ", "Image ")}${index + 1}`;
      row.append(view);
      if (index > 0) row.append(button(t("Раньше", "Move earlier"), () => {
        [mediaPaths[index - 1], mediaPaths[index]] = [mediaPaths[index], mediaPaths[index - 1]];
        setDirty(true);
        showMedia();
      }));
      row.append(button(t("Удалить", "Remove"), () => {
        mediaPaths.splice(index, 1);
        setDirty(true);
        showMedia();
      }));
      media.append(row);
    });
    updateControls();
  }

  function edit(item) {
    editing = item;
    pendingDraft = null;
    form.elements.title.value = item.payload.title;
    form.elements.description.value = item.payload.full_description || item.payload.short_description;
    form.elements.order.value = item.payload.sort_order;
    form.elements.tags.value = item.payload.tags.join(", ");
    mediaPaths = item.payload.video ? [item.payload.video] : (item.payload.gallery || []).slice();
    setDirty(false);
    showMedia();
    form.elements.title.focus();
  }

  async function load(owner = epoch) {
    const data = await api("/api/feed/posts");
    checkSession(owner);
    list.replaceChildren();
    data.objects.forEach(item => {
      const node = document.createElement("li");
      node.append(button(item.payload.title, () => { if (!busy) edit(item); }));
      if (item.ready) node.append(document.createTextNode(t(" · Готов", " · Ready")));
      list.append(node);
    });
    updateControls();
    return data.objects;
  }

  async function reloadAfterAction(owner, success) {
    note(success);
    try { await load(owner); }
    catch {
      if (owner === epoch) note(success + t(" Не удалось обновить список. Нажмите «Показать черновики».", " Could not refresh the list. Select Show drafts."));
    }
  }

  async function upload(file, owner) {
    const isVideo = /\.mp4$/i.test(file.name);
    const setup = await api("/api/feed/uploads", {kind: isVideo ? "video" : "image", size: file.size});
    checkSession(owner);
    const route = "/api/feed/uploads/" + encodeURIComponent(setup.id);
    for (let offset = 0; offset < file.size;) {
      const bytes = file.slice(offset, offset + setup.chunk_bytes);
      const result = await api(route, bytes, "POST", offset, () => note(t("Ожидаем продолжение загрузки", "Waiting to resume upload")));
      checkSession(owner);
      if (result.received !== offset + bytes.size) throw new Error("media_chunk_position");
      offset = result.received;
      note(`${t("Загружено ", "Uploaded ")}${Math.floor(100 * offset / file.size)}%`);
    }
    let result = await api(route + "/finish", {});
    checkSession(owner);
    while (result.state === "processing") {
      note(isVideo ? t("Готовим видео", "Preparing video") : t("Готовим изображение", "Preparing image"));
      await new Promise(finish => setTimeout(finish, 1800));
      checkSession(owner);
      result = await api(route);
      checkSession(owner);
    }
    if (result.state !== "ready") throw new Error(result.reason || "media_preparation_failed");
    return result.path;
  }

  form.elements.media.addEventListener("change", async (event) => {
    const files = Array.from(event.target.files);
    event.target.value = "";
    if (busy || !files.length) return;
    const uploadsVideo = files.some(file => /\.mp4$/i.test(file.name));
    if ((uploadsVideo && (files.length !== 1 || mediaPaths.length))
        || (!uploadsVideo && (mediaPaths.some(video) || mediaPaths.length + files.length > 3))) {
      note(t("Выберите до трёх изображений или одно видео.", "Choose up to three images or one video."));
      return;
    }
    setBusy(true);
    const owner = epoch;
    try {
      for (const file of files) {
        const path = await upload(file, owner);
        mediaPaths.push(path);
        setDirty(true);
        showMedia();
      }
      note(t("Медиа готово. Сохраните черновик или отметьте пост готовым.",
        "Media is ready. Save the draft or mark the post ready."));
    } catch (error) { if (owner === epoch) refused(error); }
    finally { setBusy(false); }
  });

  form.addEventListener("reset", event => {
    if (busy) { event.preventDefault(); return; }
    editing = null;
    pendingDraft = null;
    mediaPaths = [];
    setDirty(true);
    showMedia();
    note("");
  });
  form.addEventListener("input", () => { setDirty(true); });

  async function saveDraft(owner) {
    if (editing && !dirty) return;
    const description = form.elements.description.value;
    const payload = {
      title: form.elements.title.value, short_description: description.slice(0, 4096),
      full_description: description, event_date: editing ? editing.payload.event_date : null,
      place: editing ? editing.payload.place : "", sort_order: Number(form.elements.order.value),
      status: "active", images: editing ? editing.payload.images : [],
      tags: [...new Set(form.elements.tags.value.split(",").map(tag => tag.trim()).filter(Boolean))],
      gallery: mediaPaths.filter(path => !video(path)), video: mediaPaths.find(video) || null,
    };
    if (!editing) {
      pendingDraft ??= {
        identity: null, expected_version: 0, payload,
        request_id: Array.from(crypto.getRandomValues(new Uint8Array(16)),
          value => value.toString(16).padStart(2, "0")).join(""),
      };
      const created = await api("/api/feed/draft", pendingDraft);
      checkSession(owner);
      const submitted = pendingDraft.payload;
      editing = {id: created.identity, version: created.version_number, payload: submitted, ready: false};
      pendingDraft = null;
      if (JSON.stringify(submitted) === JSON.stringify(payload)) {
        setDirty(false);
        return;
      }
    }
    const id = editing.id;
    const result = await api("/api/feed/draft", {identity: id, expected_version: editing.version, payload});
    checkSession(owner);
    editing = {id, version: result.version_number, payload, ready: false};
    setDirty(false);
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const markReady = event.submitter === ready;
    if (markReady && editing?.ready && !dirty) return;
    setBusy(true);
    const owner = epoch;
    try {
      await saveDraft(owner);
      checkSession(owner);
      if (markReady) {
        await api("/api/feed/ready", {identity: editing.id, version: editing.version});
        checkSession(owner);
        editing.ready = true;
      }
      await reloadAfterAction(owner, markReady ? t("Можно публиковать.", "Ready to publish.") :
        t("Черновик сохранён.", "Draft saved."));
      if (markReady) {
        try {
          if (!await loadTargets(owner)) noTargets();
        } catch {
          if (owner === epoch) note(t("Пост готов. Предпросмотр недоступен. Повторите из списка экранов.",
            "The post is ready. Preview is unavailable. Use Preview screens to retry."));
        }
      }
    } catch (error) { if (owner === epoch) refused(error); }
    finally { setBusy(false); }
  });
  el("feed-load").addEventListener("click", () => load().catch(refused));
  const noTargets = () => note(t("Подключите экраны с версией MVP.", "Connect screens running the MVP."));
  async function loadTargets(owner) {
    checkSession(owner);
    const result = await api("/api/feed/targets");
    checkSession(owner);
    const targets = el("feed-targets");
    targets.replaceChildren();
    for (const target of result.targets) {
      const node = document.createElement("li");
      const link = document.createElement("a");
      link.className = "button-link";
      link.href = "/api/feed/target-preview?" + new URLSearchParams({
        device: target.device_id, target: target.projection, revision_sha256: result.plan.revision_sha256,
      });
      link.textContent = `${target.mode === "tv" ? t("ТВ", "TV") : t("Киоск", "Kiosk")} · ${target.profile_id} · ${target.device_id}`;
      node.append(link);
      targets.append(node);
    }
    return result.targets.length;
  }
  el("feed-preview-targets").addEventListener("click", async () => {
    const owner = epoch;
    try { if (!await loadTargets(owner)) noTargets(); }
    catch (error) { if (owner === epoch) refused(error); }
  });
  el("feed-inbox-load").addEventListener("click", async () => {
    try {
      const owner = account;
      const inbox = await api("/api/feed/inbox");
      if (account !== owner) return;
      lines(el("feed-inbox-list"), inbox.messages.map(item => item.text));
    } catch (error) { refused(error); }
  });
  configure.addEventListener("click", () => {
    confirmation.hidden = false;
    el("feed-configure-cancel").focus();
  });
  el("feed-configure-cancel").addEventListener("click", () => {
    confirmation.hidden = true;
    configure.focus();
  });
  el("feed-configure-apply").addEventListener("click", async () => {
    if (busy || confirmation.hidden || !account) return;
    const owner = epoch;
    setBusy(true);
    try {
      const result = await api("/api/feed/configure", {});
      checkSession(owner);
      confirmation.hidden = true;
      note(`${t("Настроено экранов: ", "Screens connected: ")}${result.targets}`);
    } catch (error) { if (owner === epoch) refused(error); }
    finally {
      setBusy(false);
      if (owner === epoch) (confirmation.hidden ? configure : el("feed-configure-apply")).focus();
    }
  });
  window.refreshMvpFeed = data => {
    const canEdit = data.pages_editor || data.account_feed_publish;
    const next = data.authenticated && data.state === "active" && canEdit && data.user ? data.user.id : null;
    if (account !== next) {
      account = next;
      epoch += 1;
      list.replaceChildren();
      el("feed-targets").replaceChildren();
      el("feed-inbox-list").replaceChildren();
      editing = null;
      pendingDraft = null;
      mediaPaths = [];
      setDirty(true);
      confirmation.hidden = true;
      form.elements.title.value = "";
      form.elements.description.value = "";
      form.elements.tags.value = "";
      form.elements.order.value = "0";
      form.elements.media.value = "";
      note("");
      showMedia();
    }
    const canManage = Boolean(next && data.trusted && data.admin);
    setVisible("feed-article", Boolean(next));
    setVisible("feed-configure", canManage);
    if (!canManage) confirmation.hidden = true;
    setVisible("feed-inbox", canManage);
  };
})();
