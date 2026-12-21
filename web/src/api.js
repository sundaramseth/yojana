const rawBase = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';
const API_BASE = rawBase.replace(/\/+$/, '');

function authHeaders({ token = '', orderToken = '' } = {}) {
  const h = {};
  if (token) h.Authorization = `Bearer ${token}`;
  if (orderToken) h['X-Order-Token'] = orderToken;
  return h;
}

export function getStoredOrderToken(trackingCode) {
  if (!trackingCode) return '';
  try {
    return sessionStorage.getItem(`yojana_order_tok_${trackingCode.toUpperCase()}`) || '';
  } catch {
    return '';
  }
}

export function saveOrderToken(trackingCode, token) {
  if (!trackingCode || !token) return;
  try {
    sessionStorage.setItem(`yojana_order_tok_${trackingCode.toUpperCase()}`, token);
  } catch {
    // ignore storage errors
  }
}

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
      'सर्वर से कनेक्शन नहीं हो पाया (Failed to fetch)। कृपया थोड़ी देर बाद दोबारा कोशिश करें।'
    );
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Server Error' }));
    const msg =
      typeof err?.error?.message === 'string'
        ? err.error.message
        : typeof err?.detail === 'string'
        ? err.detail
        : Array.isArray(err?.detail)
        ? err.detail[0]?.msg || 'Invalid input'
        : 'Request failed';
    const e = new Error(msg);
    e.status = res.status;
    e.code = err?.error?.code || 'HTTP_ERROR';
    throw e;
  }
  return res.json();
}

export const api = {
  resolveUrl: (pathOrUrl) =>
    pathOrUrl && pathOrUrl.startsWith('http') ? pathOrUrl : `${API_BASE}${pathOrUrl}`,

  // ================= SCHEMES & ELIGIBILITY =================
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

  getSchemeDetail: (schemeId) =>
    request(`/api/schemes/${encodeURIComponent(schemeId)}`),

  checkEligibility: (payload) =>
    request('/api/eligibility', { method: 'POST', body: JSON.stringify(payload) }),

  // ================= APPLICATIONS & TRACKING =================
  createOrder: async (payload, token = '') => {
    const order = await request('/api/applications', {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    });
    if (order?.tracking_code && order?.order_token) {
      saveOrderToken(order.tracking_code, order.order_token);
    }
    return order;
  },

  citizenLookup: async (phone, trackingCode) => {
    const order = await request('/api/citizen/lookup', {
      method: 'POST',
      body: JSON.stringify({ phone, tracking_code: trackingCode.trim() }),
    });
    if (order?.tracking_code && order?.order_token) {
      saveOrderToken(order.tracking_code, order.order_token);
    }
    return order;
  },

  getCitizenOrders: (phone, token = '') =>
    request(`/api/citizen/orders?phone=${encodeURIComponent((phone || '').trim())}`, {
      headers: authHeaders({ token }),
    }),

  trackApplication: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/applications/${encodeURIComponent(trackingCode.trim())}`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  uploadDocument: (trackingCode, docType, file, { token = '', orderToken = '' } = {}) => {
    const form = new FormData();
    form.append('doc_type', docType);
    form.append('file', file, file.name || 'document.jpg');
    return request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: form,
    });
  },

  attachVaultDoc: (trackingCode, vaultDocId, token) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/attach-vault-doc`, {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify({ vault_doc_id: vaultDocId }),
    }),

  deleteDocuments: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/documents`, {
      method: 'DELETE',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  confirmPayment: (trackingCode, upiUtr, { token = '', orderToken = '' } = {}) =>
    request(`/api/applications/${encodeURIComponent(trackingCode)}/confirm-payment`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({ upi_utr: upiUtr }),
    }),

  // ================= PAYMENTS CONFIG & RAZORPAY =================
  getPaymentConfig: () => request('/api/payments/config'),

  razorpayCreateOrder: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/payments/razorpay/create-order?tracking_code=${encodeURIComponent(trackingCode)}`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  razorpayVerify: (payload, { token = '', orderToken = '' } = {}) =>
    request('/api/payments/razorpay/verify', {
      method: 'POST',
      headers: authHeaders({
        token,
        orderToken: orderToken || getStoredOrderToken(payload?.tracking_code),
      }),
      body: JSON.stringify(payload),
    }),

  // ================= USER PROFILE, VAULT & CONSENTS =================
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

  userLogout: (token) =>
    request('/api/users/logout', {
      method: 'POST',
      headers: authHeaders({ token }),
    }),

  userMe: (token) =>
    request('/api/users/me', {
      headers: authHeaders({ token }),
    }),

  userUpdate: (payload, token) =>
    request('/api/users/me', {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  userMyOrders: (token) =>
    request('/api/users/me/orders', {
      headers: authHeaders({ token }),
    }),

  getVaultCategories: () => request('/api/vault/categories'),

  userListVault: (token, category = '') => {
    const qs = category && category !== 'all' ? `?category=${encodeURIComponent(category)}` : '';
    return request(`/api/users/me/vault${qs}`, {
      headers: authHeaders({ token }),
    });
  },

  userUploadVaultDoc: (docType, file, token, options = {}) => {
    const form = new FormData();
    form.append('doc_type', docType);
    if (options.category) form.append('category', options.category);
    if (options.retentionDays) form.append('retention_days', String(options.retentionDays));
    if (options.ocrConsent !== undefined) form.append('ocr_consent', String(Boolean(options.ocrConsent)));
    if (options.autoExtract !== undefined) form.append('auto_extract', String(Boolean(options.autoExtract)));
    if (options.allowDuplicate !== undefined) form.append('allow_duplicate', String(Boolean(options.allowDuplicate)));
    form.append('file', file, file.name || 'document.jpg');
    return request('/api/users/me/vault', {
      method: 'POST',
      headers: authHeaders({ token }),
      body: form,
    });
  },

  userPreviewVaultDoc: (docId, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}/preview`, {
      headers: authHeaders({ token }),
    }),

  userUpdateVaultRetention: (docId, retentionDays, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}/retention`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify({ retention_days: Number(retentionDays) }),
    }),

  userDeleteVaultDoc: (docId, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}`, {
      method: 'DELETE',
      headers: authHeaders({ token }),
    }),

  userExtractVaultDoc: (docId, token, grantOcrConsent = true) =>
    request(
      `/api/users/me/vault/${encodeURIComponent(docId)}/extract?grant_ocr_consent=${Boolean(grantOcrConsent)}`,
      {
        method: 'POST',
        headers: authHeaders({ token }),
      }
    ),

  userGetVaultExtraction: (docId, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}/extraction`, {
      headers: authHeaders({ token }),
    }),

  userReviewVaultExtraction: (docId, payload, token) =>
    request(`/api/users/me/vault/${encodeURIComponent(docId)}/extraction`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  userVerifiedProfile: (token) =>
    request('/api/users/me/verified-profile', {
      headers: authHeaders({ token }),
    }),

  recordConsent: (payload, token = '') =>
    request('/api/consents', {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  // ================= AI FORM ASSISTANT =================
  aiVerifyDocument: (docType, file, aiConsent = false) => {
    const form = new FormData();
    form.append('doc_type', docType);
    form.append('ai_consent', String(Boolean(aiConsent)));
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

  aiPrepareForm: (payload, { token = '', orderToken = '' } = {}) =>
    request('/api/ai/prepare-form', {
      method: 'POST',
      headers: authHeaders({
        token,
        orderToken: orderToken || getStoredOrderToken(payload?.tracking_code),
      }),
      body: JSON.stringify(payload),
    }),

  // ================= AGENT & ADMIN OPS =================
  agentLogin: (phone, password) =>
    request('/api/agent/login', {
      method: 'POST',
      body: JSON.stringify({ phone, password }),
    }),

  getAgentOrders: (status = 'ALL', token = '') => {
    const qs = status && status !== 'ALL' ? `?status=${encodeURIComponent(status)}` : '';
    return request(`/api/agent/orders${qs}`, {
      headers: authHeaders({ token }),
    });
  },

  verifyAgentPayment: (trackingCode, token, verified = true, noteHi = undefined) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/verify-payment`, {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify({ verified, ...(noteHi ? { note_hi: noteHi } : {}) }),
    }),

  requestAgentOtp: (trackingCode, token) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/request-otp`, {
      method: 'POST',
      headers: authHeaders({ token }),
    }),

  updateAgentOrderStatus: (trackingCode, payload, token) =>
    request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/status`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  uploadAgentReceipt: (trackingCode, file, token) => {
    const form = new FormData();
    form.append('file', file, file.name || 'receipt.pdf');
    return request(`/api/agent/orders/${encodeURIComponent(trackingCode)}/receipt`, {
      method: 'POST',
      headers: authHeaders({ token }),
      body: form,
    });
  },

  // ================= PHASE 5: CLOUD BROWSER SESSIONS =================
  browserListOrderSessions: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/by-order/${encodeURIComponent(trackingCode)}`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  browserStartSession: (payload, { token = '', orderToken = '' } = {}) =>
    request('/api/browser/sessions', {
      method: 'POST',
      headers: authHeaders({
        token,
        orderToken: orderToken || getStoredOrderToken(payload?.tracking_code),
      }),
      body: JSON.stringify(payload),
    }),

  browserGetSession: (sessionId, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  browserNavigate: (sessionId, url, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}/navigate`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({ url }),
    }),

  browserInspect: (sessionId, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}/inspect`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  browserScreenshotBlob: async (sessionId, trackingCode, { token = '', orderToken = '' } = {}) => {
    const res = await fetch(`${API_BASE}/api/browser/sessions/${encodeURIComponent(sessionId)}/screenshot`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      cache: 'no-store',
    });
    if (!res.ok) {
      throw new Error('Screenshot unavailable');
    }
    return res.blob();
  },

  browserFillSafe: (sessionId, fields, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}/fill-safe`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({ fields }),
    }),

  browserSubmitUserInput: (sessionId, payload, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}/user-input`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify(payload),
    }),

  browserClickAction: (sessionId, payload, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}/action`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify(payload),
    }),

  browserCloseSession: (sessionId, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/browser/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  // ================= PHASE 6: FORM AUTOMATION & 3-WAY REVIEW =================
  automationListPortals: () => request('/api/automation/portals'),

  automationAnalyzeAndMap: (sessionId, trackingCode, { token = '', orderToken = '', portalId = '' } = {}) =>
    request(`/api/automation/sessions/${encodeURIComponent(sessionId)}/analyze-and-map`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify(portalId ? { portal_id: portalId } : {}),
    }),

  automationAutofill: (
    sessionId,
    trackingCode,
    { token = '', orderToken = '', portalId = '', includeFileUploads = true } = {}
  ) =>
    request(`/api/automation/sessions/${encodeURIComponent(sessionId)}/autofill`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({
        ...(portalId ? { portal_id: portalId } : {}),
        include_file_uploads: Boolean(includeFileUploads),
      }),
    }),

  automationStep: (sessionId, direction, trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/automation/sessions/${encodeURIComponent(sessionId)}/step`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({ direction }),
    }),

  automationVerify: (sessionId, trackingCode, { token = '', orderToken = '', portalId = '' } = {}) =>
    request(`/api/automation/sessions/${encodeURIComponent(sessionId)}/verify`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify(portalId ? { portal_id: portalId } : {}),
    }),

  automationApproveReview: (
    sessionId,
    reviewSnapshotHash,
    statementAccepted,
    trackingCode,
    { token = '', orderToken = '' } = {}
  ) =>
    request(`/api/automation/sessions/${encodeURIComponent(sessionId)}/approve-review`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({
        review_snapshot_hash: reviewSnapshotHash,
        statement_accepted: Boolean(statementAccepted),
      }),
    }),

  // ================= PHASE 7: PAYMENTS, RECEIPTS, REFUNDS & SUPPORT =================
  getPaymentDetails: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/payments/orders/${encodeURIComponent(trackingCode)}`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  getPaymentReceipt: (trackingCode, { token = '', orderToken = '' } = {}) =>
    request(`/api/payments/orders/${encodeURIComponent(trackingCode)}/receipt`, {
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
    }),

  requestPaymentRefund: (trackingCode, reason, { token = '', orderToken = '' } = {}) =>
    request(`/api/payments/orders/${encodeURIComponent(trackingCode)}/refund-request`, {
      method: 'POST',
      headers: authHeaders({ token, orderToken: orderToken || getStoredOrderToken(trackingCode) }),
      body: JSON.stringify({ reason }),
    }),

  createSupportTicket: (payload, token = '') =>
    request('/api/support', {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  listMySupportTickets: (token) =>
    request('/api/support/my', {
      headers: authHeaders({ token }),
    }),

  // ================= PHASE 7: ADMIN DASHBOARD (RBAC) =================
  adminOverview: (token) =>
    request('/api/admin/overview', { headers: authHeaders({ token }) }),

  adminListPayments: (status = 'ALL', token) => {
    const qs = status && status !== 'ALL' ? `?status=${encodeURIComponent(status)}` : '';
    return request(`/api/admin/payments${qs}`, { headers: authHeaders({ token }) });
  },

  adminProcessRefund: (refundId, payload, token) =>
    request(`/api/admin/payments/refunds/${encodeURIComponent(refundId)}/process`, {
      method: 'POST',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  adminListFailedApps: (token) =>
    request('/api/admin/applications/failed', { headers: authHeaders({ token }) }),

  adminUpdateWorkflowStatus: (trackingCode, payload, token) =>
    request(`/api/admin/applications/${encodeURIComponent(trackingCode)}/workflow-status`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  adminListSchemes: (token) =>
    request('/api/admin/schemes', { headers: authHeaders({ token }) }),

  adminUpdateScheme: (schemeId, payload, token) =>
    request(`/api/admin/schemes/${encodeURIComponent(schemeId)}`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  adminListPortals: (token) =>
    request('/api/admin/portals', { headers: authHeaders({ token }) }),

  adminUpdatePortal: (portalId, payload, token) =>
    request(`/api/admin/portals/${encodeURIComponent(portalId)}`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  adminListSupport: (status = 'ALL', token) => {
    const qs = status && status !== 'ALL' ? `?status=${encodeURIComponent(status)}` : '';
    return request(`/api/admin/support${qs}`, { headers: authHeaders({ token }) });
  },

  adminUpdateSupport: (ticketId, payload, token) =>
    request(`/api/admin/support/${encodeURIComponent(ticketId)}`, {
      method: 'PATCH',
      headers: authHeaders({ token }),
      body: JSON.stringify(payload),
    }),

  adminAuditLogs: (token, limit = 100) =>
    request(`/api/admin/audit-logs?limit=${encodeURIComponent(String(limit))}`, {
      headers: authHeaders({ token }),
    }),
};
