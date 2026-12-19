import { $, OUTCOME_LABELS, api, esc, fmt } from './api.js';
import { ICON } from './icons.js';

const BELTS = [
  { name: 'White', range: '0–20' },
  { name: 'Yellow', range: '21–40' },
  { name: 'Orange', range: '41–60' },
  { name: 'Green', range: '61–80' },
  { name: 'Black', range: '81–100' },
];

function buildTrendSvg(trend) {
  if (!trend.length) {
    return '<p class="mu small stack-sm">Complete a practice call to see your score trend over time.</p>';
  }
  const W = 620;
  const H = 180;
  const padX = 38;
  const padY = 22;
  const innerW = W - padX * 2;
  const innerH = H - padY * 2;
  const pts = trend.map((pt, i) => {
    const x = trend.length === 1 ? padX + innerW / 2 : padX + (i / (trend.length - 1)) * innerW;
    const y = padY + innerH - (pt.score / 100) * innerH;
    return { ...pt, x, y };
  });
  const poly = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const area = `${pts[0].x.toFixed(1)},${padY + innerH} ${poly} ${pts[pts.length - 1].x.toFixed(1)},${padY + innerH}`;

  return `
    <div class="chart-wrap">
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Training score trend over time">
        ${[0, 50, 100]
          .map((v) => {
            const y = padY + innerH - (v / 100) * innerH;
            return `<line x1="${padX}" y1="${y}" x2="${W - padX}" y2="${y}" stroke="#E4DFD7" stroke-dasharray="4 4"/>
                    <text x="6" y="${y + 4}" fill="#57606F" font-size="11" font-weight="600">${v}</text>`;
          })
          .join('')}
        ${pts.length > 1 ? `<polygon points="${area}" fill="rgba(217,119,6,0.12)"/>` : ''}
        ${pts.length > 1 ? `<polyline points="${poly}" fill="none" stroke="#0F172A" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>` : ''}
        ${pts
          .map(
            (p) => `
            <g>
              <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="5" fill="#D97706" stroke="#FFFFFF" stroke-width="2">
                <title>${esc(p.scenario)}: ${p.score}/100</title>
              </circle>
              <text x="${p.x.toFixed(1)}" y="${(p.y - 10).toFixed(1)}" text-anchor="middle" fill="#0F172A" font-size="11" font-weight="700">${p.score}</text>
            </g>`
          )
          .join('')}
      </svg>
    </div>`;
}

export async function loadDashboardHome(onPickPractice) {
  const box = $('#dash-dynamic');
  box.innerHTML = `
    <div class="surface">
      <div class="skeleton" style="width:35%"></div>
      <div class="skeleton stack-sm" style="width:68%"></div>
    </div>`;

  try {
    const p = await api('/api/progress');
    if (!p.total_calls) {
      box.innerHTML = `
        <div class="surface">
          <div class="row-between">
            <div>
              <h2 style="font-size:20px">Your training log is ready</h2>
              <p class="mu small stack-sm">After your first practice call, your scores, strengths, and personalised next exercise will appear here.</p>
            </div>
            <a class="btn secondary sm" href="#help">View India reporting helplines</a>
          </div>
        </div>`;
      return;
    }

    const topRec = p.suggestions?.[0];
    const recent = (p.recent_sessions || []).slice(0, 4);

    box.innerHTML = `
      <div class="grid-2">
        <div class="surface">
          <div class="row-between">
            <h2 style="font-size:19px">Learning progress</h2>
            <a class="small" href="#progress" style="color:var(--info);font-weight:600">View full report</a>
          </div>
          <div class="stats-row">
            <div><span>Practice calls</span><b>${p.total_calls}</b></div>
            <div><span>Average score</span><b>${p.avg_score != null ? `${p.avg_score}/100` : '—'}</b></div>
            <div><span>Best belt</span><b>${p.best_belt ? `<span class="badge belt-${esc(p.best_belt)}">${esc(p.best_belt)}</span>` : '—'}</b></div>
          </div>
          <p class="mu small stack-md">${esc(p.score_disclaimer)}</p>
        </div>

        <div class="surface">
          <div class="eyebrow">Recommended exercise</div>
          ${
            topRec
              ? `<h2 style="font-size:19px">${esc(topRec.name)}</h2>
                 <p class="mu small stack-sm">${esc(topRec.reason)}</p>
                 <button class="btn sm stack-md dash-rec-btn" type="button" data-sc="${esc(topRec.scenario)}" data-diff="${esc(topRec.recommended_difficulty)}">
                   Practise (${esc(topRec.recommended_difficulty)}) ${ICON.arrowRight(15)}
                 </button>`
              : '<p class="mu small">Start a practice call to receive personalised coaching suggestions.</p>'
          }
        </div>
      </div>

      <div class="surface stack-md">
        <div class="row-between">
          <h2 style="font-size:19px">Recent activity</h2>
          <a class="small" href="#progress" style="color:var(--info);font-weight:600">All sessions</a>
        </div>
        <div style="overflow:auto;margin-top:8px">
          <table>
            <thead>
              <tr><th>Date</th><th>Scenario</th><th>Score</th><th>Length</th><th>Outcome</th></tr>
            </thead>
            <tbody>
              ${recent
                .map(
                  (x) => `
                <tr class="row" tabindex="0" onclick="location.hash='debrief/${esc(x.id)}'" onkeydown="if(event.key==='Enter')location.hash='debrief/${esc(x.id)}'">
                  <td>${new Date(x.created * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}</td>
                  <td><b>${esc(x.scenario)}</b></td>
                  <td>${x.score != null ? `${x.score}/100` : x.analysis_status === 'too_short' ? 'Too short' : 'Pending'}</td>
                  <td>${fmt(x.duration)}</td>
                  <td>${esc(OUTCOME_LABELS[x.outcome] || (x.analysis_status === 'too_short' ? 'Too short' : 'Open report'))}</td>
                </tr>`
                )
                .join('')}
            </tbody>
          </table>
        </div>
      </div>`;

    const recBtn = box.querySelector('.dash-rec-btn');
    if (recBtn) {
      recBtn.onclick = () => onPickPractice(recBtn.dataset.sc, recBtn.dataset.diff || 'beginner');
    }
  } catch (e) {
    box.innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
  }
}

export async function loadProgress(onPickPractice) {
  const box = $('#progress-body');
  box.innerHTML = `
    <div class="surface">
      <div class="skeleton" style="width:40%"></div>
      <div class="skeleton stack-sm" style="width:80%"></div>
      <div class="skeleton stack-sm" style="width:60%"></div>
    </div>`;

  try {
    const d = await api('/api/progress');

    if (!d.total_calls) {
      box.innerHTML = `
        <div class="surface">
          <h2 style="font-size:22px">No practice sessions recorded yet</h2>
          <p class="mu stack-sm">Check a suspicious message in Scam Detective or complete a simulated voice call to start tracking your strengths and blind spots.</p>
          <div class="stack-md" style="display:flex;gap:10px;flex-wrap:wrap">
            <a class="btn" href="#detective">Check a suspicious message</a>
            <a class="btn secondary" href="#setup">Start a practice call</a>
          </div>
        </div>`;
      return;
    }

    const bestIdx = d.best_belt ? BELTS.findIndex((b) => b.name === d.best_belt) : -1;
    const weaknesses = d.weaknesses || [];
    const strengths = d.strengths || [];
    const recent = d.recent_sessions || [];

    box.innerHTML = `
      <div class="surface-subtle small mu">${esc(d.score_disclaimer)}</div>

      <div class="kpi-grid stack-md">
        <div class="surface"><span class="mu small">Practice calls</span><div class="kpi-val">${d.total_calls}</div></div>
        <div class="surface"><span class="mu small">Average training score</span><div class="kpi-val">${d.avg_score ?? '—'}</div></div>
        <div class="surface"><span class="mu small">Best training score</span><div class="kpi-val">${d.best_score ?? '—'}</div></div>
        <div class="surface"><span class="mu small">Highest belt</span><div class="kpi-val">${
          d.best_belt ? `<span class="badge belt-${esc(d.best_belt)}">${esc(d.best_belt)}</span>` : '—'
        }</div></div>
      </div>

      <div class="grid-2 stack-md">
        <div class="surface">
          <h2 style="font-size:19px">Strengths</h2>
          ${
            strengths.length
              ? `<div class="stack-sm" style="display:flex;flex-direction:column;gap:8px">${strengths
                  .map(
                    (s) => `
                  <div class="surface-subtle row-between">
                    <span style="font-weight:600;color:var(--navy);font-size:14px">${ICON.check(15)} ${esc(s.title)}</span>
                    <span class="badge low">${s.pass_rate}%</span>
                  </div>`
                  )
                  .join('')}</div>`
              : '<p class="mu small stack-sm">Complete more scored calls to highlight your strongest habits.</p>'
          }
        </div>

        <div class="surface">
          <h2 style="font-size:19px">Recurring weaknesses</h2>
          ${
            weaknesses.length
              ? `<div class="stack-sm" style="display:flex;flex-direction:column;gap:10px">${weaknesses
                  .slice(0, 3)
                  .map(
                    (w) => `
                  <div class="surface-subtle" style="border-left:3px solid var(--red)">
                    <div class="row-between">
                      <b style="font-size:14px;color:var(--navy)">${esc(w.title)}</b>
                      <span class="badge high">${w.pass_rate}%</span>
                    </div>
                    <p class="mu small" style="margin:6px 0 10px">${esc(w.coaching_tip)}</p>
                    <button class="btn secondary sm pick-practice" type="button" data-sc="${esc(w.recommended_scenario)}" data-diff="beginner">
                      Practise this skill
                    </button>
                  </div>`
                  )
                  .join('')}</div>`
              : '<p class="mu small stack-sm">No recurring weaknesses detected across your scored calls yet.</p>'
          }
        </div>
      </div>

      <div class="grid-2 stack-md">
        <div class="surface">
          <h2 style="font-size:19px">Progress over time</h2>
          ${buildTrendSvg(d.trend)}
        </div>
        <div class="surface">
          <h2 style="font-size:19px">Belt progression</h2>
          <p class="mu small" style="margin-top:4px">${
            d.best_belt_label ? `Highest tier reached: ${esc(d.best_belt)} (${esc(d.best_belt_label)})` : 'Complete a scored call to earn your first belt.'
          }</p>
          <div class="belt-track">
            ${BELTS.map((b, idx) => {
              const reached = bestIdx >= idx;
              const current = bestIdx === idx;
              return `<div class="belt-step ${reached ? 'reached' : ''} ${current ? 'current' : ''}">
                <span class="badge belt-${b.name}">${b.name}</span>
                <div class="mu" style="margin-top:6px;font-size:11px">${b.range}</div>
              </div>`;
            }).join('')}
          </div>
        </div>
      </div>

      <div class="surface stack-md">
        <h2 style="font-size:19px">Recommended exercises</h2>
        <div class="grid-auto stack-sm">
          ${d.suggestions
            .map(
              (s) => `
            <div class="surface-subtle">
              <b style="color:var(--navy)">${esc(s.name)}</b>
              <p class="mu small" style="margin:6px 0 12px">${esc(s.reason)}</p>
              <button class="btn sm pick-practice" type="button" data-sc="${esc(s.scenario)}" data-diff="${esc(s.recommended_difficulty)}">
                Practise (${esc(s.recommended_difficulty)})
              </button>
            </div>`
            )
            .join('')}
        </div>
      </div>

      <div class="surface stack-md" style="overflow:auto">
        <h2 style="font-size:19px;margin-bottom:10px">Previous session reports</h2>
        <table>
          <thead>
            <tr><th>Date</th><th>Scenario</th><th>Score</th><th>Belt</th><th>Length</th><th>Outcome</th></tr>
          </thead>
          <tbody>
            ${recent
              .map(
                (x) => `
              <tr class="row" tabindex="0" onclick="location.hash='debrief/${esc(x.id)}'" onkeydown="if(event.key==='Enter')location.hash='debrief/${esc(x.id)}'">
                <td>${new Date(x.created * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}</td>
                <td><b>${esc(x.scenario)}</b></td>
                <td>${x.score != null ? `${x.score}/100` : x.analysis_status === 'too_short' ? 'Too short' : 'Pending'}</td>
                <td>${x.belt ? `<span class="badge belt-${esc(x.belt)}">${esc(x.belt)}</span>` : '—'}</td>
                <td>${fmt(x.duration)}</td>
                <td>${esc(OUTCOME_LABELS[x.outcome] || (x.analysis_status === 'too_short' ? 'Too short' : 'Open report'))}</td>
              </tr>`
              )
              .join('')}
          </tbody>
        </table>
      </div>`;

    box.querySelectorAll('.pick-practice').forEach((btn) => {
      btn.onclick = () => onPickPractice(btn.dataset.sc, btn.dataset.diff || 'beginner');
    });
  } catch (e) {
    box.innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
  }
}

export function bindProgressControls(onDeleted) {
  const delBtn = $('#clear-history-btn');
  if (!delBtn) return;
  delBtn.onclick = async () => {
    if (!confirm('Delete all your saved practice history and scores? This cannot be undone.')) return;
    delBtn.disabled = true;
    try {
      await api('/api/sessions', { method: 'DELETE' });
      onDeleted();
    } catch (e) {
      alert(e.message);
    } finally {
      delBtn.disabled = false;
    }
  };
}
