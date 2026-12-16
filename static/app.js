

let currentMode = "single";

const $ = (id) => document.getElementById(id);

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);

  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error("Сервер вернул некорректный ответ.");
  }

  if (!response.ok) {
    throw new Error(data.detail || "Ошибка сервера.");
  }

  return data;
}

function vehicleData() {
  return {
    make: $("make").value || null,
    model: $("model").value.trim() || null,
    year: $("year").value.trim() || null,
    vehicle_ref: $("vehicleValue").value.trim() || null
  };
}

function setMode(mode) {
  if (!["single", "bulk"].includes(mode)) return;

  currentMode = mode;

  $("singleMode").hidden = mode !== "single";
  $("bulkMode").hidden = mode !== "bulk";

  $("singleTab").classList.toggle("active", mode === "single");
  $("bulkTab").classList.toggle("active", mode === "bulk");

  $("results").replaceChildren();
}

async function identifyVehicle() {
  const value = $("vehicleValue").value.trim();
  const kind = $("vehicleKind").value;
  const out = $("vehicleMessage");
  const btn = $("identifyBtn");

  if (value.length < 5) {
    out.textContent = "Введите VIN или номер FRAME (не менее 5 символов).";
    return;
  }

  btn.disabled = true;
  out.textContent = "Проверяем…";

  try {
    const data = await requestJson("/api/vehicle/identify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, value })
    });

    out.textContent = data.message || "Проверка завершена.";
  } catch (error) {
    out.textContent = error.message || "Не удалось проверить автомобиль.";
  } finally {
    btn.disabled = false;
  }
}

async function runSearch() {
  const btn = $("searchBtn");
  const out = $("results");

  const query = $("query").value.trim();
  const query_type = $("kind").value;

  if (query.length < 2) {
    showNotice("Введите минимум два символа.");
    return;
  }

  btn.disabled = true;
  btn.textContent = "Ищем…";

  try {
    const data = await requestJson("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query_type,
        query,
        ...vehicleData()
      })
    });

    renderResults(data);
    await loadHistory();
  } catch (error) {
    showNotice(error.message || "Не удалось выполнить поиск.");
  } finally {
    btn.disabled = false;
    btn.textContent = "Найти запчасть";
  }
}

async function runBulkSearch() {
  const btn = $("bulkBtn");

  const items = $("bulkItems").value
    .split(/\n|,|;/)
    .map(item => item.trim())
    .filter(Boolean);

  if (!items.length) {
    showNotice("Добавьте хотя бы одну деталь.");
    return;
  }

  if (items.length > 50) {
    showNotice("Максимум 50 позиций за один запрос.");
    return;
  }

  btn.disabled = true;
  btn.textContent = "Обрабатываем…";

  try {
    const data = await requestJson("/api/bulk-search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query_type: $("bulkKind").value,
        items,
        ...vehicleData()
      })
    });

    renderResults(data);
    await loadHistory();
  } catch (error) {
    showNotice(error.message || "Не удалось обработать список.");
  } finally {
    btn.disabled = false;
    btn.textContent = "Подобрать список";
  }
}

function showNotice(message) {
  const out = $("results");
  out.replaceChildren();

  const notice = document.createElement("div");
  notice.className = "notice";
  notice.textContent = message;

  out.appendChild(notice);
}

function renderResults(data) {
  const out = $("results");
  out.replaceChildren();

  const note = document.createElement("div");
  note.className = "notice";
  note.textContent = data.notice || "Результаты поиска.";
  out.appendChild(note);

  const results = Array.isArray(data.results) ? data.results : [];

  if (!results.length) {
    const empty = document.createElement("div");
    empty.className = "notice";
    empty.textContent = "По этому запросу результатов нет.";
    out.appendChild(empty);
    return;
  }

  results.forEach((item, index) => {
    const card = document.createElement("article");
    card.className = "result";

    const title = document.createElement("h3");
    title.textContent = `${index + 1}. ${item.name || "Без названия"}`;

    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent =
      `Запрос: ${item.searched_for || "—"} · ` +
      `Артикул: ${item.article || "—"} · ` +
      `Производитель: ${item.brand || "—"} · ` +
      `Цена: ${item.price ?? "не предоставляется"} · ` +
      `Наличие: ${item.availability || "не проверено"}`;

    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent =
      `${item.status || "Требуется проверка"} · ` +
      `${item.fitment || "Совместимость не подтверждена"}`;

    card.append(title, meta, tag);
    out.appendChild(card);
  });
}

async function loadHistory() {
  const el = $("historyList");

  try {
    const data = await requestJson("/api/history");
    const items = Array.isArray(data.items) ? data.items : [];

    if (!items.length) {
      el.textContent = "Пока нет запросов.";
      return;
    }

    el.replaceChildren();

    items.forEach(item => {
      const row = document.createElement("div");
      row.className = "history-item";

      const date = item.created_at
        ? new Date(item.created_at).toLocaleString("ru-RU")
        : "Дата неизвестна";

      row.textContent =
        `${date} · ${(item.query_type || "").toUpperCase()} · ` +
        `${item.query || ""} · записей: ${item.result_count ?? 0}`;

      el.appendChild(row);
    });
  } catch {
    el.textContent = "История временно недоступна.";
  }
}

function updateBulkCount() {
  const items = $("bulkItems").value
    .split(/\n|,|;/)
    .map(item => item.trim())
    .filter(Boolean);

  const count = items.length;
  $("bulkCount").textContent = count;
  $("bulkCount").style.color = count > 50 ? "#ff8c8c" : "";
  $("bulkBtn").disabled = count > 50;
}

function initApp() {
  $("bulkItems").addEventListener("input", updateBulkCount);
  loadHistory();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initApp);
} else {
  initApp();
}
