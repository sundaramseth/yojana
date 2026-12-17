const rawBase = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';
const API_BASE = rawBase.replace(/\/+$/, '');

async function request(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData
    ? { ...(options.headers || {}) }
    : { 'Content-Type': 'application/json', ...(options.headers || {}) };

  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new Error(
      'सर्वर से कनेक्शन नहीं हो पाया (Failed to fetch)। Render फ्री सर्वर जागने में 30-50 सेकंड लेता है—कृपया थोड़ी देर बाद दोबारा कोशिश करें।'
    );
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Server Error' }));
    const msg =
      typeof err.detail === 'string'
        ? err.detail
        : Array.isArray(err.detail)
        ? err.detail[0]?.msg || 'Invalid input'
        : 'Request failed';
    throw new Error(msg);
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
    form.append('file', file, file.name || 'document.jpg');
    return request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'POST',
      body: form,
    });
  },

  attachVaultDoc: (trackingCode, vaultDocId, token) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/attach-vault-doc`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify({ vault_doc_id: vaultDocId }),
    }),

  deleteDocuments: (trackingCode) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'DELETE',
    }),

  confirmPayment: (trackingCode, upiUtr) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/confirm-payment`, {
      method: 'POST',
      body: JSON.stringify({ upi_utr: upiUtr }),
    }),

  // ================= PAYMENTS CONFIG & RAZORPAY =================
  getPaymentConfig: () => request('/api/payments/config'),

  razorpayCreateOrder: (trackingCode) =>
    request(`/api/payments/razorpay/create-order?tracking_code=${encodeURIComponent(trackingCode)}`, {
      method: 'POST',
    }),

  razorpayVerify: (payload) =>
    request('/api/payments/razorpay/verify', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // ================= USER PROFILE & VAULT =================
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

  userListVault: (token) =>
    request('/api/users/me/vault', {
      headers: { Authorization: `Bearer ${token}` },
    }),

  userUploadVaultDoc: (docType, file, token) => {
    const form = new FormData();
    form.append('doc_type', docType);
    form.append('file', file, file.name || 'document.jpg');
    return request('/api/users/me/vault', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    });
  },

  userDeleteVaultDoc: (docId, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${token}` },
    }),

  // ================= AI FORM ASSISTANT =================
  getSchemeDetail: (schemeId) =>
    request(`/api/schemes/${encodeURIComponent(schemeId)}`),

  aiVerifyDocument: (docType, file) => {
    const form = new FormData();
    form.append('doc_type', docType);
    form.append('file', file, file.name || 'document.jpg');
    return request('/api/ai/verify-document', {
      method: 'POST',
      body: form,
    });
  },

  aiChat: (payload) =>
    request('/api/ai/chat', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),


  aiPrepareForm: (payload) =>
    request('/api/ai/prepare-form', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
