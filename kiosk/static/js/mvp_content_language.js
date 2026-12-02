"use strict";

(() => {
    const select = document.getElementById("mvp-content-language");
    const current = document.documentElement.lang;
    const status = document.getElementById("mvp-language-status");
    let edited = false;
    function track(event) {
        if (event.target.form) edited = true;
    }
    document.addEventListener("input", track);
    document.addEventListener("change", track);
    function selectLanguage(value) {
        if ((value !== "en" && value !== "ru") || value === current) return;
        if (edited) {
            select.value = current;
            status.textContent = current === "en" ? "Save or cancel your changes before switching languages."
                : "Сохраните или отмените изменения перед сменой языка.";
            return;
        }
        const name = "kiosk_mvp_language";
        const secure = location.protocol === "https:" ? "; Secure" : "";
        document.cookie = `${name}=${value}; Path=/; Max-Age=31536000; SameSite=Strict${secure}`;
        if (document.cookie.split("; ").includes(`${name}=${value}`)) location.reload();
        else {
            select.value = current;
            status.textContent = current === "en" ? "Language preference could not be saved."
                : "Не удалось сохранить выбор языка.";
        }
    }
    select.addEventListener("change", () => selectLanguage(select.value));
    function useNativeLocale(value) {
        if (value !== "ru" && value !== "en") return;
        selectLanguage(value);
        if (!edited) document.getElementById("mvp-language-control").hidden = true;
    }
    window.addEventListener("kiosk:mvp-language", (event) => useNativeLocale(event.detail));
    useNativeLocale(window.__kioskInterfaceLanguage);
})();
