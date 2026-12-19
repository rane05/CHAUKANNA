import { $, api, esc } from './api.js';
import { getAuthState, resetAnonymousSession } from './auth.js';
import { ICON } from './icons.js';

export async function loadSettings(onOpenAuth) {
  const box = $('#settings-body');
  box.innerHTML = `<div class="surface"><div class="skeleton" style="width:40%"></div><div class="skeleton stack-sm" style="width:70%"></div></div>`;
  try {
    const s = await api('/api/settings');
    const auth = getAuthState();

    box.innerHTML = `
      <div class="surface">
        <div class="row-between">
          <div>
            <h2 style="font-size:19px">Account</h2>
            <p class="mu small stack-sm">
              ${
                auth.isAnonymous
                  ? 'Using a guest session on this device. Sign in so practice callers address you by name.'
                  : `Signed in as <b>${esc(auth.name || '')}</b> (${esc(auth.email || auth.uid)})`
              }
            </p>
          </div>
          ${
            auth.isAnonymous
              ? '<button class="btn sm" id="st-signin" type="button">Sign in / Create account</button>'
              : '<button class="btn secondary sm" id="st-signout" type="button">Sign out</button>'
          }
        </div>
      </div>

      <div class="surface stack-md">
        <h2 style="font-size:19px">Simulation defaults</h2>
        <div class="grid-2 stack-md">
          <div>
            <label class="field-label" for="st-lang">Default language</label>
            <select id="st-lang">
              <option value="english" ${s.default_lang === 'english' ? 'selected' : ''}>English</option>
              <option value="hindi" ${s.default_lang === 'hindi' ? 'selected' : ''}>Hindi</option>
              <option value="hinglish" ${s.default_lang === 'hinglish' ? 'selected' : ''}>Hinglish (Hindi + English)</option>
              <option value="marathi" ${s.default_lang === 'marathi' ? 'selected' : ''}>Marathi (experimental)</option>
            </select>
          </div>
          <div>
            <label class="field-label" for="st-diff">Default difficulty</label>
            <select id="st-diff">
              <option value="beginner" ${s.default_difficulty === 'beginner' ? 'selected' : ''}>Beginner</option>
              <option value="intermediate" ${s.default_difficulty === 'intermediate' ? 'selected' : ''}>Intermediate</option>
              <option value="advanced" ${s.default_difficulty === 'advanced' ? 'selected' : ''}>Advanced</option>
            </select>
          </div>
        </div>

        <label style="display:flex;gap:10px;align-items:center;margin-top:16px;cursor:pointer;font-size:14px">
          <input type="checkbox" id="st-ret" ${s.retain_transcripts ? 'checked' : ''}>
          <span>Keep call transcripts in My Progress &amp; Debrief (recommended for reviewing evidence quotes)</span>
        </label>

        <div style="max-width:260px" class="stack-md">
          <label class="field-label" for="st-days">Auto-delete transcripts after (days, 0 = never)</label>
          <input id="st-days" type="number" min="0" max="365" value="${Number(s.retention_days ?? 30)}">
        </div>

        <button class="btn stack-md" id="st-save" type="button">Save settings</button>
        <div id="st-msg" class="stack-sm"></div>
      </div>

      <div class="surface stack-md" style="border-color:var(--red-border)">
        <h2 style="font-size:19px;color:var(--red)">Delete my data</h2>
        <p class="mu small stack-sm">Permanently removes your saved practice sessions, transcripts, custom scenarios, and settings from this server.</p>
        <button class="btn danger stack-md" id="st-del" type="button">Delete all my data</button>
      </div>`;

    const si = $('#st-signin');
    if (si && onOpenAuth) si.onclick = onOpenAuth;
    const so = $('#st-signout');
    if (so) {
      so.onclick = async () => {
        await resetAnonymousSession();
        await loadSettings(onOpenAuth);
      };
    }

    $('#st-save').onclick = async () => {
      try {
        await api('/api/settings', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            default_lang: $('#st-lang').value,
            default_difficulty: $('#st-diff').value,
            retain_transcripts: $('#st-ret').checked,
            retention_days: Math.max(0, Math.min(365, Number($('#st-days').value || 0))),
          }),
        });
        $('#st-msg').innerHTML = `<div class="alert-box success">${ICON.check(16)}<span>Settings saved.</span></div>`;
      } catch (e) {
        $('#st-msg').innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
      }
    };

    $('#st-del').onclick = async () => {
      if (!confirm('Delete all your Chaukanna sessions and settings? This cannot be undone.')) return;
      try {
        const res = await api('/api/account/data', { method: 'DELETE' });
        await resetAnonymousSession();
        $('#st-msg').innerHTML = `<div class="alert-box success">${ICON.check(16)}<span>Deleted ${res.sessions_deleted} sessions.</span></div>`;
      } catch (e) {
        $('#st-msg').innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
      }
    };
  } catch (e) {
    box.innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
  }
}
