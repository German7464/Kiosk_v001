"use strict";

(() => {
  const key = "kiosk.mvp.language";
  const select = document.getElementById("mvp-language");
  if (!select) return;
  const labels = document.querySelectorAll("[data-mvp-en][data-mvp-ru]");
  let language = "ru";
  function apply(value) {
    language = value === "en" ? "en" : "ru";
    select.value = language;
    document.documentElement.lang = language;
    document.title = language === "en" ? "Kiosk maintenance" : "Управление киоском";
    for (const label of labels) label.textContent = language === "en" ? label.dataset.mvpEn : label.dataset.mvpRu;
  }
  window.mvpText = (en, ru) => language === "en" ? en : ru;
  try { apply(localStorage.getItem(key)); } catch { apply("ru"); }
  select.addEventListener("change", () => {
    apply(select.value);
    try { localStorage.setItem(key, language); } catch { /* The current page still uses the selected language. */ }
  });
  window.addEventListener("kiosk:mvp-language", event => {
    if (event.detail !== "ru" && event.detail !== "en") return;
    apply(event.detail);
    document.getElementById("mvp-language-control").hidden = true;
  });
  const nativeLanguage = window.__kioskInterfaceLanguage;
  if (nativeLanguage === "ru" || nativeLanguage === "en") {
    apply(nativeLanguage);
    document.getElementById("mvp-language-control").hidden = true;
  }
})();
