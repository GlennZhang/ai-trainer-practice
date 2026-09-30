/* ---------- 模拟考试（官方卷 / 随机卷） ---------- */
const examState = { id: null, paper: null, cur: 0, timer: null, remaining: 0 };

function fmtHMS(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return (h ? h + ':' : '') + String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
}

async function examHome() {
  stopTimer();
  examState.id = null;
  const list = await (await fetch('/api/exam/list')).json();
  const ongoing = list.filter(x => x.status !== 'submitted');
  const done = list.filter(x => x.status === 'submitted').reverse();
  $('#main').innerHTML = `
    <div class="card"><h2>📝 模拟考试</h2>
      <p style="font-size:13.5px;line-height:1.9;margin:8px 0 14px">
        按认定方案考核项目表组卷：<b>业务分析</b>抽 1 题（25分/30min）、<b>数据处理规范制定</b>（15分）、<b>算法测试</b>（20分）、<b>智能系统监控和优化</b>（15分）、<b>人机交互流程设计</b>（20分）各 1 题、<b>培训与指导</b>抽 1 题（5分）。合计 6 题 / 120 分钟 / 100 分，<b>60 分合格</b>。<br>
        ⏱ 整卷计时，可随时「暂停退出」，下次从这里续考；考试中不显示参考答案与评分细则，交卷后解锁。
      </p>
      <div class="actions">
        <button class="primary" onclick="startExam('official')">📋 官方模拟卷（第6部分 6 题）</button>
        <button class="success" onclick="startExam('random')">🎲 随机抽题模拟卷（认定方案）</button>
      </div>
    </div>
    ${ongoing.length ? `<div class="card"><h2>⏸ 进行中的考试</h2>
      ${ongoing.map(x => `<div style="display:flex;align-items:center;gap:12px;padding:8px 0;border-bottom:1px solid var(--line)">
        <span class="qid" style="font-family:var(--font-mono);color:var(--blue)">${esc(x.mode_name)}</span>
        <span style="font-size:12.5px;color:#6b7c8f">${esc(x.created_at)} · ${x.status === 'paused' ? '已暂停' : '进行中'}${x.remaining_seconds != null ? ' · 剩余 ' + fmtHMS(x.remaining_seconds) : ''}</span>
        <button class="mini" style="margin-left:auto" onclick="openExam('${x.id}')">▶ 继续</button>
      </div>`).join('')}
    </div>` : ''}
    ${done.length ? `<div class="card"><h2>📜 历史成绩单</h2>
      <table class="blanks"><tr><th>时间</th><th>试卷</th><th>得分</th><th>结果</th><th></th></tr>
      ${done.map(x => `<tr><td>${esc(x.created_at)}</td><td>${esc(x.mode_name)}</td>
        <td><b>${x.result_summary.total_earned}</b> / ${x.result_summary.total_points}</td>
        <td>${x.result_summary.passed ? '<span class="ok">✓ 合格</span>' : '<span class="no">✗ 未合格</span>'}</td>
        <td><button class="mini" onclick="openExamResult('${x.id}')">查看</button></td></tr>`).join('')}
      </table>
    </div>` : ''}`;
  document.querySelectorAll('.qitem').forEach(el => el.classList.remove('active'));
}

async function startExam(mode) {
  if (!confirm(mode === 'official' ? '开始官方模拟卷？共 6 题，120 分钟整卷计时。' : '开始随机抽题模拟卷？将随机组卷，120 分钟整卷计时。')) return;
  const r = await (await fetch('/api/exam/start', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode})
  })).json();
  if (r.detail) { alert(r.detail); return; }
  openExam(r.exam_id);
}

function stopTimer() { if (examState.timer) { clearInterval(examState.timer); examState.timer = null; } }

async function openExam(id) {
  const r = await (await fetch(`/api/exam/${id}`)).json();
  if (r.detail) { openExamResult(id); return; }  // 已交卷 → 成绩单
  if (r.status === 'paused') {
    const rr = await (await fetch(`/api/exam/${id}/resume`, { method: 'POST' })).json();
    if (rr.detail) { alert(rr.detail); return; }
    r.status = rr.status;
    r.remaining_seconds = rr.remaining_seconds;
  }
  examState.id = id; examState.paper = r; examState.cur = 0;
  renderExam();
}

function renderExam() {
  const p = examState.paper;
  stopTimer();
  examState.remaining = p.remaining_seconds;
  const low = examState.remaining < 600;
  $('#main').innerHTML = `
    <div class="card" style="position:sticky;top:60px;z-index:5;background:${low ? '#fff4f4' : 'var(--card)'}">
      <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">
        <b style="font-size:15px">📝 ${esc(p.mode_name)}</b>
        <span id="exam-clock" style="font-family:var(--font-mono);font-size:20px;font-weight:700;color:${low ? 'var(--red)' : 'var(--blue-dark)'}">⏱ ${fmtHMS(examState.remaining)}</span>
        <span class="hint" style="margin:0">整卷计时 · 到 0 自动交卷</span>
        <span style="margin-left:auto;display:flex;gap:8px">
          <button onclick="examSave(true)">💾 保存</button>
          <button onclick="pauseExam()">⏸ 暂停退出</button>
          <button class="danger" onclick="submitExam()">📤 交卷</button>
        </span>
      </div>
      <div style="display:flex;gap:6px;margin-top:10px;flex-wrap:wrap">
        ${p.questions.map((q, i) => `<button class="mini" id="tab-${i}" onclick="switchQ(${i})"
          style="${i === examState.cur ? 'background:var(--blue);color:#fff' : ''}">
          ${q.qid} · ${q.points}分 <span style="opacity:.7">(${q.minutes}min)</span></button>`).join('')}
      </div>
    </div>
    <div id="exam-qarea"></div>`;
  examState.timer = setInterval(tick, 1000);
  switchQ(examState.cur, false);
}

function tick() {
  examState.remaining -= 1;
  const el = $('#exam-clock');
  if (el) el.textContent = '⏱ ' + fmtHMS(examState.remaining);
  if (examState.remaining <= 0) { stopTimer(); alert('考试时间到，自动交卷。'); submitExam(true); }
}

function switchQ(i, autosave = true) {
  if (autosave) examSave(false);
  examState.cur = i;
  document.querySelectorAll('[id^=tab-]').forEach((b, j) => {
    b.style.background = j === i ? 'var(--blue)' : '';
    b.style.color = j === i ? '#fff' : '';
  });
  const q = examState.paper.questions[i];
  const isCode = q.type === 'code', isOutline = q.type === 'outline';
  const files = (q.files || []).length
    ? `<div class="files">📁 ${q.files.map(f => `<a href="/api/material/${q.qid}/${encodeURIComponent(f)}" download>${esc(f)}</a>`).join('')}</div>` : '';
  $('#exam-qarea').innerHTML = `
    <div class="card">
      <h2><span style="font-family:var(--font-mono)">${q.qid}</span> ${esc(q.title)}
        <span class="tag">${esc(q.unit_name)} · 配分 ${q.points} 分 · 参考 ${q.minutes}min</span></h2>
      ${files}
    </div>
    <div class="card collapsible">
      <h2 class="head">📄 试题单</h2>
      <div class="body md">${mdToHtml(q.question_md)}</div>
    </div>
    <div class="card" id="exam-answer-area"></div>`;
  document.querySelectorAll('.collapsible .head').forEach(h => h.onclick = () => h.parentElement.classList.toggle('closed'));
  const area = $('#exam-answer-area');
  if (isCode) {
    const cells = q.answer && q.answer.cells ? q.answer.cells : (q.cells || []);
    area.innerHTML = cells.map((src, j) => `
      <div class="cellbox">
        <div class="label"><span>In [${j + 1}]</span><span>
          <button class="mini" onclick="examRunCell(${j})" id="exrunbtn-${j}" title="从头执行到本格并显示输出">▶ 运行</button>
          <span class="kbd-hint">Tab 缩进 · 运行验证后请截图/导出，交卷时统一评分</span></span></div>
        <textarea id="excell-${j}" spellcheck="false">${esc(src)}</textarea>
        <div class="cellout" id="exout-${j}"></div>
      </div>`).join('') + `
      <h2 style="font-size:14px;margin:14px 0 6px">✍️ 文字作答区（本题答题卷内容，如规范/报告）</h2>
      <textarea id="extext" style="width:100%;min-height:160px;padding:12px;border:1px solid var(--line);border-radius:6px;font-size:14px;line-height:1.8;" placeholder="若本题要求提交 docx 答题卷，在此填写其文字内容…">${esc((q.answer && q.answer.text_answer) || '')}</textarea>`;
    cells.forEach((_, j) => {
      const ta = $(`#excell-${j}`);
      ta.addEventListener('keydown', e => {
        if (e.key === 'Tab') { e.preventDefault(); const s = ta.selectionStart;
          ta.value = ta.value.slice(0, s) + '    ' + ta.value.slice(ta.selectionEnd);
          ta.selectionStart = ta.selectionEnd = s + 4; }
      });
      ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 20, 600) + 'px';
      ta.oninput = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 20, 600) + 'px'; };
    });
  } else if (isOutline) {
    const fills = (q.answer && q.answer.outline_fills) || [];
    const paras = q.outline.paragraphs;
    const heads = new Set(paras.map((pp, i2) => (pp[0].startsWith('学习目标') || /^\d+[.、]/.test(pp[0])) && pp[1] < 0 ? i2 : -1).filter(i2 => i2 >= 0));
    area.innerHTML = `<div class="outline-doc">${paras.map(([text, bi], i2) => {
      if (bi < 0) return `<div class="${heads.has(i2) ? 'ol-head' : 'ol-line'}">${esc(text)}</div>`;
      const parts = text.split(/_{4,}/);
      const n = Math.max(1, parts.length - 1);
      let html = parts[0];
      for (let k = 0; k < n; k++)
        html += `<input id="exfill-${bi + k}" placeholder="填写…" value="${esc(fills[bi + k] || '')}">` + (parts[k + 1] || '');
      return `<div class="ol-goal">${html}</div>`;
    }).join('')}</div>`;
  } else {
    area.innerHTML = `<textarea id="extext" placeholder="在此输入你的答案（设计流程 / 分析报告等）…">${esc((q.answer && q.answer.text_answer) || '')}</textarea>`;
  }
  window.scrollTo(0, 0);
}

function collectCurrentAnswer() {
  const q = examState.paper.questions[examState.cur];
  if (q.type === 'code') {
    const cells = [];
    let j = 0;
    while ($(`#excell-${j}`) !== null) { cells.push($(`#excell-${j}`).value); j++; }
    return { cells, text_answer: $(`#extext`).value };
  }
  if (q.type === 'outline') {
    const out = [];
    for (const [text, bi] of q.outline.paragraphs) {
      if (bi < 0) continue;
      const n = Math.max(1, text.split(/_{4,}/).length - 1);
      for (let k = 0; k < n; k++) out.push($(`#exfill-${bi + k}`).value);
    }
    return { outline_fills: out };
  }
  return { text_answer: $(`#extext`).value };
}

/* 考中运行代码（与练习模式同款无状态执行；只显示输出，不判分） */
async function examRunCell(i) {
  const btn = $(`#exrunbtn-${i}`);
  btn.disabled = true; btn.textContent = '⏳';
  const qid = examState.paper.questions[examState.cur].qid;
  try {
    const r = await (await fetch(`/api/questions/${qid}/run-cell`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ cells: collectCurrentAnswer().cells, upto: i })
    })).json();
    if (r.detail) { alert(r.detail); return; }
    // 清空所有输出区，将执行结果集中显示在所点单元格下方
    document.querySelectorAll('.cellout').forEach(el => { el.style.display = 'none'; el.textContent = ''; });
    const out = $(`#exout-${i}`);
    const parts = (r.cell_reports || []).map((c, j) => {
      let t = '';
      if (c.stdout) t += c.stdout;
      if (c.has_image) t += (t ? '\n' : '') + '[图像输出]';
      if (c.error) t += (t ? '\n' : '') + `❌ ${c.error}`;
      return t ? `── In [${j+1}] ──\n${t}` : '';
    }).filter(Boolean);
    const hasErr = (r.cell_reports || []).some(c => c.error);
    if (parts.length) {
      out.style.display = 'block';
      out.classList.toggle('err', hasErr);
      out.textContent = parts.join('\n');
      out.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  } catch (e) { alert('运行失败: ' + e); }
  finally { btn.disabled = false; btn.textContent = '▶ 运行'; }
}

async function examSave(showMsg) {
  if (!examState.id) return;
  const q = examState.paper.questions[examState.cur];
  const body = { answers: { [q.qid]: collectCurrentAnswer() } };
  const r = await (await fetch(`/api/exam/${examState.id}/save`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  })).json();
  if (r.detail) { alert(r.detail); return; }
  examState.paper.questions[examState.cur].answer = Object.assign(
    {}, examState.paper.questions[examState.cur].answer || {}, collectCurrentAnswer());
  if (showMsg) alert('已保存，可暂停退出后下次续考。');
}

async function pauseExam() {
  await examSave(false);
  const r = await (await fetch(`/api/exam/${examState.id}/pause`, { method: 'POST' })).json();
  if (r.detail) { alert(r.detail); return; }
  stopTimer(); examState.id = null;
  alert(`已暂停，剩余 ${fmtHMS(r.remaining_seconds)}。可随时从「模拟考试」继续。`);
  examHome();
}

async function submitExam(auto = false) {
  if (!auto) {
    await examSave(false);
    const unanswered = examState.paper.questions.filter(q => {
      const a = q.answer || {};
      return !a.cells && !a.text_answer && !a.outline_fills;
    }).length;
    if (!confirm(`确定交卷？${unanswered ? `还有 ${unanswered} 题未作答。` : ''}交卷后立即评分（代码题需执行，可能等待数分钟）。`)) return;
  }
  stopTimer();
  $('#main').innerHTML = `<div class="empty"><h2>⏳ 评分中…</h2><p>代码题正在沙箱执行，请勿关闭页面</p></div>`;
  const r = await (await fetch(`/api/exam/${examState.id}/submit`, { method: 'POST' })).json();
  if (r.detail) { alert(r.detail); return; }
  examState.id = null;
  renderResult(r.result);  // submit 返回 {exam_id, status, result}
}

async function openExamResult(id) {
  const r = await (await fetch(`/api/exam/${id}/result`)).json();
  if (r.detail) { alert(r.detail); return; }
  renderResult(r);
}

function renderResult(r) {
  examState.result = r;
  const rows = r.questions.map((g, i) => `
    <tr>
      <td><span style="font-family:var(--font-mono)">${g.qid}</span> ${esc(g.title)}</td>
      <td>${g.earned} / ${g.points}</td>
      <td>${esc(g.unit_name)}</td>
      <td>${g.method === 'rate-fallback' ? '<span style="color:#c47f00">折算计分</span>' : esc(g.method)}${g.pending ? ' · <span style="color:#c47f00">待评分</span>' : ''}</td>
      <td>${esc(g.note || '')}</td>
      <td><button class="mini" onclick="reviewQuestion(${i})">解析</button></td>
    </tr>`).join('');
  $('#main').innerHTML = `
    <div class="score-banner ${r.passed ? 'good' : 'bad'}">
      <div class="num">${r.total_earned}<span style="font-size:16px;opacity:.8"> / ${r.total_points}</span></div>
      <div class="info"><b>${r.passed ? '🎉 合格' : '未合格'}（合格线 ${r.pass_score} 分）</b><br>
        用时 ${fmtHMS(r.used_seconds)} · 交卷时间 ${esc(r.submitted_at)}${r.pending_note ? '<br>⚠ ' + esc(r.pending_note) : ''}</div>
    </div>
    <div class="card">
      <h2>📊 各题得分明细</h2>
      <table class="blanks">
        <tr><th style="width:34%">试题</th><th>得分</th><th>单元</th><th>计分方式</th><th>说明</th><th></th></tr>
        ${rows}
      </table>
      <div class="hint">「解析」展开本题逐空评分明细（你的填写 vs 参考答案）。计分方式为"折算计分"的题存在 ±2 分级误差；AI 判分题请对照评分细则复核。</div>
      <div class="actions" style="margin-top:12px">
        <button class="primary" onclick="examHome()">← 返回模拟考试</button>
      </div>
    </div>
    <div class="card" id="review-panel" style="display:none"></div>`;
  loadQuestions();
}

/* 成绩单页内逐题解析：逐空对照（你的填写 vs 参考答案），可返回成绩单 */
function reviewQuestion(idx) {
  const g = examState.result.questions[idx];
  const panel = $('#review-panel');
  let body = '';
  const d = g.detail || {};

  if (g.method === 'blank') {
    body = '<p class="hint">本题未作答。</p>';
  } else if (d.blank_results && d.blank_results.length) {
    // 代码题：按细则分组逐空对照
    const rows = [];
    let lastKey = null;
    d.blank_results.forEach(b => {
      const key = b.section + '|' + b.cell + ':' + Math.floor(b.line / 6);
      if (b.section && key !== lastKey) {
        rows.push(`<tr class="section-row"><td colspan="4">${esc(b.section)}</td></tr>`);
        lastKey = key;
      }
      const mark = b.correct ? '<span class="ok">✓</span>' : '<span class="no">✗</span>';
      const stu = b.student_fill === null ? '<i style="color:#999">未识别</i>' : esc(b.student_fill || '(空)');
      rows.push(`<tr><td class="code">${esc(b.skeleton_line.trim()).replace(/_{4,}/g, m => `<u style="color:#888">${m}</u>`)}</td>
        <td class="code">${stu}</td><td class="code">${esc(b.expected || '—')}</td><td>${mark}</td></tr>`);
    });
    const files = d.stdout_match === undefined ? '' :
      `<div class="hint">输出比对：${d.stdout_match ? '<span class="ok">✓ 与参考输出一致</span>' : '<span class="no">✗ 不一致</span>'}${d.exec_error ? ' · 执行错误: ' + esc(String(d.exec_error).slice(0, 120)) : ''}</div>`;
    body = `${files}
      <table class="blanks"><tr><th style="width:42%">题目代码（空位）</th><th style="width:22%">你的填写</th><th style="width:26%">参考答案</th><th>结果</th></tr>${rows.join('')}</table>`;
    if (d.text_partial) {
      const tp = d.text_partial;
      body += `<h2 style="font-size:14px;margin:14px 0 6px">✍️ 文字作答部分（AI 评分${tp.pending ? ' · 待评分' : ''}）</h2>
        ${tp.pending ? '<p class="hint">' + esc(tp.note || '待评分') + '</p>' : `
        <table class="blanks"><tr><th style="width:30%">评分项</th><th>得分</th><th>评语</th></tr>
        ${(tp.items || []).map(it => `<tr><td>${esc(it.item)}</td><td>${it.score} / ${it.full}</td><td>${esc(it.comment || '')}</td></tr>`).join('')}</table>`}`;
    }
  } else if (d.items && d.items.length && d.items[0].yours !== undefined) {
    // 大纲填空题：逐空对照
    body = `<table class="blanks"><tr><th style="width:20%">章节</th><th style="width:32%">你的填写</th><th style="width:38%">参考答案</th><th>结果</th></tr>
      ${d.items.map(it => `<tr><td>${esc(it.section)}</td>
        <td class="code">${esc(it.yours) || '<i>（未填）</i>'}</td>
        <td class="code">${esc(it.expected)}</td>
        <td>${it.earned ? '<span class="ok">✓</span>' : '<span class="no">✗</span>'}</td></tr>`).join('')}</table>`;
  } else if (d.items && d.items.length) {
    // 文本题：AI 逐项评分
    body = `${d.overall_comment ? `<p style="font-size:13.5px;line-height:1.7"><b>总体评语：</b>${esc(d.overall_comment)}</p>` : ''}
      <table class="blanks"><tr><th style="width:30%">评分项</th><th>得分</th><th>评语</th></tr>
      ${d.items.map(it => `<tr><td>${esc(it.item)}</td><td>${it.score} / ${it.full}</td><td>${esc(it.comment || '')}</td></tr>`).join('')}</table>
      <p class="hint">AI 判分仅供参考，请对照评分细则复核。</p>`;
  } else {
    body = '<p class="hint">本题无逐空明细（整体计分）。</p>';
  }

  panel.innerHTML = `
    <h2>🔍 ${g.qid} ${esc(g.title)}
      <span class="tag">${g.earned} / ${g.points} 分 · ${esc(g.note || '')}</span>
      <button class="mini" style="margin-left:auto" onclick="panel.style.display='none';window.scrollTo(0,0)">▲ 收起</button>
    </h2>
    ${body}
    <div class="actions" style="margin-top:10px">
      <button onclick="openQuestion('${g.qid}')">📖 在练习视图中查看逐步解析</button>
      <span class="hint" style="align-self:center">练习视图可随时点顶部「📝 模拟考试」或历史成绩单返回</span>
    </div>`;
  panel.style.display = 'block';
  panel.scrollIntoView({ behavior: 'smooth' });
}
