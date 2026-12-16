const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'सर्वर एरर' }));
    throw new Error(err.detail || 'अनुरोध असफल रहा');
  }
  return res.json();
}

export const api = {
  getSchemes: (state) =>
    request(state && state !== 'ALL' ? `/api/schemes?state=${state}` : '/api/schemes'),

  checkEligibility: (payload) =>
    request('/api/eligibility', { method: 'POST', body: JSON.stringify(payload) }),

  createApplication: (payload) =>
    request('/api/applications', { method: 'POST', body: JSON.stringify(payload) }),

  trackApplication: (trackingCode) =>
    request(`/api/applications/${encodeURIComponent(trackingCode.trim())}`),

  confirmPayment: (trackingCode, upiUtr) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/confirm-payment`, {
      method: 'POST',
      body: JSON.stringify({ upi_utr: upiUtr }),
    }),

  getAgentOrders: (status) =>
    request(status && status !== 'ALL' ? `/api/agent/orders?status=${status}` : '/api/agent/orders'),

  updateAgentOrderStatus: (trackingCode, payload) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/status`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
};
