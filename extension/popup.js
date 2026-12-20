const API_BASE = 'https://yojana-bgy4.onrender.com';

const loginView = document.getElementById('login-view');
const readyView = document.getElementById('ready-view');
const loginStatus = document.getElementById('login-status');
const fillStatus = document.getElementById('fill-status');
const profileSummary = document.getElementById('profile-summary');

function showError(el, msg) {
  el.textContent = msg;
  el.classList.add('error');
}

function showOk(el, msg) {
  el.textContent = msg;
  el.classList.remove('error');
}

function renderProfile(user) {
  loginView.classList.add('hidden');
  readyView.classList.remove('hidden');
  profileSummary.textContent = '';
  const rows = [
    ['नाम:', user.name || '—'],
    ['मोबाइल:', user.phone || '—'],
    ['राज्य:', `${user.state_code || '—'}${user.district ? ` (${user.district})` : ''}`],
    ['उम्र / लिंग:', `${user.age ?? '—'} / ${user.gender || '—'}`],
    ['वार्षिक आय:', user.annual_income_inr ? `₹${user.annual_income_inr}` : '—'],
  ];
  for (const [label, value] of rows) {
    const row = document.createElement('div');
    row.className = 'profile-row';
    const strong = document.createElement('strong');
    strong.textContent = label + ' ';
    row.appendChild(strong);
    row.appendChild(document.createTextNode(String(value)));
    profileSummary.appendChild(row);
  }
}

// Restore saved session
chrome.storage.local.get(['yojanaUser', 'yojanaToken'], (data) => {
  if (data.yojanaUser && data.yojanaToken) {
    renderProfile(data.yojanaUser);
  }
});

document.getElementById('login-btn').addEventListener('click', async () => {
  const phone = document.getElementById('phone').value.trim();
  const pin = document.getElementById('pin').value.trim();
  if (phone.length < 10 || pin.length < 4) {
    showError(loginStatus, 'सही 10-अंक मोबाइल नंबर और 4-अंक PIN डालें।');
    return;
  }
  showOk(loginStatus, 'लॉगिन हो रहा है...');
  try {
    const res = await fetch(`${API_BASE}/api/users/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone, pin }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'लॉगिन विफल');

    await chrome.storage.local.set({
      yojanaToken: data.access_token,
      yojanaUser: data.user,
    });
    showOk(loginStatus, '');
    renderProfile(data.user);
  } catch (err) {
    showError(loginStatus, err.message || 'सर्वर से कनेक्शन नहीं हुआ।');
  }
});

document.getElementById('logout-btn').addEventListener('click', async () => {
  await chrome.storage.local.remove(['yojanaToken', 'yojanaUser']);
  readyView.classList.add('hidden');
  loginView.classList.remove('hidden');
  fillStatus.textContent = '';
});

document.getElementById('autofill-btn').addEventListener('click', async () => {
  const { yojanaUser } = await chrome.storage.local.get(['yojanaUser']);
  if (!yojanaUser) {
    showError(fillStatus, 'कृपया पहले लॉगिन करें।');
    return;
  }

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id || !tab.url) {
    showError(fillStatus, 'कोई सक्रिय टैब नहीं मिला।');
    return;
  }

  if (!tab.url.includes('.gov.in') && !tab.url.includes('.nic.in')) {
    showError(fillStatus, 'कृपया पहले कोई आधिकारिक .gov.in या .nic.in पोर्टल टैब खोलें।');
    return;
  }

  showOk(fillStatus, 'फॉर्म भरा जा रहा है...');
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: (profile) => {
        window.__YOJANA_PROFILE__ = profile;
      },
      args: [yojanaUser],
    });
    void results;

    const fillRes = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ['autofill.js'],
    });
    const count = fillRes?.[0]?.result ?? 0;
    showOk(
      fillStatus,
      count > 0
        ? `✅ ${count} फील्ड्स ऑटो-फिल हुए! अब CAPTCHA / OTP खुद डालकर Submit करें।`
        : 'इस पेज पर ऑटो-फिल योग्य कोई बॉक्स नहीं मिला — कृपया सीधे फॉर्म पेज खोलें।'
    );
  } catch (err) {
    showError(fillStatus, 'ऑटो-फिल अनुमति नहीं मिली: ' + (err.message || 'error'));
  }
});
