import { $, api, esc, getScenarios } from './api.js';
import { getAuthState, initAuth, loginAccount, registerAccount, resetAnonymousSession } from './auth.js';
import { bindDetectiveControls } from './analyze.js';
import { bindCallControls, getActiveCall, initCallScreen, setCallConfig, teardownCall } from './call.js';
import { bindProgressControls, loadDashboardHome, loadProgress } from './dashboard.js';
import { loadDebrief } from './debrief.js';
import { ICON } from './icons.js';
import { loadSettings } from './settings.js';

let presetPractice = null;

function hydrateIcons() {
  document.querySelectorAll('[data-icon]').forEach((el) => {
    const key = el.dataset.icon;
    const size = Number(el.dataset.size || 18);
    if (key === 'brand') {
      el.innerHTML = ICON.brand;
    } else if (typeof ICON[key] === 'function') {
      el.innerHTML = ICON[key](size);
    }
  });
}

function pickPractice(scenario, difficulty = 'beginner') {
  presetPractice = { scenario, difficulty };
  location.hash = 'setup';
}

async function loadSetup() {
  try {
    const list = await getScenarios();
    let defaults = { default_lang: 'hinglish', default_difficulty: 'beginner' };
    try {
      defaults = await api('/api/settings');
    } catch {}

    const targetScenario = presetPractice?.scenario || list[0]?.id;
    const targetDiff = presetPractice?.difficulty || defaults.default_difficulty || 'beginner';
    const targetLang = defaults.default_lang || 'hinglish';
    presetPractice = null;

    $('#sclist').innerHTML = list
      .map(
        (x) => `
      <label class="opt">
        <input type="radio" name="sc" value="${esc(x.id)}" ${x.id === targetScenario ? 'checked' : ''}>
        <span><b>${esc(x.name)}</b><br><span class="mu small">${esc(x.blurb)}</span></span>
      </label>`
      )
      .join('');

    const langEl = document.querySelector(`[name=lang][value="${targetLang}"]`);
    if (langEl) langEl.checked = true;
    const diffEl = document.querySelector(`[name=diff][value="${targetDiff}"]`);
    if (diffEl) diffEl.checked = true;
  } catch (e) {
    $('#sclist').innerHTML = `<div class="alert-box danger">${ICON.alert(16)}<span>${esc(e.message)}</span></div>`;
  }
}

function closeMobileMenu() {
  const drawer = $('#mobile-drawer');
  const btn = $('#menu-btn');
  drawer.classList.remove('open');
  drawer.hidden = true;
  btn.setAttribute('aria-expanded', 'false');
}

function openAuthModal() {
  const modal = $('#auth-modal');
  const auth = getAuthState();
  const err = $('#auth-err');
  err.hidden = true;
  if (!auth.isAnonymous) {
    $('#auth-form').hidden = true;
    $('.auth-tabs').hidden = true;
    $('#auth-signed-in-box').hidden = false;
    $('#auth-signed-info').textContent = `Signed in as ${auth.name || ''} (${auth.email || auth.uid}). Your name is used automatically in practice calls.`;
  } else {
    $('#auth-form').hidden = false;
    $('.auth-tabs').hidden = false;
    $('#auth-signed-in-box').hidden = true;
  }
  modal.hidden = false;
}

function closeAuthModal() {
  $('#auth-modal').hidden = true;
}

function bindAuthModal() {
  let mode = 'login';
  const setMode = (next) => {
    mode = next;
    const isReg = mode === 'register';
    $('#tab-login').classList.toggle('active', !isReg);
    $('#tab-register').classList.toggle('active', isReg);
    $('#auth-name-wrap').hidden = !isReg;
    $('#auth-name').required = isReg;
    $('#auth-submit').textContent = isReg ? 'Create account' : 'Sign in';
    $('#auth-err').hidden = true;
  };

  $('#auth-btn').onclick = openAuthModal;
  $('#mobile-auth-link').onclick = (e) => {
    e.preventDefault();
    closeMobileMenu();
    openAuthModal();
  };
  $('#auth-close').onclick = closeAuthModal;
  $('#auth-modal').onclick = (e) => {
    if (e.target.id === 'auth-modal') closeAuthModal();
  };
  $('#tab-login').onclick = () => setMode('login');
  $('#tab-register').onclick = () => setMode('register');

  $('#auth-form').onsubmit = async (e) => {
    e.preventDefault();
    const err = $('#auth-err');
    const submit = $('#auth-submit');
    err.hidden = true;
    submit.disabled = true;
    try {
      const email = $('#auth-email').value.trim();
      const pass = $('#auth-pass').value;
      if (mode === 'register') {
        const name = $('#auth-name').value.trim();
        await registerAccount(name, email, pass);
      } else {
        await loginAccount(email, pass);
      }
      closeAuthModal();
      route();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    } finally {
      submit.disabled = false;
    }
  };

  $('#auth-logout-btn').onclick = async () => {
    await resetAnonymousSession();
    closeAuthModal();
    route();
  };
}

function bindGlobalControls() {
  const btn = $('#menu-btn');
  const drawer = $('#mobile-drawer');
  btn.onclick = () => {
    const open = !drawer.classList.contains('open');
    drawer.classList.toggle('open', open);
    drawer.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  };
  drawer.querySelectorAll('a').forEach((a) => {
    if (a.id !== 'mobile-auth-link') a.onclick = closeMobileMenu;
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeMobileMenu();
      closeAuthModal();
    }
  });

  $('#ack').onchange = (e) => ($('#go').disabled = !e.target.checked);
  $('#go').onclick = () => {
    setCallConfig({
      lang: document.querySelector('[name=lang]:checked').value,
      diff: document.querySelector('[name=diff]:checked').value,
      sc: document.querySelector('[name=sc]:checked').value,
    });
    location.hash = 'call';
  };

  bindAuthModal();
  bindCallControls();
  bindDetectiveControls();
  bindProgressControls(() => loadProgress(pickPractice));
}

function route() {
  closeMobileMenu();
  const raw = location.hash.slice(1);
  const [v0, arg] = raw.split('/');
  const aliases = { analyze: 'detective', history: 'progress', '': 'dashboard', landing: 'dashboard' };
  const v = aliases[v0] ?? v0;
  const valid = ['dashboard', 'detective', 'setup', 'call', 'debrief', 'progress', 'help', 'settings'];
  const name = valid.includes(v) ? v : 'dashboard';

  if (name !== 'call' && getActiveCall()) teardownCall();

  document.querySelectorAll('section.v').forEach((s) => s.classList.toggle('on', s.id === 'v-' + name));
  document.querySelectorAll('[data-route]').forEach((a) => a.classList.toggle('active', a.dataset.route === name || (name === 'call' && a.dataset.route === 'setup')));
  scrollTo(0, 0);

  if (name === 'dashboard') {
    loadDashboardHome(pickPractice);
  } else if (name === 'setup') {
    loadSetup();
  } else if (name === 'call') {
    initCallScreen();
  } else if (name === 'debrief' && arg) {
    loadDebrief(arg, (sc, diff) => {
      if (String(sc).startsWith('custom_')) {
        setCallConfig({ lang: 'hinglish', diff: diff || 'beginner', sc });
        location.hash = 'call';
      } else {
        pickPractice(sc, diff || 'beginner');
      }
    });
  } else if (name === 'progress') {
    loadProgress(pickPractice);
  } else if (name === 'settings') {
    loadSettings(openAuthModal);
  }
}

async function boot() {
  hydrateIcons();
  bindGlobalControls();
  await initAuth();
  addEventListener('hashchange', route);
  route();
}

boot();
