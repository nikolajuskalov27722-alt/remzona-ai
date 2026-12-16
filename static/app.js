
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
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Ошибка сервера."
    );
  }

  return data;
}


// Данные выбранного автомобиля
function vehicleData() {
  return {
    make: $("make").value || null,
    model: $("model").value.trim() || null,
    year: $("year").value.trim() || null,
    vehicle_ref: $("vehicleValue").value.trim() || null
  };
}


// Настройки поиска: бренды и сортировка
function getSearchPreferences() {
  const brandsInput = $("brands");

  const brands = brandsInput
    ? brandsInput.value
        .split(/[,;\n]+/)
        .map(item => item.trim())
        .filter(Boolean)
        .filter((item, index, array) =>
          array.findIndex(
            value => value.toLowerCase() === item.toLowerCase()
          ) === index
        )
    : [];

  const sortSelect = $("sortBy");

  return {
    brands,
    sort_by: sortSelect ? sortSelect.value : "relevance"
  };
}


// Переключение режимов поиска
function setMode(mode) {
  if (!["single", "bulk"].includes(mode)) return;

  currentMode = mode;

  $("singleMode").hidden = mode !== "single";
  $("bulkMode").hidden = mode !== "bulk";

  $("singleTab").classList.toggle(
    "active",
    mode === "single"
  );

  $("bulkTab").classList.toggle(
    "active",
    mode === "bulk"
  );

  $("results").replaceChildren();
}


// Автоматическое определение автомобиля по VIN или FRAME
async function identifyVehicle() {
  const value = $("vehicleValue").value.trim();
  const kind = $("vehicleKind").value;
  const out = $("vehicleMessage");
  const btn = $("identifyBtn");

  if (value.length < 5) {
    out.textContent =
      "Введите VIN или номер FRAME (не менее 5 символов).";
    return;
  }

  btn.disabled = true;
  out.textContent = "Определяем автомобиль…";

  try {
    const data = await requestJson(
      "/api/vehicle/identify",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          kind,
          value
        })
      }
    );

    if (data.status !== "identified") {
      out.textContent =
        data.message || "Автомобиль не определён.";
      return;
    }

    if (data.make) {
      const makeSelect = $("make");
      const normalizedMake = data.make.trim().toLowerCase();

      let option = Array.from(makeSelect.options).find(
        item =>
          item.value.trim().toLowerCase() === normalizedMake ||
          item.textContent.trim().toLowerCase() === normalizedMake
      );

      if (!option) {
        option = document.createElement("option");
        option.value = data.make;
        option.textContent = data.make;
        makeSelect.appendChild(option);
      }

      makeSelect.value = option.value;
    }

    if (data.model) {
      $("model").value = data.model;
    }

    if (data.year) {
      $("year").value = String(data.year);
    }

    out.textContent =
      (data.message || "Автомобиль определён.") +
      " Данные автомобиля заполнены.";

  } catch (error) {
    out.textContent =
      error.message || "Не удалось определить автомобиль.";

  } finally {
    btn.disabled = false;
  }
}


// Одиночный поиск запчасти
async function runSearch() {
  const btn = $("searchBtn");

  const query = $("query").value.trim();
  const query_type = $("kind").value;

  if (query.length < 2) {
    showNotice("Введите минимум два символа.");
    return;
  }

  btn.disabled = true;
  btn.textContent = "Ищем…";

  try {
    const data = await requestJson(
      "/api/search",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          query_type,
          query,
          ...vehicleData(),
          ...getSearchPreferences()
        })
      }
    );

    renderResults(data);
    await loadHistory();

  } catch (error) {
    showNotice(
      error.message || "Не удалось выполнить поиск."
    );

  } finally {
    btn.disabled = false;
    btn.textContent = "Найти запчасть";
  }
}


// Пакетный поиск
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
    const data = await requestJson(
      "/api/bulk-search",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          query_type: $("bulkKind").value,
          items,
          ...vehicleData(),
          ...getSearchPreferences()
        })
      }
    );

    renderResults(data);
    await loadHistory();

  } catch (error) {
    showNotice(
      error.message || "Не удалось обработать список."
    );

  } finally {
    btn.disabled = false;
    btn.textContent = "Подобрать список";
  }
}


// Уведомление
function showNotice(message) {
  const out = $("results");
  out.replaceChildren();

  const notice = document.createElement("div");
  notice.className = "notice";
  notice.textContent = message;

  out.appendChild(notice);
}


// Отображение результатов
function renderResults(data) {
  const out = $("results");
  out.replaceChildren();

  const note = document.createElement("div");
  note.className = "notice";
  note.textContent = data.notice || "Результаты поиска.";

  out.appendChild(note);

  const results = Array.isArray(data.results)
    ? data.results
    : [];

  if (!results.length) {
    const empty = document.createElement("div");
    empty.className = "notice";
    empty.textContent =
      "По этому запросу результатов нет.";

    out.appendChild(empty);
    return;
  }

  results.forEach((item, index) => {
    const card = document.createElement("article");
    card.className = "result";

    const title = document.createElement("h3");
    title.textContent =
      `${index + 1}. ${item.name || "Без названия"}`;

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

    if (Array.isArray(item.analogs) && item.analogs.length) {
      const analogs = document.createElement("div");
      analogs.className = "meta";

      analogs.textContent =
        "Аналоги: " +
        item.analogs.map(analog => {
          if (typeof analog === "string") return analog;

          const brand = analog.brand || "";
          const article = analog.article || "";

          return [brand, article].filter(Boolean).join(" ");
        }).join(", ");

      card.appendChild(analogs);
    }

    out.appendChild(card);
  });
}


// История поиска
async function loadHistory() {
  const el = $("historyList");

  try {
    const data = await requestJson("/api/history");

    const items = Array.isArray(data.items)
      ? data.items
      : [];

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


// Счётчик пакетного поиска
function updateBulkCount() {
  const items = $("bulkItems").value
    .split(/\n|,|;/)
    .map(item => item.trim())
    .filter(Boolean);

  const count = items.length;

  $("bulkCount").textContent = count;

  $("bulkCount").style.color =
    count > 50 ? "#ff8c8c" : "";

  $("bulkBtn").disabled = count > 50;
}


// Инициализация приложения
function initApp() {
  $("bulkItems").addEventListener(
    "input",
    updateBulkCount
  );

  loadHistory();
}


// Запуск после загрузки страницы
if (document.readyState === "loading") {
  document.addEventListener(
    "DOMContentLoaded",
    initApp
  );
} else {
  initApp();
}
