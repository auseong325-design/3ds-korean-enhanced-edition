// 배지 뽑기 센터 타이틀 간판 ｢배지 뽑기 센터｣의 글자 벡터 (docs/SHOP.md 2절 6차, 2026-11-30).
//
// Affinity의 스크립트 실행기에서 돌린다. 512×128 px 문서에 글자를 벡터로 그리고, 바탕 화면의 k3ee-title 폴더에
//   preview.png            색을 입힌 미리 보기
//   band.png               글자에서 12.5px 떨어진 선(금속 테의 바탕) — 채움 + 둥근 이음의 굵기 25 선
//   red0.png~red2.png      낱말별 빨간 띠(글자에서 5px) — 채움 + 둥근 이음의 굵기 10 선
//   text.png               글자
//   title_logo.af          고칠 수 있는 원본
// 을 2048×512로 내보낸다(폴더는 미리 만들어 둔다). 그 뒤 저장소에서
//   .venv\Scripts\python.exe -m k3ee.badge_title <바탕 화면>\k3ee-title
// 을 돌리면 마스크가 이 폴더(modules/badge-arcade/title/)로 들어오고, 재질은 k3ee/badge_title.py가 입힌다.
//
// 글자 설계 — 영문판 BADGE ARCADE 서체의 양식을 한글에 옮긴 것(영문판을 16배로 확대해 잰 것: 높이 31·획 9,
// 끝은 반듯하게 잘림, 볼 쪽 모서리는 크게 둥글고 줄기 쪽은 각짐, B·D·R은 줄기와 볼 사이에 1px 틈이 위만 붙은 채 아래로 나 있고,
// E는 왼쪽 가운데에 V자 홈이 있다):
//   - 여섯 자 모두 y 0~38을 꽉 채운다(위아래 끝이 같아야 테가 반듯하다). 칸은 40×38, ｢뽑｣만 42.
//   - 글자의 바깥 어깨(줄기 끝 5, 가로획 끝 6)를 둥글려 글자 사이에 영문판 같은 뾰족한 홈이 생기게 한다.
//   - 이음새(SL): ｢배｣ ㅂ의 아래 가로획과 왼 줄기 사이, ｢지｣ ㅈ·｢센｣ ㅅ의 오른 다리, ｢뽑｣ 받침 ㅂ의 가운데 가로획 왼쪽.
//     ｢터｣ ㅌ은 E처럼 왼쪽 모서리가 둥글고 가운데에 홈이 있다.
//   - ｢뽑｣의 ㅃ은 줄기 6·가로획 3.2로 가늘게, 속을 넓게(7) 해서 무겁지 않게 한다.
// 모든 수치는 512×128 기준 px. H·TOP·SYL·WORD·RED·SILVER는 k3ee/badge_title.py의 값과 같아야 한다(시험이 대조한다).
const { Document, NewDocumentOptions, UnitType, FileExportOptions, FileExportArea } = require('/document.js');
const { CurveBuilder, PolyCurve } = require('/geometry.js');
const { PolyCurveNodeDefinition, ContainerNodeDefinition } = require('/nodes.js');
const { FillDescriptor } = require('/fills.js');
const { Colour } = require('/colours.js');
const { BlendMode, DocumentCommand } = require('/commands.js');
const { LineStyle, LineStyleDescriptor, LineCap, LineJoin } = require('/linestyle.js');
const { Selection } = require('/selections.js');
const { app } = require('/application.js');

const H = 38, TOP = 53, SYL = 7.5, WORD = 14, RED = 5, SILVER = 7.5;
const RS = 1.0, SL = 1.15;    // 각진 모서리의 반지름, 이음새 폭
const STEM = 5, BAR = 6;      // 글자 바깥 어깨의 둥근 정도: 줄기 끝, 가로획 끝

function cross(p, d, q, e) {            // 두 직선(점 + 방향)의 교점
  const det = d[0] * e[1] - d[1] * e[0];
  const t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / det;
  return [p[0] + d[0] * t, p[1] + d[1] * t];
}
// 삐침의 오른쪽 변(edgeA→edgeB)에 이음새만큼 떨어져 붙는 다리. 발은 footY의 footL~footR, 위로 갈수록 왼쪽으로 k씩 기운다.
function leg(edgeA, edgeB, footL, footR, footY, k) {
  const d = [edgeB[0] - edgeA[0], edgeB[1] - edgeA[1]];
  const shift = SL * Math.hypot(d[0], d[1]) / Math.abs(d[1]);
  const a = [edgeA[0] + shift, edgeA[1]];
  const up = [-k, -1];
  const apex = cross(a, d, [footR, footY], up);
  const crotch = cross(a, d, [footL, footY], up);
  return [[apex[0], apex[1], 0.4], [footR, footY, 0.8], [footL, footY, 0.8], [crotch[0], crotch[1], 0.5]];
}
function bieupSmall(x, rl, rr) {        // ㅃ의 한 쪽: U자 + 가로획, 속(구멍)은 따로
  return [[[x, 0, rl], [x + 6, 0, 0.8], [x + 6, 4.6, 0.6], [x + 13, 4.6, 0.6], [x + 13, 0, 0.8], [x + 19, 0, rr], [x + 19, 15, 3.5], [x, 15, 3.5]],
          [[x + 6, 7.8, 0.6], [x + 13, 7.8, 0.6], [x + 13, 11, 1.2], [x + 6, 11, 1.2]]];
}
// 조각 = 윤곽들(첫째가 바깥, 나머지는 구멍), 윤곽 = [x, y, 모서리 반지름]들. 좌표는 글자 칸의 왼쪽 위가 (0, 0).
const GLYPHS = [
  { name: '배', w: 40, word: 0, pieces: [
    [[[0, 0, 1.5], [7.5, 0], [7.5, 14.5], [13, 14.5], [13, 0], [20.5, 0, 2.5], [20.5, 38, 7], [7.5 + SL, 38, 0.6], [7.5 + SL, 31, 0.4], [13, 31, 2.2], [13, 21], [7.5, 21, 0.5], [7.5, 38, 0.6], [0, 38, 1.5]]],
    [[[23.5, 0, 1.5], [30.5, 0], [30.5, 15], [33, 15], [33, 0], [40, 0, 4.5], [40, 38, 4.5], [33, 38], [33, 21.5], [30.5, 21.5], [30.5, 38], [23.5, 38, 1.5]]],
  ] },
  { name: '지', w: 40, word: 0, pieces: [
    [[[0, 0, BAR], [28.5, 0, 3], [28.5, 8], [19, 8, 1.5], [9, 38, 0.8], [0, 38, 0.8], [10, 8, 1.5], [0, 8]]],
    [leg([19, 8], [9, 38], 19.5, 28.5, 38, 8 / 22)],
    [[[31.5, 0, 1.5], [40, 0, STEM], [40, 38, STEM], [31.5, 38, 1.5]]],
  ] },
  { name: '뽑', w: 42, word: 1, pieces: [
    bieupSmall(0, 3.5, RS), bieupSmall(23, RS, 3.5),
    [[[18, 16.3, 0.8], [24, 16.3, 0.8], [24, 18.5, 0.8], [42, 18.5, 1.5], [42, 23.6, 1.5], [0, 23.6, 1.5], [0, 18.5, 1.5], [18, 18.5, 0.8]]],
    [[[0, 25.9, 1.2], [7, 25.9, 0.8], [7, 34, 1.2], [35, 34, 1.2], [35, 31.6, 0.6], [7 + SL, 31.6, 0.4], [7 + SL, 28.4, 0.4], [35, 28.4, 0.6], [35, 25.9, 0.8], [42, 25.9, 1.2], [42, 38, 5.5], [0, 38, 5.5]]],
  ] },
  { name: '기', w: 40, word: 1, pieces: [
    [[[0, 0, BAR], [28, 0, 5], [28, 8, 8], [16.5, 38, 0.8], [7.5, 38, 0.8], [19, 8, 1.5], [0, 8]]],
    [[[31.5, 0, 1.5], [40, 0, STEM], [40, 38, STEM], [31.5, 38, 1.5]]],
  ] },
  { name: '센', w: 40, word: 2, pieces: [
    [[[7, 0, RS], [14, 0, 1.5], [7, 24, 0.8], [0, 24, 0.8]]],
    [leg([14, 0], [7, 24], 12, 19, 24, 7 / 15)],
    [[[24, 0, RS], [30.5, 0, RS], [30.5, 24, RS], [24, 24, RS], [24, 14.5, 0.6], [20, 14.5, 0.8], [20, 8.5, 0.8], [24, 8.5, 0.6]]],
    [[[33.5, 0, RS], [40, 0, 4.5], [40, 24, 1.2], [33.5, 24, RS]]],
    [[[0, 26.6, 1.2], [7.5, 26.6, RS], [7.5, 31, 2], [40, 31, 1.2], [40, 38, 5], [0, 38, 6.5]]],
  ] },
  { name: '터', w: 40, word: 2, pieces: [
    [[[0, 0, 6.5], [21.5, 0, RS], [21.5, 7.5, RS], [8, 7.5, 2], [8, 15.25, 2], [21.5, 15.25, RS], [21.5, 22.75, RS], [8, 22.75, 2], [8, 30.5, 2], [21.5, 30.5, RS], [21.5, 38, RS], [0, 38, 6.5], [0, 21.6, 0.3], [2.2, 19, 0.2], [0, 16.4, 0.3]]],
    [[[32, 0, 1.5], [40, 0, STEM], [40, 38, STEM], [32, 38, 1.5], [32, 22.6, 0.6], [25, 22.6, 0.8], [25, 15.4, 0.8], [32, 15.4, 0.6]]],
  ] },
];

// 모서리를 둥글린 다각형 → 곡선(모서리마다 원호를 3차 베지에 하나로: 손잡이 길이 (4/3)·tan(꺾인 각/4)·r)
function contour(points, ox, oy) {
  const n = points.length;
  const v = points.map(p => ({ x: p[0] + ox, y: p[1] + oy, r: p[2] === undefined ? RS : p[2] }));
  const info = v.map((p, i) => {
    const a = v[(i + n - 1) % n], b = v[(i + 1) % n];
    let ux = a.x - p.x, uy = a.y - p.y, vx = b.x - p.x, vy = b.y - p.y;
    const lu = Math.hypot(ux, uy), lv = Math.hypot(vx, vy);
    ux /= lu; uy /= lu; vx /= lv; vy /= lv;
    const theta = Math.acos(Math.max(-1, Math.min(1, ux * vx + uy * vy)));
    return { p, ux, uy, vx, vy, lu, lv, theta, t: p.r / Math.tan(theta / 2) };
  });
  info.forEach((c, i) => {              // 한 변에서 두 모서리의 접선 길이가 겹치면 둘 다 줄인다
    const next = info[(i + 1) % n];
    if (c.t + next.t > c.lv) { const f = c.lv / (c.t + next.t); c.f = Math.min(c.f || 1, f); next.f = Math.min(next.f || 1, f); }
  });
  const seg = info.map(c => {
    const t = c.t * (c.f || 1), r = t * Math.tan(c.theta / 2), h = (4 / 3) * Math.tan((Math.PI - c.theta) / 4) * r;
    return { r, i: [c.p.x + c.ux * t, c.p.y + c.uy * t], o: [c.p.x + c.vx * t, c.p.y + c.vy * t],
             c0: [c.p.x + c.ux * (t - h), c.p.y + c.uy * (t - h)], c1: [c.p.x + c.vx * (t - h), c.p.y + c.vy * (t - h)] };
  });
  const b = CurveBuilder.create();
  b.beginXY(seg[0].o[0], seg[0].o[1]);
  for (let k = 1; k <= n; k++) {
    const s = seg[k % n];
    b.lineToXY(s.i[0], s.i[1]);
    if (s.r > 0.02) b.addBezierXY(s.c0[0], s.c0[1], s.c1[0], s.c1[1], s.o[0], s.o[1]);
  }
  b.close();
  return b.createCurve();
}
function shape(piece, ox, oy) {
  const poly = PolyCurve.create();
  piece.forEach(points => poly.addCurve(contour(points, ox, oy)));
  return poly;
}

const opts = NewDocumentOptions.createDefault();
opts.units = UnitType.Pixel;
opts.width = 512; opts.height = 128; opts.dpi = 72;
opts.isTransparentBackground = true;
const doc = Document.createFromOptions(opts);
const spread = doc.currentSpread;
const rgb = (r, g, b) => FillDescriptor.createSolid(Colour.createRGBA8({ r, g, b, alpha: 255 }), BlendMode.Normal);
const none = FillDescriptor.createNone();
const round = w => LineStyleDescriptor.create(LineStyle.create({ cap: LineCap.Round, join: LineJoin.Round, weight: w }), {});

const total = GLYPHS.reduce((s, g) => s + g.w, 0) + 3 * SYL + 2 * WORD;
let x = (512 - total) / 2;
const placed = [];
GLYPHS.forEach((g, i) => {
  placed.push({ g, x });
  x += g.w + (i === GLYPHS.length - 1 ? 0 : (GLYPHS[i + 1].word !== g.word ? WORD : SYL));
});
function layer(name, fill, line, style, only) {     // 묶음 하나에 글자 조각들을 넣는다(only = 낱말 번호)
  doc.addNode(ContainerNodeDefinition.create(name), spread);
  const group = [...spread.children].pop();
  placed.forEach(({ g, x }) => {
    if (only !== undefined && g.word !== only) return;
    g.pieces.forEach(piece => doc.addNode(PolyCurveNodeDefinition.create(shape(piece, x, TOP), fill, line, style, none), group));
  });
  return group;
}
const groups = [layer('band', rgb(170, 176, 180), rgb(170, 176, 180), round(2 * (RED + SILVER)))];
for (let w = 0; w < 3; w++) groups.push(layer('red' + w, rgb(238, 17, 34), rgb(238, 17, 34), round(2 * RED), w));
groups.push(layer('text', rgb(255, 232, 20), none, round(0.1)));

const dir = app.userDesktopPath + '\\k3ee-title\\';
const png = name => doc.export(dir + name + '.png', FileExportOptions.createWithPresetName('PNG'), FileExportArea.createForWholeDocument(), { width: 2048, height: 512 });
const show = only => groups.forEach((g, i) => doc.executeCommand(DocumentCommand.createSetVisibility(Selection.create(doc, g), only === null || only === i)));
png('preview');
['band', 'red0', 'red1', 'red2', 'text'].forEach((name, i) => { show(i); png(name); });
show(null);
doc.saveAs(dir + 'title_logo.af');
console.log('uuid', doc.sessionUuid, 'total', total, 'x0', (512 - total) / 2);
