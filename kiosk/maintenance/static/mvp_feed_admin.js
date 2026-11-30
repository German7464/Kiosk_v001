"use strict";

(() => {
  const form = el("feed-draft");
  if (!form) return;
  const status = el("feed-state");
  const media = el("feed-media");
  const ready = el("feed-ready");
  const list = el("feed-posts");
  let editing = null, mediaPaths = [], busy = false, account = null, epoch = 0;
  const errors = {
    draft_version_conflict: "Черновик изменился. Текст в форме сохранён. Откройте свежую версию в списке.",
    native_session_required: "Войдите на доверенном устройстве.",
    feed_targets_not_configured: "Подключите экраны к ленте из профиля администратора.",
    video_tools_unavailable: "Инструменты подготовки видео не настроены на сервере.",
    media_queue_full: "Очередь подготовки медиа заполнена. Повторите позже.",
  };
  const note = value => { status.textContent = value; };
  const checkSession = owner => { if (owner !== epoch) throw new Error("session_changed"); };
  const refused = error => note(errors[error.message] || `Операция не выполнена (${error.message}).`);
  const video = path => path.endsWith(".mp4");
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
      else view.alt = `Изображение ${index + 1}`;
      row.append(view);
      if (index > 0) row.append(button("Раньше", () => {
        [mediaPaths[index - 1], mediaPaths[index]] = [mediaPaths[index], mediaPaths[index - 1]];
        ready.disabled = true;
        showMedia();
      }));
      row.append(button("Удалить", () => {
        mediaPaths.splice(index, 1);
        ready.disabled = true;
        showMedia();
      }));
      media.append(row);
    });
  }

  function edit(item) {
    editing = item;
    form.elements.title.value = item.payload.title;
    form.elements.description.value = item.payload.full_description || item.payload.short_description;
    form.elements.order.value = item.payload.sort_order;
    form.elements.tags.value = item.payload.tags.join(", ");
    mediaPaths = item.payload.video ? [item.payload.video] : (item.payload.gallery || []).slice();
    ready.disabled = item.ready;
    showMedia();
    form.elements.title.focus();
  }

  async function load(owner = epoch) {
    const data = await api("/api/drafts");
    checkSession(owner);
    list.replaceChildren();
    data.objects.forEach(item => {
      const node = document.createElement("li");
      node.append(button(item.payload.title, () => { if (!busy) edit(item); }));
      if (item.ready) node.append(document.createTextNode(" · Готов"));
      list.append(node);
    });
    return data.objects;
  }

  async function upload(file, owner) {
    const isVideo = /\.mp4$/i.test(file.name);
    const setup = await api("/api/feed/uploads", {kind: isVideo ? "video" : "image", size: file.size});
    checkSession(owner);
    const route = "/api/feed/uploads/" + encodeURIComponent(setup.id);
    for (let offset = 0; offset < file.size;) {
      const bytes = file.slice(offset, offset + setup.chunk_bytes);
      const result = await api(route, bytes, "POST", offset, () => note("Ожидаем продолжение загрузки"));
      checkSession(owner);
      if (result.received !== offset + bytes.size) throw new Error("media_chunk_position");
      offset = result.received;
      note(`Загружено ${Math.floor(100 * offset / file.size)}%`);
    }
    let result = await api(route + "/finish", {});
    checkSession(owner);
    while (result.state === "processing") {
      note(isVideo ? "Готовим видео" : "Готовим изображение");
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
      note("Выберите до трёх изображений или одно видео.");
      return;
    }
    busy = true;
    const owner = epoch;
    const prior = ready.disabled;
    ready.disabled = true;
    form.querySelector('button[type="submit"]').disabled = true;
    form.elements.media.disabled = true;
    try {
      for (const file of files) {
        const path = await upload(file, owner);
        mediaPaths.push(path);
        showMedia();
      }
      note("Медиа готово. Сохраните черновик.");
    } catch (error) { if (owner === epoch) { refused(error); if (!mediaPaths.length) ready.disabled = prior; } }
    finally {
      busy = false;
      form.elements.media.disabled = false;
      form.querySelector('button[type="submit"]').disabled = false;
    }
  });

  form.addEventListener("reset", event => {
    if (busy) { event.preventDefault(); return; }
    editing = null;
    mediaPaths = [];
    ready.disabled = true;
    showMedia();
    note("");
  });
  form.addEventListener("input", () => { ready.disabled = true; });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    const owner = epoch;
    try {
      let id = editing && editing.id;
      if (!id) {
        const existing = await load(owner);
        id = String(1 + Math.max(0, ...existing.map(post => Number(post.id))));
      }
      const description = form.elements.description.value;
      const payload = {
        title: form.elements.title.value, short_description: description.slice(0, 4096),
        full_description: description, event_date: editing ? editing.payload.event_date : null,
        place: editing ? editing.payload.place : "", sort_order: Number(form.elements.order.value),
        status: "active", images: editing ? editing.payload.images : [],
        tags: [...new Set(form.elements.tags.value.split(",").map(tag => tag.trim()).filter(Boolean))],
        gallery: mediaPaths.filter(path => !video(path)), video: mediaPaths.find(video) || null,
      };
      const result = await api("/api/feed/draft", {identity: id, expected_version: editing ? editing.version : 0, payload});
      checkSession(owner);
      editing = {id, version: result.version_number, payload, ready: false};
      ready.disabled = false;
      note("Черновик сохранён.");
      await load(owner);
    } catch (error) { if (owner === epoch) refused(error); }
    finally { busy = false; }
  });
  ready.addEventListener("click", async () => {
    if (busy || !editing) return;
    const owner = epoch;
    try {
      await api("/api/feed/ready", {identity: editing.id, version: editing.version});
      checkSession(owner);
      ready.disabled = true;
      note("Можно публиковать.");
      await load(owner);
    } catch (error) { if (owner === epoch) refused(error); }
  });
  el("feed-load").addEventListener("click", () => load().catch(refused));
  el("feed-preview-targets").addEventListener("click", async () => {
    try {
      const owner = account;
      const result = await api("/api/feed/targets");
      if (account !== owner) return;
      const targets = el("feed-targets");
      targets.replaceChildren();
      for (const target of result.targets) {
        const node = document.createElement("li");
        const link = document.createElement("a");
        link.className = "button-link";
        link.href = "/editor/pages/target-preview?" + new URLSearchParams({
          device: target.device_id, target: target.projection, revision_sha256: result.plan.revision_sha256,
        });
        link.textContent = `${target.mode === "tv" ? "ТВ" : "Киоск"} · ${target.profile_id} · ${target.device_id}`;
        node.append(link);
        targets.append(node);
      }
      if (!result.targets.length) note("Подключите экраны с версией MVP.");
    } catch (error) { refused(error); }
  });
  el("feed-inbox-load").addEventListener("click", async () => {
    try {
      const owner = account;
      const inbox = await api("/api/feed/inbox");
      if (account !== owner) return;
      lines(el("feed-inbox-list"), inbox.messages.map(item => item.text));
    } catch (error) { refused(error); }
  });
  el("feed-configure").addEventListener("click", async () => {
    if (!window.confirm("Назначить одну ленту подходящим экранам? Показ изменится только после подтверждения выпуска.")) return;
    try { note(`Настроено экранов: ${(await api("/api/feed/configure", {})).targets}`); }
    catch (error) { refused(error); }
  });
  window.refreshMvpFeed = data => {
    const next = data.authenticated && data.state === "active" && data.trusted && data.user ? data.user.id : null;
    if (account !== next) {
      account = next;
      epoch += 1;
      list.replaceChildren();
      el("feed-targets").replaceChildren();
      el("feed-inbox-list").replaceChildren();
      editing = null;
      mediaPaths = [];
      ready.disabled = true;
      form.elements.title.value = "";
      form.elements.description.value = "";
      form.elements.tags.value = "";
      form.elements.order.value = "0";
      form.elements.media.value = "";
      note("");
      showMedia();
    }
    setVisible("feed-article", Boolean(next && data.pages_editor));
    setVisible("feed-configure", Boolean(next && data.admin));
    setVisible("feed-inbox", Boolean(next && data.admin));
  };
})();
