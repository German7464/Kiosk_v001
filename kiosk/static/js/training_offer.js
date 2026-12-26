(() => {
    const offer = document.querySelector("[data-training-offer]");
    async function request(action) {
        const response = await fetch(offer.querySelector("a").href + "/appearance", {
            method: "POST", headers: { "X-CSRF-Token": document.querySelector("meta[name=csrf-token]").content },
            body: new URLSearchParams({ [action]: "1" }), signal: AbortSignal.timeout(4000),
        });
        if (response.ok) return response.json();
    }
    request("offer").then(value => {
        if (value?.offer) offer.hidden = false;
    }).catch(() => {});
    offer.querySelector("button").addEventListener("click", () => {
        offer.hidden = true;
        request("dismiss").catch(() => {});
    });
})();
