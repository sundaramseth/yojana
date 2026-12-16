const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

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

  agentLogin: (phone, password) =>
    request('/api/agent/login', {
      method: 'POST',
      body: JSON.stringify({ phone, password }),
    }),

  getAgentOrders: (status, token) =>
    request(status && status !== 'ALL' ? `/api/agent/orders?status=${status}` : '/api/agent/orders', {
      headers: { Authorization: `Bearer ${token}` },
    }),

  verifyAgentPayment: (trackingCode, token) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/verify-payment`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify({ verified: true }),
    }),

  requestAgentOtp: (trackingCode, token) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/request-otp`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    }),

  updateAgentOrderStatus: (trackingCode, payload, token) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/status`, {
      method: 'PATCH',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify(payload),
    }),

  uploadAgentReceipt: (trackingCode, file, token) => {
    const form = new FormData();
    form.append('file', file);
    return request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/receipt`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    });
  },
};
