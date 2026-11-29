const byId = (id) => document.getElementById(id);
const message = byId("message");
const sessionBox = document.querySelector(".session");

function showMessage(text, kind = "success") {
  message.textContent = text;
  message.dataset.kind = kind;
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      cache: "no-store",
      ...options,
      headers: { "content-type": "application/json", ...options.headers },
    });
  } catch {
    throw new Error("ارتباط با سرویس برقرار نشد. اتصال را بررسی و دوباره تلاش کنید.");
  }
  if (!response.ok) {
    if (response.status === 401) throw new Error("برای این کار ابتدا وارد حساب شوید.");
    if (response.status === 403) throw new Error("درخواست از این صفحه پذیرفته نشد. صفحه را تازه‌سازی کنید.");
    if (response.status === 409) throw new Error("این روش ورود به حساب دیگری پیوند خورده است.");
    if (response.status === 404 || response.status === 405) {
      throw new Error("این قابلیت هنوز در سرویس فعال نشده است.");
    }
    if (response.status >= 500) {
      throw new Error("سرویس ورود در دسترس نیست یا هنوز پیکربندی نشده است.");
    }
    throw new Error("درخواست انجام نشد. اطلاعات را بررسی و دوباره تلاش کنید.");
  }
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function setBusy(button, busy, busyText) {
  if (!button.dataset.label) button.dataset.label = button.textContent;
  button.disabled = busy;
  button.textContent = busy ? busyText : button.dataset.label;
}

async function refreshSession() {
  const refresh = byId("refresh-session");
  refresh.disabled = true;
  sessionBox.dataset.state = "checking";
  try {
    const result = await request("/auth/session", { method: "GET", headers: {} });
    const authenticated = result?.authenticated === true;
    byId("session-title").textContent = authenticated ? "ورود به حساب فعال است" : "هنوز وارد حساب نشده‌اید";
    byId("session-detail").textContent = authenticated
      ? `شناسهٔ حساب: ${result.account_id || "فعال"}`
      : "برای ادامه، یکی از روش‌های ورود را انتخاب کنید.";
    sessionBox.dataset.state = authenticated ? "signed-in" : "signed-out";
    byId("signed-out-panel").hidden = authenticated;
    byId("signed-in-panel").hidden = !authenticated;
    if (authenticated) byId("page-title").textContent = "حساب کاربری";
    else byId("page-title").textContent = "ورود به رادبرگ";
    return authenticated;
  } catch (error) {
    byId("session-title").textContent = "وضعیت حساب در دسترس نیست";
    byId("session-detail").textContent = "دوباره تلاش کنید؛ وضعیت ورود از روی کوکی مرورگر خوانده نمی‌شود.";
    sessionBox.dataset.state = "error";
    byId("signed-out-panel").hidden = false;
    byId("signed-in-panel").hidden = true;
    showMessage(error.message, "error");
    return false;
  } finally {
    refresh.disabled = false;
  }
}

async function submitEmail(event, path, inputId, buttonId) {
  event.preventDefault();
  const input = byId(inputId);
  if (!input.reportValidity()) return;
  const button = byId(buttonId);
  setBusy(button, true, "در حال ارسال…");
  showMessage("");
  try {
    await request(path, {
      method: "POST",
      body: JSON.stringify({ email: input.value.trim() }),
    });
    showMessage(path.endsWith("/link")
      ? "اگر نشانی قابل پیوند باشد، پیوند تأیید برایتان ارسال می‌شود. برای تأیید، در همین حساب بمانید."
      : "اگر نشانی قابل استفاده باشد، پیوند ورود برایتان ارسال می‌شود.");
    input.value = "";
  } catch (error) {
    showMessage(error.message, "error");
  } finally {
    setBusy(button, false);
  }
}

async function beginGoogle(path, buttonId) {
  const button = byId(buttonId);
  setBusy(button, true, "در حال اتصال…");
  showMessage("");
  try {
    const result = await request(path, { method: "POST", body: "{}" });
    if (!result?.authorization_url || typeof result.authorization_url !== "string") {
      throw new Error("سرویس ورود Google نشانی مجاز برنگرداند.");
    }
    const target = new URL(result.authorization_url, window.location.origin);
    if (target.protocol !== "https:" || target.hostname !== "accounts.google.com") {
      throw new Error("نشانی ورود Google معتبر نیست.");
    }
    window.location.assign(target.href);
  } catch (error) {
    showMessage(error.message, "error");
    setBusy(button, false);
  }
}

byId("signin-form").addEventListener("submit", (event) =>
  submitEmail(event, "/auth/email", "email", "email-submit"));
byId("link-email-form").addEventListener("submit", (event) =>
  submitEmail(event, "/auth/email/link", "link-email", "link-email-submit"));
byId("google-signin").addEventListener("click", () => beginGoogle("/auth/google", "google-signin"));
byId("google-link").addEventListener("click", () => beginGoogle("/auth/google/link", "google-link"));
byId("refresh-session").addEventListener("click", refreshSession);
byId("logout").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  setBusy(button, true, "در حال خروج…");
  showMessage("");
  try {
    await request("/auth/logout", { method: "POST", body: "{}" });
    showMessage("از حساب خارج شدید.");
    await refreshSession();
  } catch (error) {
    showMessage(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

refreshSession();
