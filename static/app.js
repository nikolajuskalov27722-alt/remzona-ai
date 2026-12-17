let currentMode = "single";
let currentCatalogContext = null;

const FIELD_HISTORY_STORAGE_KEY = "remzona.fieldHistory.v1";
const FIELD_HISTORY_LIMIT = 3;

const $ = (id) => document.getElementById(id);

function readFieldHistory() {
  try {
    const stored = localStorage.getItem(FIELD_HISTORY_STORAGE_KEY);
    const parsed = stored ? JSON.parse(stored) : {};

    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? parsed
      : {};
  } catch {
    return {};
  }
}

function getFieldHistory(type) {
  const history = readFieldHistory();
  const values = Array.isArray(history[type]) ? history[type] : [];

  return values
    .filter(value => typeof value === "string" && value.trim())
    .slice(0, FIELD_HISTORY_LIMIT);
}

function saveFieldHistory(type, rawValue) {
  const value = String(rawValue || "").trim();

  if (!value || !["vehicle", "oem", "name"].includes(type)) {
    return;
  }

  const history = readFieldHistory();
  const normalized = value.toLocaleLowerCase();
  const previous = Array.isArray(history[type]) ? history[type] : [];

  history[type] = [
    value,
    ...previous.filter(item =>
      typeof item === "string" &&
      item.trim().toLocaleLowerCase() !== normalized
    )
  ].slice(0, FIELD_HISTORY_LIMIT);

  try {
    localStorage.setItem(
      FIELD_HISTORY_STORAGE_KEY,
      JSON.stringify(history)
    );
  } catch {
    // Если хранилище браузера недоступно, поиск всё равно продолжается.
  }
}

function hideFieldHistory() {
  ["vehicleHistory", "queryHistory"].forEach(id => {
    const container = $(id);
    if (container) container.hidden = true;
  });
}

function renderFieldHistory(type, containerId, inputId) {
  const container = $(containerId);
  const input = $(inputId);

  if (!container || !input) return;

  container.replaceChildren();

  const values = getFieldHistory(type);

  if (!values.length) {
    container.hidden = true;
    return;
  }

  values.forEach(value => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "field-history-option";
    button.textContent = value;
    button.addEventListener("click", () => {
      input.value = value;
      container.hidden = true;
    });

    container.appendChild(button);
  });

  container.hidden = false;
}

function saveAndRefreshFieldHistory(type, value, containerId, inputId) {
  saveFieldHistory(type, value);

  const container = $(containerId);
  if (container && !container.hidden) {
    renderFieldHistory(type, containerId, inputId);
  }
}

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

function vehicleData() {
  return {
    make: $("make").value || null,
    model: $("model").value.trim() || null,
    year: $("year").value.trim() || null,
    vehicle_ref: $("vehicleValue").value.trim() || null
  };
}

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

function setMode(mode) {
  if (!["single", "bulk"].includes(mode)) return;

  currentMode = mode;

  $("singleMode").hidden = mode !== "single";
  $("bulkMode").hidden = mode !== "bulk";

  $("singleTab").classList.toggle("active", mode === "single");
  $("bulkTab").classList.toggle("active", mode === "bulk");

  $("results").replaceChildren();
}

function clearVehicleProfile() {
  const profile = $("vehicleProfile");
  const conflicts = $("vehicleConflicts");

  if (profile) {
    profile.hidden = true;
    $("vehicleProfileContent").replaceChildren();
  }

  if (conflicts) {
    conflicts.hidden = true;
    $("vehicleConflictsContent").replaceChildren();
  }
}

const FIELD_LABELS = {
  vin: "VIN",
  frame: "Номер FRAME",
  make: "Марка",
  model: "Модель",
  model_year: "Год выпуска",
  year: "Год выпуска",
  trim: "Комплектация",
  manufacturer: "Производитель",
  vehicle_type: "Тип автомобиля",
  body_style: "Тип кузова",
  body: "Кузов",
  drive_type: "Привод",
  fuel_type: "Тип топлива",
  transmission_type: "Коробка передач",
  transmission: "Коробка передач",
  transmission_gears: "Количество передач",
  engine_size: "Объём двигателя",
  displacement_l: "Объём двигателя",
  cylinders: "Количество цилиндров",
  engine_code: "Код двигателя",
  engine_power_hp: "Мощность",
  engine_configuration: "Конфигурация двигателя",
  doors: "Количество дверей",
  plant_country: "Страна производства",
  plant_city: "Город производства",
  plant_state: "Регион производства",
  market_region: "Рынок",
  wheelbase: "Колёсная база",
  seats: "Количество мест",
  seat_rows: "Ряды сидений",
  curb_weight_lb: "Снаряжённая масса",
  abs: "ABS",
  brake_system_type: "Тормозная система",
  steering_location: "Расположение руля",
  series: "Серия",
  series2: "Дополнительная серия",
  engine_manufacturer: "Производитель двигателя",
  turbo: "Турбонаддув",
  fuel_injection_type: "Тип впрыска"
};

function humanizeField(key) {
  return FIELD_LABELS[key] ||
    String(key)
      .replace(/_/g, " ")
      .replace(/\b\w/g, char => char.toUpperCase());
}

function displayValue(value) {
  if (value === null || value === undefined || value === "") {
    return "Не указано";
  }

  if (typeof value === "boolean") {
    return value ? "Да" : "Нет";
  }

  if (Array.isArray(value)) {
    return value.map(displayValue).join(", ");
  }

  if (typeof value === "object") {
    if ("value" in value) {
      return displayValue(value.value);
    }

    return JSON.stringify(value);
  }

  return String(value);
}

function appendText(parent, tag, className, value) {
  const element = document.createElement(tag);

  if (className) {
    element.className = className;
  }

  element.textContent = value;
  parent.appendChild(element);

  return element;
}

function getFieldSource(field) {
  if (!field || typeof field !== "object") return "";

  const sources =
    field.sources ||
    field.source ||
    field.source_metadata;

  if (Array.isArray(sources)) {
    return sources.map(item => {
      if (typeof item === "string") return item;

      return item.name || item.source || item.provider || "";
    }).filter(Boolean).join(", ");
  }

  if (typeof sources === "string") return sources;

  if (sources && typeof sources === "object") {
    return Object.keys(sources).join(", ");
  }

  return "";
}

function getFieldConfidence(field) {
  if (!field || typeof field !== "object") return "";

  const confidence = field.confidence || field.status || "";

  const labels = {
    high: "Высокая достоверность",
    medium: "Средняя достоверность",
    low: "Низкая достоверность",
    found: "Данные найдены",
    conflict: "Есть расхождение",
    source_conflict: "Конфликт источников",
    unknown: "Не подтверждено"
  };

  return labels[confidence] || confidence;
}

function getProfileFields(profile) {
  if (!profile || typeof profile !== "object") return {};

  if (profile.fields && typeof profile.fields === "object") {
    return profile.fields;
  }

  return profile;
}

function renderVehicleProfile(profile) {
  const container = $("vehicleProfile");
  const content = $("vehicleProfileContent");

  if (!container || !content) return;

  content.replaceChildren();

  const fields = getProfileFields(profile);

  if (!fields || typeof fields !== "object") {
    container.hidden = true;
    return;
  }

  const entries = Object.entries(fields).filter(([key, field]) =>
    key !== "source_metadata" &&
    key !== "sources" &&
    field !== null &&
    field !== undefined
  );

  if (!entries.length) {
    container.hidden = true;
    return;
  }

  const grid = document.createElement("div");
  grid.className = "vehicle-profile-grid";

  entries.forEach(([key, field]) => {
    const row = document.createElement("div");
    row.className = "vehicle-profile-item";

    appendText(
      row,
      "span",
      "vehicle-field-label",
      humanizeField(key)
    );

    let value;

    if (
      field &&
      typeof field === "object" &&
      !Array.isArray(field) &&
      "value" in field
    ) {
      value = displayValue(field.value);
    } else {
      value = displayValue(field);
    }

    appendText(row, "strong", "vehicle-field-value", value);

    const source = getFieldSource(field);

    if (source) {
      appendText(
        row,
        "small",
        "vehicle-field-source",
        "Источник: " + source
      );
    }

    const confidence = getFieldConfidence(field);

    if (confidence) {
      appendText(
        row,
        "small",
        "vehicle-field-confidence",
        confidence
      );
    }

    grid.appendChild(row);
  });

  content.appendChild(grid);

  const metadata = profile.source_metadata || profile.sources;

  if (metadata) {
    const sourceBox = document.createElement("div");
    sourceBox.className = "vehicle-source-summary";

    appendText(sourceBox, "strong", "", "Источники данных");

    if (Array.isArray(metadata)) {
      appendText(
        sourceBox,
        "p",
        "meta",
        metadata.map(displayValue).join(", ")
      );
    } else if (typeof metadata === "object") {
      Object.entries(metadata).forEach(([key, value]) => {
        appendText(
          sourceBox,
          "p",
          "meta",
          humanizeField(key) + ": " + displayValue(value)
        );
      });
    } else {
      appendText(
        sourceBox,
        "p",
        "meta",
        displayValue(metadata)
      );
    }

    content.appendChild(sourceBox);
  }

  container.hidden = false;
}

function collectConflicts(profile, explicitConflicts) {
  const conflicts = [];

  if (Array.isArray(explicitConflicts)) {
    explicitConflicts.forEach(item => conflicts.push(item));
  } else if (
    explicitConflicts &&
    typeof explicitConflicts === "object"
  ) {
    Object.entries(explicitConflicts).forEach(([key, value]) => {
      conflicts.push(
        value && typeof value === "object"
          ? { field: key, ...value }
          : { field: key, values: value }
      );
    });
  }

  const fields = getProfileFields(profile);

  Object.entries(fields || {}).forEach(([key, field]) => {
    if (!field || typeof field !== "object") return;

    if (
      field.status !== "conflict" &&
      field.confidence !== "source_conflict"
    ) {
      return;
    }

    if (!conflicts.some(item =>
      (item.field || item.key || item.name) === key
    )) {
      conflicts.push({ field: key, ...field });
    }
  });

  return conflicts;
}

function renderVehicleConflicts(profile, explicitConflicts) {
  const container = $("vehicleConflicts");
  const content = $("vehicleConflictsContent");

  if (!container || !content) return;

  content.replaceChildren();

  const conflicts = collectConflicts(
    profile,
    explicitConflicts
  );

  if (!conflicts.length) {
    container.hidden = true;
    return;
  }

  conflicts.forEach(conflict => {
    const card = document.createElement("div");
    card.className = "vehicle-conflict-item";

    const key =
      conflict.field ||
      conflict.key ||
      conflict.name ||
      "Характеристика";

    appendText(
      card,
      "strong",
      "vehicle-conflict-title",
      humanizeField(key)
    );

    const values =
      conflict.values ||
      conflict.options ||
      conflict.variants;

    if (Array.isArray(values)) {
      values.forEach(value => {
        const source = value && typeof value === "object"
          ? value.source || value.provider || value.name
          : "";

        const actualValue = value && typeof value === "object"
          ? value.value ?? value.result ?? value.data
          : value;

        appendText(
          card,
          "p",
          "vehicle-conflict-value",
          displayValue(actualValue) +
            (source ? " · Источник: " + source : "")
        );
      });
    } else if (values && typeof values === "object") {
      Object.entries(values).forEach(([source, value]) => {
        appendText(
          card,
          "p",
          "vehicle-conflict-value",
          source + ": " + displayValue(value)
        );
      });
    } else if (conflict.value !== undefined) {
      appendText(
        card,
        "p",
        "vehicle-conflict-value",
        displayValue(conflict.value)
      );
    } else {
      appendText(
        card,
        "p",
        "vehicle-conflict-value",
        "Источники сообщили разные значения. Подробности не предоставлены сервером."
      );
    }

    const note =
      conflict.message ||
      conflict.description ||
      conflict.reason;

    if (note) {
      appendText(card, "p", "meta", displayValue(note));
    }

    content.appendChild(card);
  });

  container.hidden = false;
}

async function identifyVehicle() {
  clearCatalogPanel();
  const value = $("vehicleValue").value.trim();
  const kind = $("vehicleKind").value;
  const out = $("vehicleMessage");
  const btn = $("identifyBtn");

  if (value.length < 5) {
    out.textContent =
      "Введите VIN или номер FRAME (не менее 5 символов).";
    return;
  }

  if (kind === "vin" && value.length === 17) {
    $("catalogPanel").hidden = false;
  }

  saveAndRefreshFieldHistory(
    "vehicle",
    value,
    "vehicleHistory",
    "vehicleValue"
  );

  clearVehicleProfile();

  btn.disabled = true;
  out.textContent = "Определяем автомобиль…";

  try {
    const data = await requestJson("/api/vehicle/identify", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ kind, value })
    });

    if (data.status !== "identified") {
      out.textContent =
        data.message || "Автомобиль не определён.";
      return;
    }

    if (data.make) {
      const makeSelect = $("make");
      const normalizedMake = data.make.trim().toLowerCase();

      let option = Array.from(makeSelect.options).find(item =>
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

    if (data.vehicle_profile) {
      renderVehicleProfile(data.vehicle_profile);

      renderVehicleConflicts(
        data.vehicle_profile,
        data.source_conflicts || data.profile_conflicts
      );
    } else if (data.profile_conflicts || data.source_conflicts) {
      renderVehicleConflicts(
        {},
        data.source_conflicts || data.profile_conflicts
      );
    }

    const conflicts =
      data.source_conflicts ||
      data.profile_conflicts;

    const hasConflicts = Array.isArray(conflicts)
      ? conflicts.length > 0
      : Boolean(
          conflicts &&
          typeof conflicts === "object" &&
          Object.keys(conflicts).length
        );

    out.textContent =
      (data.message || "Автомобиль определён.") +
      (data.vehicle_profile
        ? " Профиль автомобиля получен."
        : " Подробный профиль сервером не предоставлен.");

    if (hasConflicts) {
      out.textContent +=
        " Обнаружены расхождения между источниками.";
    }

  } catch (error) {
    out.textContent =
      error.message || "Не удалось определить автомобиль.";
  } finally {
    btn.disabled = false;
  }
}

async function runSearch() {
  const btn = $("searchBtn");
  const query = $("query").value.trim();
  const query_type = $("kind").value;

  if (query.length < 2) {
    showNotice("Введите минимум два символа.");
    return;
  }

  saveAndRefreshFieldHistory(
    query_type,
    query,
    "queryHistory",
    "query"
  );

  btn.disabled = true;
  btn.textContent = "Ищем…";

  try {
    const data = await requestJson("/api/search", {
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
    });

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
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        query_type: $("bulkKind").value,
        items,
        ...vehicleData(),
        ...getSearchPreferences()
      })
    });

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

function showNotice(message) {
  const out = $("results");
  out.replaceChildren();

  const notice = document.createElement("div");
  notice.className = "notice";
  notice.textContent = message;

  out.appendChild(notice);
}

function createButton(text, className, onClick) {
  const button = document.createElement("button");

  button.type = "button";
  button.textContent = text;
  button.className = className;

  button.addEventListener("click", onClick);

  return button;
}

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

  const buttons =
    status.parentElement.querySelectorAll("button");

  buttons.forEach(button => {
    button.disabled = true;
  });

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
    buttons.forEach(button => {
      button.disabled = false;
    });
  }
}

async function sendFeedback(
  resultId,
  part,
  feedback,
  status
) {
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

  const buttons =
    status.parentElement.querySelectorAll("button");

  buttons.forEach(button => {
    button.disabled = true;
  });

  status.className = "meta feedback-status";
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

    const classes = {
      fits: "status-fits",
      does_not_fit: "status-no",
      not_checked: "status-unknown"
    };

    status.textContent = labels[feedback];
    status.classList.add(classes[feedback]);

    await loadHistory();

  } catch (error) {
    status.textContent =
      error.message || "Не удалось сохранить оценку.";
  } finally {
    buttons.forEach(button => {
      button.disabled = false;
    });
  }
}

function createPartActions(resultId, part) {
  const box = document.createElement("div");
  box.className = "part-actions";

  const status = document.createElement("div");
  status.className = "meta feedback-status";
  status.textContent =
    "Совместимость не подтверждена.";

  const selectButton = createButton(
    "Выбрать",
    "action-btn select-btn",
    () => selectPart(resultId, part, status)
  );

  const feedbackTitle = document.createElement("div");
  feedbackTitle.className = "feedback-title";
  feedbackTitle.textContent = "Проверка совместимости:";

  const feedbackButtons = document.createElement("div");
  feedbackButtons.className = "feedback-buttons";

  const feedbackOptions = [
    {
      label: "Подошло",
      value: "fits",
      className: "action-btn feedback-btn-fits"
    },
    {
      label: "Не подошло",
      value: "does_not_fit",
      className: "action-btn feedback-btn-no"
    },
    {
      label: "Не проверено",
      value: "not_checked",
      className: "action-btn feedback-btn-unknown"
    }
  ];

  feedbackOptions.forEach(option => {
    feedbackButtons.appendChild(
      createButton(
        option.label,
        option.className,
        () => sendFeedback(
          resultId,
          part,
          option.value,
          status
        )
      )
    );
  });

  box.append(
    selectButton,
    feedbackTitle,
    feedbackButtons,
    status
  );

  return box;
}

function getPartClassification(part) {
  const classification = String(
    part.classification || ""
  ).trim().toLowerCase();

  const label = String(
    part.classification_label || ""
  ).trim();

  const source = String(
    part.classification_source ||
    part.classification_reason ||
    ""
  ).trim();

  if (
    classification === "original" &&
    part.is_original === true
  ) {
    return {
      key: "original",
      label: "Оригинал OEM",
      description: label || "Производитель подтверждён.",
      className: "classification-original"
    };
  }

  if (classification === "analog") {
    return {
      key: "analog",
      label: "Аналог",
      description:
        label || source || "Аналоговая запчасть.",
      className: "classification-analog"
    };
  }

  return {
    key: "unknown",
    label: "Не определено",
    description:
      label ||
      source ||
      "Статус оригинальности производителя не подтверждён.",
    className: "classification-unknown"
  };
}

function renderPart(parent, resultId, part, label) {
  if (typeof part === "string") {
    part = {
      article: part,
      brand: null,
      name: part,
      classification: "unknown"
    };
  }

  if (!part || typeof part !== "object") {
    return;
  }

  const section = document.createElement("div");

  const classification = getPartClassification(part);

  section.className =
    classification.key === "original"
      ? "original-item"
      : "analog-item";

  const headingRow = document.createElement("div");
  headingRow.className = "part-heading";

  const heading = document.createElement("strong");
  heading.textContent = label;

  const type = document.createElement("span");
  type.className =
    "part-type " + classification.className;
  type.textContent = classification.label;

  headingRow.append(heading, type);

  const details = document.createElement("div");
  details.className = "meta";

  details.textContent =
    `Название: ${part.name || "—"} · ` +
    `Артикул: ${part.article || "—"} · ` +
    `Производитель: ${part.brand || "—"} · ` +
    `Цена: ${part.price ?? "не предоставляется"} · ` +
    `Наличие: ${part.availability || "не проверено"}`;

  section.append(headingRow, details);

  if (part.oem_reference) {
    appendText(
      section,
      "div",
      "meta",
      "Исходный OEM-номер запроса: " + part.oem_reference
    );
  }

  if (part.oem_article) {
    appendText(
      section,
      "div",
      "meta",
      "OEM-артикул: " + part.oem_article
    );
  }

  if (part.classification_reason) {
    appendText(
      section,
      "div",
      "meta",
      "Основание классификации: " + part.classification_reason
    );
  }

  if (part.classification_source) {
    appendText(
      section,
      "div",
      "meta",
      "Источник классификации: " + part.classification_source
    );
  }

  if (part.source || part.supplier) {
    appendText(
      section,
      "div",
      "meta",
      "Источник предложения: " +
        (part.source || part.supplier)
    );
  }

  if (part.fitment) {
    appendText(
      section,
      "div",
      "meta",
      "Совместимость: " + part.fitment
    );
  }

  if (part.learning_message) {
    appendText(
      section,
      "div",
      "meta",
      "История обучения: " + part.learning_message
    );
  }

  if (part.article) {
    section.appendChild(
      createPartActions(resultId, part)
    );
  }

  parent.appendChild(section);
}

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

    if (item.article) {
      renderPart(
        card,
        item.result_id,
        item,
        "Основная найденная позиция"
      );
    }

    if (
      Array.isArray(item.analogs) &&
      item.analogs.length
    ) {
      const analogTitle = document.createElement("h4");
      analogTitle.className = "analog-title";
      analogTitle.textContent =
        `АНАЛОГИ (${item.analogs.length})`;

      const analogSubtitle = document.createElement("p");
      analogSubtitle.className = "analog-subtitle";
      analogSubtitle.textContent =
        "Совместимость каждого аналога требует отдельной проверки.";

      card.append(analogTitle, analogSubtitle);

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

function clearCatalogPanel() {
  currentCatalogContext = null;
  const panel = $("catalogPanel");
  if (panel) panel.hidden = true;
  $("catalogFigures").replaceChildren();
  $("catalogDetail").replaceChildren();
  $("catalogMessage").textContent = "";
}

function renderCatalogFigures(figures) {
  const container = $("catalogFigures");
  container.replaceChildren();

  if (!Array.isArray(figures) || !figures.length) {
    appendText(container, "p", "meta", "Для этого VIN схемы не найдены.");
    return;
  }

  figures.forEach(figure => {
    if (!figure || typeof figure !== "object") return;

    const number = String(
      figure.figureNumber || figure.figureCode || figure.id || ""
    );
    if (!number) return;

    const button = document.createElement("button");
    button.type = "button";
    button.className = "catalog-figure-btn";

    const name = figure.name || figure.originalName || "Схема без названия";
    const count = Number(figure.partCount);
    button.textContent = (
      number + " · " + name +
      (Number.isFinite(count) && count > 0 ? " · " + count + " поз." : "")
    );
    button.dataset.label = button.textContent;

    button.addEventListener("click", () => {
      loadCatalogFigure(number, button);
    });

    container.appendChild(button);
  });
}

function renderCatalogFigureDetail(result) {
  const container = $("catalogDetail");
  container.replaceChildren();

  const figure = result && result.figure;
  if (!figure || typeof figure !== "object") {
    appendText(container, "p", "meta", "Не удалось прочитать состав схемы.");
    return;
  }

  appendText(
    container,
    "h4",
    "catalog-detail-title",
    (figure.figureNumber || result.requested_figure_number || "") +
      " · " + (figure.name || figure.originalName || "Состав схемы")
  );

  if (result.figure_number_matches === false) {
    appendText(
      container,
      "p",
      "catalog-warning",
      "Внимание: API вернул номер схемы, отличный от выбранного. Проверьте схему перед использованием OEM."
    );
  }

  if (figure.description) {
    appendText(container, "p", "meta", String(figure.description));
  }

  const parts = Array.isArray(figure.parts) ? figure.parts : [];
  if (!parts.length) {
    appendText(container, "p", "meta", "В этой схеме позиции не найдены.");
    return;
  }

  parts.forEach(part => {
    if (!part || typeof part !== "object") return;

    const card = document.createElement("div");
    card.className = "catalog-part";

    const partName = part.name || part.originalName || "Наименование не указано";
    appendText(card, "strong", "catalog-part-name", String(partName));

    const article = String(
      part.partNumberNormalized || part.partNumber || ""
    ).trim();

    if (article) {
      appendText(card, "div", "catalog-part-oem", "OEM: " + article);
    }

    const details = [];
    if (part.callout) details.push("Выноска: " + part.callout);
    if (part.quantity) details.push("Количество: " + part.quantity);
    if (part.applicationPnc) details.push("PNC: " + part.applicationPnc);
    if (details.length) {
      appendText(card, "p", "meta", details.join(" · "));
    }

    const status = String(part.fitmentStatus || "").toLowerCase();
    const statusText = status === "vin-confirmed"
      ? "Применимость позиции подтверждена SoloCatalog для этого VIN"
      : status
        ? "Статус каталога: " + status
        : "Каталог не указал статус применимости";

    appendText(
      card,
      "p",
      status === "vin-confirmed" ? "catalog-fitment-confirmed" : "catalog-fitment-unknown",
      statusText
    );

    if (article) {
      const searchButton = document.createElement("button");
      searchButton.type = "button";
      searchButton.className = "catalog-oem-search";
      searchButton.textContent = "Искать этот OEM в ROSSKO";
      searchButton.addEventListener("click", () => {
        $("kind").value = "oem";
        $("query").value = article;
        setMode("single");
        runSearch();
      });
      card.appendChild(searchButton);
    }

    container.appendChild(card);
  });
}

async function loadCatalogFigures() {
  const vin = $("vehicleValue").value.trim().toUpperCase();
  const button = $("catalogBtn");
  const message = $("catalogMessage");

  if ($("vehicleKind").value !== "vin" || vin.length !== 17) {
    message.textContent = "Каталог SoloCatalog требует 17-значный VIN. FRAME этим запросом не поддерживается.";
    return;
  }

  button.disabled = true;
  button.textContent = "Загружаем каталог…";
  message.textContent = "Определяем каталог автомобиля и загружаем схемы…";
  $("catalogFigures").replaceChildren();
  $("catalogDetail").replaceChildren();

  try {
    const data = await requestJson("/api/catalog/figures", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ vin })
    });

    currentCatalogContext = {
      vin,
      catalogue_region: data.catalogueRegion,
      catalogue_group_code: data.catalogueGroupCode
    };

    renderCatalogFigures(data.figures || []);
    const vehicle = data.vehicle || {};
    message.textContent =
      "Каталог: " + (vehicle.manufacturer || "производитель не указан") +
      (vehicle.model ? " · " + vehicle.model : "") +
      " · регион " + data.catalogueRegion +
      " · группа " + data.catalogueGroupCode +
      " · схем: " + (data.total ?? 0);

  } catch (error) {
    message.textContent = error.message || "Не удалось загрузить каталог SoloCatalog.";
  } finally {
    button.disabled = false;
    button.textContent = "Обновить схемы каталога";
  }
}

async function loadCatalogFigure(figureNumber, button) {
  if (!currentCatalogContext) return;

  const message = $("catalogMessage");
  const buttons = $("catalogFigures").querySelectorAll("button");
  buttons.forEach(item => { item.disabled = true; });

  if (button) button.textContent = "Загружаем состав схемы…";

  try {
    const data = await requestJson("/api/catalog/figure", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        vin: currentCatalogContext.vin,
        catalogue_region: currentCatalogContext.catalogue_region,
        catalogue_group_code: currentCatalogContext.catalogue_group_code,
        figure_number: figureNumber
      })
    });

    renderCatalogFigureDetail(data);
    message.textContent =
      "Состав схемы загружен из SoloCatalog. Статусы применимости показаны отдельно для каждой позиции.";

  } catch (error) {
    message.textContent = error.message || "Не удалось загрузить состав схемы.";
  } finally {
    buttons.forEach(item => { item.disabled = false; });
    if (button) button.textContent = button.dataset.label || button.textContent;
  }
}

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

function initApp() {
  $("bulkItems").addEventListener(
    "input",
    updateBulkCount
  );

  $("catalogBtn").addEventListener("click", loadCatalogFigures);

  $("vehicleKind").addEventListener("change", clearCatalogPanel);
  $("vehicleValue").addEventListener("input", clearCatalogPanel);

  const vehicleInput = $("vehicleValue");
  vehicleInput.addEventListener("focus", () => {
    renderFieldHistory("vehicle", "vehicleHistory", "vehicleValue");
  });
  vehicleInput.addEventListener("click", () => {
    renderFieldHistory("vehicle", "vehicleHistory", "vehicleValue");
  });

  const queryInput = $("query");
  const showQueryHistory = () => {
    renderFieldHistory($("kind").value, "queryHistory", "query");
  };
  queryInput.addEventListener("focus", showQueryHistory);
  queryInput.addEventListener("click", showQueryHistory);

  $("kind").addEventListener("change", hideFieldHistory);

  document.addEventListener("click", event => {
    if (
      !event.target.closest("#vehicleHistory") &&
      !event.target.closest("#vehicleValue") &&
      !event.target.closest("#queryHistory") &&
      !event.target.closest("#query")
    ) {
      hideFieldHistory();
    }
  });

  updateBulkCount();
  loadHistory();
}

if (document.readyState === "loading") {
  document.addEventListener(
    "DOMContentLoaded",
    initApp
  );
} else {
  initApp();
}



