/* matrix.js — 🧭 자산별 투자매력 매트릭스 + 지금 시장환경 (2026-12-12 신설)
   데이터: /api/db/matrix (scripts/fetch_matrix.py 매일 07:50 · FRED 10지표 + 채권 탭 FF선물·실질/기대인플레 분해 재사용)
   구성: ① 지금 환경(성장 G × 물가·금리 I 좌표 + 4환경 적합도) ② 매트릭스(현재 행 강조 + 최근 1M·3M 자산 실적)
         ③ 판정 근거 10지표 ④ 표는 실제로 맞았나(2013~ 동행·이후 3개월 실측) ⑤ 최근 60개월 환경 타임라인. 투자권유 아님. */
(function(){
'use strict';
const $=id=>document.getElementById(id);
const E=s=>String(s??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const pf=(v,d=1)=>v==null?'—':`<span class="${v>0?'up':(v<0?'dn':'')}">${v>0?'+':''}${v.toFixed(d)}%</span>`;
const TD='border:1px solid #e2e8f0;padding:6px 10px;', TH='border:1px solid #e2e8f0;padding:6px 10px;font-size:12px;';
const COL={rec:'#16a34a',dis:'#0ea5e9',ref:'#dc2626',rsk:'#7c3aed'}, ORD=['rec','dis','ref','rsk'];
const AS=[['stock','주식','#dbeafe'],['bond','채권','#dcfce7'],['gold','금','#fef3c7'],['usd','달러','#fce7f3']];
const tone=s=>s>0?['#dcfce7','#166534']:s<0?['#fee2e2','#991b1b']:['#f8fafc','#475569'];
let D=null,_init=false,M='kr';   // (2026-12-12) 한국판 추가 — 기본 한국, 버튼으로 미국 전환
const V=()=>(D&&D[M])||{};

function quad(){
  /* G(세로)·I(가로) 좌표 — 2D 캔버스 직접(전역 canvas 200px 규칙 회피용으로 SVG 사용) */
  const R=V().regime, W=300,H=230, cx=W/2, cy=H/2, sx=(W-60)/10, sy=(H-50)/10;
  const px=cx+R.I*sx, py=cy-R.G*sy;
  const tl=(V().timeline||[]).slice(-6).map(r=>[cx+r.I*sx, cy-r.G*sy]);
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:340px;height:auto;background:#fff;border:1px solid #e2e8f0;border-radius:8px">
    <rect x="${cx}" y="0" width="${W-cx}" height="${H}" fill="#fef2f2"/><rect x="0" y="0" width="${cx}" height="${cy}" fill="#f0f9ff"/><rect x="0" y="${cy}" width="${cx}" height="${H-cy}" fill="#f5f3ff"/>
    <rect x="${cx-sx*1.5}" y="0" width="${sx*3}" height="${cy-sy*1.5}" fill="#f0fdf4"/>
    <line x1="0" y1="${cy}" x2="${W}" y2="${cy}" stroke="#94a3b8" stroke-width=".8"/><line x1="${cx}" y1="0" x2="${cx}" y2="${H}" stroke="#94a3b8" stroke-width=".8"/>
    <text x="${cx}" y="13" text-anchor="middle" font-size="10.5" fill="#166534" font-weight="700">경기 회복</text>
    <text x="6" y="${cy-8}" font-size="10.5" fill="#0369a1" font-weight="700">물가 안정·금리 하락</text>
    <text x="${W-6}" y="${cy-8}" text-anchor="end" font-size="10.5" fill="#991b1b" font-weight="700">물가 재상승·고금리</text>
    <text x="${cx}" y="${H-6}" text-anchor="middle" font-size="10.5" fill="#6d28d9" font-weight="700">경기 침체·위험 회피</text>
    <text x="${W-4}" y="${cy+12}" text-anchor="end" font-size="9" fill="#64748b">물가·금리 ↑ →</text><text x="${cx+4}" y="24" font-size="9" fill="#64748b">↑ 성장·위험선호</text>
    ${tl.length>1?`<polyline points="${tl.map(p=>p.join(',')).join(' ')} ${px},${py}" fill="none" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 2"/>`:''}
    ${tl.map((p,i)=>`<circle cx="${p[0]}" cy="${p[1]}" r="${2+i*.3}" fill="#cbd5e1"/>`).join('')}
    <circle cx="${px}" cy="${py}" r="8" fill="${COL[R.k]}" stroke="#fff" stroke-width="2"/><text x="${px+11}" y="${py+4}" font-size="11" font-weight="800" fill="#0f172a">지금</text></svg>`;
}
function now(){
  const R=V().regime, f=R.fits||{}, mx=Math.max(...ORD.map(k=>f[k]),1.5), mn=Math.min(...ORD.map(k=>f[k]),-1);
  const bars=ORD.map(k=>{const w=Math.max(3,(f[k]-mn)/(mx-mn)*100); return `<div style="display:flex;align-items:center;gap:8px;margin:3px 0;font-size:12px"><div style="width:150px;${k===R.k?'font-weight:800':''}">${E(D.labels[k])}</div><div style="flex:1;background:#f1f5f9;border-radius:4px;height:14px"><div style="width:${w}%;height:14px;border-radius:4px;background:${COL[k]};opacity:${k===R.k?1:.45}"></div></div><div style="width:44px;text-align:right;font-variant-numeric:tabular-nums">${f[k]>0?'+':''}${f[k].toFixed(1)}</div></div>`;}).join('');
  const st=R.mixed?(R.carried?`혼조 — 4개 환경 적합도가 모두 낮아 뚜렷한 쪽이 없습니다. 직전 달까지 이어진 <b>${E(R.label)}</b>(${R.streak-1}개월)이 약해지는 중으로 표시합니다.`:`혼조 — <b>${E(R.label)}</b> 쪽이 가장 가깝지만 신호가 약합니다(적합도 1.5 미만). 2순위 ${E(D.labels[R.second])}.`)
    :`${R.streak>1?R.streak+'개월째 ':''}이 환경입니다. 2순위 ${E(D.labels[R.second])}.`;
  return `<div style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start">
    <div style="flex:1.3;min-width:300px">
      <div class="note">지금 시장환경 <span style="font-size:10.5px">${E(D.as_of)}</span></div>
      <div style="font-size:26px;font-weight:900;color:${COL[R.k]};line-height:1.2">${E(R.label)}${R.mixed?' <span style="font-size:14px;color:#ca8a04">· 혼조</span>':''}</div>
      <div style="font-size:12.5px;margin:4px 0 10px;line-height:1.5">${st}</div>
      ${R.warn?`<div style="font-size:12.5px;margin:-4px 0 10px;padding:6px 10px;background:#fffbeb;border:1px solid #fde68a;border-radius:6px;line-height:1.5">⚠ ${E(R.warn)}</div>`:''}
      <div style="display:flex;gap:10px;margin-bottom:8px;font-size:12.5px"><div style="border:1px solid #e2e8f0;border-radius:8px;padding:6px 12px;background:#fff">성장·위험선호 <b style="font-size:17px;color:${R.G>0?'#16a34a':R.G<0?'#dc2626':'#475569'}">${R.G>0?'+':''}${R.G}</b><span class="note"> /5</span></div><div style="border:1px solid #e2e8f0;border-radius:8px;padding:6px 12px;background:#fff">물가·금리 <b style="font-size:17px;color:${R.I>0?'#dc2626':R.I<0?'#0ea5e9':'#475569'}">${R.I>0?'+':''}${R.I}</b><span class="note"> /5</span></div></div>
      <div class="note" style="margin-bottom:2px">4개 환경 적합도</div>${bars}
      <div class="note" style="font-size:11px;margin-top:6px;line-height:1.5">적합도: 회복 = 성장 − 0.5×|물가| · 금리 하락 = −물가 + 0.3×성장(성장이 음수면 그대로 감점) · 고금리 = 물가 · 침체 = −성장. 기준금리가 인상 중이면 금리 하락 −1.5, 인하 중이면 고금리 −1.5. 가장 높은 환경을 고르고 1.5 미만이면 '혼조'.</div></div>
    <div style="flex:1;min-width:280px">${quad()}<div class="note" style="font-size:11px;margin-top:3px">회색 점 = 최근 6개월 월말 위치 → 지금</div></div></div>`;
}
function mtx(){
  const R=V().regime, N=V().now_ret||{};
  let h=`<table style="border-collapse:collapse;font-size:13px;background:#fff;width:100%"><thead><tr><th style="${TH}background:#e7e5e4">시장 환경</th>${AS.map(([k,n,c])=>`<th style="${TH}background:${c}">${n}</th>`).join('')}</tr></thead><tbody>${
    ORD.map(k=>{const on=k===R.k; return `<tr style="${on?'outline:3px solid '+COL[k]+';outline-offset:-2px':''}"><td style="${TD}background:#fafaf9;font-weight:${on?800:500};white-space:nowrap">${on?'<span style="color:'+COL[k]+'">▶ 지금</span> ':''}${E(D.labels[k])}</td>${AS.map(([a])=>{const [t,s]=D.matrix[k][a]; const [bg,fg]=tone(s); return `<td style="${TD}text-align:center;background:${on?bg:'#fff'};color:${on?fg:'#334155'};font-weight:${on?700:400}">${E(t)}</td>`;}).join('')}</tr>`;}).join('')}
    <tr><td style="${TD}background:#f8fafc;font-size:11.5px;color:#475569">실제 최근 1개월 / 3개월</td>${AS.map(([a])=>`<td style="${TD}text-align:center;font-size:12px;background:#f8fafc">${N[a]?pf(N[a].m1)+' / '+pf(N[a].m3):'—'}</td>`).join('')}</tr></tbody></table>`;
  const g=V().gold_sub;
  if(g) h+=`<div style="margin-top:6px;font-size:12px;padding:6px 10px;background:#fffbeb;border-radius:6px"><b>금 — '실질금리에 따라 상이'의 지금 값:</b> ${E(g.txt)} <span class="note">(美10Y 3M ${g.us10>0?'+':''}${g.us10}%p = 실질 ${g.real>0?'+':''}${g.real} + 기대인플레 ${g.bei>0?'+':''}${g.bei} · 📜 채권 ⓪ 패널)</span></div>`;
  const an=V().assets||{}; h+=`<div class="note" style="margin-top:5px">${AS.map(([k,n])=>n+'='+E(an[k]||'')).join(' · ')}. 표의 유리/부담은 방향 성향이지 보장이 아닙니다 — 아래 실측 참고.</div>`;
  return h;
}
function feats(){
  const F=V().feats||[]; const sec=(ax,t)=>{const L=F.filter(f=>f.axis===ax); const sum=L.reduce((a,b)=>a+b.s,0);
    return `<div style="flex:1;min-width:320px"><div style="font-weight:700;font-size:12.5px;margin-bottom:4px">${t} <span style="color:${sum>0?(ax==='G'?'#16a34a':'#dc2626'):sum<0?(ax==='G'?'#dc2626':'#0ea5e9'):'#475569'}">${sum>0?'+':''}${sum}</span></div>
      <table style="border-collapse:collapse;font-size:12px;background:#fff;width:100%"><tbody>${L.map(f=>`<tr><td style="${TD}">${E(f.name)}<div class="note" style="font-size:10.5px">${E(f.rule)}</div></td><td style="${TD}text-align:right;white-space:nowrap;font-weight:700">${E(f.val)}</td><td style="${TD}text-align:center;width:44px;font-weight:800;color:${f.s>0?(ax==='G'?'#16a34a':'#dc2626'):f.s<0?(ax==='G'?'#dc2626':'#0ea5e9'):'#94a3b8'}">${f.s>0?'+1':f.s<0?'−1':'0'}</td></tr>`).join('')}</tbody></table></div>`;};
  return `<div style="display:flex;gap:12px;flex-wrap:wrap">${sec('G','성장·위험선호 축')}${sec('I','물가·금리 축')}</div>
    <div class="note" style="margin-top:5px;line-height:1.5">${M==='us'?'전부 FRED 일·주·월 자료. CPI·고용은 발표 시차(45일·35일)만큼 지난 값만 씁니다. 기준금리 항목만 오늘은 FF선물 반영분(📜 채권 탭)을 더합니다 — 과거 소급에는 선물이 없어 6개월 변화만 사용.':'전부 한국은행 ECOS. 월 자료는 공표 가능일 기준으로만 씁니다(수출 익월 1일 · 물가 익월 초 · 선행지수 약 2개월 뒤). 기준금리 항목만 오늘은 국고 3년−기준금리 선반영 폭을 더합니다 — 과거 소급에는 6개월 변화만 사용.'}</div>`;
}
function backtest(){
  const B=V().backtest||{}, base=V().base||{};
  const tbl=(pre,title,sub)=>`<div style="flex:1;min-width:340px"><div style="font-weight:700;font-size:12.5px;margin-bottom:4px">${title} <span class="note" style="font-weight:400">${sub}</span></div>
    <table style="border-collapse:collapse;font-size:12px;background:#fff;width:100%"><thead><tr><th style="${TH}background:#f8fafc">환경 (개월)</th>${AS.map(([k,n])=>`<th style="${TH}background:#f8fafc">${n}</th>`).join('')}</tr></thead><tbody>${
      ORD.map(k=>{const o=B[k]||{}; return `<tr><td style="${TD}white-space:nowrap"><b style="color:${COL[k]}">■</b> ${E(D.labels[k])} <span class="note">${o.n||0}</span></td>${AS.map(([a])=>{const v=o[pre+a], bs=base[pre+a], exp=D.matrix[k][a][1]; if(!v) return `<td style="${TD}text-align:center">—</td>`;
        const ok=exp===0?null:(exp>0?v.avg>bs.avg:v.avg<bs.avg);
        return `<td style="${TD}text-align:center" title="표: ${E(D.matrix[k][a][0])} · 전체 평균 ${bs.avg}%">${pf(v.avg)} <span class="note" style="font-size:10.5px">${v.hit}%</span> ${ok==null?'':ok?'<span style="color:#16a34a" title="표와 같은 방향(전체 평균 대비)">✓</span>':'<span style="color:#dc2626" title="표와 반대(전체 평균 대비)">✗</span>'}</td>`;}).join('')}</tr>`;}).join('')}
      <tr><td style="${TD}background:#f8fafc">전체 평균</td>${AS.map(([a])=>`<td style="${TD}text-align:center;background:#f8fafc">${base[pre+a]?pf(base[pre+a].avg)+` <span class="note" style="font-size:10.5px">${base[pre+a].hit}%</span>`:'—'}</td>`).join('')}</tr></tbody></table></div>`;
  return `<div style="display:flex;gap:12px;flex-wrap:wrap">${tbl('c_','그 환경이었던 3개월','표의 직접 검증')}${tbl('','판정 뒤 3개월','판정을 보고 사도 통했나')}</div>
    <div class="note" style="margin-top:5px;line-height:1.6">${E(V().bt_from||'')}부터 월말 ${V().bt_n||0}개월에 같은 규칙을 소급. 숫자 = 3개월 평균 수익률, 작은 숫자 = 오른 비율, ✓✗ = 표의 유리/부담이 전체 평균 대비 맞았는지(보통·상이는 표시 없음). ${E(V().note||'')} ${((V().backtest||{}).rsk||{}).n<12?'침체는 표본이 몇 달뿐이라 참고만 하세요.':''}</div>`;
}
function timeline(){
  const T=V().timeline||[];
  return `<div style="display:flex;gap:1px;align-items:flex-end;height:46px">${T.map(r=>`<div title="${E(r.d)} · ${E(D.labels[r.k])}${r.mix?' (혼조)':''} · 성장 ${r.G} · 물가 ${r.I}" style="flex:1;height:${r.mix?22:40}px;background:${COL[r.k]};opacity:${r.mix?.45:1};border-radius:2px 2px 0 0"></div>`).join('')}</div>
    <div style="display:flex;justify-content:space-between;font-size:10.5px;color:#64748b"><span>${E(T[0]?.d||'')}</span><span>${E(T[Math.floor(T.length/2)]?.d||'')}</span><span>${E(T[T.length-1]?.d||'')}</span></div>
    <div style="font-size:11.5px;margin-top:4px">${ORD.map(k=>`<span style="color:${COL[k]};font-weight:700">■</span> ${E(D.labels[k])} <span class="note">${(V().backtest[k]||{}).share||0}%</span>`).join(' · ')} <span class="note">· 낮고 흐린 막대 = 혼조(신호 약함) · 괄호 %는 2013년 이후 전체 비중</span></div>`;
}
function render(){
  $('mx_asof').textContent='기준 '+(D.as_of||'')+' · 서버 매일 07:50 자동';
  const sw=$('mx_sw'); if(sw){ sw.innerHTML=[['kr','🇰🇷 한국'],['us','🇺🇸 미국']].map(([k,t])=>{const r=(D[k]||{}).regime; return `<button data-m="${k}" style="border:2px solid ${M===k?'#0f766e':'#d0d7de'};background:${M===k?'#0f766e':'#fff'};color:${M===k?'#fff':'#333'};border-radius:8px;padding:6px 14px;font-size:13px;font-weight:700;cursor:pointer">${t}${r?` <span style="font-weight:400;font-size:11.5px;opacity:.9">· ${E(r.label)}${r.mixed?'(혼조)':''}</span>`:''}</button>`;}).join('');
    sw.querySelectorAll('button').forEach(b=>b.onclick=()=>{M=b.dataset.m; render();}); }
  if(!D[M]){ M=D.kr?'kr':'us'; }
  $('mx_now').innerHTML=now(); $('mx_tbl').innerHTML=mtx(); $('mx_feat').innerHTML=feats(); $('mx_bt').innerHTML=backtest(); $('mx_tl').innerHTML=timeline();
}
function init(){ if(_init) return; _init=true;
  fetch('/api/db/matrix',{cache:'no-cache'}).then(r=>{if(!r.ok) throw new Error('HTTP '+r.status); return r.json();})
    .then(d=>{D=d; try{render();}catch(err){$('mx_now').innerHTML=`<div style="color:#b91c1c;font-weight:700">렌더 오류: ${E(err&&err.message||err)}</div>`; throw err;}})
    .catch(e=>{ if(!D) $('mx_now').innerHTML=`<div class="note">matrix 로딩 실패: ${E(e.message||e)}</div>`; });
}
const tb=document.querySelector('.tab[data-pane="p_mx"]'); if(tb) tb.addEventListener('click',init);
})();
