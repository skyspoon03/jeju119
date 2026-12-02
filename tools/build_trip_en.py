# -*- coding: utf-8 -*-
"""[2026-11-27] 영어 '하루 코스' 페이지(pages/en.html)를 중국어 페이지(pages/zh.html)에서 만든다.

한국어 페이지(tools/build_trip_ko.py)와 같은 방법: 중국어 페이지에서 바꿀 글자 목록(build_trip_ko.R 의 왼쪽 글자)을 그대로 쓰고,
오른쪽 글자만 영어로 바꾼다. 모양(색·단추)은 한국어 페이지와 같다. 택시 기사에게 보여주기·할랄·버스 타는 법은 영어 페이지에도 남긴다.
왜 영어 페이지인가: 중국 다음으로 많은 대만·홍콩·싱가포르·미국 관광객용 (2025년 입도 통계에서 중국 70.2%, 대만 10.4%, 일본 3.7%, 미국 2.5%).

쓰는 법:  python tools/build_trip_en.py     (zh.html 을 고친 뒤에는 build_trip_ko.py 와 함께 돌릴 것. 테스트가 확인함)
번역은 사람이 한 번 더 확인해야 함.
"""
import os

import build_trip_ko as KO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAME = object()      # 한국어 페이지와 같은 값 (색·모양)
KEEP = object()      # 중국어 페이지 그대로 (글자가 없는 줄)

# 번호 = build_trip_ko.R 에서 몇 번째 줄인지, 두 번째 = 그 줄 왼쪽 글자의 앞부분(순서가 바뀌면 바로 알아채려고), 세 번째 = 영어 페이지에 넣을 글자
EN = [
    (0, '<html lang="zh-CN">', '<html lang="en">'),
    (1, '<title>', '<title>Anxin Jeju · Where to today</title>'),
    (2, 'content="', 'content="Enter where you are staying and get a day route of nearby sights, food streets and cafes, with walking, bus and rough taxi costs."'),
    (3, '<!-- [2026-11-23]', "<!-- [2026-11-27] English day-course page. Built from pages/zh.html by tools/build_trip_en.py — edit zh.html or that script, not this file -->\n<style>"),
    (4, '--ink', SAME), (5, '--sea', SAME), (6, '--lamp', SAME),
    (7, 'body { font-family', "body { font-family: -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, 'Pretendard', 'Malgun Gothic', sans-serif;"),
    (8, '.chip[aria-pressed', SAME), (9, '.go {', SAME), (10, '.pin.home', SAME),
    (11, '.stop.home .n', '.stop.home .n { background: var(--ink); font-size: 11px; }'),
    (12, '.leg .ic', '.leg .ic { flex: none; width: 36px; font-size: 12px; font-weight: 700; color: var(--sub); }'),
    (13, '.fb button', SAME), (14, '<circle cx="16" cy="16"', SAME), (15, '<circle cx="16" cy="9"', SAME),
    (16, '<div><b role="heading"', '<div><b role="heading" aria-level="1">Anxin Jeju</b><span>Where to today · a day route near your stay</span></div>'),
    (17, '<a href="/map?lang=zh">', '<a href="/map">Map (Korean)</a>'),
    (18, '<label for="start">', '<label for="start">Where you are staying or starting</label>'),
    (19, 'placeholder=', 'placeholder="Hotel name, address or sight"'),
    (20, 'id="here">', 'id="here">My location</button>'),
    (21, 'aria-label="常用出发地"', 'aria-label="Common starting points"'),
    (22, 'data-q="济州市厅"', 'data-q="제주시청">Jeju City Hall<'), (23, 'data-q="东门市场"', 'data-q="동문시장">Dongmun Market<'),
    (24, 'data-q="莲洞"', 'data-q="연동">Yeon-dong<'), (25, 'data-q="老衡洞"', 'data-q="노형동">Nohyeong-dong<'), (26, 'data-q="济州机场"', 'data-q="제주공항">Jeju Airport<'),
    (27, '<span class="lab">想做什么', '<span class="lab">What would you like to do? (pick any)</span>'),
    (28, 'aria-label="想做什么"', 'aria-label="What to do"'),
    (29, 'aria-pressed="true">🏞', 'aria-pressed="true">Sights</button>'), (30, 'aria-pressed="false">🌊', 'aria-pressed="false">Sea</button>'),
    (31, 'aria-pressed="true">🍚', 'aria-pressed="true">Food</button>'), (32, 'aria-pressed="true">☕', 'aria-pressed="true">Cafes</button>'),
    (33, 'aria-pressed="false">🛍', 'aria-pressed="false">Shopping</button>'),
    (34, '        <button type="button" class="chip" data-w="halal"', '        <button type="button" class="chip" data-w="halal" aria-pressed="false">Halal food</button>\n'),
    (35, '<span class="lab">时间', '<span class="lab">Time</span>'), (36, 'role="group" aria-label="时间"', 'role="group" aria-label="Time"'),
    (37, '半天', 'Half day<small>3 places</small>'), (38, '一天', 'Full day<small>5 places</small>'),
    (39, '<input type="checkbox" id="quiet">', '<input type="checkbox" id="quiet"> Avoid areas crowded with tourists</label>'),
    (40, '<input type="checkbox" id="prefer"', '<input type="checkbox" id="prefer" checked> Put places popular with international visitors first</label>'),
    (41, 'type="submit">', 'type="submit">Plan my route</button>'),
    (42, '<p class="hint">', '<p class="hint">No sign-up needed. Your location is used only for this calculation and is not saved. <a href="/zh">中文</a> · <a href="/trip">한국어</a></p>'),
    (43, '<span>这条路线', '<span>How was this route?</span>'),
    (44, 'aria-pressed="false">👍', 'aria-pressed="false">Good</button>'), (45, 'aria-pressed="false">👎', 'aria-pressed="false">Not great</button>'),
    (46, 'm >= 1000', "m >= 1000 ? (m / 1000).toFixed(1) + ' km' : Math.round(m / 10) * 10 + ' m'"),
    (47, 'const KIND', "const KIND = { sight: 'Sight', sea: 'Sea', food: 'Food street', cafe: 'Cafe street', halal: 'Halal restaurant', shop: 'Shopping' };"),
    (48, 'const SHOP', "const SHOP = { market: 'Traditional market', street: 'Shopping street', dutyfree: 'Duty-free shop' };"),
    (49, '<span class="ic">🌙</span>', '<span class="ic">Night</span><div><b>Walking back at night: about <span class="num">${r.min}</span> min${md ? \'\' : \' on the brighter route\'}</b> (about ${km(r.dist_m)})`'),
    (50, '`<small>${r.dark_n', "`<small>${r.dark_n ? `This route still has <span class=\"num\">${r.dark_n}</span> darker stretch(es), about ${km(r.dark_m)} in total` : 'No dark stretches on this route'}`"),
    (51, '`${r.short_dark_m', "`${r.short_dark_m > r.dark_m ? `. The shortest way has about ${km(r.short_dark_m)} of dark road, so we suggest this one` : ''}. “Dark” means fewer than 5 street lights within 200 m, based on public street-light data (lights installed by resorts and other facilities are not in the data). For reference only.</small></div></div>`;"),
    (52, 'no_start', "no_start: 'Enter where you are staying or starting, or tap “My location”.', start_not_found: 'We could not find that place. Try another name, the Korean name or an address.',"),
    (53, 'out_of_jeju', "out_of_jeju: 'That place is outside Jeju. Enter a place on Jeju Island.', nothing_near: 'Nothing suitable was found nearby. Pick more options or choose “Full day”.',"),
    (54, 'no_want', "no_want: 'Pick at least one thing to do.', error: 'Something went wrong while planning. Please try again shortly.' };"),
    (55, '    // 清真', "    // Halal and Food share the one meal slot, so only one can be on\n"
         "    if (on && b.dataset.w === 'halal') $('wants').querySelector('[data-w=food]').setAttribute('aria-pressed', 'false');\n"
         "    if (on && b.dataset.w === 'food') $('wants').querySelector('[data-w=halal]').setAttribute('aria-pressed', 'false');\n"),
    (56, "msg('error', '这个浏览器", "msg('error', 'This browser cannot get your location. Please type a place.')"),
    (57, "msg('loading', '正在获取", "msg('loading', 'Getting your location…')"),
    (58, "$('start').value", "$('start').value = 'My location'; msg();"),
    (59, "msg('error', '无法获取", "msg('error', 'Could not get your location. Allow location access or type a place.')"),
    (60, 'prefer:', "prefer: $('prefer').checked ? '1' : '0', lang: 'en' });"),
    (61, 'const big', "const big = n => n >= 1000000 ? (n / 1000000).toFixed(1).replace(/\\.0$/, '') + 'M' : n >= 1000 ? Math.round(n / 1000) + 'k' : won(n);"),
    (62, "    let t = '';", "    let t = '';\n"
         "    if (s.popular_with === 'foreign') t += '<span class=\"tag pop\">Popular with international visitors</span>';\n"
         "    const f = s.fdong;\n"
         "    if (f && f.top) t += `<span class=\"tag\" title=\"No. ${f.rank} of ${f.of} neighbourhoods by international visitors\">Area with many international visitors</span>`;\n"
         "    return t;\n"),
    (63, '`<p class="sub">${s.adm.year}', '`<p class="sub">${s.adm.year} admissions: <span class="num">${big(s.adm.total)}</span>, international visitors <b class="num">${Math.round(s.adm.foreign_pct)}%</b></p>`;'),
    (64, '\'<p class="note">已优先推荐', '\'<p class="note">Sights popular with international visitors were put first (you can turn this off above).</p>\''),
    (65, '`“外国游客常去”', '`“Popular with international visitors” = the top ${d.aud_basis.sight_top} sights by international admissions in ${d.aud_basis.sight_year} (Jeju Province admission statistics, ${d.aud_basis.sights} ticketed sights). “Area with many international visitors” = the top ${d.aud_basis.dong_top} of ${d.aud_basis.dongs} neighbourhoods by international visitors (mobile-phone data, monthly average ${esc(d.aud_basis.months[0])} to ${esc(d.aud_basis.months[1])}; small-area figures for international visitors are less precise). Free places such as beaches and markets have no admission count.`,'),
    (66, '`“外国游客”包括', '`There is no public data on which individual shops visitors from each country go to, so we only tell places apart at the level of sights and neighbourhoods.`,'),
    (67, "msg('loading', '正在安排", "msg('loading', 'Planning your route… (a few seconds)')"),
    (68, '{ quiet:', "{ quiet: ['quiet', 'Fewer tourists here'], normal: ['', 'Average crowds'], busy: ['busy', 'Busy tourist area'] }"),
    (69, 'title="游客数', 'title="No. ${c.rank} of ${c.of} neighbourhoods by visitors"'),
    (70, 'const head', 'const head = s.name_en ? esc(s.name_en) : street ? esc(KIND[s.kind]) : `<span class="ko">${esc(s.name)}</span>`;'),
    (71, 'if (s.name_zh || street)', 'if (s.name_en || street) h += `<div class="kname ko">${esc(s.name)}</div>`;'),
    (72, 'h += \'<span class="tag ad">', 'h += \'<span class="tag ad">Partner (ad)</span>\';'),
    (73, 'esc(s.partner ?', "esc(s.partner ? (s.kind === 'cafe' ? 'Cafe' : 'Restaurant') : KIND[s.kind] || '')"),
    (74, '    if (s.menu_zh)', ''),
    (75, 'h += \'<span class="tag">清真', 'h += \'<span class="tag">Halal</span>\';'), (76, 'h += \'<span class="tag">夜景', 'h += \'<span class="tag">Night view</span>\';'),
    (77, 'if (s.partner && s.intro_zh)', 'if (s.partner && s.intro_en) h += `<p>${esc(s.intro_en)}</p>`;'),
    (78, 'if (s.partner && s.offer_zh)', 'if (s.partner && s.offer_en) h += `<p>Offer: ${esc(s.offer_en)}</p>`;'),
    (79, 'h += `<p>200', "h += `<p><b class=\"num\">${esc(s.count)}</b> ${s.kind === 'cafe' ? 'cafes' : 'restaurants'} within 200 m` + (s.kinds && s.kinds.length ? `: ${esc(s.kinds.join(', '))}` : '') + '</p>';"),
    (80, 'h += `<p class="sub">例如', "h += `<p class=\"sub\">e.g. <span class=\"ko\">${esc(s.examples.slice(0, 3).join(', '))}</span></p>`;"),
    (81, 'h += \'<p class="sub">不是按评分', 'h += \'<p class="sub">Chosen by how many places are clustered together, not by ratings. Pick one you like when you get there.</p>\';'),
    (82, 'h += \'<p class="sub">这是按店名', 'h += \'<p class="sub">Found by searching restaurant names. Please check halal certification with the restaurant.</p>\';'),
    (83, 'if (s.address)', KEEP),
    (84, '` data-pid=', '` data-pid="${esc(s.pid)}"` : \'\'}><button type="button" data-show="${i}">Show to driver</button>`\n       + `<a target'),
    (85, '>Kakao', '>Kakao Map</a>`'),
    (86, '`<a href="tel:', '`<a href="tel:${esc(s.phone)}">Call ${esc(s.phone)}</a>`'),
    (87, '<span class="ic">🚶</span>', '<span class="ic">Walk</span><div><b>About <span class="num">${l.min}</span> min on foot</b> (about ${km(l.dist_m)})`'),
    (88, '${(night ||', "${(night || l.night_return) ? 'See route (brighter streets first)' : 'See walking route'}"),
    (89, 'won(b.fare[0])', "won(b.fare[0]) + '~' + won(b.fare[1])) + ' KRW' : '';"),
    (90, '<span class="ic">🚌</span><div><b>', '<span class="ic">Bus</span><div><b>Bus <span class="num ko">${esc(b.no)}</span></b> · about <span class="num">${b.min}</span> min (incl. walking and waiting)`'),
    (91, '`<small><span class="ko">${esc(b.board)}', "`<small>Board at <span class=\"ko\">${esc(b.board)}</span>${b.board_en ? ' (' + esc(b.board_en) + ')' : ''} → get off at <span class=\"ko\">${esc(b.alight)}</span>${b.alight_en ? ' (' + esc(b.alight_en) + ')' : ''}</small>` + busHow() + '</div></div>';"),
    (92, '`<small>这班公交', '`<small>This bus is slow (walking takes about <span class="num">${b.walk_min}</span> min)</small>`'),
    (93, '<span class="ic">🚌</span><div>没有', '<span class="ic">Bus</span><div>No direct bus found<small>You may need to transfer. See the link below</small></div></div>'),
    (94, '<span class="ic">🚕</span>', '<span class="ic">Taxi</span><div><b>Taxi about <span class="num">${won(t.low)}~${won(t.high)}</span> KRW</b>`'),
    (95, '(t.min ?', "(t.min ? ` · about <span class=\"num\">${t.min}</span> min` : '') + ` (about ${km(l.dist_m)})`"),
    (96, "'<small>已计入", "'<small>Includes the 20% late-night surcharge (23:00–04:00)</small>'"),
    (97, '>查看公交', '>See bus route and stops (Korean map)</a>'),
    (98, 'function carHTML', KEEP),
    (99, '(d.aud_basis.f_taxi_pct', "(d.aud_basis.f_taxi_pct ? `In the 2025 Jeju visitor survey, international visitors mainly got around by taxi (${d.aud_basis.f_taxi_pct}%) and bus (${d.aud_basis.f_bus_pct}%), so each leg shows both.` : ''),"),
    (100, '`从 <b>', '`From <b><span class="ko">${esc(d.start.name)}</span></b> and back · <b class="num">${n}</b> place${n === 1 ? \'\' : \'s\'} · about <b class="num">${km(d.total_m)}</b> in total`'),
    (101, '🌙 现在是晚上', 'It is night now (${esc(d.time)}). Walking links suggest streets with more street lights first.'),
    (102, '`<p class="note">附近没有', "`<p class=\"note\">Not enough found nearby: ${esc(d.missing.map(k => KIND[k] || k).join(', '))}.</p>`"),
    (103, '\'<p class="note">已优先选择', '\'<p class="note">Areas with fewer tourists were chosen first.</p>\''),
    (104, '<div class="n">🏨</div>', '<div class="n">Start</div>'),
    (105, '<h3 class="ko">', KEEP),
    (106, '<h3>回到', '<h3>Back to where you started</h3>'),
    (107, '`如果乘车路段', "`If you take a taxi for every ride: about <b class=\"num\">${won(rides.reduce((a, l) => a + l.taxi.low, 0))}~${won(rides.reduce((a, l) => a + l.taxi.high, 0))}</b> KRW per car` : 'You can walk the whole route.';"),
    (108, '`<br>全部坐公交', "`<br>If you take the bus for every ride: about <b class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</b> KRW per person`"),
    (109, '`<br><span class="num">${rides.length}', "`<br><span class=\"num\">${busLegs.length}</span> of the <span class=\"num\">${rides.length}</span> rides can be done by bus (about <span class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</span> KRW per person). The rest need a transfer or a taxi`"),
    (110, '`公交票价', '`Bus fares: trunk and branch lines 1,150 KRW (transport card), express 2,000~3,000 KRW, airport limousine 600 4,500~5,500 KRW (as of ${esc(fb.bus_asof)}).`'),
    (111, '`出租车费用', '`Taxi fares are estimates: base ${won(fb.taxi_base)} KRW (${fb.taxi_base_m / 1000} km), then ${fb.taxi_step_won} KRW per ${fb.taxi_step_m} m (as of ${esc(fb.taxi_asof)}). It costs more in traffic. The meter is what counts.`'),
    (112, "'“游客多", "'“Busy / fewer tourists” comes from monthly average visitors per neighbourhood (Jeju Tourism Big Data Platform, mobile-phone data). It is not live crowd information.'"),
    (113, "'“合作", "'“Partner (ad)” marks a shop that partners with this service. It is shown separately below the route, is never placed in the recommended route, and does not affect route safety scores.'"),
    (114, "'地点和路线", "'Places and routes are looked up fresh each time. Your location and searches are not saved.'"),
    (115, "'路线、时间", "'Routes, times, fares and safety information are calculated from public data for reference only and do not guarantee safety. Check conditions on site. In an emergency call 112 (police) or 119 (ambulance, fire).'"),
    (116, "mode: 'trip'", "mode: 'trip', lang: 'en',"),
    (117, "$('fbDone')", "$('fbDone').textContent = 'Thank you for your feedback!';"),
    (118, 'strokeColor', SAME),
    (119, 'pin(d.start', "pin(d.start, 'S', 'home');"),
    (120, "'<small><b>", "'<small><b>Most of this route is dark. No brighter route was found nearby.</b></small>'"),
    (121, "`<small>${esc(FAC", "`<small>Near ${esc(FAC[r.facility] || r.facility)}: lights installed by the facility itself are not in the public street-light data, so it may be brighter than calculated.</small>`"),
    (122, "const FAC = {", "const FAC = { '탑동광장': 'Tapdong Plaza', '제주종합경기장': 'Jeju Stadium', '제주월드컵경기장': 'Jeju World Cup Stadium', '제주국제공항': 'Jeju International Airport', '제주항': 'Jeju Port' };"),
    (123, "'<div class=\"adhead\">", "'<div class=\"adhead\"><span class=\"tag ad\">Partner (ad)</span><span>This is an ad. It is not part of the route above.</span></div>'"),
    (124, '<span class="adDist">', '<span class="adDist">About ${km(ad.dist_m)} from your start</span>'),
    (125, ">${'Kakao'}", ">Open in Kakao Map</a>`"),
    (126, '      <label for="my">', '      <label for="my">Places you want to visit (optional)</label>\n      <input type="text" id="my" maxlength="200" placeholder="e.g. Seongsan Ilchulbong, Seopjikoji" enterkeyhint="go">\n      <label class="check" style="margin-top:6px"><input type="checkbox" id="keep"> Keep the order I typed</label>\n      <p class="hint">Separate with commas, up to 5. If you fill this in, the route uses only these places and shows restaurants and cafes near each one. Leave it empty and we will pick places for you.</p>\n'),
    (127, '<input type="checkbox" id="kfood"', '<input type="checkbox" id="kfood" checked> Korean restaurants only</label>'),
    (128, '  const T = {', '  const T = {\n    nameKey: \'name_en\', showBtn: \'Show to driver\', mapBtn: \'Open in Kakao Map\', sep: \', \',\n    myKind: \'My place\',\n    nearFood: \'Restaurants nearby\', nearKfood: \'Korean restaurants nearby\', nearCafe: \'Cafes nearby\',\n    nearCount: (r, n) => `about ${n} within ${km(r)}`,\n    kfoodCount: (checked, k) => `${k} Korean among the ${checked} nearest restaurants`,\n    nearNone: \'None found nearby.\', kfoodNone: \'No Korean restaurant among the nearest ones.\',\n    nearHow: \'Listed by distance, not by rating. No ads in this list.\',\n    dist: m => `about ${km(m)}`,\n    walk: \'Brighter walk\',\n    paren: s => ` (${s})`,\n    xferTitle: (a, b) => `Bus ${a} → Bus ${b} (1 transfer)`,\n    xferMin: m => `about ${m} min (incl. walking, waiting and the transfer)`,\n    xferLeg: (no, from, to) => `Bus ${no}: board at ${from} → get off at ${to}`,\n    xferWalk: m => `Walk about ${m} m to change buses`,\n    trTitle: (nos, n) => `Bus ${nos}` + (n ? ` (${n} transfer${n > 1 ? \'s\' : \'\'})` : \'\'),\n    trMin: m => `about ${m} min`,\n    trFare: w => `${w} KRW`,\n    trBus: (no, from, to, n, m) => `Bus ${no}: ${from} → ${to} (${n} stop${n > 1 ? \'s\' : \'\'}, about ${m} min)`,\n    trWalk: (m, min) => `walk about ${m} m (about ${min} min)`,\n    trSlow: w => `This bus route is slow (walking takes about ${w} min)`,\n    trFoot: n => `incl. about ${n} min on foot`,\n    trSrc: \'From Kakao Map transit directions. Actual times may differ.\', trOpen: \'Open in Kakao Map\',\n    skip: (name, why) => `${name} (${why})`,\n    why: { not_found: \'not found\', out_of_jeju: \'outside Jeju\', island: \'needs a ferry\', at_start: \'same as your start\', same: \'same as another place\', too_many: \'up to 5 places\' },\n    noteSkipped: \'Not included in the route: \',\n    noteReorder: \'Reordered for the shortest trip. Tick "Keep the order I typed" to keep your own order.\',\n    noteMy: \'This route uses only the places you entered. No extra sights were added.\',\n    noteFar: \'This route is long and may be too much for one day. Consider grouping nearby places on the same day.\',\n    noteKfoodFallback: \'No street with a cluster of Korean restaurants was found nearby, so this recommends where restaurants of any kind cluster.\',\n    koreanStreet: \'Only Korean restaurants were counted here (Kakao categories "Korean" and "Bunsik" snacks). Untick "Korean restaurants only" above to see all.\',\n    errMy: \'Could not plan a route with the places you entered. Try another name, the Korean name or an address.\',\n    fineNear: \'"Restaurants / cafes nearby" are shops within 500 m of that place (widened to 1, 2, then 3 km when fewer than 3 are found), listed by distance (Kakao place search), not by rating. "Korean" means restaurants in the Kakao categories "Korean" and "Bunsik" (gimbap, tteokbokki). "Brighter walk" opens the walking route from that place to the shop.\',\n  };\n'),
]

# 한국어 페이지에서는 통째로 뺀 부분(택시 기사에게 보여주기, 버스 타는 법)의 글자 — 영어 페이지에는 남기므로 따로 바꿈
MORE = [
    ('aria-label="给司机看"', 'aria-label="Show to driver"', 1),
    ('<div class="to">请把这个画面给司机看</div>', '<div class="to">Please show this screen to the driver</div>', 1),
    ('id="showClose">关闭</button>', 'id="showClose">Close</button>', 1),
    ("  // 给司机看: 한국어 이름·주소를 크게\n", "  // Show to driver: Korean name and address in large type\n", 1),
    ("<summary>第一次在济州坐公交？</summary>", "<summary>First time on a Jeju bus?</summary>", 1),
    ("'<li>上车：从前门上车，刷交通卡（T-money，便利店可以买和充值）。也可以用支付宝或微信支付扫车内贴的二维码付车费。</li>'",
     "'<li>Getting on: board at the front door and tap a transport card (T-money, sold and topped up at convenience stores). Alipay and WeChat Pay users can also pay by scanning the QR code posted inside the bus.</li>'", 1),
    ("'<li>下车：快到站时按车内的下车铃，从后门下车。刷交通卡的话，下车时再刷一次，换乘可以优惠。</li>'",
     "'<li>Getting off: press the stop bell before your stop and leave by the rear door. If you paid by transport card, tap again when you get off to get the transfer discount.</li>'", 1),
    ("'<li>站名：上面同时写了韩文和中文站名。不确定时，把韩文站名给司机看。</li>'",
     "'<li>Stop names: both the Korean and English names are shown above. If unsure, show the Korean name to the driver.</li>'", 1),
    ("'<li>付款方式可能有变化，请以车内的标示为准。</li></ul></details>';", "'<li>Payment options can change. Follow the signs inside the bus.</li></ul></details>';", 1),
]


def build(src):
    assert len(EN) == len(KO.R), f"한국어 목록은 {len(KO.R)}줄인데 영어 목록은 {len(EN)}줄이에요 (build_trip_ko.R 를 고쳤으면 여기도 같은 자리에 고쳐 주세요)"
    R = []
    for (i, head, new), (old, ko_new, n) in zip(EN, KO.R):
        assert EN[i][0] == i and old.startswith(head), f"{i}번째 줄이 서로 달라요: 한국어 목록은 {old[:40]!r}, 영어 목록은 {head!r}"
        R.append((old, ko_new if new is SAME else (old if new is KEEP else new), n))
    return KO.apply(src, R + MORE, [], {"中文"})


if __name__ == "__main__":
    with open(os.path.join(ROOT, "pages", "zh.html"), encoding="utf-8") as f:
        src = f.read()
    out = build(src)          # 먼저 다 만들고 나서 씀 (만들다 멈추면 저장돼 있던 페이지가 빈 파일이 되던 것을 막음)
    with open(os.path.join(ROOT, "pages", "en.html"), "w", encoding="utf-8") as f:
        f.write(out)
    print("pages/en.html 을 다시 만들었어요.")
