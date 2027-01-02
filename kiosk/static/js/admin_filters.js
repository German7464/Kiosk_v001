(() => {
    const options = document.querySelector(".filter-options");
    if (options.closest(".diagnostic-panel").clientWidth < 760 && !options.querySelector(".section-count")) {
        options.open = false;
    }
    options.addEventListener("invalid", () => { options.open = true; }, true);
})();
