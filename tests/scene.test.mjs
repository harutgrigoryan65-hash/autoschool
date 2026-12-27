// node --test tests/scene.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { CAMERA, bodies, bodiesAt, collide, drawList, orbit, planScene, stepAt, toSvg, touch } from "../web/static/scene.js";

const file = new URL("../web/scenes.json", import.meta.url);
const scenes = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {
  sample: {
    vehicles: [
      { id: "a", type: "car", color: "blue", from: "S", to: "N" },
      { id: "b", type: "truck", color: "yellow", from: "W", to: "E" },
    ],
    steps: [{ go: ["a"], who: "", why: "" }, { go: ["b"], who: "", why: "" }],
  },
};

for (const [id, scene] of Object.entries(scenes)) {
  const plan = planScene(scene);
  test(`${id}: машины не сталкиваются`, () => {
    for (let t = 0; t <= plan.duration + 3; t += 0.04) {
      plan.vehicles.forEach((a, i) => plan.vehicles.slice(i + 1).forEach((b) => {
        assert.ok(!collide(a, b, t), `${a.id} и ${b.id} в ${t.toFixed(2)} c`);
      }));
    }
  });
  test(`${id}: следующий едет, только когда перекрёсток свободен`, () => {
    plan.steps.forEach((step, i) => {
      assert.ok(step.go - step.start >= 1.2, "мало времени прочитать пояснение");
      if (i) assert.ok(step.go > plan.steps[i - 1].end);
      assert.equal(stepAt(plan, step.go), i);
      for (const v of plan.vehicles.filter((v) => v.order === i + 1)) {
        for (const b of bodies(v, step.end)) {
          if (v.type !== "people") assert.ok(Math.max(Math.abs(b.x), Math.abs(b.y)) > plan.edge, `${v.id} ещё на перекрёстке`);
        }
      }
    });
    assert.equal(stepAt(plan, plan.duration), plan.steps.length);
  });
  test(`${id}: кадры рисуются`, () => {
    for (let t = 0; t <= plan.duration; t += 0.5) {
      assert.ok(!/NaN|undefined|Infinity/.test(toSvg(drawList(plan, t))));
    }
  });
}

// Кто кому уступает по правилам. Считается отдельно от порядка шагов и потом сверяется с ним.
const ORDER = "SENW"; // против часовой стрелки: следующий в строке стоит справа
const isRight = (a, b) => ORDER[(ORDER.indexOf(a.from) + 1) % 4] === b.from;
const isOpposite = (a, b) => ORDER[(ORDER.indexOf(a.from) + 2) % 4] === b.from;

function yields(scene, a, b) {
  if (a.type === "people") return false;
  if (b.type === "people") return true;
  if (Boolean(a.siren) !== Boolean(b.siren)) return Boolean(b.siren);
  if (scene.ring) return a.on === undefined && b.on !== undefined;
  const lights = scene.lights && !Object.values(scene.lights).includes("blink") ? scene.lights : null;
  if (lights && lights[a.from] && lights[b.from]) {
    const rank = { green: 0, "red-right": 1, red: 2 };
    const difference = rank[lights[a.from]] - rank[lights[b.from]];
    if (difference) return difference > 0;
  } else if (scene.signs || scene.dirt) {
    const minor = (v) => ["yield", "stop"].includes(scene.signs?.[v.from]) || Boolean(scene.dirt?.includes(v.from));
    if (minor(a) !== minor(b)) return minor(a);
  }
  if ((a.type === "tram") !== (b.type === "tram")) return b.type === "tram";
  if (isRight(a, b)) return true;
  return isOpposite(a, b) && a.path.turn === "left" && b.path.turn !== "left";
}

// Пересекаются ли пути двух машин, если не смотреть на время.
function pathsCross(plan, a, b) {
  const sweep = (v) => {
    const list = [];
    const end = v.path.stop ?? (v.path.turnEnd ?? 320) + 70;
    for (let s = v.s0; s <= end; s += 8) list.push(...bodiesAt(v, s));
    return list;
  };
  const other = sweep(b);
  return sweep(a).some((x) => other.some((y) => touch(x, y)));
}

for (const [id, scene] of Object.entries(scenes)) {
  test(`${id}: очередь совпадает с правилами`, () => {
    const plan = planScene(scene);
    const moving = plan.vehicles.filter((v) => v.order);
    for (const a of moving) {
      for (const b of moving) {
        if (a === b || a.order > b.order || !yields(scene, a, b) || !pathsCross(plan, a, b)) continue;
        assert.fail(`${a.id} (шаг ${a.order}) должен уступить ${b.id} (шаг ${b.order})`);
      }
    }
  });
}

test("до ответа нет номеров и стрелок, машины стоят", () => {
  for (const scene of Object.values(scenes)) {
    const { steps, ...setup } = scene;
    const plan = planScene(setup);
    const count = (t) => drawList(plan, t).filter((i) => /^\d+$/.test(i.text ?? "")).length;
    assert.equal(count(1) + count(9), 0);
    assert.ok(!drawList(plan, 1).some((i) => i.fill === "#ffd21f"));
    assert.deepEqual(bodies(plan.vehicles[0], 0), bodies(plan.vehicles[0], 30));
    assert.ok(!/NaN|undefined|Infinity/.test(toSvg(drawList(plan, 3))));
  }
});

test("знак виден лицом только со своей дороги", () => {
  const scene = { signs: { S: "stop", E: "main", N: "stop", W: "main" }, vehicles: [] };
  const looks = (turn) => drawList(planScene(scene), 0, { turn, tilt: 0.6 });
  const stops = (turn) => looks(turn).filter((i) => i.text === "STOP").length;
  assert.deepEqual([stops(0), stops(Math.PI)], [1, 1]);
  const yellow = (turn) => looks(turn).filter((i) => i.fill === "#f7bf00").length;
  assert.deepEqual([yellow(Math.PI / 2 - 0.01), yellow(-Math.PI / 2 + 0.01)], [1, 1]);
});

test("сцены рисуются с любой стороны", () => {
  for (const scene of Object.values(scenes)) {
    const plan = planScene(scene);
    for (let i = 0; i < 12; i++) {
      const camera = orbit(CAMERA, i * 0.55, i % 2 ? 2 : -2);
      assert.ok(!/NaN|undefined|Infinity/.test(toSvg(drawList(plan, (i * plan.duration) / 12, camera))));
    }
  }
});
