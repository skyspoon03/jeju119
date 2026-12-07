# -*- coding: utf-8 -*-
"""[2026-11-27] 한국어 '하루 코스' 페이지(pages/trip.html)를 중국어 페이지(pages/zh.html)에서 만든다.

왜 이렇게 하나: 두 페이지는 계산(/api/trip)과 화면 뼈대가 같고 글자만 다르다. 파일을 손으로 두 벌 고치면
한쪽만 고치고 잊기 쉬워서, 중국어 페이지를 고친 뒤 이 스크립트를 돌려 한국어 페이지를 다시 만든다.
(tests/test_tourist.py 가 '다시 만든 것과 저장된 trip.html 이 같은지' 확인한다)

쓰는 법:  python tools/build_trip_ko.py
한국어 페이지에서 다른 점: 글자, 새 지도 화면과 같은 색(검정 단추·파란 길), 택시 기사에게 보여주기·할랄·중국어 메뉴 표시는 뺌.
바꿀 글자를 zh.html 에서 못 찾으면(중국어 페이지가 바뀌었으면) 어디가 안 맞는지 알려 주고 멈춘다.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

R = [  # (중국어 페이지에 있는 글자, 한국어 페이지에 넣을 글자, 나오는 횟수)
    # ── 머리 ──
    ('<html lang="zh-CN">', '<html lang="ko">', 1),
    ('<title>安心济州 · 今天去哪儿</title>', '<title>안심제주 · 오늘 어디 갈까</title>', 1),
    ('content="输入住宿地点，为您安排附近的景点、美食和咖啡店，并告诉您步行、公交和出租车的大概费用。"',
     'content="숙소를 적으면 근처 볼거리·맛집 거리·카페 거리를 이어서 하루 코스를 짜 주고, 걷기·버스·택시 대략 요금을 알려 드려요."', 1),
    ("<!-- [2026-11-23] 중국어권 관광객용 '하루 동선' 페이지. 기존 지도(/map)와 따로 둔 새 페이지이고, 계산은 /api/trip 이 함 -->\n<style>",
     "<!-- [2026-11-27] 한국어 '하루 코스' 페이지. pages/zh.html 에서 tools/build_trip_ko.py 로 만든 파일 — 여기를 직접 고치지 말고 zh.html 이나 그 스크립트를 고친 뒤 다시 만들 것 -->\n"
     '<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css">\n<style>', 1),
    # ── 색·글꼴: 새 지도 화면(index.html)과 같게 ──
    ('--ink: #23292E; --sub: #5B646B; --faint: #8A9399; --line: #E3E6E4; --bg: #F6F7F5; --paper: #FFFFFF;',
     '--ink: #191F28; --sub: #4E5968; --faint: #8B95A1; --line: #E5E8EB; --bg: #F2F4F6; --paper: #FFFFFF;', 1),
    ('--sea: #0E6E7E; --sea-deep: #0A5562; --sea-soft: #E3F1F2;', '--sea: #2272EB; --sea-deep: #1B5BC0; --sea-soft: #E8F1FE;', 1),
    ('--lamp: #EE7A1A; --lamp-soft: #FBE3C9; --night: #2B3440;', '--lamp: #EE7A1A; --lamp-soft: #FBE3C9; --night: #333D4B;', 1),
    ("body { font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', 'Pretendard', -apple-system, sans-serif;",
     "body { font-family: 'Pretendard', -apple-system, 'Malgun Gothic', sans-serif;", 1),
    ('.chip[aria-pressed=true] { background: var(--sea); border-color: var(--sea); color: #fff; font-weight: 700; }',
     '.chip[aria-pressed=true] { background: var(--ink); border-color: var(--ink); color: #fff; font-weight: 700; }', 1),
    ('.go { width: 100%; height: 52px; margin-top: 18px; border: 0; border-radius: 12px; background: var(--sea);',
     '.go { width: 100%; height: 52px; margin-top: 18px; border: 0; border-radius: 999px; background: var(--ink);', 1),
    ('.pin.home { background: var(--lamp); }', '.pin.home { background: var(--ink); }', 1),
    ('.stop.home .n { background: var(--lamp); font-size: 16px; }', '.stop.home .n { background: var(--ink); font-size: 12px; }', 1),
    ('.leg .ic { flex: none; width: 22px; text-align: center; }',
     '.leg .ic { flex: none; width: 30px; font-size: 12px; font-weight: 700; color: var(--sub); }', 1),
    ('.fb button[aria-pressed=true] { background: var(--sea); color: #fff; border-color: var(--sea); }',
     '.fb button[aria-pressed=true] { background: var(--ink); color: #fff; border-color: var(--ink); }', 1),
    ('<circle cx="16" cy="16" r="15" fill="#0E6E7E"/>', '<circle cx="16" cy="16" r="15" fill="#191F28"/>', 1),
    ('<circle cx="16" cy="9" r="2.6" fill="#F5B544"/>', '<circle cx="16" cy="9" r="2.6" fill="#FFC83D"/>', 1),
    # ── 위쪽·입력 칸 ──
    ('<div><b role="heading" aria-level="1">安心济州</b><span>今天去哪儿 · 住宿附近的一日路线</span></div>', '<div><b role="heading" aria-level="1">안심제주</b><span>오늘 어디 갈까 · 숙소 근처 하루 코스</span></div>', 1),
    ('<a href="/map?lang=zh">地图找路</a>', '<a href="/map">지도에서 길찾기</a>', 1),
    ('<label for="start">住宿或出发地点</label>', '<label for="start">숙소나 출발하는 곳</label>', 1),
    ('placeholder="酒店名称、地址或景点（可输入韩文、英文）"', 'placeholder="호텔 이름, 주소, 관광지"', 1),
    ('id="here">📍 我的位置</button>', 'id="here">내 위치</button>', 1),
    ('aria-label="常用出发地"', 'aria-label="자주 쓰는 출발지"', 1),
    ('data-q="济州市厅">济州市厅<', 'data-q="제주시청">제주시청<', 1),
    ('data-q="东门市场">东门市场<', 'data-q="동문시장">동문시장<', 1),
    ('data-q="莲洞">莲洞<', 'data-q="연동">연동<', 1),
    ('data-q="老衡洞">老衡洞<', 'data-q="노형동">노형동<', 1),
    ('data-q="济州机场">济州机场<', 'data-q="제주공항">제주공항<', 1),
    ('<span class="lab">想做什么（可多选）</span>', '<span class="lab">하고 싶은 것 (여러 개 고를 수 있어요)</span>', 1),
    ('aria-label="想做什么"', 'aria-label="하고 싶은 것"', 1),
    ('aria-pressed="true">🏞 景点</button>', 'aria-pressed="true">볼거리</button>', 1),
    ('aria-pressed="false">🌊 海边</button>', 'aria-pressed="false">바다</button>', 1),
    ('aria-pressed="true">🍚 美食</button>', 'aria-pressed="true">맛집 거리</button>', 1),
    ('aria-pressed="true">☕ 咖啡店</button>', 'aria-pressed="true">카페 거리</button>', 1),
    ('aria-pressed="false">🛍 购物</button>', 'aria-pressed="false">쇼핑</button>', 1),
    ('        <button type="button" class="chip" data-w="halal" aria-pressed="false">🥗 清真餐厅</button>\n', '', 1),
    ('<span class="lab">时间</span>', '<span class="lab">시간</span>', 1),
    ('role="group" aria-label="时间"', 'role="group" aria-label="시간"', 1),
    ('半天<small>3 个地方</small>', '반나절<small>3곳</small>', 1),
    ('一天<small>5 个地方</small>', '하루<small>5곳</small>', 1),
    ('<input type="checkbox" id="quiet"> 尽量避开游客多的地方</label>', '<input type="checkbox" id="quiet"> 관광객이 많은 동네는 되도록 피하기</label>', 1),
    ('<input type="checkbox" id="prefer" checked> 优先推荐外国游客常去的地方</label>', '<input type="checkbox" id="prefer" checked> 내국인 관광객이 많이 찾는 곳 먼저</label>', 1),
    ('type="submit">生成路线</button>', 'type="submit">코스 짜기</button>', 1),
    ('<p class="hint">不需要注册。您的位置只用于这一次计算，不会保存。 <a href="/trip">한국어</a> · <a href="/en">English</a></p>',
     '<p class="hint">가입하지 않아도 돼요. 내 위치는 이번 계산에만 쓰고 저장하지 않아요. <a href="/zh">中文</a> · <a href="/en">English</a></p>', 1),
    ('<span>这条路线怎么样？</span>', '<span>이 코스 어땠나요?</span>', 1),
    ('aria-pressed="false">👍 不错</button>', 'aria-pressed="false">좋아요</button>', 1),
    ('aria-pressed="false">👎 不太好</button>', 'aria-pressed="false">별로예요</button>', 1),
    # ── 계산 부르기·알림 ──
    ("m >= 1000 ? (m / 1000).toFixed(1) + ' 公里' : Math.round(m / 10) * 10 + ' 米'", "m >= 1000 ? (m / 1000).toFixed(1) + 'km' : Math.round(m / 10) * 10 + 'm'", 1),
    ("const KIND = { sight: '景点', sea: '海边', food: '美食街', cafe: '咖啡街', halal: '清真餐厅', shop: '购物' };",
     "const KIND = { sight: '볼거리', sea: '바다', food: '맛집 거리', cafe: '카페 거리', halal: '할랄 식당', shop: '쇼핑' };", 1),
    ("const SHOP = { market: '传统市场', street: '商业街', dutyfree: '免税店' };", "const SHOP = { market: '전통시장', street: '상점가', dutyfree: '면세점' };", 1),
    # 돌아가는 밝은 길
    ('<span class="ic">🌙</span><div><b>晚上走回住处：${md ? \'\' : \'走亮的路\'}约 <span class="num">${r.min}</span> 分钟</b>（约 ${km(r.dist_m)}）`',
     '<span class="ic">밤</span><div><b>밤에 걸어서 돌아올 때: ${md ? \'\' : \'밝은 길로 \'}약 <span class="num">${r.min}</span>분</b> (약 ${km(r.dist_m)})`', 1),
    ("`<small>${r.dark_n ? `这条路上还有 <span class=\"num\">${r.dark_n}</span> 段较暗（共约 ${km(r.dark_m)}）` : '这条路上没有较暗的路段'}`",
     "`<small>${r.dark_n ? `이 길에도 어두운 구간이 <span class=\"num\">${r.dark_n}</span>곳 있어요 (모두 약 ${km(r.dark_m)})` : '이 길에는 어두운 구간이 없어요'}`", 1),
    ("`${r.short_dark_m > r.dark_m ? `；最短的路有约 ${km(r.short_dark_m)} 较暗，所以推荐这条` : ''}。“较暗”指 200 米内路灯少于 5 盏，按公开的路灯数据计算（度假区等设施自己装的灯不在数据里），仅供参考。</small></div></div>`;",
     "`${r.short_dark_m > r.dark_m ? `. 가장 짧은 길은 약 ${km(r.short_dark_m)}가 어두워서 이 길을 추천해요` : ''}. ‘어두운 구간’은 200m 안에 가로등이 5개보다 적은 곳이고, 공공 가로등 자료로 계산한 참고 정보예요 (리조트·시설이 따로 단 조명은 자료에 없어요).</small></div></div>`;", 1),
    ("no_start: '请输入住宿或出发地点，或点“我的位置”。', start_not_found: '没有找到这个地点。请换一个名称，或输入韩文名称、地址。',",
     "no_start: '숙소나 출발하는 곳을 적거나 ‘내 위치’를 눌러 주세요.', start_not_found: '그 장소를 찾지 못했어요. 다른 이름이나 주소로 적어 보세요.',", 1),
    ("out_of_jeju: '这个地点不在济州。请输入济州岛内的地点。', nothing_near: '附近没有找到合适的地方。请多选几项，或选择“一天”。',",
     "out_of_jeju: '제주 밖의 장소예요. 제주 안의 장소를 적어 주세요.', nothing_near: '근처에서 알맞은 곳을 찾지 못했어요. 하고 싶은 것을 더 고르거나 ‘하루’를 골라 보세요.',", 1),
    ("no_want: '请至少选择一项想做的事。', error: '计算路线时出了问题，请稍后再试。' };",
     "no_want: '하고 싶은 것을 하나 이상 골라 주세요.', error: '코스를 짜다가 문제가 생겼어요. 잠시 뒤에 다시 해 주세요.' };", 1),
    ("    // 清真餐厅과 美食는 식사 자리 하나를 두고 겹치므로 하나만\n"
     "    if (on && b.dataset.w === 'halal') $('wants').querySelector('[data-w=food]').setAttribute('aria-pressed', 'false');\n"
     "    if (on && b.dataset.w === 'food') $('wants').querySelector('[data-w=halal]').setAttribute('aria-pressed', 'false');\n", '', 1),
    ("msg('error', '这个浏览器不能获取位置，请直接输入地点。')", "msg('error', '이 브라우저에서는 위치를 알 수 없어요. 장소를 직접 적어 주세요.')", 1),
    ("msg('loading', '正在获取我的位置…')", "msg('loading', '내 위치를 찾고 있어요…')", 1),
    ("$('start').value = '我的位置'; msg();", "$('start').value = '내 위치'; msg();", 1),
    ("msg('error', '无法获取位置。请允许位置权限，或直接输入地点。')", "msg('error', '위치를 알 수 없었어요. 위치 권한을 허용하거나 장소를 직접 적어 주세요.')", 1),
    ("prefer: $('prefer').checked ? '1' : '0' });", "prefer: $('prefer').checked ? '1' : '0', lang: 'ko' });", 1),
    ("const big = n => n >= 10000 ? (n / 10000).toFixed(1).replace(/\\.0$/, '') + ' 万' : won(n);", "const big = n => n >= 10000 ? Math.round(n / 10000) + '만' : won(n);", 1),
    # ── 누가 많이 가는 곳인가: 한국어 페이지는 내국인 기준 ──
    ("""    let t = '';
    if (s.popular_with === 'foreign') t += '<span class="tag pop">外国游客常去</span>';
    const f = s.fdong;
    if (f && f.china_card_rank) t += `<span class="tag pop" title="2024年第1~3季度，中国发行的信用卡在济州消费第 ${f.china_card_rank} 多的街区（新韩卡数据）">中国游客刷卡消费第 ${f.china_card_rank} 位的街区</span>`;
    else if (f && f.top) t += `<span class="tag" title="外国游客数第 ${f.rank} 位（共 ${f.of} 个街区）">外国游客多的街区</span>`;
    return t;
""", """    return s.popular_with === 'domestic' ? '<span class="tag pop">내국인이 많이 찾는 곳</span>' : '';
""", 1),
    ('`<p class="sub">${s.adm.year} 年入场 <span class="num">${big(s.adm.total)}</span> 人次，其中外国游客 <b class="num">${Math.round(s.adm.foreign_pct)}%</b></p>`;',
     '`<p class="sub">${s.adm.year}년 입장객 <span class="num">${big(s.adm.total)}</span> 명 (외국인 <span class="num">${Math.round(s.adm.foreign_pct)}%</span>)</p>`;', 1),
    ("""'<p class="note">已优先推荐外国游客常去的景点（可在上面取消）。</p>'""", """'<p class="note">내국인 관광객이 많이 찾는 관광지를 먼저 골랐어요. (위에서 끌 수 있어요)</p>'""", 1),
    ('`“外国游客常去”是 ${d.aud_basis.sight_year} 年外国游客入场人数前 ${d.aud_basis.sight_top} 位的景点（济州特别自治道《主要观光地点入场客统计》，共 ${d.aud_basis.sights} 处）。“外国游客多的街区”是外国游客数前 ${d.aud_basis.dong_top} 位的街区（济州旅游大数据平台移动通信数据，${esc(d.aud_basis.months[0])}~${esc(d.aud_basis.months[1])} 月均，共 ${d.aud_basis.dongs} 个街区；小范围的外国游客数误差较大）。`,',
     '`‘내국인이 많이 찾는 곳’은 ${d.aud_basis.sight_year}년 내국인 입장객이 많은 순으로 ${d.aud_basis.sight_top}위 안에 든 관광지예요 (제주특별자치도 「주요관광지점 입장객 통계」, 입장객을 세는 관광지 ${d.aud_basis.sights}곳 중). 입장객을 세지 않는 곳(해변·오름·시장 등)은 이 표시가 없어요.`,', 1),
    ('`“外国游客”包括所有国家的游客，不只是中国游客（同一数据中，中国游客约占外国游客的 ${d.aud_basis.china_share_pct}%）。目前没有按国家区分每家店铺客人的公开数据，所以只区分到景点和街区。“中国游客刷卡消费”来自济州观光公社 2024 年第 1~3 季度的信用卡分析（新韩卡）。`,',
     '`가게 하나하나를 내국인·외국인으로 나눈 공개 자료는 없어서, 관광지와 동네 단위까지만 나눠서 추천해요. 중국어 페이지는 같은 방법으로 외국인 관광객이 많이 가는 곳을 먼저 추천해요.`,', 1),
    ("msg('loading', '正在安排路线…（大约需要几秒钟）')", "msg('loading', '코스를 짜고 있어요… (몇 초 걸려요)')", 1),
    # ── 들를 곳 ──
    ("{ quiet: ['quiet', '游客较少的街区'], normal: ['', '游客一般'], busy: ['busy', '游客多的街区'] }",
     "{ quiet: ['quiet', '관광객이 적은 동네'], normal: ['', '관광객 보통'], busy: ['busy', '관광객이 많은 동네'] }", 1),
    ('title="游客数第 ${c.rank} 位（共 ${c.of} 个街区）"', 'title="관광객 수 ${c.rank}위 (${c.of}개 동네 중)"', 1),
    ("const head = s.name_zh ? esc(s.name_zh) : street ? esc(KIND[s.kind]) : `<span class=\"ko\">${esc(s.name)}</span>`;",
     "const head = street ? esc(KIND[s.kind]) : esc(s.name);", 1),
    ("if (s.name_zh || street) h += `<div class=\"kname ko\">${esc(s.name)}</div>`;", "if (street) h += `<div class=\"kname\">${esc(s.name)}</div>`;", 1),
    ("h += '<span class=\"tag ad\">合作（广告）</span>';", "h += '<span class=\"tag ad\">광고 (제휴 가게)</span>';", 1),
    ("esc(s.partner ? (s.kind === 'cafe' ? '咖啡店' : '餐厅') : KIND[s.kind] || '')", "esc(s.partner ? (s.kind === 'cafe' ? '카페' : '음식점') : KIND[s.kind] || '')", 1),
    ("    if (s.menu_zh) h += '<span class=\"tag\">有中文菜单</span>';\n", '', 1),
    ("h += '<span class=\"tag\">清真</span>';", "h += '<span class=\"tag\">할랄</span>';", 1),
    ("h += '<span class=\"tag\">夜景</span>';", "h += '<span class=\"tag\">야경</span>';", 1),
    ("if (s.partner && s.intro_zh) h += `<p>${esc(s.intro_zh)}</p>`;", "if (s.partner && s.intro) h += `<p>${esc(s.intro)}</p>`;", 1),
    ("if (s.partner && s.offer_zh) h += `<p>🎁 ${esc(s.offer_zh)}</p>`;", "if (s.partner && s.offer) h += `<p>혜택: ${esc(s.offer)}</p>`;", 1),
    ("h += `<p>200 米内聚集了 <b class=\"num\">${esc(s.count)}</b> 家${s.kind === 'cafe' ? '咖啡店' : '餐厅'}` + (s.kinds && s.kinds.length ? `：${esc(s.kinds.join('、'))}` : '') + '</p>';",
     "h += `<p>200m 안에 ${s.kind === 'cafe' ? '카페가' : '음식점이'} <b class=\"num\">${esc(s.count)}</b>곳 모여 있어요` + (s.kinds && s.kinds.length ? ` (${esc(s.kinds.join(', '))})` : '') + '</p>';", 1),
    ("h += `<p class=\"sub\">例如：<span class=\"ko\">${esc(s.examples.slice(0, 3).join('、'))}</span></p>`;",
     "h += `<p class=\"sub\">예: ${esc(s.examples.slice(0, 3).join(', '))}</p>`;", 1),
    ("h += '<p class=\"sub\">不是按评分选的，而是按店铺聚集的程度选的。请到了以后自己挑一家。</p>';",
     "h += '<p class=\"sub\">별점으로 고른 게 아니라 가게가 모여 있는 정도로 골랐어요. 가서 마음에 드는 곳을 골라 보세요.</p>';", 1),
    ("h += '<p class=\"sub\">这是按店名搜索到的餐厅，是否有清真认证请向店家确认。</p>';",
     "h += '<p class=\"sub\">가게 이름으로 찾은 식당이에요. 할랄 인증 여부는 가게에 확인해 주세요.</p>';", 1),
    ("if (s.address) h += `<p class=\"sub ko\">${esc(s.address)}</p>`;", "if (s.address) h += `<p class=\"sub\">${esc(s.address)}</p>`;", 1),
    ("` data-pid=\"${esc(s.pid)}\"` : ''}><button type=\"button\" data-show=\"${i}\">🚕 给司机看</button>`\n       + `<a target", "` data-pid=\"${esc(s.pid)}\"` : ''}>`\n       + `<a target", 1),
    ('>Kakao 地图</a>`', '>카카오맵에서 보기</a>`', 1),
    ("`<a href=\"tel:${esc(s.phone)}\">📞 ${esc(s.phone)}</a>`", "`<a href=\"tel:${esc(s.phone)}\">전화 ${esc(s.phone)}</a>`", 1),
    # ── 가는 방법 ──
    ('<span class="ic">🚶</span><div><b>步行约 <span class="num">${l.min}</span> 分钟</b>（约 ${km(l.dist_m)}）`',
     '<span class="ic">걷기</span><div><b>걸어서 약 <span class="num">${l.min}</span>분</b> (약 ${km(l.dist_m)})`', 1),
    ("${(night || l.night_return) ? '看路线（夜间优先走亮的路）' : '看步行路线'}", "${(night || l.night_return) ? '밝은 길로 가는 길 보기' : '걷는 길 보기'}", 1),
    ("won(b.fare[0]) + '~' + won(b.fare[1])) + ' 韩元' : '';", "won(b.fare[0]) + '~' + won(b.fare[1])) + '원' : '';", 1),
    ('<span class="ic">🚌</span><div><b>公交 <span class="num ko">${esc(b.no)}</span> 路</b> · 约 <span class="num">${b.min}</span> 分钟（含步行和等车）`',
     '<span class="ic">버스</span><div><b><span class="num">${esc(b.no)}</span>번 버스</b> · 약 <span class="num">${b.min}</span>분 (걷기·기다리는 시간 포함)`', 1),
    ("`<small><span class=\"ko\">${esc(b.board)}</span>${b.board_zh ? '（' + esc(b.board_zh) + '）' : ''} 上车 → <span class=\"ko\">${esc(b.alight)}</span>${b.alight_zh ? '（' + esc(b.alight_zh) + '）' : ''} 下车</small>` + busHow() + '</div></div>';",
     "`<small>${esc(b.board)}에서 타서 ${esc(b.alight)}에서 내려요</small>` + busHow() + '</div></div>';", 1),
    ('`<small>这班公交比较慢（步行约 <span class="num">${b.walk_min}</span> 分钟）</small>`', '`<small>이 버스는 오래 걸려요 (걸어서 가면 약 <span class="num">${b.walk_min}</span>분)</small>`', 1),
    ('<span class="ic">🚌</span><div>没有找到不用换乘的公交<small>可能需要换乘，请点下面的链接查看</small></div></div>',
     '<span class="ic">버스</span><div>갈아타지 않고 가는 버스를 못 찾았어요<small>갈아타야 할 수 있어요. 아래 링크에서 확인해 보세요</small></div></div>', 1),
    ('<span class="ic">🚕</span><div><b>出租车 大约 <span class="num">${won(t.low)}~${won(t.high)}</span> 韩元</b>`',
     '<span class="ic">택시</span><div><b>택시 대략 <span class="num">${won(t.low)}~${won(t.high)}</span>원</b>`', 1),
    ("(t.min ? ` · 约 <span class=\"num\">${t.min}</span> 分钟` : '') + `（约 ${km(l.dist_m)}）`", "(t.min ? ` · 약 <span class=\"num\">${t.min}</span>분` : '') + ` (약 ${km(l.dist_m)})`", 1),
    ("'<small>已计入深夜加价 20%（23:00~04:00）</small>'", "'<small>심야 할증 20%를 넣은 금액이에요 (23:00~04:00)</small>'", 1),
    ('>查看公交路线和车站</a>', '>버스 노선과 정류장 보기</a>', 1),
    ("function carHTML(l) { return ''; }", "function carHTML(l) { return l.taxi && l.taxi.min ? `<div class=\"line\"><span class=\"ic\">차</span><div><b>차로 약 <span class=\"num\">${l.taxi.min}</span>분</b> (약 ${km(l.dist_m)})</div></div>` : ''; }", 1),
    ('(d.aud_basis.f_taxi_pct ? `2025 年的调查中，外国游客在济州主要乘坐出租车（${d.aud_basis.f_taxi_pct}%）和公交（${d.aud_basis.f_bus_pct}%），所以每段路都显示公交和出租车。` : \'\'),',
     '(d.aud_basis.rentcar_pct ? `내국인 관광객은 렌터카를 가장 많이 써서(2025년 실태조사 ${d.aud_basis.rentcar_pct}%), 차로 가는 시간을 먼저 보여 줘요. 주차할 곳은 따로 확인해 주세요.` : \'\'),', 1),
    # ── 결과 요약·안내문 ──
    ('`从 <b><span class="ko">${esc(d.start.name)}</span></b> 出发并返回 · <b class="num">${n}</b> 个地方 · 全程约 <b class="num">${km(d.total_m)}</b>`',
     '`<b>${esc(d.start.name)}</b>에서 출발해 돌아오는 코스 · <b class="num">${n}</b>곳 · 모두 약 <b class="num">${km(d.total_m)}</b>`', 1),
    ('🌙 现在是晚上（${esc(d.time)}）。步行路段的链接会优先推荐路灯多的路。', '지금은 밤이에요 (${esc(d.time)}). 걷는 구간 링크는 가로등이 많은 길을 먼저 추천해요.', 1),
    ("`<p class=\"note\">附近没有找到足够的：${esc(d.missing.map(k => KIND[k] || k).join('、'))}。</p>`", "`<p class=\"note\">근처에서 충분히 찾지 못했어요: ${esc(d.missing.map(k => KIND[k] || k).join(', '))}</p>`", 1),
    ("'<p class=\"note\">已优先选择游客较少的街区。</p>'", "'<p class=\"note\">관광객이 적은 동네를 먼저 골랐어요.</p>'", 1),
    ('<div class="n">🏨</div>', '<div class="n">출발</div>', 2),
    ('<h3 class="ko">${esc(d.start.name)}</h3>', '<h3>${esc(d.start.name)}</h3>', 1),
    ('<h3>回到出发地</h3>', '<h3>출발한 곳으로 돌아와요</h3>', 1),
    ("`如果乘车路段全部坐出租车：大约 <b class=\"num\">${won(rides.reduce((a, l) => a + l.taxi.low, 0))}~${won(rides.reduce((a, l) => a + l.taxi.high, 0))}</b> 韩元（一辆车）` : '全程都可以步行。';",
     "`차를 타는 구간을 모두 택시로 가면 대략 <b class=\"num\">${won(rides.reduce((a, l) => a + l.taxi.low, 0))}~${won(rides.reduce((a, l) => a + l.taxi.high, 0))}</b>원 (차 한 대)` : '모두 걸어서 갈 수 있어요.';", 1),
    ("`<br>全部坐公交：每人大约 <b class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</b> 韩元`", "`<br>모두 버스로 가면 한 사람에 대략 <b class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</b>원`", 1),
    ("`<br><span class=\"num\">${rides.length}</span> 段乘车路段中有 <span class=\"num\">${busLegs.length}</span> 段有公交（每人大约 <span class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</span> 韩元），其余路段需要换乘或坐出租车`",
     "`<br>차를 타는 <span class=\"num\">${rides.length}</span>구간 중 <span class=\"num\">${busLegs.length}</span>구간은 버스로 갈 수 있어요 (한 사람에 대략 <span class=\"num\">${bLo === bHi ? won(bLo) : won(bLo) + '~' + won(bHi)}</span>원). 나머지는 갈아타거나 택시를 타야 해요`", 1),
    ('`公交票价：干线·支线 1,150 韩元（刷交通卡），急行 2,000~3,000 韩元，机场大巴 600 路 4,500~5,500 韩元（${esc(fb.bus_asof)} 标准）。`',
     '`버스 요금: 간선·지선 1,150원(교통카드), 급행 2,000~3,000원, 공항리무진 600번 4,500~5,500원 (${esc(fb.bus_asof)} 기준).`', 1),
    ('`出租车费用是估算：起步价 ${won(fb.taxi_base)} 韩元（${fb.taxi_base_m / 1000} 公里），之后每 ${fb.taxi_step_m} 米 ${fb.taxi_step_won} 韩元（${esc(fb.taxi_asof)} 标准）。堵车时会更贵，请以计价器为准。`',
     '`택시 요금은 어림값이에요: 기본 ${won(fb.taxi_base)}원(${fb.taxi_base_m / 1000}km), 이후 ${fb.taxi_step_m}m마다 ${fb.taxi_step_won}원 (${esc(fb.taxi_asof)} 기준). 길이 막히면 더 나와요. 실제 요금은 미터기를 따라요.`', 1),
    ("'“游客多 / 较少”来自济州旅游大数据平台的街区月均游客数（移动通信数据），不是实时人流。'",
     "'‘관광객이 많은 / 적은 동네’는 제주관광빅데이터플랫폼의 동네별 월평균 관광객 수(이동통신 자료)로 나눈 것이고, 지금 사람이 많은지를 보여 주는 것은 아니에요.'", 1),
    ("'“合作（广告）”是与本服务合作的店铺，单独显示在路线下面，不会放进推荐路线，也不影响路线的安全评分。'", "'‘광고’는 안심제주와 제휴한 가게예요. 코스 아래에 따로 보여 주고, 추천 코스에는 넣지 않아요. 길의 안전 점수에도 영향을 주지 않아요.'", 1),
    ("'地点和路线是每次即时查询的，本服务不保存您的位置和查询内容。'", "'장소와 길은 그때그때 찾아요. 내 위치와 찾은 내용은 저장하지 않아요.'", 1),
    ("'路线、时间、票价和安全信息根据公开数据计算，仅供参考，不保证实际安全。请以现场情况为准；紧急情况请拨打 112（警察）或 119（急救·消防）。'",
     "'길·시간·요금·안전 정보는 공공데이터로 계산한 참고 정보이며 실제 안전을 보장하지 않아요. 현장 상황을 먼저 봐 주세요. 급할 때는 112(경찰), 119(구급·소방)에 전화하세요.'", 1),
    # ── 평가·지도 ──
    ("mode: 'trip', lang: 'zh',", "mode: 'trip', lang: 'ko',", 1),
    ("$('fbDone').textContent = '谢谢您的评价！';", "$('fbDone').textContent = '평가해 주셔서 고마워요!';", 1),
    ("strokeColor: l.mode === 'walk' ? '#0E6E7E' : (real ? '#4E5968' : '#8A9399')", "strokeColor: l.mode === 'walk' ? '#2272EB' : (real ? '#4E5968' : '#8B95A1')", 1),      # [2026-12-07] 실제 길(real)은 진한 회색 실선
    ("pin(d.start, '住', 'home');", "pin(d.start, '출', 'home');", 1),
    # [2026-11-28] 돌아가는 길의 절반 넘게 어두울 때 (더 밝은 길이 없었음)
    ("'<small><b>这条路大部分较暗，附近没有找到更亮的路。</b></small>'", "'<small><b>이 길은 절반 넘게 어두워요. 주변에서 더 밝은 길을 찾지 못했어요.</b></small>'", 1),
    # [2026-11-28] 시설(공항·항구·경기장·광장) 옆의 어두운 구간
    ("`<small>${esc(FAC[r.facility] || r.facility)}附近：设施自己装的灯不在公开的路灯数据里，实际可能更亮。</small>`", "`<small>${esc(r.facility)} 근처예요. 시설이 따로 단 조명은 가로등 자료에 없어서 실제로는 더 밝을 수 있어요.</small>`", 1),
    ("const FAC = { '탑동광장': '塔洞广场', '제주종합경기장': '济州综合运动场', '제주월드컵경기장': '济州世界杯体育场', '제주국제공항': '济州国际机场', '제주항': '济州港' };", "const FAC = {};", 1),
    # [2026-11-28] 제휴 가게는 코스에 넣지 않고 코스 아래에 광고로 따로 보여 줌
    ("'<div class=\"adhead\"><span class=\"tag ad\">合作（广告）</span><span>这是广告，不在上面的路线里。</span></div>'", "'<div class=\"adhead\"><span class=\"tag ad\">광고 (제휴 가게)</span><span>광고예요. 위 코스에는 들어 있지 않아요.</span></div>'", 1),
    ('<span class="adDist">距出发地约 ${km(ad.dist_m)}</span>', '<span class="adDist">출발지에서 약 ${km(ad.dist_m)}</span>', 1),
    (">${'Kakao'} 地图</a>`", ">카카오맵에서 보기</a>`", 1),
    # [2026-11-30] 내가 갈 곳 직접 넣기 · 한식만 (넣는 칸, 체크 칸, 글자 묶음 T)
    ('      <label for="my">想去的地方（可以不填）</label>\n      <input type="text" id="my" maxlength="200" placeholder="例如：城山日出峰、涉地可支" enterkeyhint="go">\n      <label class="check" style="margin-top:6px"><input type="checkbox" id="keep"> 按我填写的顺序走</label>\n      <p class="hint">用逗号分开，最多 5 个。填了就只按这些地方安排路线，并显示每个地方附近的餐厅和咖啡店。不填就由我们推荐。</p>\n',
     '      <label for="my">내가 갈 곳 (안 적어도 돼요)</label>\n      <input type="text" id="my" maxlength="200" placeholder="예: 성산일출봉, 섭지코지" enterkeyhint="go">\n      <label class="check" style="margin-top:6px"><input type="checkbox" id="keep"> 적은 순서대로 가기</label>\n      <p class="hint">쉼표로 나눠 5곳까지 적을 수 있어요. 적으면 그곳들로만 코스를 짜고, 곳마다 근처 음식점·카페를 보여 드려요. 비워 두면 우리가 골라 드려요.</p>\n', 1),
    ('<input type="checkbox" id="kfood" checked> 餐厅只看韩餐（韩国菜）</label>', '<input type="checkbox" id="kfood"> 음식점은 한국 음식만 보기 (한식·분식)</label>', 1),
    ("  const T = {\n    nameKey: 'name_zh', showBtn: '🚕 给司机看', mapBtn: 'Kakao 地图', sep: '、',\n    myKind: '我填写的地方',\n    nearFood: '附近的餐厅', nearKfood: '附近的韩餐（韩国菜）', nearCafe: '附近的咖啡店',\n    nearCount: (r, n) => `${km(r)}内约 ${n} 家`,\n    kfoodCount: (checked, k) => `最近的 ${checked} 家餐厅里有 ${k} 家韩餐`,\n    nearNone: '附近没有找到。', kfoodNone: '附近的餐厅里没有找到韩餐。',\n    nearHow: '按距离近的顺序显示，不是按评分推荐，也不含广告。',\n    dist: m => `约 ${km(m)}`,\n    walk: '走亮的路',\n    paren: s => `（${s}）`,\n    xferTitle: (a, b) => `公交 ${a} 路 → ${b} 路（换乘 1 次）`,\n    xferMin: m => `约 ${m} 分钟（含步行、等车和换乘）`,\n    xferLeg: (no, from, to) => `${no} 路：${from} 上车 → ${to} 下车`,\n    xferWalk: m => `换乘时步行约 ${m} 米`,\n    trTitle: (nos, n) => `公交 ${nos}` + (n ? `（换乘 ${n} 次）` : ''),\n    trMin: m => `约 ${m} 分钟`,\n    trFare: w => `${w} 韩元`,\n    trBus: (no, from, to, n, m) => `${no} 路：${from} 上车 → ${to} 下车（${n} 站，约 ${m} 分钟）`,\n    trWalk: (m, min) => `步行约 ${m} 米（约 ${min} 分钟）`,\n    trSlow: w => `这条公交路线比较慢（步行约 ${w} 分钟）`,\n    trFoot: n => `其中步行约 ${n} 分钟`,\n    trSrc: '这是 Kakao 地图公交路线查询的结果，实际时间可能不同。', trOpen: '在 Kakao 地图中查看',\n    skip: (name, why) => `${name}（${why}）`,\n    why: { not_found: '没有找到', out_of_jeju: '不在济州', island: '需要坐船', at_start: '就是出发地', same: '和另一个地方是同一处', too_many: '最多 5 个' },\n    noteSkipped: '以下地方没有放进路线：',\n    noteReorder: '已按最省路的顺序重新排列。想按填写的顺序走，请勾选“按我填写的顺序走”。',\n    noteMy: '只按您填写的地方安排路线，没有另外添加景点。',\n    noteFar: '这条路线全程比较长，一天走完可能很赶。建议把近的地方分在同一天。',\n    noteKfoodFallback: '附近没有找到韩餐聚集的街，所以不分种类推荐了餐厅聚集的地方。',\n    koreanStreet: '这里只统计了韩餐（Kakao 分类为“韩食”或“粉食”的餐厅）。可在上面取消“只看韩餐”。',\n    errMy: '无法按您填写的地方安排路线。请换一个名称，或输入韩文名称、地址。',\n    fineNear: '“附近的餐厅 / 咖啡店”是该地点 500 米内（不到 3 家时依次扩大到 1、2、3 公里）的店铺，按距离近的顺序显示（Kakao 地点搜索），不是按评分推荐。“韩餐”指 Kakao 分类为“韩食”或“粉食”（紫菜包饭、炒年糕等小吃）的餐厅。点“走亮的路”可以查看从该地点到店铺的步行路线。',\n  };\n",
     '  const T = {\n    nameKey: \'\', showBtn: \'\', mapBtn: \'카카오맵에서 보기\', sep: \', \',\n    myKind: \'내가 넣은 곳\',\n    nearFood: \'근처 음식점\', nearKfood: \'근처 한국 음식점\', nearCafe: \'근처 카페\',\n    nearCount: (r, n) => `${km(r)} 안에 약 ${n}곳`,\n    kfoodCount: (checked, k) => `가까운 음식점 ${checked}곳 중 한식·분식 ${k}곳`,\n    nearNone: \'근처에서 찾지 못했어요.\', kfoodNone: \'가까운 음식점 중에 한식·분식집을 찾지 못했어요.\',\n    nearHow: \'별점으로 고른 게 아니라 가까운 순서예요. 광고는 넣지 않았어요.\',\n    dist: m => `약 ${km(m)}`,\n    walk: \'밝은 길\',\n    paren: s => ` (${s})`,\n    xferTitle: (a, b) => `${a}번 → ${b}번 버스 (한 번 갈아타기)`,\n    xferMin: m => `약 ${m}분 (걷기·기다리기·갈아타기 포함)`,\n    xferLeg: (no, from, to) => `${no}번: ${from}에서 타서 ${to}에서 내려요`,\n    xferWalk: m => `갈아탈 때 약 ${m}m 걸어요`,\n    trTitle: (nos, n) => `${nos}번 버스` + (n ? ` (갈아타기 ${n}번)` : \'\'),\n    trMin: m => `약 ${m}분`,\n    trFare: w => `${w}원`,\n    trBus: (no, from, to, n, m) => `${no}번: ${from}에서 타서 ${to}에서 내려요 (${n}정류장, 약 ${m}분)`,\n    trWalk: (m, min) => `걸어서 약 ${m}m (약 ${min}분)`,\n    trSlow: w => `이 버스 길은 오래 걸려요 (걸어가면 약 ${w}분)`,\n    trFoot: n => `이 가운데 걷기 약 ${n}분`,\n    trSrc: \'카카오맵 대중교통 길찾기 결과예요. 실제 시간은 달라질 수 있어요.\', trOpen: \'카카오맵에서 보기\',\n    skip: (name, why) => `${name}(${why})`,\n    why: { not_found: \'찾지 못함\', out_of_jeju: \'제주 밖\', island: \'배를 타야 하는 곳\', at_start: \'출발지와 같은 곳\', same: \'다른 곳과 같은 곳\', too_many: \'5곳까지만 넣을 수 있음\' },\n    noteSkipped: \'코스에 넣지 못한 곳: \',\n    noteReorder: "가장 덜 돌아가는 순서로 바꿨어요. 적은 순서대로 가려면 \'적은 순서대로 가기\'를 눌러 주세요.",\n    noteMy: \'적어 주신 곳만으로 코스를 짰어요. 볼거리를 따로 더 넣지 않았어요.\',\n    noteFar: \'다 돌면 길이 꽤 길어요. 하루에 다니기에는 빠듯할 수 있어요. 가까운 곳끼리 묶어서 날을 나눠 보세요.\',\n    noteKfoodFallback: \'근처에 한국 음식점이 모인 거리를 찾지 못해, 종류를 가리지 않고 음식점이 모인 곳을 추천했어요.\',\n    koreanStreet: "한국 음식점만 세었어요 (카카오 분류가 \'한식\'·\'분식\'인 곳).",\n    errMy: \'적어 주신 곳으로 코스를 짜지 못했어요. 다른 이름이나 주소로 적어 주세요.\',\n    fineNear: "\'근처 음식점·카페\'는 그곳에서 500m 안(3곳도 안 되면 1km, 2km, 3km로 넓혀서)의 가게를 가까운 순서로 보여 줘요 (카카오 장소 검색). 별점으로 추천하는 게 아니에요. \'한국 음식\'은 카카오 분류가 \'한식\'·\'분식\'인 음식점이에요. \'밝은 길\'를 누르면 그곳에서 가게까지 걷는 길을 볼 수 있어요.",\n  };\n', 1),
]

# 택시 기사에게 보여주는 창(중국어 이용자용)은 한국어 페이지에서 통째로 뺌
CUTS = [
    (r"    return '<details class=\"how\">.*?</details>';\n", "    return '';\n"),                 # 버스 타는 법(외국인용)
    (r"\n  #show \{.*?\n  #show button \{[^\n]*\n", "\n"),                                             # 창 모양(CSS)
    (r'<div id="show" role="dialog".*?</div>\n</div>\n\n', ""),                                        # 창(HTML)
    (r"    const b = e\.target\.closest\('\[data-show\]'\); if \(!b \|\| !last\) return;\n.*?\n  \}\);\n"
     r"  \$\('showClose'\)[^\n]*\n  \$\('show'\)[^\n]*\n  document\.addEventListener\('keydown'[^\n]*\n", "  });\n"),   # 창 여닫기(JS)
    (r"  // 给司机看: 한국어 이름·주소를 크게\n", ""),
]


def apply(src, R, CUTS, keep):
    """zh.html 에 (찾을 글자 → 바꿀 글자) 목록과 뺄 부분을 적용. keep = 남아도 되는 중국어 글자"""
    out = src
    for old, new, n in R:
        got = out.count(old)
        if got != n:
            raise SystemExit(f"zh.html 에서 이 글자가 {n}번 나와야 하는데 {got}번 나와요 (중국어 페이지가 바뀌었으면 이 스크립트도 고쳐 주세요):\n  {old[:120]}")
        out = out.replace(old, new)
    for pat, new in CUTS:
        out, k = re.subn(pat, new, out, count=1, flags=re.S)
        if k != 1:
            raise SystemExit(f"zh.html 에서 뺄 부분을 못 찾았어요: {pat[:80]}")
    left = sorted(set(re.findall("[\u4e00-\u9fff]+", out)) - set(keep))
    if left:
        raise SystemExit("바꾼 페이지에 중국어 글자가 남았어요: " + ", ".join(left[:20]))
    return out


def build(src):
    return apply(src, R, CUTS, {"中文"})


if __name__ == "__main__":
    with open(os.path.join(ROOT, "pages", "zh.html"), encoding="utf-8") as f:
        src = f.read()
    out = build(src)          # 먼저 다 만들고 나서 씀 (만들다 멈추면 저장돼 있던 페이지가 빈 파일이 되던 것을 막음)
    with open(os.path.join(ROOT, "pages", "trip.html"), "w", encoding="utf-8") as f:
        f.write(out)
    print("pages/trip.html 을 다시 만들었어요.")
