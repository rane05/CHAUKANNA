export const $ = (s) => document.querySelector(s);

export const esc = (s) =>
  String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

export const fmt = (s) =>
  `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

export const OUTCOME_LABELS = {
  verified_independently: 'Verified independently',
  identified_scam: 'Spotted the scam',
  hung_up: 'Hung up',
  stayed_unsure: 'Stayed unsure',
  partially_complied: 'Partly complied',
  fully_complied: 'Fully complied',
};

let authTokenProvider = async () => localStorage.getItem('chk_token') || '';

export function setTokenProvider(fn) {
  authTokenProvider = fn;
}

export async function api(path, opts = {}) {
  const token = await authTokenProvider();
  const headers = new Headers(opts.headers || {});
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...opts, headers });
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(json.detail || resp.statusText);
  }
  return json;
}

let cachedScenarios = null;
export async function getScenarios() {
  if (!cachedScenarios) {
    cachedScenarios = await api('/api/scenarios');
  }
  return cachedScenarios;
}
