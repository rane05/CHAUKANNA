import { $, OUTCOME_LABELS, api, esc, fmt } from './api.js';
import { ICON } from './icons.js';

function renderDebrief(box, s, a, nextRec, onRepeatScenario) {
  const ev = a.events || [];
  const cats = a.category_scores || [];
  const correct = a.handled_correctly || [];
  const mistakes = a.mistakes || [];
  const missed = a.missed_red_flags || [];
  const C2 = 2 * Math.PI * 52;

  const transcriptHtml = s.transcript?.length
    ? s.transcript
        .map(
          (x) =>
            `<p class="${x.speaker}"><small class="mu">${fmt(x.t_seconds)} · ${esc(x.speaker)}</small><br>${esc(x.text)}</p>`
        )
        .join('')
    : '<p class="mu small">Transcript not stored per your privacy settings.</p>';

  box.innerHTML = `
    <div class="page-head row-between">
      <div>
        <h1>Simulation Debrief</h1>
        <p>${esc(s.scenario)} · ${fmt(s.duration)}</p>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn" id="repeat-scenario-btn" type="button">${ICON.refresh(15)}Practise again</button>
        <a class="btn secondary" href="#progress">My Progress</a>
      </div>
    </div>

    <div class="debrief-top">
      <div class="surface" style="text-align:center">
        <div class="ringsvg">
          <svg viewBox="0 0 120 120" width="176" height="176" aria-label="Training score">
            <circle cx="60" cy="60" r="52" fill="none" stroke="#E4DFD7" stroke-width="9"/>
            <circle id="arc" cx="60" cy="60" r="52" fill="none" stroke="#D97706" stroke-width="9" stroke-linecap="round"
              stroke-dasharray="${C2}" stroke-dashoffset="${C2}" transform="rotate(-90 60 60)" style="transition:stroke-dashoffset 1.2s ease"/>
          </svg>
          <b id="num">0</b>
        </div>
        <div class="mu small" style="font-weight:600">Training score</div>
      </div>

      <div class="surface">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <span class="badge belt-${esc(a.belt)}">${esc(a.belt)} belt</span>
          <b style="color:var(--navy)">${esc(a.belt_label)}</b>
        </div>
        <p class="stack-sm" style="font-size:16px;color:var(--navy)">${esc(a.summary)}</p>
        <div class="stats-row">
          <div><span>Outcome</span><b>${esc(OUTCOME_LABELS[a.outcome] || a.outcome)}</b></div>
          <div><span>Call length</span><b>${fmt(s.duration)}</b></div>
          <div><span>Scenario</span><b>${esc(s.scenario)}</b></div>
        </div>
        <div class="surface-subtle small mu stack-md">${esc(a.score_disclaimer || 'Training indicator only — not a validated fraud-risk prediction.')}</div>
      </div>
    </div>

    <div class="surface stack-md">
      <h2 style="font-size:20px">Category-wise performance</h2>
      <div class="cat-grid">
        ${cats
          .map(
            (c) => `
          <div class="cat-item ${c.passed ? 'strong' : 'needs_work'}">
            <div style="display:flex;align-items:center;gap:7px;font-weight:700;color:${c.passed ? 'var(--green)' : 'var(--red)'};font-size:14px">
              ${c.passed ? ICON.check(15) : ICON.alert(15)}
              <span>${esc(c.label)}</span>
            </div>
            ${c.note ? `<p class="mu small" style="margin-top:5px">${esc(c.note)}</p>` : ''}
          </div>`
          )
          .join('')}
      </div>
    </div>

    <div class="grid-2 stack-md">
      <div class="surface">
        <h2 style="font-size:19px">What you handled correctly</h2>
        ${
          correct.length
            ? `<ul style="margin:10px 0 0 18px;line-height:1.65;font-size:14px;color:var(--text-2)">${correct.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
            : '<p class="mu small stack-sm">Review the recommendations below for your next practice call.</p>'
        }
      </div>
      <div class="surface">
        <h2 style="font-size:19px">Red flags missed</h2>
        ${
          missed.length
            ? `<ul style="margin:10px 0 0 18px;line-height:1.65;font-size:14px;color:var(--text-2)">${missed.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
            : '<p class="mu small stack-sm">You challenged the major warning signs in this conversation.</p>'
        }
      </div>
    </div>

    <div class="surface stack-md">
      <h2 style="font-size:19px">Mistakes &amp; transcript-backed evidence</h2>
      ${
        mistakes.length
          ? mistakes
              .map(
                (m) => `
            <div class="quote-box">
              <div style="font-weight:600;color:var(--navy);font-size:14px">${esc(m.mistake)}</div>
              ${m.evidence ? `<q>“${esc(m.evidence)}”</q>` : '<div class="mu small">(No verbatim quote available)</div>'}
            </div>`
              )
              .join('')
          : '<p class="mu small stack-sm">No specific mistakes were flagged in this transcript.</p>'
      }
    </div>

    <div class="surface stack-md">
      <h2 style="font-size:19px">Conversation timeline</h2>
      <div class="tl">
        ${
          ev.length
            ? ev
                .map(
                  (e) => `
            <div class="ev ${e.speaker === 'scammer' ? (e.red_flag_missed ? 'miss' : '') : e.red_flag_missed ? 'miss' : 'ok'}">
              <div class="ts">
                <span>${fmt(e.t_seconds)} · ${esc(e.speaker)}</span>
                <span class="badge">${esc(String(e.tactic).replace(/_/g, ' '))}</span>
                ${e.red_flag_missed ? '<span class="badge high">missed</span>' : '<span class="badge low">handled</span>'}
              </div>
              ${e.evidence ? `<q>“${esc(e.evidence)}”</q>` : ''}
              <div class="mu small">${esc(e.lesson)}</div>
            </div>`
                )
                .join('')
            : '<p class="mu small">No tactic events recorded.</p>'
        }
      </div>
    </div>

    <div class="surface stack-md">
      <h2 style="font-size:19px">Practical recommendations</h2>
      <div class="grid-3 stack-sm">
        ${a.top_lessons
          .map(
            (l, i) => `
          <div class="surface-subtle">
            <div style="font-weight:700;color:var(--amber-text);font-size:12px">TAKEAWAY ${i + 1}</div>
            <p style="font-size:14px;margin-top:4px;color:var(--navy)">${esc(l)}</p>
          </div>`
          )
          .join('')}
      </div>
      <ul class="stack-md" style="margin-left:18px;line-height:1.65;font-size:14px;color:var(--text-2)">
        ${a.improvement_tips.map((t) => `<li>${esc(t)}</li>`).join('')}
      </ul>
      <details><summary>How the training score is calculated</summary><p class="mu small stack-sm">${esc(a.methodology)}</p></details>
      <details><summary>View call transcript</summary><div class="tr-light">${transcriptHtml}</div></details>
    </div>

    ${
      nextRec
        ? `<div class="surface stack-md" style="background:var(--navy);color:#F8FAFC;border-color:var(--navy)">
             <div class="row-between">
               <div>
                 <div class="eyebrow" style="color:#FCD34D">Recommended next exercise</div>
                 <h3 style="color:#FFFFFF;font-size:19px">${esc(nextRec.name)}</h3>
                 <p style="color:#CBD5E1;font-size:14px;margin-top:4px">${esc(nextRec.reason)}</p>
               </div>
               <button class="btn" id="next-rec-btn" type="button">Start next exercise ${ICON.arrowRight(15)}</button>
             </div>
           </div>`
        : ''
    }
  `;

  const repBtn = $('#repeat-scenario-btn');
  if (repBtn && onRepeatScenario) {
    repBtn.onclick = () => onRepeatScenario(s.skey, s.difficulty);
  }
  const nextBtn = $('#next-rec-btn');
  if (nextBtn && nextRec && onRepeatScenario) {
    nextBtn.onclick = () => onRepeatScenario(nextRec.scenario, nextRec.recommended_difficulty || 'beginner');
  }

  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      const arc = $('#arc');
      if (arc) arc.style.strokeDashoffset = C2 * (1 - a.score / 100);
      const t0 = performance.now();
      (function tick(t) {
        const p = Math.min(1, (t - t0) / 1200);
        const num = $('#num');
        if (num) num.textContent = Math.round(a.score * p);
        if (p < 1) requestAnimationFrame(tick);
      })(t0);
    })
  );
}

export async function loadDebrief(id, onRepeatScenario) {
  const box = $('#deb');
  box.innerHTML = `
    <div class="surface">
      <div class="skeleton" style="width:36%"></div>
      <div class="skeleton stack-sm" style="width:76%"></div>
      <p class="mu small stack-md">The Referee is reviewing your transcript (usually 3–5 seconds)…</p>
    </div>`;
  try {
    const s = await api('/api/sessions/' + encodeURIComponent(id));
    let a = s.analysis;
    if (!a) {
      a = await api(`/api/sessions/${encodeURIComponent(id)}/analyze`, { method: 'POST' });
    }
    let nextRec = null;
    try {
      const prog = await api('/api/progress');
      nextRec = prog.suggestions?.find((x) => x.scenario !== s.skey) || prog.suggestions?.[0] || null;
    } catch {}
    renderDebrief(box, s, a, nextRec, onRepeatScenario);
  } catch (e) {
    box.innerHTML = `
      <div class="surface">
        <div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>
        <p class="mu small stack-md">Your session is saved in My Progress.</p>
        <div class="stack-md" style="display:flex;gap:10px;flex-wrap:wrap">
          <button class="btn" id="retry-debrief" type="button">${ICON.refresh(15)}Retry analysis</button>
          <a class="btn secondary" href="#setup">Start another call</a>
        </div>
      </div>`;
    const btn = $('#retry-debrief');
    if (btn) btn.onclick = () => loadDebrief(id, onRepeatScenario);
  }
}
