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
    const err = await res.json().catch(() => ({ detail: 'सर्वर एरर' }));
    throw new Error(err.detail || 'अनुरोध असफल रहा');
  }
  return res.json();
}

export const api = {
  getDownloadUrl: (relativePath) =>
    relativePath.startsWith('http') ? relativePath : `${API_BASE}${relativePath}`,

  getSchemes: (state) =>
    request(state && state !== 'ALL' ? `/api/schemes?state=${state}` : '/api/schemes'),

  checkEligibility: (payload) =>
    request('/api/eligibility', { method: 'POST', body: JSON.stringify(payload) }),

  createApplication: (payload) =>
    request('/api/applications', { method: 'POST', body: JSON.stringify(payload) }),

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

  getAgentOrders: (status, pin) =>
    request(status && status !== 'ALL' ? `/api/agent/orders?status=${status}` : '/api/agent/orders', {
      headers: { 'X-Agent-Pin': pin },
    }),

  updateAgentOrderStatus: (trackingCode, payload, pin) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/status`, {
      method: 'PATCH',
      headers: { 'X-Agent-Pin': pin },
      body: JSON.stringify(payload),
    }),

  uploadAgentReceipt: (trackingCode, file, pin) => {
    const form = new FormData();
    form.append('file', file);
    return request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/receipt`, {
      method: 'POST',
      headers: { 'X-Agent-Pin': pin },
      body: form,
    });
  },
};
