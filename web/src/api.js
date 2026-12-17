const rawBase = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';
const API_BASE = rawBase.replace(/\/+$/, '');

async function request(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData
    ? { ...(options.headers || {}) }
    : { 'Content-Type': 'application/json', ...(options.headers || {}) };

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Server Error' }));
    throw new Error(err.detail || 'Request failed');
  }
  return res.json();
}

export const api = {
  resolveUrl: (pathOrUrl) =>
    pathOrUrl.startsWith('http') ? pathOrUrl : `${API_BASE}${pathOrUrl}`,

  getSchemes: ({ state, category, age, gender, income, occupation } = {}) => {
    const params = new URLSearchParams();
    if (state && state !== 'ALL') params.set('state', state);
    if (category && category !== 'all') params.set('category', category);
    if (age !== undefined && age !== '') params.set('age', String(age));
    if (gender && gender !== 'all') params.set('gender', gender);
    if (income !== undefined && income !== '') params.set('income', String(income));
    if (occupation && occupation !== 'all') params.set('occupation', occupation);
    const qs = params.toString();
    return request(qs ? `/api/schemes?${qs}` : '/api/schemes');
  },

  checkEligibility: (payload) =>
    request('/api/eligibility', { method: 'POST', body: JSON.stringify(payload) }),

  createOrder: (payload) =>
    request('/api/applications', { method: 'POST', body: JSON.stringify(payload) }),

  citizenLookup: (phone, trackingCode) =>
    request('/api/citizen/lookup', {
      method: 'POST',
      body: JSON.stringify({ phone, tracking_code: trackingCode.trim() }),
    }),

  getCitizenOrders: (phone) =>
    request(`/api/citizen/orders?phone=${encodeURIComponent(phone.trim())}`),

  trackApplication: (trackingCode) =>
    request(`/api/applications/${encodeURIComponent(trackingCode.trim())}`),

  uploadDocument: (trackingCode, docType, file) => {
    const form = new FormData();
    form.append('doc_type', docType);
    form.append('file', file);
    return request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'POST',
      body: form,
    });
  },

  deleteDocuments: (trackingCode) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'DELETE',
    }),

  confirmPayment: (trackingCode, upiUtr) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/confirm-payment`, {
      method: 'POST',
      body: JSON.stringify({ upi_utr: upiUtr }),
    }),

  // ================= USER PROFILE (v2.0.0) =================
  userRegister: (payload) =>
    request('/api/users/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  userLogin: (phone, pin) =>
    request('/api/users/login', {
      method: 'POST',
      body: JSON.stringify({ phone, pin }),
    }),

  userMe: (token) =>
    request('/api/users/me', {
      headers: { Authorization: `Bearer ${token}` },
    }),

  userUpdate: (payload, token) =>
    request('/api/users/me', {
      method: 'PATCH',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify(payload),
    }),

  userMyOrders: (token) =>
    request('/api/users/me/orders', {
      headers: { Authorization: `Bearer ${token}` },
    }),

  // ================= AI FORM ASSISTANT (v2.0.0) =================
  aiPrepareForm: (payload) =>
    request('/api/ai/prepare-form', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
