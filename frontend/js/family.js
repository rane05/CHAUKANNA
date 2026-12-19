import { $, OUTCOME_LABELS, api, esc, fmt, getScenarios } from './api.js';
import { setCallConfig } from './call.js';

const LS_KEY = 'chk';

function getLocalChallenges() {
  try {
    return JSON.parse(localStorage.getItem(LS_KEY) || '[]');
  } catch {
    return [];
  }
}

function saveLocalChallenges(list) {
  localStorage.setItem(LS_KEY, JSON.stringify(list));
}

function renderStatus(x) {
  if (x.score != null) {
    return `${x.score}/100 <span class="badge b-${esc(x.belt)}" style="padding:1px 10px">${esc(x.belt)}</span> · ${esc(OUTCOME_LABELS[x.outcome] || '')}`;
  }
  if (x.analysis_status === 'too_short') return '<span class="mu">call too short to score</span>';
  if (x.analysis_status === 'failed') return '<span class="mu">analysis failed</span>';
  return '<span class="mu">result pending</span>';
}

export async function loadFamily() {
  try {
    const list = await getScenarios();
    $('#fsc').innerHTML = list.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('');
  } catch {}
  await renderMyChallenges();
}

async function renderMyChallenges() {
  const box = $('#fmine');
  let serverChallenges = [];
  try {
    serverChallenges = await api('/api/challenges');
  } catch {}

  const localList = getLocalChallenges();
  const seen = new Set();
  const combined = [];
  for (const c of serverChallenges) {
    seen.add(c.code);
    combined.push({ code: c.code, key: '' });
  }
  for (const c of localList) {
    if (!seen.has(c.code)) {
      seen.add(c.code);
      combined.push(c);
    }
  }

  if (!combined.length) {
    box.innerHTML = '<p class="mu">No challenges yet. Create one above.</p>';
    return;
  }

  box.innerHTML = '';
  let hasPending = false;
  for (const c of combined) {
    const card = document.createElement('div');
    card.className = 'card sub';
    box.append(card);
    try {
      const q = c.key ? `?key=${encodeURIComponent(c.key)}` : '';
      const r = await api(`/api/challenges/${encodeURIComponent(c.code)}/results${q}`);
      const expText = r.expires_at
        ? r.expired
          ? 'Expired'
          : `Expires ${new Date(r.expires_at * 1000).toLocaleDateString()}`
        : '';
      if (r.results.some((x) => x.score == null && ['pending', 'running'].includes(x.analysis_status))) {
        hasPending = true;
      }
      card.innerHTML = `
        <div class="row-between">
          <div>
            <b class="serif">${esc(r.scenario_name)}</b>
            <span class="mu">· ${location.origin}/#join/${esc(c.code)}</span>
            ${expText ? `<span class="chip">${esc(expText)}</span>` : ''}
          </div>
          <button class="btn ghost sm del-chal" type="button" data-code="${esc(c.code)}" data-key="${esc(c.key || '')}">Delete</button>
        </div>
        ${
          r.results.length
            ? r.results
                .map(
                  (x) => `
              <div class="sub">
                <b>${esc(x.player)}</b> · ${renderStatus(x)} · ${fmt(x.duration)}
                ${
                  x.shared
                    ? `<details><summary>Shared transcript (player agreed)</summary><div class="tr" style="width:100%">${x.transcript
                        .map((t) => `<p class="${t.speaker}">${esc(t.text)}</p>`)
                        .join('')}</div></details>`
                    : ' <small class="mu">(call kept private)</small>'
                }
              </div>`
                )
                .join('')
            : '<p class="mu sub">Nobody has taken this challenge yet.</p>'
        }`;
    } catch (e) {
      card.innerHTML = `<div class="banner">${esc(e.message)}</div>`;
    }
  }

  box.querySelectorAll('.del-chal').forEach((btn) => {
    btn.onclick = async () => {
      const code = btn.dataset.code;
      const key = btn.dataset.key;
      const q = key ? `?key=${encodeURIComponent(key)}` : '';
      try {
        await api(`/api/challenges/${encodeURIComponent(code)}${q}`, { method: 'DELETE' });
        saveLocalChallenges(getLocalChallenges().filter((x) => x.code !== code));
        await renderMyChallenges();
      } catch (e) {
        alert(e.message);
      }
    };
  });

  if (hasPending && location.hash === '#family') {
    setTimeout(() => {
      if (location.hash === '#family') renderMyChallenges();
    }, 4000);
  }
}

export function bindFamilyControls() {
  $('#fmk').onclick = async () => {
    try {
      const r = await api('/api/challenges', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scenario: $('#fsc').value,
          lang: $('#fl').value,
          difficulty: $('#fd').value,
          creator: $('#fn').value.trim() || 'A family member',
        }),
      });
      saveLocalChallenges([{ code: r.code, key: r.manage_key }, ...getLocalChallenges()]);
      const url = `${location.origin}/#join/${r.code}`;
      $('#flink').innerHTML = `
        <p class="sub"><b>Share this link with your family member:</b></p>
        <input readonly id="lnk" value="${esc(url)}" onclick="this.select()">
        <button class="btn ghost sub" id="copy-lnk" type="button">Copy link</button>`;
      $('#copy-lnk').onclick = () =>
        navigator.clipboard.writeText(url).then(() => ($('#copy-lnk').textContent = 'Copied'));
      await renderMyChallenges();
    } catch (e) {
      $('#flink').innerHTML = `<div class="banner sub">${esc(e.message)}</div>`;
    }
  };
}

export async function loadJoin(code) {
  const box = $('#jbox');
  box.innerHTML = '<p class="mu">Loading…</p>';
  try {
    const c = await api('/api/challenges/' + encodeURIComponent(code));
    box.innerHTML = `
      <h1 style="font-size:32px;margin:20px 0 8px">${esc(c.creator)} invited you to a practice call</h1>
      <p class="mu">Scenario: ${esc(c.scenario_name)} · ${esc(c.difficulty)}. It takes about 3 minutes.</p>
      <div class="card sub">
        <label for="jn"><b>Your display name</b> <span class="mu">(no phone number or email needed)</span></label>
        <input id="jn" type="text" maxlength="40" placeholder="Shown to ${esc(c.creator)}">
        <div class="warn sub">
          <span aria-hidden="true">⚠️</span>
          <div>
            <b>Practice simulation only.</b> Everyone and everything in the call is fictional. Never share real OTPs, Aadhaar, banking details or passwords.
            <label style="display:flex;gap:8px;margin-top:10px;align-items:center;cursor:pointer">
              <input type="checkbox" id="ja">I understand this is a simulation.
            </label>
          </div>
        </div>
        <p class="mu sub"><b>Privacy notice:</b> ${esc(c.creator)} will see only your display name, score, belt, and outcome. Your voice recording is not stored, and your call transcript stays private unless you tick the box below.</p>
        <label style="display:flex;gap:8px;margin-top:10px;align-items:center;cursor:pointer">
          <input type="checkbox" id="js">Also let ${esc(c.creator)} read my transcript (optional)
        </label>
        <button class="btn sub" id="jgo" type="button" disabled>Start practice call</button>
      </div>`;

    const chk = () => ($('#jgo').disabled = !($('#ja').checked && $('#jn').value.trim()));
    $('#ja').onchange = chk;
    $('#jn').oninput = chk;
    $('#jgo').onclick = () => {
      setCallConfig({
        lang: c.lang,
        diff: c.difficulty,
        sc: c.scenario,
        ch: code,
        player: $('#jn').value.trim(),
        share: $('#js').checked,
      });
      location.hash = 'call';
    };
  } catch (e) {
    box.innerHTML = `<div class="banner">${esc(e.message)}</div><a class="btn sub" href="#">Go home</a>`;
  }
}
