import { CAMERA, HEIGHT, WIDTH, drawList, orbit, paintCanvas, planScene, stepAt } from "/scene.js";

const app = document.getElementById("app");
const KEY = "exam-session";
// Внутри Telegram вход, размер окна и жесты идут через его мост. В обычном браузере его нет.
const telegram = window.Telegram?.WebApp?.initData ? window.Telegram.WebApp : null;
const canUse = (version) => Boolean(telegram?.isVersionAtLeast?.(version));
let exam = null;
let view = 0;
let endsAt = 0;
let busy = false;
let preferPhoto = false;
let stopScene = () => {};
let reveal = () => {};

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, body = {}) {
  const response = await fetch(`/api/${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(telegram ? { "X-Telegram-Init-Data": telegram.initData } : {}),
    },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error), { code: data.error, bot: data.bot });
  return data;
}

function remember(sid) {
  try {
    if (sid) sessionStorage.setItem(KEY, sid);
    else sessionStorage.removeItem(KEY);
  } catch { /* хранилище отключено: экзамен работает, но не переживёт обновление страницы */ }
}

function show(...nodes) {
  stopScene();
  stopScene = () => {};
  app.className = "";
  app.replaceChildren(...nodes);
}

// Во время экзамена Telegram переспрашивает, прежде чем закрыть окно.
function guardClosing(on) {
  if (!canUse("6.2")) return;
  if (on) telegram.enableClosingConfirmation();
  else telegram.disableClosingConfirmation();
}

const ask = (text) => canUse("6.2")
  ? new Promise((resolve) => telegram.showConfirm(text, resolve))
  : Promise.resolve(confirm(text));

// Без подписи Telegram вопросы не отдаются. Подпись живёт сутки, потом окно надо открыть заново.
function signIn(bot) {
  exam = null;
  show(el("section", { class: "board intro" }, el("div", {},
    el("h1", {}, "Վարորդական քննություն"),
    el("p", {}, telegram ? "Փակեք այս պատուհանը և նորից բացեք քննությունը բոտից։" : "Քննությունը բացվում է Telegram բոտից։")),
  telegram || !bot ? null : el("a", { class: "primary link", href: `https://t.me/${bot}` }, "Բացել բոտը")));
}

const FAILED = "Սերվերը չի պատասխանում։ Ստուգեք, որ այն աշխատում է, և կրկին փորձեք։";
const testName = () => (typeof exam.test === "string" ? `Խաչմերուկներ ${exam.test.slice(4)}` : `Թեստ ${exam.test}`);

async function guarded(action) {
  if (busy) return;
  busy = true;
  app.querySelector(".error")?.remove();
  try {
    await action();
  } catch (error) {
    if (error.code === "unauthorized") return signIn(error.bot);
    if (error.code === "wrong_question") {
      // Пока окно было открыто, ученик ответил в чате: показываем вопрос, до которого дошли.
      busy = false;
      return resume();
    }
    if (error.code === "unknown_session") {
      remember(null);
      exam = null;
      busy = false;
      return home("Քննությունն այլևս հասանելի չէ։ Սկսեք նորից։");
    }
    (app.querySelector(".error-slot") || app).append(el("p", { class: "error", role: "alert" }, FAILED));
  } finally {
    busy = false;
  }
}

const STATUS = { passed: "Հանձնված", attempted: "Փորձված" };

async function home(message) {
  exam = null;
  guardClosing(false);
  let data;
  try {
    data = await api("tests");
  } catch (error) {
    if (error.code === "unauthorized") return signIn(error.bot);
    show(el("p", { class: "error", role: "alert" }, FAILED), el("button", { class: "plain", onclick: () => home() }, "Կրկին փորձել"));
    return;
  }
  const progress = data.progress || {};
  const { tests } = data;
  // Следующий: ещё не начатый, потом не сданный.
  const active = data.active && tests.includes(data.active.test) ? data.active : null;
  const following = active?.test ?? tests.find((n) => !progress[n]) ?? tests.find((n) => progress[n] !== "passed");
  const passed = tests.filter((n) => progress[n] === "passed").length;
  const stops = alongRoad(tests, data.demo);
  const height = roadHeight(stops.length);
  const list = el("ol", {}, ...stops.map((stop, i) => {
    const status = stop.test ? progress[stop.test] : null;
    const [x, y] = roadPoint(i);
    const item = el("li", {}, stop.test
      ? el("button", {
        class: [status, stop.test === following ? "next-up" : ""].filter(Boolean).join(" "),
        "aria-label": `Թեստ ${stop.test}${status ? `, ${STATUS[status]}` : ""}`,
        onclick: () => (stop.test === active?.test ? proceed() : start(stop.test)),
      }, String(stop.test))
      : el("button", {
        class: "crossroad",
        "aria-label": `Խաչմերուկներ 3D ${stop.demo}, ${stop.count} հարց`,
        onclick: () => start(`demo${stop.demo}`),
      }, el("span", {}, String(stop.demo))));
    item.style.left = `${(x / ROAD.width) * 100}%`;
    item.style.top = `${(y / height) * 100}%`;
    return item;
  }));
  const road = el("section", { class: "road", "aria-label": "Թեստեր" }, list);
  road.style.aspectRatio = `${ROAD.width} / ${height}`;
  const picture = el("div", { class: "asphalt", "aria-hidden": "true" });
  picture.innerHTML = roadPicture(stops.length);
  road.prepend(picture);

  show(
    el("header", { class: "progress" },
      el("div", {},
        el("h1", {}, `Հանձնված է ${passed} / ${tests.length}`),
        el("p", {}, active ? `Թեստ ${active.test}, հարց ${active.answered + 1}/20` : "20 հարց, 30 րոպե, 1 սխալ")),
      active ? el("button", { class: "primary", onclick: proceed }, "Շարունակել")
        : following ? el("button", { class: "primary", onclick: () => start(following) }, `Թեստ ${following}`) : null),
    el("div", { class: "error-slot" }, message ? el("p", { class: "error", role: "alert" }, message) : null),
    el("p", { class: "legend", "aria-hidden": "true" },
      el("span", { class: "passed" }, STATUS.passed), el("span", { class: "attempted" }, STATUS.attempted),
      data.demo.length ? el("span", { class: "crossroad" }, "Խաչմերուկներ 3D") : null),
    road);
  app.className = "home";
  // Кто уже далеко, сразу видит свой следующий тест, а не начало дороги.
  scrollTo(0, 0);
  const here = road.querySelector(".next-up");
  if (here && here.getBoundingClientRect().bottom > innerHeight) here.scrollIntoView({ block: "center" });
}

// Дорога змейкой по четыре остановки в ряд. Наборы с перекрёстками стоят через равное число тестов.
const ROAD = { width: 375, side: 54, step: 89, row: 78, top: 36, bottom: 60, perRow: 4 };

function alongRoad(tests, demo) {
  const every = Math.max(1, Math.ceil(tests.length / (demo.length || 1)));
  const stops = [];
  let set = 0;
  const crossroad = () => stops.push({ demo: set + 1, count: demo[set++] });
  tests.forEach((test, i) => {
    stops.push({ test });
    if ((i + 1) % every === 0 && set < demo.length) crossroad();
  });
  while (set < demo.length) crossroad();
  return stops;
}

function roadPoint(i) {
  const row = Math.floor(i / ROAD.perRow);
  const place = i % ROAD.perRow;
  const column = row % 2 ? ROAD.perRow - 1 - place : place;
  return [ROAD.side + column * ROAD.step, ROAD.top + row * ROAD.row];
}

const roadHeight = (count) => ROAD.top + (Math.ceil(count / ROAD.perRow) - 1) * ROAD.row + ROAD.bottom;

function roadPicture(count) {
  const rows = Math.ceil(count / ROAD.perRow);
  const [near, far] = [ROAD.side + 18, ROAD.side + (ROAD.perRow - 1) * ROAD.step - 18];
  let path = `M-10 ${ROAD.top}`;
  for (let row = 0; row < rows; row += 1) {
    const right = row % 2 === 0;
    if (row === rows - 1) path += right ? ` H${ROAD.width + 10}` : " H-10";
    else path += ` H${right ? far : near} a${ROAD.row / 2} ${ROAD.row / 2} 0 0 ${right ? 1 : 0} 0 ${ROAD.row}`;
  }
  const line = (color, width, extra = "") => `<path d="${path}" fill="none" stroke="${color}" stroke-width="${width}" ${extra}/>`;
  let trees = "";
  for (let row = 0; row < rows - 1; row += 1) {
    if (row % 3 === 1) continue;
    const x = 110 + ((row * 67) % 150);
    const y = ROAD.top + (row + 0.5) * ROAD.row;
    trees += `<g transform="translate(${x} ${y})"><ellipse cx="3" cy="9" rx="11" ry="3" fill="#7fa866"/>`
      + '<path d="M0-13 9 8-9 8z" fill="#2f7d3b"/><path d="M0-13 9 8 1 9z" fill="#256630"/></g>';
  }
  return `<svg viewBox="0 0 ${ROAD.width} ${roadHeight(count)}">${line("#d3d8da", 54)}${line("#5d646c", 46)}`
    + `${line("#fff", 2, 'stroke-dasharray="10 9"')}${trees}</svg>`;
}

function load(state) {
  exam = state;
  endsAt = Date.now() + state.remaining * 1000;
  remember(state.sid);
}

const start = (test) => guarded(async () => {
  load(await api("start", { test }));
  view = 0;
  renderQuestion();
  scrollTo(0, 0);
});

// Тест, начатый в чате или в другом окне.
const proceed = () => guarded(async () => {
  load(await api("resume"));
  if (exam.result) return renderResult();
  view = exam.answered.length;
  renderQuestion();
  scrollTo(0, 0);
});

const choose = (choice) => guarded(async () => {
  const picked = app.querySelectorAll(".answers button")[choice];
  picked?.classList.toggle("picked", true);
  try {
    const reply = await api("answer", { sid: exam.sid, index: view, choice });
    exam.result = reply.result;
    exam.failed = reply.failed;
    if (!reply.answer) return renderResult();
    exam.answered[view] = reply.answer;
    reveal(reply.answer);
  } finally {
    picked?.classList.toggle("picked", false);
  }
});

function next() {
  if (exam.result) return renderResult();
  view += 1;
  renderQuestion();
  scrollTo(0, 0);
}

const finish = () => guarded(async () => {
  exam.result = (await api("finish", { sid: exam.sid })).result;
  renderResult();
});

async function quit() {
  // Экзамен уже не сдан: выход показывает итог и ошибки, а не выбрасывает ответы.
  if (exam.failed) return finish();
  const left = Math.ceil(clock().left / 60);
  const question = exam.common
    ? `Դուրս գա՞լ քննությունից։ Կարող եք շարունակել այստեղ կամ բոտում՝ ${left} րոպեի ընթացքում։`
    : "Դուրս գա՞լ քննությունից։ Պատասխանները չեն պահպանվի։";
  if (exam.answered.length && !await ask(question)) return;
  remember(null);
  home();
}

function clock() {
  const left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));
  return { left, text: `${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}` };
}

function photo(src) {
  return el("img", {
    class: "photo",
    src,
    alt: "Հարցի նկարը",
    onerror: (event) => event.target.replaceWith(el("p", { class: "photo-error" }, "Նկարը չբեռնվեց։")),
  });
}

// 3D-сцена и фото с экзамена в одной рамке, переключатель над ней. До ответа машины стоят
// и мигают поворотниками. reveal() запускает проезд в той же рамке, экран не перестраивается.
let knowsTurning = false;

function sceneView(setup, image) {
  let plan = planScene(setup);
  const canvas = el("canvas", { role: "img", tabindex: "0", "aria-label": "Իրավիճակը 3D տեսքով, պտտեք սլաքներով" });
  const ctx = canvas.getContext("2d");
  const photoLayer = image ? el("div", { class: "original" }, photo(image)) : null;
  const play = el("button", { class: "plain play" });
  let captions = [];
  let chips = [];
  let revealed = false;
  let time = 0;
  let last = 0;
  let request = 0;
  let blinking = 0;
  let shown = null;

  // Виден один шаг: тот, что сейчас едет. После проезда всех видна вся очередь.
  // Пояснения лежат в одной ячейке друг на друге, поэтому высота панели не меняется.
  const explain = (current) => {
    if (shown === current) return;
    shown = current;
    captions.forEach((caption, i) => caption.classList.toggle("now", i === current));
    chips.forEach((chip, i) => {
      chip.classList.toggle("now", i === current);
      chip.classList.toggle("done", i < current);
    });
  };
  const draw = () => {
    const width = canvas.clientWidth || WIDTH;
    const scale = Math.min(2.5, window.devicePixelRatio || 1) * (width / WIDTH);
    const pixels = Math.round(WIDTH * scale);
    if (canvas.width !== pixels) {
      canvas.width = pixels;
      canvas.height = Math.round(HEIGHT * scale);
    }
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    paintCanvas(ctx, drawList(plan, time, camera));
    if (!revealed) return;
    explain(stepAt(plan, time));
    const label = request ? "Դադար" : time >= plan.duration ? "Կրկնել" : "Դիտել";
    if (play.textContent !== label) play.textContent = label;
  };

  // Сцену крутят пальцем, мышью или стрелками.
  let camera = CAMERA;
  let grip = null;
  let turning = 0;
  const hint = el("p", { class: "hint", "aria-hidden": "true" }, "Պտտեք մատով");
  const reset = el("button", { class: "reset", onclick: () => look(CAMERA) }, "Սկզբնական դիրք");
  hint.hidden = knowsTurning;
  reset.hidden = true;
  const look = (next) => {
    camera = next;
    reset.hidden = camera === CAMERA;
    if (camera !== CAMERA) hint.hidden = knowsTurning = true;
    if (!request && !turning) turning = requestAnimationFrame(() => { turning = 0; draw(); });
  };
  canvas.addEventListener("pointerdown", (event) => {
    if (grip || event.button) return;
    grip = { id: event.pointerId, x: event.clientX, y: event.clientY };
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (grip?.id !== event.pointerId) return;
    const speed = Math.PI / (canvas.clientWidth || WIDTH);
    look(orbit(camera, (grip.x - event.clientX) * speed, (event.clientY - grip.y) * speed));
    grip = { id: grip.id, x: event.clientX, y: event.clientY };
  });
  for (const kind of ["pointerup", "pointercancel"]) canvas.addEventListener(kind, (event) => { if (grip?.id === event.pointerId) grip = null; });
  canvas.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [-0.2, 0], ArrowRight: [0.2, 0], ArrowUp: [0, 0.12], ArrowDown: [0, -0.12] }[event.key];
    if (!step) return;
    event.preventDefault();
    look(orbit(camera, ...step));
  });

  const pause = () => {
    cancelAnimationFrame(request);
    request = 0;
  };
  const tick = (now) => {
    time = Math.min(plan.duration, time + Math.max(0, Math.min(0.1, (now - last) / 1000)));
    last = now;
    request = time >= plan.duration ? 0 : requestAnimationFrame(tick);
    draw();
  };
  const run = () => {
    if (time >= plan.duration) time = 0;
    last = performance.now();
    cancelAnimationFrame(request);
    request = requestAnimationFrame(tick);
    draw();
  };

  const view3d = el("button", {}, "3D տեսք");
  const viewPhoto = el("button", {}, "Քննության նկարը");
  const select = (toPhoto) => {
    if (photoLayer) photoLayer.hidden = !toPhoto;
    view3d.setAttribute("aria-pressed", String(!toPhoto));
    viewPhoto.setAttribute("aria-pressed", String(toPhoto));
    if (toPhoto && request) { pause(); draw(); }
  };
  view3d.addEventListener("click", () => { if (!revealed) preferPhoto = false; select(false); });
  viewPhoto.addEventListener("click", () => { if (!revealed) preferPhoto = true; select(true); });
  const start3d = () => { select(false); run(); };
  play.addEventListener("click", () => {
    if (request) { pause(); draw(); } else start3d();
  });
  // До ответа помним выбор ученика, после ответа всегда показываем анимацию.
  select(Boolean(photoLayer) && preferPhoto);

  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const resized = () => { if (!request) draw(); };
  addEventListener("resize", resized);
  return {
    node: el("div", { class: "scene" },
      photoLayer ? el("div", { class: "views", role: "group", "aria-label": "Նկարի տեսքը" }, view3d, viewPhoto) : null,
      el("div", { class: "stage" }, canvas, hint, reset, photoLayer)),
    begin: () => {
      draw();
      if (!calm) blinking = setInterval(() => { time += 0.2; draw(); }, 200);
    },
    reveal: (scene) => {
      clearInterval(blinking);
      plan = planScene(scene);
      time = 0;
      revealed = true;
      captions = [
        ...plan.steps.map((step, i) => el("p", {}, el("strong", {}, `${i + 1}. ${step.who}`), step.why)),
        el("p", {}, ...plan.steps.map((step, i) => el("strong", {}, `${i + 1}. ${step.who}`))),
      ];
      chips = plan.steps.map((step, i) => el("button", {
        class: "chip",
        "aria-label": `Քայլ ${i + 1}. ${step.who}`,
        onclick: () => { time = step.start; start3d(); },
      }, String(i + 1)));
      select(false);
      draw();
      return el("div", { class: "explain" },
        el("div", { class: "captions", "aria-live": "polite" }, ...captions),
        el("div", { class: "controls" }, ...chips, play));
    },
    play: () => { if (!calm) run(); },
    stop: () => {
      pause();
      cancelAnimationFrame(turning);
      clearInterval(blinking);
      removeEventListener("resize", resized);
    },
  };
}

const SHEET_DELAY = 600;

function renderQuestion() {
  const question = exam.questions[view];
  const count = exam.questions.length;
  const timer = el("span", { class: "timer" }, clock().text);
  const top = el("header", { class: "board top" },
    el("button", { onclick: quit }, "Դուրս գալ"),
    el("h1", {}, el("span", {}, `${testName()}. `), `Հարց ${view + 1}/${count}`),
    timer);
  const cells = exam.questions.map((_, i) => {
    const a = exam.answered[i];
    return el("li", { class: i === view ? "now" : a ? (a.choice === a.correct ? "ok" : "bad") : "" }, String(i + 1));
  });
  const strip = el("ol", { class: count > 25 ? "strip many" : "strip", "aria-hidden": "true" }, ...cells);
  strip.style.setProperty("--count", count);

  const buttons = question.answers.map((text, i) => el("button", { onclick: () => choose(i) },
    el("b", {}, String(i + 1)), el("span", {}, text)));
  const scene = question.setup ? sceneView(question.setup, question.image) : null;
  const media = scene ? scene.node : question.image ? photo(question.image) : null;
  const sheet = el("div", { class: "sheet", hidden: true });
  const scroll = el("div", { class: "scroll" },
    el("h2", { class: "question" }, question.text), el("div", { class: "answers" }, ...buttons),
    el("div", { class: "error-slot", "aria-live": "polite" }));

  show(top, strip, el("section", { class: media ? "task" : "task text-only" },
    media ? el("div", { class: "media" }, media) : null,
    el("div", { class: "work" }, scroll, sheet)));
  app.className = "exam";
  guardClosing(true);

  // Ответ красится на своём месте, потом снизу выезжает панель. Сцена и ответы не двигаются.
  let rising = 0;
  reveal = (reply) => {
    const right = reply.choice === reply.correct;
    buttons.forEach((button, i) => {
      button.disabled = true;
      button.className = i === reply.correct ? "ok" : i === reply.choice ? "bad" : "";
    });
    cells[view].className = right ? "now ok" : "now bad";
    const mistakes = exam.answered.filter((a) => a.choice !== a.correct).length;
    const secondMistake = exam.failed && !right && mistakes === 2 && !exam.result;

    const details = scene && reply.scene ? scene.reveal(reply.scene) : null;
    const room = () => { scroll.style.paddingBottom = `${sheet.offsetHeight + 8}px`; };
    const toggle = details ? el("button", { class: "toggle", "aria-expanded": "true", onclick: () => {
      details.hidden = !details.hidden;
      toggle.textContent = details.hidden ? "Բացատրությունը" : "Պատասխանները";
      toggle.setAttribute("aria-expanded", String(!details.hidden));
      room();
    } }, "Պատասխանները") : null;
    const forward = el("button", { class: "primary next", onclick: next }, exam.result ? "Տեսնել արդյունքը" : "Հաջորդ հարցը");
    sheet.replaceChildren(
      el("div", { class: "verdict", role: "status" }, el("strong", {}, right ? "Ճիշտ է" : "Սխալ է"), ...(toggle ? [toggle] : [])),
      ...(right ? [] : [el("p", { class: "answer" }, "Ճիշտ պատասխանը՝ ", el("b", {}, `${reply.correct + 1}. ${question.answers[reply.correct]}`))]),
      ...(secondMistake ? [el("p", { class: "failed" }, "Սա երկրորդ սխալն է։ Քննությունը հանձնված չէ, բայց կարող եք շարունակել թեստը։")] : []),
      ...(details ? [details] : []),
      secondMistake ? el("div", { class: "choice" }, el("button", { class: "plain", onclick: finish }, "Ավարտել"), forward) : forward);
    rising = setTimeout(() => {
      sheet.className = right ? "sheet ok" : "sheet bad";
      sheet.hidden = false;
      room();
      forward.focus({ preventScroll: true });
      scene?.play();
    }, SHEET_DELAY);
  };

  const ticking = setInterval(() => {
    const { left, text } = clock();
    timer.textContent = text;
    timer.classList.toggle("low", left <= 300);
    if (left === 0 && !exam.result) {
      clearInterval(ticking);
      timeUp();
    }
  }, 250);
  stopScene = () => {
    clearInterval(ticking);
    clearTimeout(rising);
    scene?.stop();
  };
  scene?.begin();
}

const timeUp = () => guarded(async () => {
  load(await api("state", { sid: exam.sid }));
  if (exam.result) renderResult();
  else renderQuestion();
});

const REASONS = {
  stopped: "Թեստն ավարտել եք մինչև վերջին հարցը։",
  time: "30 րոպեն ավարտվեց։",
  complete: "Պատասխանել եք բոլոր հարցերին։",
};

function renderResult() {
  remember(null);
  guardClosing(false);
  const { passed, correct, total, reason } = exam.result;
  const title = passed === null ? "Փորձնական թեստն ավարտվեց" : passed ? "Հանձնեցիք քննությունը" : "Չհանձնեցիք քննությունը";
  const test = exam.test;
  const board = el("section", { class: "board result" },
    el("h1", {}, title),
    el("p", {}, `${REASONS[reason]} Ճիշտ պատասխաններ՝ ${correct}, հարցեր՝ ${total}։`),
    el("div", { class: "actions" },
      el("button", { class: "primary", onclick: () => start(test) }, "Կրկնել թեստը"),
      el("button", { class: "plain", onclick: () => home() }, "Ընտրել այլ թեստ")));

  const wrong = exam.answered.map((a, i) => ({ ...a, q: exam.questions[i], i })).filter((a) => a.choice !== a.correct);
  const table = wrong.length ? el("section", { class: "mistakes" }, el("h2", {}, "Սխալները"),
    el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Հարցը"), el("th", {}, "Ձեր պատասխանը"), el("th", {}, "Ճիշտ պատասխանը"))),
      el("tbody", {}, ...wrong.map(({ q, i, choice, correct: right }) => el("tr", {},
        el("td", { "data-label": `Հարց ${i + 1}` }, q.text, q.image ? el("img", { src: q.image, alt: "", loading: "lazy" }) : null),
        el("td", { class: "bad", "data-label": "Ձեր պատասխանը" }, q.answers[choice]),
        el("td", { class: "ok", "data-label": "Ճիշտ պատասխանը" }, q.answers[right])))))) : null;
  show(board, ...(table ? [table] : []), el("div", { class: "error-slot" }));
  scrollTo(0, 0);
}

addEventListener("keydown", (event) => {
  if (!exam || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
  const buttons = app.querySelectorAll(".answers button:enabled");
  const button = buttons[Number(event.key) - 1];
  if (button) button.click();
});

// Кнопка под видео в чате открывает одну сцену: покрутить и посмотреть ещё раз.
async function openScene(id) {
  let data;
  try {
    data = await api("scene", { id });
  } catch (error) {
    if (error.code === "unauthorized") return signIn(error.bot);
    return home(error.code === "unknown_scene" ? null : FAILED);
  }
  const scene = sceneView(data.setup, data.image);
  const close = () => (telegram ? telegram.close() : home());
  show(el("header", { class: "board top" }, el("button", { onclick: close }, "Փակել"), el("h1", {}, "Իրավիճակը 3D տեսքով"), el("span", { class: "timer" })),
    el("section", { class: "task" },
      el("div", { class: "media" }, scene.node),
      el("div", { class: "work" }, el("div", { class: "scroll" }, el("h2", { class: "question" }, data.text), scene.reveal(data.scene)))));
  app.className = "exam";
  stopScene = scene.stop;
  scene.play();
}

async function resume() {
  const wanted = Number(new URLSearchParams(location.search).get("scene"));
  if (wanted) return openScene(wanted);
  let sid = null;
  try { sid = sessionStorage.getItem(KEY); } catch { /* см. remember */ }
  if (!sid) return home();
  try {
    load(await api("state", { sid }));
  } catch {
    remember(null);
    return home();
  }
  if (exam.result) return renderResult();
  view = Math.min(exam.answered.length, exam.questions.length - 1);
  renderQuestion();
}

if (telegram) {
  telegram.ready();
  telegram.expand();
  if (canUse("6.1")) telegram.setHeaderColor("#0b57a4");
  // Иначе вращение сцены вниз сворачивает окно Telegram.
  if (canUse("7.7")) telegram.disableVerticalSwipes();
}
resume();
