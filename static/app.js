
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


// Настройки поиска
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

  $("singleTab").classList.toggle("active", mode === "single");
  $("bulkTab").classList.toggle("active", mode === "bulk");

  $("results").replaceChildren();
}


// Определение автомобиля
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
        body: JSON.stringify({ kind, value })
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

    if (data.model) $("model").value = data.model;
    if (data.year) $("year").value = String(data.year);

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


// Одиночный поиск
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
    showNotice(error.message || "Не удалось выполнить поиск.");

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
    showNotice(error.message || "Не удалось обработать список.");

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


// Создание кнопки
function createButton(text, className, onClick) {
  const button = document.createElement("button");

  button.type = "button";
  button.textContent = text;
  button.className = className;
  button.addEventListener("click", onClick);

  return button;
}


// Сохранение выбранной детали или аналога
async function selectPart(resultId, part, status) {
  if (!resultId) {
    status.textContent =
      "Не найден ID результата. Повторите поиск.";
    return;
  }

  if (!part.article) {
    status.textContent =
      "У этой позиции отсутствует артикул.";
    return;
  }

  const buttons = status.parentElement.querySelectorAll("button");
  buttons.forEach(button => button.disabled = true);

  status.textContent = "Сохраняем выбор…";

  try {
    await requestJson(
      `/api/results/${resultId}/select`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          article: String(part.article),
          brand: part.brand || null
        })
      }
    );

    status.textContent = "Выбор сохранён.";

  } catch (error) {
    status.textContent =
      error.message || "Не удалось сохранить выбор.";

  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}


// Сохранение обратной связи о совместимости
async function sendFeedback(resultId, part, feedback, status) {
  if (!resultId) {
    status.textContent =
      "Не найден ID результата. Повторите поиск.";
    return;
  }

  if (!part.article) {
    status.textContent =
      "У этой позиции отсутствует артикул.";
    return;
  }

  const buttons = status.parentElement.querySelectorAll("button");
  buttons.forEach(button => button.disabled = true);

  status.textContent = "Сохраняем оценку…";

  try {
    await requestJson(
      `/api/results/${resultId}/feedback`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          feedback,
          article: String(part.article),
          brand: part.brand || null
        })
      }
    );

    const labels = {
      fits: "Подтверждено: подошло.",
      does_not_fit: "Отмечено: не подошло.",
      not_checked: "Отмечено: ещё не проверено."
    };

    status.textContent = labels[feedback];

    await loadHistory();

  } catch (error) {
    status.textContent =
      error.message || "Не удалось сохранить оценку.";

  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}


// Блок выбора и проверки одной позиции
function createPartActions(resultId, part) {
  const box = document.createElement("div");
  box.className = "part-actions";

  const selectButton = createButton(
    "Выбрать",
    "action-btn",
    () => selectPart(resultId, part, status)
  );

  const feedbackTitle = document.createElement("div");
  feedbackTitle.className = "meta";
  feedbackTitle.textContent = "Проверка совместимости:";

  const feedbackButtons = document.createElement("div");
  feedbackButtons.className = "feedback-buttons";

  const status = document.createElement("div");
  status.className = "meta feedback-status";
  status.textContent = "Совместимость не подтверждена.";

  const feedbackOptions = [
    {
      label: "Подошло",
      value: "fits"
    },
    {
      label: "Не подошло",
      value: "does_not_fit"
    },
    {
      label: "Не проверено",
      value: "not_checked"
    }
  ];

  feedbackOptions.forEach(option => {
    const button = createButton(
      option.label,
      "action-btn",
      () => sendFeedback(
        resultId,
        part,
        option.value,
        status
      )
    );

    feedbackButtons.appendChild(button);
  });

  box.append(
    selectButton,
    feedbackTitle,
    feedbackButtons,
    status
  );

  return box;
}


// Отображение одной детали
function renderPart(parent, resultId, part, label) {
  if (typeof part === "string") {
    part = {
      article: part,
      brand: null,
      name: part
    };
  }

  const section = document.createElement("div");
  section.className = "analog-item";

  const heading = document.createElement("strong");
  heading.textContent = label;

  const details = document.createElement("div");
  details.className = "meta";

  details.textContent =
    `Название: ${part.name || "—"} · ` +
    `Артикул: ${part.article || "—"} · ` +
    `Производитель: ${part.brand || "—"} · ` +
    `Цена: ${part.price ?? "не предоставляется"} · ` +
    `Наличие: ${part.availability || "не проверено"}`;

  section.append(heading, details);

  if (part.article) {
    section.appendChild(
      createPartActions(resultId, part)
    );
  }

  parent.appendChild(section);
}


// Отображение результатов поиска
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
    empty.textContent = "По этому запросу результатов нет.";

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

    // Оригинальная деталь
    if (item.article) {
      renderPart(
        card,
        item.result_id,
        item,
        "Оригинальная / найденная позиция"
      );
    }

    // Аналоги
    if (Array.isArray(item.analogs) && item.analogs.length) {
      const analogTitle = document.createElement("h4");
      analogTitle.textContent = "Аналоги";

      card.appendChild(analogTitle);

      item.analogs.forEach((analog, analogIndex) => {
        renderPart(
          card,
          item.result_id,
          analog,
          `Аналог №${analogIndex + 1}`
        );
      });

    } else {
      const emptyAnalogs = document.createElement("div");
      emptyAnalogs.className = "meta";
      emptyAnalogs.textContent = "Аналоги не найдены.";

      card.appendChild(emptyAnalogs);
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


// Инициализация
function initApp() {
  $("bulkItems").addEventListener(
    "input",
    updateBulkCount
  );

  updateBulkCount();
  loadHistory();
}


// Запуск приложения
if (document.readyState === "loading") {
  document.addEventListener(
    "DOMContentLoaded",
    initApp
  );
} else {
  initApp();
}
