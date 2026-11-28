// 밤 위성 밝기와 가로등 판정 견주기 — 다시 돌리는 법
//   1) 브라우저에서 https://jeju119.onrender.com/verify 를 연다
//   2) 개발자 도구(F12) → 콘솔에 이 파일 전체를 붙여 넣는다
//   3) 결과가 콘솔에 표로 나온다. data/verify/satellite_night.json 의 숫자와 견줘 본다
// 자료: NASA GIBS 의 VIIRS_NOAA20_GapFilled_BRDF_Corrected_DayNightBand_Radiance (Black Marble VJ146A2)
// 그림(PNG)의 회색 단계를 읽는다. 회색이 진할수록 어둡고, 255 는 38.2 nW/(cm2 sr) 이상(최대치).
// 화면의 POP(도로 표본 6,000구간: [위도*1e4, 경도*1e4, 0 어두움·1 중간·2 밝음])을 쓴다.
(async () => {
  const LAYER = 'VIIRS_NOAA20_GapFilled_BRDF_Corrected_DayNightBand_Radiance';
  const DATES = ['2026-11-20', '2026-10-20', '2026-09-20', '2026-08-20', '2026-07-20', '2026-06-20',
                 '2026-05-20', '2026-04-20', '2026-03-20', '2026-02-20', '2026-01-20', '2025-12-20'];
  const RES = 0.00439453125, LON0 = 126.0, LAT0 = 33.75;   // 500m 타일 7단계의 25행 136열 (제주 전체가 한 장에 들어감)
  const load = u => new Promise((ok, no) => { const im = new Image(); im.crossOrigin = 'anonymous'; im.onload = () => ok(im); im.onerror = () => no(new Error('그림을 못 받음: ' + u)); im.src = u; });
  const stack = [];
  for (const dt of DATES) {
    const im = await load(`https://gibs.earthdata.nasa.gov/wmts/epsg4326/best/${LAYER}/default/${dt}/500m/7/25/136.png`);
    const c = document.createElement('canvas'); c.width = c.height = 512;
    const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(im, 0, 0);
    const d = g.getImageData(0, 0, 512, 512).data, a = new Int16Array(512 * 512);
    for (let i = 0; i < a.length; i++) a[i] = d[4 * i + 3] < 128 ? -1 : d[4 * i];   // 투명 = 자료 없음
    stack.push(a);
  }
  const med = new Int16Array(512 * 512);                     // 12일의 칸별 가운데값
  for (let i = 0; i < med.length; i++) { const v = []; for (const a of stack) if (a[i] >= 0) v.push(a[i]); v.sort((p, q) => p - q); med[i] = v.length ? v[Math.floor(v.length / 2)] : -1; }
  const S = POP.map(p => { const lat = p[0] / 1e4, lng = p[1] / 1e4, y = Math.floor((LAT0 - lat) / RES), x = Math.floor((lng - LON0) / RES); return { lat, lng, k: p[2], v: med[y * 512 + x], x, y }; });
  const q = (a, f) => { const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.floor(f * s.length))]; };
  const by = [0, 1, 2].map(k => S.filter(s => s.k === k).map(s => s.v));
  const win = (A, B) => { let w = 0; for (const a of A) for (const b of B) w += a > b ? 1 : a === b ? 0.5 : 0; return w / (A.length * B.length); };
  const all = S.map(s => s.v), t1 = q(all, 1 / 3), t2 = q(all, 2 / 3);
  console.table(['어두움', '중간', '밝음'].map((name, k) => ({
    판정: name, 구간수: by[k].length, 회색_25: q(by[k], .25), 회색_가운데: q(by[k], .5), 회색_75: q(by[k], .75),
    위성_어두운_3분의1: by[k].filter(v => v <= t1).length, 위성_중간: by[k].filter(v => v > t1 && v <= t2).length, 위성_밝은_3분의1: by[k].filter(v => v > t2).length })));
  console.log('밝음이 어두움보다 위성에서 밝을 비율', win(by[2], by[0]).toFixed(3), '· 중간 vs 어두움', win(by[1], by[0]).toFixed(3), '· 밝음 vs 중간', win(by[2], by[1]).toFixed(3));
  const within = (B, lit) => {                               // 같은 동네(B칸 x B칸) 안에서만 견줌
    const m = new Map();
    for (const s of S) { const key = Math.floor(s.y / B) * 1000 + Math.floor(s.x / B); if (!m.has(key)) m.set(key, [[], []]); if (lit(s)) m.get(key)[1].push(s.v); else if (s.k === 0) m.get(key)[0].push(s.v); }
    let w = 0, t = 0, n = 0, blocks = 0, same = 0, opp = 0;
    for (const [d, b] of m.values()) { if (!d.length || !b.length) continue; blocks++; let bw = 0, bt = 0; for (const vb of b) for (const vd of d) { if (vb > vd) bw++; else if (vb === vd) bt++; } w += bw; t += bt; n += d.length * b.length; const r = (bw + bt / 2) / (d.length * b.length); if (r > .5) same++; else if (r < .5) opp++; }
    return { 칸크기: B, 동네수: blocks, 쌍: n, 더밝음: (w / n).toFixed(3), 같음: (t / n).toFixed(3), 더어두움: ((n - w - t) / n).toFixed(3), 같은방향_동네: same, 반대_동네: opp };
  };
  console.table([within(10, s => s.k === 2), within(20, s => s.k === 2), within(10, s => s.k >= 1), within(5, s => s.k >= 1)]);
  console.log('어두움 판정인데 위성에서 가장 밝은 곳', S.filter(s => s.k === 0).sort((a, b) => b.v - a.v).slice(0, 12).map(s => [s.lat, s.lng, s.v]));
  console.log('밝음 판정인데 위성에서 가장 어두운 곳', S.filter(s => s.k === 2).sort((a, b) => a.v - b.v).slice(0, 12).map(s => [s.lat, s.lng, s.v]));
})();
