const fullscreenButton = document.querySelector("[data-kiosk-fullscreen]");
const fullscreenMenuIcon = fullscreenButton.querySelector("[data-fullscreen-icon]");
const fullscreenMenuLabel = fullscreenButton.querySelector("[data-fullscreen-label]");
const credentialDialog = document.querySelector("[data-kiosk-credentials]");
const credentialForm = credentialDialog.querySelector("[data-credential-form]");
const credentialSubmit = credentialForm.querySelector("[data-credential-submit]");
const credentialError = credentialForm.querySelector("[data-credential-error]");
const credentialAttempts = credentialForm.querySelector("[data-credential-attempts]");
const credentialPassword = credentialForm.elements.password;
const credentialLabels = credentialDialog.dataset;
const fullscreenRoot = document.documentElement;
const enterFullscreen = fullscreenRoot.requestFullscreen || fullscreenRoot.webkitRequestFullscreen || fullscreenRoot.msRequestFullscreen;
const leaveFullscreen = document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen;
let credentialMode;
let credentialRequest = false;
let credentialDeadline = 0;
let attemptState = { used: 0, remaining: 3, retry_after: 0 };
let nativeExitToken;
try {
    const marker = /^#kiosk-native=([a-f0-9]{64})$/.exec(location.hash);
    if (marker) {
        sessionStorage.setItem("kiosk.nativeExit", marker[1]);
        history.replaceState(null, "", location.pathname + location.search);
    }
    nativeExitToken = marker ? marker[1] : sessionStorage.getItem("kiosk.nativeExit");
} catch {
    nativeExitToken = null;
}

function kioskIsFullscreen() {
    return Boolean(nativeExitToken || document.fullscreenElement || document.webkitFullscreenElement || document.msFullscreenElement);
}

function updateKioskFullscreenButton() {
    const active = kioskIsFullscreen();
    const label = active ? fullscreenButton.dataset.fullscreenExit : fullscreenButton.dataset.fullscreenEnter;
    fullscreenButton.setAttribute("aria-label", label);
    fullscreenButton.title = label;
    fullscreenButton.setAttribute("aria-pressed", String(active));
    if (fullscreenMenuLabel) {
        fullscreenMenuLabel.textContent = label;
        fullscreenMenuIcon.src = active ? fullscreenMenuIcon.dataset.exit : fullscreenMenuIcon.dataset.enter;
    }
}

function showCredentialError(message) {
    credentialError.textContent = message;
    credentialError.hidden = !message;
}

function updateCredentialDisplay() {
    const seconds = Math.max(0, Math.ceil((credentialDeadline - Date.now()) / 1000));
    const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    const counts = credentialLabels.attempts.replace("{used}", attemptState.used).replace("{remaining}", attemptState.remaining);
    const message = seconds ? `${counts} · ${credentialLabels.locked.replace("{time}", clock)}` : counts;
    if (credentialAttempts.textContent !== message) credentialAttempts.textContent = message;
    credentialSubmit.disabled = credentialRequest || seconds > 0;
}

function recordCredentialState(attempts) {
    attemptState = attempts;
    credentialDeadline = Date.now() + (attempts.retry_after || 0) * 1000;
    updateCredentialDisplay();
}

async function refreshCredentialState() {
    const response = await fetch("/admin/kiosk/auth-status", { cache: "no-store", signal: AbortSignal.timeout(8000) });
    if (!response.ok) throw new Error();
    recordCredentialState(await response.json());
}

async function openKioskCredentials(mode) {
    if (credentialDialog.open) return;
    credentialMode = mode;
    credentialForm.reset();
    credentialPassword.type = "password";
    const isLogin = mode === "login";
    credentialDialog.querySelector("[data-credential-title]").textContent = isLogin ? credentialLabels.loginTitle : credentialLabels.unlockTitle;
    credentialDialog.querySelector("[data-credential-copy]").textContent = isLogin ? credentialLabels.loginCopy : nativeExitToken ? credentialLabels.nativeCopy : credentialLabels.unlockCopy;
    credentialSubmit.textContent = isLogin ? credentialLabels.loginAction : credentialLabels.unlockAction;
    showCredentialError("");
    credentialDialog.showModal();
    credentialRequest = true;
    updateCredentialDisplay();
    try {
        await refreshCredentialState();
    } catch {
        showCredentialError(credentialLabels.error);
    } finally {
        credentialRequest = false;
        updateCredentialDisplay();
    }
}

async function sendKioskCredentials() {
    const isLogin = credentialMode === "login";
    const token = document.querySelector('meta[name="csrf-token"]');
    if (!token.content) {
        const session = await fetch("/api/display/diagnostics", { cache: "no-store", signal: AbortSignal.timeout(5000) });
        if (!session.ok) throw new Error();
        token.content = (await session.json()).csrf_token;
    }
    const headers = {
        "Content-Type": "application/json",
        "X-Kiosk-Controls": "1",
        "X-CSRF-Token": token.content,
    };
    if (!isLogin && nativeExitToken) headers["X-Kiosk-Native-Exit"] = nativeExitToken;
    const response = await fetch(isLogin ? "/admin/kiosk/login" : "/admin/fullscreen/validate", {
        method: "POST",
        headers,
        signal: AbortSignal.timeout(8000),
        body: JSON.stringify({ username: credentialForm.elements.username.value, password: credentialPassword.value }),
    });
    const data = await response.json();
    if (data.attempts && Number.isInteger(data.attempts.used)) recordCredentialState(data.attempts);
    if (!data.success) {
        showCredentialError(data.error || credentialLabels.error);
        credentialPassword.value = "";
        credentialPassword.focus();
        return false;
    }
    if (!isLogin && !nativeExitToken && kioskIsFullscreen()) await leaveFullscreen.call(document);
    credentialDialog.close();
    if (isLogin) location.assign(data.destination);
    return true;
}

credentialForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (credentialRequest || credentialDeadline > Date.now()) return;
    credentialRequest = true;
    updateCredentialDisplay();
    try {
        await sendKioskCredentials();
    } catch {
        showCredentialError(credentialLabels.error);
    } finally {
        credentialRequest = false;
        updateCredentialDisplay();
    }
});
credentialDialog.querySelector("[data-credential-close]").addEventListener("click", () => credentialDialog.close());
credentialForm.querySelector("[data-show-password]").addEventListener("change", (event) => {
    credentialPassword.type = event.target.checked ? "text" : "password";
});
credentialDialog.addEventListener("close", () => {
    credentialForm.reset();
    credentialPassword.type = "password";
});
window.setInterval(() => {
    if (!credentialDialog.open || !credentialDeadline || credentialRequest) return;
    updateCredentialDisplay();
    if (Date.now() >= credentialDeadline) {
        credentialDeadline = 0;
        credentialRequest = true;
        updateCredentialDisplay();
        refreshCredentialState().catch(() => showCredentialError(credentialLabels.error)).finally(() => {
            credentialRequest = false;
            updateCredentialDisplay();
        });
    }
}, 250);

fullscreenButton.hidden = !nativeExitToken && !enterFullscreen;
fullscreenButton.addEventListener("click", async () => {
    if (kioskIsFullscreen()) {
        await openKioskCredentials("unlock");
    } else {
        try {
            await enterFullscreen.call(fullscreenRoot);
        } catch {
            updateKioskFullscreenButton();
        }
    }
});
for (const name of ["fullscreenchange", "webkitfullscreenchange", "MSFullscreenChange"]) {
    document.addEventListener(name, updateKioskFullscreenButton);
}
const adminEntrance = document.querySelector("[data-open-admin]");
if (adminEntrance) adminEntrance.addEventListener("click", () => openKioskCredentials("login"));
updateKioskFullscreenButton();
