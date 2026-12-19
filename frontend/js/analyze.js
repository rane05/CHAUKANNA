import { $, api, esc } from './api.js';
import { setCallConfig } from './call.js';
import { ICON } from './icons.js';

const RISK_META = {
  high: { label: 'High risk warning signs', cls: 'high' },
  medium: { label: 'Medium risk warning signs', cls: 'medium' },
  low: { label: 'Low risk warning signs', cls: 'low' },
  insufficient_information: { label: 'Insufficient information', cls: 'info' },
};

const ul = (items) =>
  items?.length
    ? `<ul style="margin:8px 0 0 18px;line-height:1.65;color:var(--text-2);font-size:14px">${items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
    : '<p class="mu small" style="margin-top:6px">None identified.</p>';

let selectedFile = null;
let previewUrl = null;

function clearPreview() {
  selectedFile = null;
  if (previewUrl) {
    URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  }
  const prev = $('#det-preview');
  if (prev) {
    prev.innerHTML = '';
    prev.hidden = true;
  }
  const input = $('#afile');
  if (input) input.value = '';
}

function setSelectedFile(file) {
  clearPreview();
  if (!file) return;
  const okTypes = [
    'image/png', 'image/jpeg', 'image/webp',
    'audio/mpeg', 'audio/wav', 'audio/x-wav', 'audio/ogg', 'audio/mp4', 'audio/aac', 'audio/flac', 'audio/x-m4a',
  ];
  if (!okTypes.includes(file.type) && !file.type.startsWith('audio/')) {
    $('#ares').innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>Unsupported file type. Upload a PNG/JPG/WebP screenshot or MP3/WAV/OGG/M4A voice note.</span></div>`;
    return;
  }
  if (file.size > 10_000_000) {
    $('#ares').innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>File is larger than 10 MB.</span></div>`;
    return;
  }

  selectedFile = file;
  const prev = $('#det-preview');
  const sizeKb = Math.max(1, Math.round(file.size / 1024));
  if (file.type.startsWith('image/')) {
    previewUrl = URL.createObjectURL(file);
    prev.innerHTML = `
      <div class="preview-box">
        <img class="preview-thumb" src="${previewUrl}" alt="Uploaded screenshot preview">
        <div style="flex:1;min-width:0">
          <div style="font-weight:600;color:var(--navy);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(file.name)}</div>
          <div class="mu small">${sizeKb} KB · Image ready for inspection</div>
        </div>
        <button class="btn secondary sm" id="det-remove-file" type="button">Remove</button>
      </div>`;
  } else {
    prev.innerHTML = `
      <div class="preview-box">
        <div style="color:var(--navy)">${ICON.mic(22)}</div>
        <div style="flex:1;min-width:0">
          <div style="font-weight:600;color:var(--navy);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(file.name)}</div>
          <div class="mu small">${sizeKb} KB · Audio ready for inspection</div>
        </div>
        <button class="btn secondary sm" id="det-remove-file" type="button">Remove</button>
      </div>`;
  }
  prev.hidden = false;
  $('#det-remove-file').onclick = clearPreview;
}

export function bindDetectiveControls() {
  const btn = $('#abtn');
  const clearBtn = $('#det-clear');
  const drop = $('#det-drop');
  const fileInput = $('#afile');

  if (drop && fileInput) {
    drop.onclick = () => fileInput.click();
    drop.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        fileInput.click();
      }
    };
    fileInput.onchange = () => {
      if (fileInput.files?.[0]) setSelectedFile(fileInput.files[0]);
    };
    drop.ondragover = (e) => {
      e.preventDefault();
      drop.classList.add('dragover');
    };
    drop.ondragleave = () => drop.classList.remove('dragover');
    drop.ondrop = (e) => {
      e.preventDefault();
      drop.classList.remove('dragover');
      if (e.dataTransfer?.files?.[0]) setSelectedFile(e.dataTransfer.files[0]);
    };
  }

  if (clearBtn) {
    clearBtn.onclick = () => {
      $('#det-text').value = '';
      clearPreview();
      $('#ares').innerHTML = '';
    };
  }
  if (!btn) return;

  btn.onclick = async () => {
    const file = selectedFile || fileInput?.files?.[0] || null;
    const text = ($('#det-text').value || '').trim();
    const res = $('#ares');

    if (!file && !text) {
      res.innerHTML = `<div class="alert-box warn">${ICON.alert(16)}<span>Paste a suspicious message or upload a screenshot/voice note first.</span></div>`;
      return;
    }

    btn.disabled = true;
    res.innerHTML = `
      <div class="surface">
        <div class="skeleton" style="width:32%"></div>
        <div class="skeleton stack-sm" style="width:85%"></div>
        <div class="skeleton stack-sm" style="width:68%"></div>
        <p class="mu small stack-md">Checking warning signs… Links are never opened.</p>
      </div>`;

    const fd = new FormData();
    if (file) fd.append('file', file);
    if (text) fd.append('text', text);

    try {
      const a = await api('/api/detective/analyze', { method: 'POST', body: fd });
      const meta = RISK_META[a.risk_level] || RISK_META.insufficient_information;
      const stmts = a.suspicious_statements || [];
      const techs = a.manipulation_techniques || [];

      res.innerHTML = `
        <div class="surface">
          <div class="row-between">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span class="badge ${meta.cls}">${esc(meta.label)}</span>
              <span class="badge">${esc(a.confidence)} confidence</span>
            </div>
            <span class="badge">${esc(String(a.scam_category || 'other').replace(/_/g, ' '))}</span>
          </div>

          <p class="stack-md" style="font-size:16px;color:var(--navy);font-weight:500">${esc(a.summary)}</p>
          <div class="surface-subtle small mu stack-sm">${esc(a.disclaimer || 'This is an AI warning-sign check, not a guarantee.')}</div>

          <div class="stack-lg">
            <label class="field-label">Suspicious statements &amp; why they matter</label>
            ${
              stmts.length
                ? stmts
                    .map(
                      (s) => `
                  <div class="quote-box">
                    <q>“${esc(s.quote)}”</q>
                    <div class="mu small">${esc(s.why_concerning)}</div>
                  </div>`
                    )
                    .join('')
                : '<p class="mu small">No specific suspicious statements were found in the material provided.</p>'
            }
          </div>

          <div class="stack-lg">
            <label class="field-label">Manipulation techniques used</label>
            ${
              techs.length
                ? `<div class="grid-auto">${techs
                    .map(
                      (t) => `
                    <div class="surface-subtle">
                      <div style="font-weight:700;color:var(--navy);font-size:14px">${esc(t.technique)}</div>
                      <p class="mu small" style="margin-top:4px">${esc(t.explanation)}</p>
                    </div>`
                    )
                    .join('')}</div>`
                : '<p class="mu small">No clear manipulation techniques detected.</p>'
            }
          </div>

          <div class="grid-2 stack-lg">
            <div class="surface-subtle">
              <b style="font-size:14px;color:var(--navy)">What to verify independently</b>
              ${ul(a.what_to_verify)}
            </div>
            <div class="surface-subtle">
              <b style="font-size:14px;color:var(--navy)">Safe next steps</b>
              ${ul(a.safe_next_steps)}
            </div>
          </div>

          <p class="mu small stack-md"><b>Limits of this analysis:</b> ${esc(a.uncertainty)}</p>

          <div class="surface stack-lg" style="background:var(--navy);color:#F8FAFC;border-color:var(--navy)">
            <div class="row-between">
              <div>
                <h3 style="color:#FFFFFF;font-size:19px">Practise handling a call like this</h3>
                <p style="color:#CBD5E1;font-size:14px;margin-top:4px">Personal details are stripped automatically and turned into a safe fictional voice simulation.</p>
              </div>
              <button class="btn" id="practise-similar-btn" type="button">Practise a similar scam ${ICON.arrowRight(16)}</button>
            </div>
            <div id="sim-gen-status" class="stack-sm"></div>
          </div>
        </div>`;

      const simBtn = $('#practise-similar-btn');
      if (simBtn) {
        simBtn.onclick = async () => {
          simBtn.disabled = true;
          const stBox = $('#sim-gen-status');
          stBox.innerHTML = '<p style="color:#CBD5E1;font-size:13px">Generating a safe fictional scenario without personal details…</p>';
          let lang = 'hinglish';
          let diff = 'beginner';
          try {
            const st = await api('/api/settings');
            lang = st.default_lang || 'hinglish';
            diff = st.default_difficulty || 'beginner';
          } catch {}
          try {
            const gen = await api('/api/detective/generate-scenario', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                scam_category: a.scam_category || 'other',
                techniques: techs.map((t) => t.technique),
                sanitized_theme: a.sanitized_theme || a.summary,
              }),
            });
            setCallConfig({
              lang,
              diff,
              sc: gen.id,
              callerName: gen.caller_name,
              callerOrg: gen.caller_org,
            });
            location.hash = 'call';
          } catch (err) {
            simBtn.disabled = false;
            stBox.innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(err.message)}</span></div>`;
          }
        };
      }
    } catch (e) {
      res.innerHTML = `
        <div class="surface">
          <div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>
          <button class="btn secondary stack-sm" id="det-retry" type="button">${ICON.refresh(15)}Try again</button>
        </div>`;
      const retry = $('#det-retry');
      if (retry) retry.onclick = () => btn.click();
    } finally {
      btn.disabled = false;
    }
  };
}
