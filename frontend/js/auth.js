import { $, api, setTokenProvider } from './api.js';

const TOKEN_KEY = 'chk_token';
let state = {
  uid: null,
  provider: 'local_anonymous',
  isAnonymous: true,
  email: null,
  name: null,
  firebaseEnabled: false,
  firebaseAuth: null,
  firebaseMod: null,
};

export function getAuthState() {
  return state;
}

export async function getAuthToken() {
  if (state.firebaseEnabled && state.firebaseAuth?.currentUser) {
    return await state.firebaseAuth.currentUser.getIdToken();
  }
  return localStorage.getItem(TOKEN_KEY) || '';
}

function updateAuthUI() {
  const lbl = $('#auth-btn-label');
  const mob = $('#mobile-auth-link');
  const heading = $('#dash-heading');

  if (!state.isAnonymous && state.name) {
    if (lbl) lbl.textContent = state.name;
    if (mob) mob.lastChild.textContent = `Account (${state.name})`;
    if (heading) heading.textContent = `Welcome back, ${state.name}`;
  } else {
    if (lbl) lbl.textContent = 'Sign in';
    if (mob) mob.lastChild.textContent = 'Sign in';
    if (heading) heading.textContent = 'Stay prepared before a real scam call arrives';
  }
}

export async function initAuth() {
  setTokenProvider(getAuthToken);
  try {
    const cfg = await fetch('/api/auth/config').then((r) => r.json());
    if (cfg.firebase_enabled && cfg.firebase) {
      try {
        const appMod = await import('https://www.gstatic.com/firebasejs/10.12.5/firebase-app.js');
        const authMod = await import('https://www.gstatic.com/firebasejs/10.12.5/firebase-auth.js');
        const fbApp = appMod.initializeApp(cfg.firebase);
        const fbAuth = authMod.getAuth(fbApp);
        state.firebaseEnabled = true;
        state.firebaseAuth = fbAuth;
        state.firebaseMod = authMod;
      } catch {}
    }
  } catch {}

  const token = localStorage.getItem(TOKEN_KEY);
  if (token) {
    try {
      const me = await api('/api/auth/me');
      state.uid = me.uid;
      state.provider = me.provider;
      state.isAnonymous = me.is_anonymous;
      state.name = me.name || null;
      state.email = me.email || null;
      updateAuthUI();
      return state;
    } catch {
      localStorage.removeItem(TOKEN_KEY);
    }
  }

  const anon = await fetch('/api/auth/anonymous', { method: 'POST' }).then((r) => r.json());
  localStorage.setItem(TOKEN_KEY, anon.token);
  state.uid = anon.uid;
  state.provider = anon.provider;
  state.isAnonymous = true;
  state.name = null;
  state.email = null;
  updateAuthUI();
  return state;
}

export async function registerAccount(name, email, password) {
  const res = await fetch('/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || 'Could not create account.');
  localStorage.setItem(TOKEN_KEY, data.token);
  state.uid = data.uid;
  state.name = data.name;
  state.email = data.email;
  state.provider = data.provider;
  state.isAnonymous = false;
  updateAuthUI();
  return state;
}

export async function loginAccount(email, password) {
  const res = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || 'Invalid email or password.');
  localStorage.setItem(TOKEN_KEY, data.token);
  state.uid = data.uid;
  state.name = data.name;
  state.email = data.email;
  state.provider = data.provider;
  state.isAnonymous = false;
  updateAuthUI();
  return state;
}

export async function resetAnonymousSession() {
  if (state.firebaseEnabled && state.firebaseMod && state.firebaseAuth) {
    try {
      await state.firebaseMod.signOut(state.firebaseAuth);
    } catch {}
  }
  localStorage.removeItem(TOKEN_KEY);
  const anon = await fetch('/api/auth/anonymous', { method: 'POST' }).then((r) => r.json());
  localStorage.setItem(TOKEN_KEY, anon.token);
  state.uid = anon.uid;
  state.provider = anon.provider;
  state.isAnonymous = true;
  state.name = null;
  state.email = null;
  updateAuthUI();
  return state;
}
