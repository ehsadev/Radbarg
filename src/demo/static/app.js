"use strict";

const get = id => document.getElementById(id);
const count = new Intl.NumberFormat("fa-IR");
const decimal = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });
const selected = new Set();
const stageElements = new Map();
const previews = new Map();
const stageDefinitions = [
  ["extract", "استخراج متن", "خواندن متن صفحه‌های PDF"],
  ["chunk", "قطعه‌بندی", "جدا کردن بخش‌های قابل جست‌وجو"],
  ["embed", "امبدینگ", "تبدیل قطعه‌ها به بردار عددی"],
  ["index", "ثبت در نمایه", "ذخیرهٔ بردار و نشانی منبع"],
  ["retrieve", "بازیابی", "یافتن قطعه‌های مرتبط با سؤال"],
  ["generate", "پاسخ و استناد", "آماده‌سازی پاسخ با تکیه بر منبع"],
];
const errors = {
  busy: "سرور هنوز مشغول پردازش است. کمی بعد دوباره امتحان کنید.",
  encrypted_pdf: "فایل PDF رمز دارد. نسخهٔ بدون رمز را بارگذاری کنید.",
  invalid_pdf: "این فایل به‌عنوان PDF قابل خواندن نیست.",
  ocr_required: "این PDF متن قابل استخراج ندارد و به OCR نیاز دارد.",
  empty_pdf: "در این PDF متنی پیدا نشد.",
  file_limit: "اندازهٔ فایل بیشتر از حد مجاز است.",
  page_limit: "این فایل بیش از تعداد صفحهٔ مجاز دارد.",
  extracted_text_limit: "حجم متن استخراج‌شده بیش از حد مجاز است.",
  chunk_limit: "فایل قطعهٔ قابل جست‌وجو ندارد یا تعداد قطعه‌ها بیش از حد مجاز است.",
  unknown_model: "یکی از مدل‌های موجود را انتخاب کنید.",
  document_not_found: "یکی از فایل‌های موجود در کتابخانه را انتخاب کنید.",
  library_limit: "کتابخانهٔ پیش‌نمایش پر است.",
  embedding_failed: "امبدینگ انجام نشد. وضعیت مدل را بررسی کنید یا با مدل محلی امتحان کنید.",
  generation_failed: "مدل نتوانست پاسخ مستند تولید کند. مدل دیگری انتخاب کنید یا تنظیمات سرور را بررسی کنید.",
};
let locked = false;

function make(tag, className = "", value = "") {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = value;
  return element;
}

function setFeedback(id, text = "", failed = false) {
  const target = get(id);
  target.classList.toggle("error", failed);
  target.textContent = text;
}

function updateControls() {
  const canUpload = !locked && Boolean(get("embedding").value);
  get("choose-file").disabled = !canUpload;
  get("sample").disabled = !canUpload;
  get("embedding").disabled = locked || !get("embedding").options.length;
  get("generation").disabled = locked || !get("generation").options.length;
  get("ask").disabled = !canUpload || !selected.size
    || !get("generation").value || !get("question").value.trim();
  const selectedName = selected.size === 1
    ? get("documents").querySelector("input:checked")?.closest("label")
      ?.querySelector(".document-name")?.textContent
    : null;
  get("selection").replaceChildren(selectedName
    ? make("bdi", "", selectedName)
    : document.createTextNode(selected.size ? count.format(selected.size) + " فایل انتخاب‌شده" : "فایلی انتخاب نشده"));
  for (const input of get("documents").querySelectorAll("input")) input.disabled = locked;
}

function renderDocuments(documents) {
  const list = get("documents");
  const ids = new Set(documents.map(doc => doc.id));
  for (const id of selected) {
    if (!ids.has(id)) selected.delete(id);
  }
  list.replaceChildren();
  for (const doc of documents) {
    const row = get("document-row").content.cloneNode(true);
    const checkbox = row.querySelector("input");
    checkbox.checked = selected.has(doc.id);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selected.add(doc.id);
      else selected.delete(doc.id);
      updateControls();
    });
    row.querySelector(".document-name").textContent = doc.name;
    row.querySelector(".document-pages").textContent = count.format(doc.pages) + " صفحه";
    const link = row.querySelector(".document-open");
    link.href = pdfUrl(doc.id);
    link.setAttribute("aria-label", "باز کردن PDF «" + doc.name + "»");
    list.append(row);
  }
  get("library-count").textContent = count.format(documents.length) + " فایل";
  get("saved-documents").hidden = !documents.length;
  updateControls();
}

function fillModelSelect(id, models) {
  const select = get(id);
  const current = select.value;
  select.replaceChildren(...models.map(model => new Option(model.label, model.id)));
  if (models.some(model => model.id === current)) select.value = current;
}

function pdfUrl(id, page) {
  const url = "/api/documents/" + encodeURIComponent(id) + "/pdf";
  return page ? url + "#page=" + encodeURIComponent(page) : url;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(errorText(result?.error ?? result?.detail, "ارتباط با سرور انجام نشد. دوباره امتحان کنید."));
  }
  return result;
}

function errorText(error, fallback) {
  const code = error?.code ?? error;
  const message = error?.message ?? error;
  if (Object.hasOwn(errors, code)) return errors[code];
  return typeof message === "string" && /\p{Script=Arabic}/u.test(message) ? message : fallback;
}

function postJson(path, payload) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

function drawStages(stages, status) {
  const latest = stages.filter(stage => stageElements.has(stage)).at(-1);
  for (const [id, row] of stageElements) {
    const finished = stages.includes(id) && (id !== latest || status === "done");
    const current = id === latest && status === "running";
    const failed = id === latest && status === "error";
    row.dataset.state = finished ? "done" : current ? "current" : failed ? "error" : "waiting";
    const label = finished ? "انجام شد" : current ? "در حال اجرا" : failed ? "ناموفق" : "اجرا نشده";
    row.querySelector(".stage-status").textContent = label;
    if (current) row.setAttribute("aria-current", "step");
    else row.removeAttribute("aria-current");
  }
  const title = stageDefinitions.find(([id]) => id === latest)?.[1];
  const message = status === "done" ? "پردازش کامل شد."
    : status === "error" ? "پردازش متوقف شد."
    : title ? "در حال اجرا: " + title : "";
  const live = get("pipeline-status");
  if (live.textContent !== message) live.textContent = message;
}

function setupStages() {
  for (const [id, title, description] of stageDefinitions) {
    const row = get("stage-row").content.firstElementChild.cloneNode(true);
    row.dataset.stage = id;
    row.querySelector("strong").textContent = title;
    row.querySelector("small").textContent = description;
    stageElements.set(id, row);
    get("stages").append(row);
  }
}

function renderPreview(kind) {
  const data = previews.get(kind);
  if (!data) return;
  for (const name of ["upload", "ask"]) {
    const button = get("preview-" + name);
    button.hidden = !previews.has(name);
    button.setAttribute("aria-pressed", String(kind === name));
  }
  const container = get("preview-content");
  container.replaceChildren();
  const metrics = [];
  if (Number.isFinite(data.chunks)) metrics.push(count.format(data.chunks) + " قطعه");
  if (Number.isFinite(data.dimensions)) metrics.push(count.format(data.dimensions) + " بُعد");
  if (metrics.length) container.append(make("p", "", metrics.join(" · ")));
  if (Array.isArray(data.vector) && data.vector.length) {
    const vector = data.vector.slice(0, 12).map(value => decimal.format(value)).join(", ");
    container.append(make("pre", "", "[" + vector + (data.dimensions > Math.min(data.vector.length, 12) ? ", …]" : "]")));
  }
  if (data.excerpt) appendExcerpt(container, "نمونهٔ متن استخراج‌شده", data.excerpt);
  if (Array.isArray(data.hits)) {
    for (const hit of data.hits.slice(0, 5)) {
      const title = "صفحهٔ " + count.format(hit.page_number) + " · " + hit.document_name;
      const score = Number.isFinite(hit.score) ? " · شباهت " + decimal.format(hit.score) : "";
      appendExcerpt(container, title + score, hit.excerpt);
    }
  }
  get("preview").hidden = !container.childElementCount;
}

function appendExcerpt(container, title, text) {
  const detail = make("details");
  const excerpt = make("blockquote", "", text);
  excerpt.dir = "auto";
  detail.append(make("summary", "", title), excerpt);
  container.append(detail);
}

async function followJob(submit, kind) {
  drawStages([], "running");
  const { job_id: id } = await submit();
  const deadline = Date.now() + 600000;
  while (Date.now() < deadline) {
    const job = await request("/api/jobs/" + encodeURIComponent(id));
    drawStages(job.stages, job.status);
    if (job.status === "done") {
      if (job.result.preview) {
        previews.set(kind, job.result.preview);
        renderPreview(kind);
      }
      return job.result;
    }
    if (job.status === "error") {
      throw new Error(errorText(job.error, "پردازش انجام نشد. فایل و مدل انتخاب‌شده را بررسی کنید."));
    }
    await new Promise(resolve => window.setTimeout(resolve, 260));
  }
  throw new Error("زمان انتظار به پایان رسید. اگر مدل برای اولین بار آماده می‌شود، کمی بعد دوباره امتحان کنید.");
}

async function runAction(statusId, initial, action) {
  if (locked) return;
  locked = true;
  updateControls();
  setFeedback(statusId, initial);
  try {
    await action();
  } catch (error) {
    setFeedback(statusId, error.message, true);
  } finally {
    locked = false;
    updateControls();
  }
}

function addMessage(title, text, mine = false) {
  get("welcome").hidden = true;
  const article = make("article", mine ? "message mine" : "message");
  const message = make("p", "message-text", text);
  message.dir = "auto";
  article.append(make("h3", "", title), message);
  get("messages").append(article);
  return article;
}

function appendCitations(article, citations) {
  if (!citations.length) return;
  const list = make("div", "citation-list");
  for (const citation of citations) {
    const detail = make("details", "citation");
    const summary = make("summary", "", "صفحهٔ " + count.format(citation.page_number) + " · ");
    summary.append(make("bdi", "", citation.document_name));
    const excerpt = make("blockquote", "", citation.excerpt);
    excerpt.dir = "auto";
    const link = make("a", "", "باز کردن صفحهٔ منبع");
    link.href = pdfUrl(citation.document_id, citation.page_number);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    detail.append(summary, excerpt, link);
    list.append(detail);
  }
  article.append(list);
}

function uploadFile(file) {
  if (!file || locked || !get("embedding").value) return;
  if (!file.name.toLowerCase().endsWith(".pdf") && file.type !== "application/pdf") {
    setFeedback("library-status", "یک فایل PDF انتخاب کنید.", true);
    return;
  }
  const query = new URLSearchParams({ name: file.name, embedding: get("embedding").value });
  return addDocument(() => request("/api/documents?" + query, {
    method: "POST", headers: { "Content-Type": "application/pdf" }, body: file,
  }));
}

function addDocument(submit, sample = false) {
  return runAction("library-status", "در حال آماده‌سازی PDF…", async () => {
    const result = await followJob(submit, "upload");
    selected.clear();
    selected.add(result.id);
    renderDocuments(await request("/api/documents"));
    setFeedback("library-status", "سند برای پرسش آماده است.");
    if (sample && !get("question").value.trim()) {
      get("question").value = "How many books can a library member borrow at once?";
    }
  });
}

get("question-form").addEventListener("submit", event => {
  event.preventDefault();
  if (get("ask").disabled) return;
  const question = get("question").value.trim();
  const payload = {
    question,
    document_ids: [...selected],
    embedding: get("embedding").value,
    generation: get("generation").value,
  };
  runAction("chat-status", "در حال جست‌وجوی سند و آماده‌سازی پاسخ…", async () => {
    addMessage("شما", question, true);
    const result = await followJob(() => postJson("/api/ask", payload), "ask");
    const text = result.insufficient_evidence ? "در سندهای انتخاب‌شده شواهد کافی برای پاسخ پیدا نشد." : result.answer;
    const article = addMessage("رادبرگ", text);
    appendCitations(article, result.citations);
    if (get("question").value.trim() === question) get("question").value = "";
    setFeedback("chat-status");
    const { top, bottom } = article.getBoundingClientRect();
    if (top < 0 || bottom > window.innerHeight) article.scrollIntoView({ block: "start" });
  });
});

get("question").addEventListener("input", updateControls);
get("embedding").addEventListener("change", updateControls);
get("generation").addEventListener("change", updateControls);
get("openrouter-form").addEventListener("submit", async event => {
  event.preventDefault();
  const button = get("openrouter-form").querySelector("button");
  const input = get("openrouter-key");
  if (button.disabled) return;
  button.disabled = true;
  try {
    const models = await postJson("/api/openrouter/keys", { key: input.value.trim() });
    input.value = "";
    fillModelSelect("embedding", models.embedding);
    fillModelSelect("generation", models.generation);
    updateControls();
    setFeedback("openrouter-status", "کلید برای این اجرای سرور اضافه شد.");
  } catch {
    setFeedback("openrouter-status", "کلید اضافه نشد. قالب کلید و سقف پنج کلید را بررسی کنید.", true);
  } finally {
    button.disabled = false;
  }
});
for (const name of ["upload", "ask"]) {
  get("preview-" + name).addEventListener("click", () => renderPreview(name));
}
get("choose-file").addEventListener("click", () => get("file").click());
get("file").addEventListener("change", event => {
  uploadFile(event.currentTarget.files[0]);
  event.currentTarget.value = "";
});
get("sample").addEventListener("click", () => {
  addDocument(() => postJson("/api/sample", { embedding: get("embedding").value }), true);
});

const dropZone = get("drop-zone");
dropZone.addEventListener("dragover", event => {
  event.preventDefault();
  if (!get("choose-file").disabled) dropZone.classList.add("over");
});
dropZone.addEventListener("dragleave", event => {
  if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove("over");
});
dropZone.addEventListener("drop", event => {
  event.preventDefault();
  dropZone.classList.remove("over");
  uploadFile(event.dataTransfer.files[0]);
});

setupStages();
Promise.all([request("/api/models"), request("/api/documents")])
  .then(([models, documents]) => {
    fillModelSelect("embedding", models.embedding);
    fillModelSelect("generation", models.generation);
    renderDocuments(documents);
  })
  .catch(error => setFeedback("library-status", error.message, true));
