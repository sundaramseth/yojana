import { useEffect, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Lock,
  LogOut,
  MessageCircle,
  Upload,
  UserCheck,
} from 'lucide-react';
import { api } from '../api';
import AdminConsolePanels from './AdminConsolePanels';

const QUEUE_TABS = [
  { id: 'PENDING_PAY', labelHi: 'पेमेंट जाँच', labelEn: 'Pending Payment Check' },
  { id: 'READY', labelHi: 'भरने के लिए तैयार', labelEn: 'Ready to Fill' },
  { id: 'OTP_REQUIRED', labelHi: 'OTP बाकी', labelEn: 'OTP Needed' },
  { id: 'COMPLETED', labelHi: 'पूर्ण', labelEn: 'Completed' },
  { id: 'REJECTED', labelHi: 'रद्द', labelEn: 'Rejected' },
  { id: 'ALL', labelHi: 'सभी', labelEn: 'All' },
];

export default function AgentDashboard({ lang, t }) {
  const [token, setToken] = useState(() => localStorage.getItem('yojana_agent_jwt') || '');
  const [agentInfo, setAgentInfo] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem('yojana_agent_info') || 'null');
    } catch {
      return null;
    }
  });
  const [loginForm, setLoginForm] = useState({ phone: '', password: '' });
  const [authError, setAuthError] = useState('');

  const [orders, setOrders] = useState([]);
  const [queueTab, setQueueTab] = useState('PENDING_PAY');
  const [selectedOrder, setSelectedOrder] = useState(null);
  const [copiedKey, setCopiedKey] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [loading, setLoading] = useState(false);

  const loadOrders = async (jwt = token) => {
    if (!jwt) return;
    setLoading(true);
    try {
      const data = await api.getAgentOrders('ALL', jwt);
      setOrders(data);
      if (selectedOrder) {
        const refreshed = data.find((o) => o.tracking_code === selectedOrder.tracking_code);
        if (refreshed) setSelectedOrder(refreshed);
      } else if (data.length > 0) {
        setSelectedOrder(data[0]);
      }
    } catch (err) {
      if (err.message.includes('401') || err.message.includes('टोकन') || err.message.includes('लॉगिन')) {
        handleLogout();
      }
      setAuthError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (token) loadOrders(token);
  }, [token]);

  const handleLogin = async (e) => {
    e.preventDefault();
    setAuthError('');
    try {
      const res = await api.agentLogin(loginForm.phone, loginForm.password);
      localStorage.setItem('yojana_agent_jwt', res.access_token);
      localStorage.setItem('yojana_agent_info', JSON.stringify(res.agent));
      setToken(res.access_token);
      setAgentInfo(res.agent);
    } catch (err) {
      setAuthError(err.message);
    }
  };

  const handleLogout = () => {
    localStorage.removeItem('yojana_agent_jwt');
    localStorage.removeItem('yojana_agent_info');
    setToken('');
    setAgentInfo(null);
    setOrders([]);
    setSelectedOrder(null);
  };

  const copyField = (key, val) => {
    if (!val) return;
    navigator.clipboard.writeText(String(val));
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(''), 1500);
  };

  const handleVerifyPayment = async (code, verified = true) => {
    try {
      const updated = await api.verifyAgentPayment(code, token, verified);
      setSelectedOrder(updated);
      loadOrders(token);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleRequestOtp = async (code) => {
    try {
      const res = await api.requestAgentOtp(code, token);
      window.open(res.whatsapp_url, '_blank', 'noreferrer');
      loadOrders(token);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleStatusUpdate = async (code, newStatus) => {
    try {
      const updated = await api.updateAgentOrderStatus(
        code,
        { status: newStatus, message_hi: statusMsg.trim() || `Status updated to ${newStatus}` },
        token
      );
      setStatusMsg('');
      setSelectedOrder(updated);
      loadOrders(token);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleReceiptUpload = async (code, file) => {
    if (!file) return;
    try {
      const updated = await api.uploadAgentReceipt(code, file, token);
      setSelectedOrder(updated);
      loadOrders(token);
      alert(lang === 'hi' ? 'सरकारी रसीद अपलोड हो गई!' : 'Official receipt uploaded!');
    } catch (err) {
      alert(err.message);
    }
  };

  if (!token) {
    return (
      <div className="max-w-md mx-auto bg-white rounded-2xl border border-[#E2E8F0] p-6 shadow-sm space-y-4">
        <div className="flex items-center gap-2 font-bold text-xl text-[#0F172A]">
          <Lock className="w-5 h-5 text-[#1D4ED8]" /> {t('agentLoginTitle')}
        </div>
        <p className="text-sm text-[#475569]">
          {lang === 'hi'
            ? 'अपने रजिस्टर्ड मोबाइल नंबर और पासवर्ड से लॉगिन करें।'
            : 'Sign in with your registered agent phone and password.'}
        </p>
        {authError && <div className="text-sm text-rose-600 font-medium">{authError}</div>}
        <form onSubmit={handleLogin} className="space-y-3">
          <input
            required
            type="tel"
            placeholder={t('phonePlaceholder')}
            value={loginForm.phone}
            onChange={(e) => setLoginForm({ ...loginForm, phone: e.target.value })}
            className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
          />
          <input
            required
            type="password"
            placeholder="Password"
            value={loginForm.password}
            onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })}
            className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
          />
          <button
            type="submit"
            className="w-full bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold min-h-[48px] rounded-xl text-base"
          >
            {t('agentLoginBtn')}
          </button>
        </form>
      </div>
    );
  }

  const filteredOrders = orders.filter((o) => {
    if (queueTab === 'PENDING_PAY') return o.status === 'SUBMITTED';
    if (queueTab === 'READY') return o.status === 'DOCS_CHECKED' || o.status === 'FILLING';
    if (queueTab === 'OTP_REQUIRED') return o.status === 'OTP_REQUIRED';
    if (queueTab === 'COMPLETED') return o.status === 'COMPLETED';
    if (queueTab === 'REJECTED') return o.status === 'REJECTED';
    return true;
  });

  return (
    <div className="space-y-5">
      {/* Top Bar */}
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <UserCheck className="w-6 h-6 text-[#1D4ED8]" />
          <div>
            <div className="font-bold text-base text-[#0F172A]">
              {agentInfo?.name || 'Agent'} ({agentInfo?.state_scope || 'ALL'})
            </div>
            <div className="text-xs text-[#475569]">{agentInfo?.role?.toUpperCase()}</div>
          </div>
        </div>
        <button
          onClick={handleLogout}
          className="inline-flex items-center gap-1.5 px-3 min-h-[40px] rounded-xl border border-[#E2E8F0] text-sm font-semibold text-rose-700 hover:bg-rose-50"
        >
          <LogOut className="w-4 h-4" /> {t('logoutBtn')}
        </button>
      </div>

      {/* Phase 7 RBAC Admin Console (strictly visible to admin role) */}
      {agentInfo?.role === 'admin' && <AdminConsolePanels token={token} lang={lang} />}

      {/* Queue Tabs */}
      <div className="flex flex-wrap gap-2">
        {QUEUE_TABS.map((qt) => (
          <button
            key={qt.id}
            onClick={() => setQueueTab(qt.id)}
            className={`px-4 min-h-[44px] rounded-xl text-sm font-bold border transition ${
              queueTab === qt.id
                ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                : 'bg-white text-[#475569] border-[#E2E8F0] hover:bg-slate-50'
            }`}
          >
            {lang === 'hi' ? qt.labelHi : qt.labelEn}
          </button>
        ))}
      </div>

      {/* Split-Screen Queue + Detail */}
      <div className="grid lg:grid-cols-12 gap-4">
        {/* Left List */}
        <div className="lg:col-span-5 space-y-2.5">
          {loading ? (
            <div className="bg-white p-6 rounded-2xl border border-[#E2E8F0] text-center text-[#475569]">Loading...</div>
          ) : filteredOrders.length === 0 ? (
            <div className="bg-white p-6 rounded-2xl border border-[#E2E8F0] text-center text-[#475569]">
              {lang === 'hi' ? 'इस क्यू में कोई ऑर्डर नहीं है।' : 'No orders in this queue.'}
            </div>
          ) : (
            filteredOrders.map((o) => (
              <button
                key={o.id}
                onClick={() => setSelectedOrder(o)}
                className={`w-full text-left p-4 rounded-2xl border transition ${
                  selectedOrder?.tracking_code === o.tracking_code
                    ? 'bg-blue-50/70 border-[#1D4ED8]'
                    : 'bg-white border-[#E2E8F0] hover:border-slate-300'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-bold text-[#1D4ED8]">{o.tracking_code}</span>
                  <div className="flex items-center gap-1.5">
                    {o.workflow_status && (
                      <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-blue-50 text-[#1D4ED8] border border-blue-200">
                        {o.workflow_status}
                      </span>
                    )}
                    <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 text-[#0F172A]">
                      {o.payment_status}
                    </span>
                  </div>
                </div>
                <div className="font-bold text-sm text-[#0F172A] mt-1">{o.scheme_name_hi}</div>
                <div className="text-xs text-[#475569] mt-0.5">
                  {o.citizen_name} • {o.citizen_phone}
                </div>
              </button>
            ))
          )}
        </div>

        {/* Right Detail Panel with 1-Click Copy */}
        <div className="lg:col-span-7">
          {selectedOrder ? (
            <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 space-y-4 shadow-sm">
              <div className="flex items-start justify-between flex-wrap gap-2">
                <div>
                  <div className="font-mono text-xs font-bold text-[#1D4ED8]">{selectedOrder.tracking_code}</div>
                  <h3 className="text-lg font-bold text-[#0F172A]">{selectedOrder.scheme_name_hi}</h3>
                </div>
                {selectedOrder.official_url && (
                  <a
                    href={selectedOrder.official_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 bg-[#1D4ED8] text-white text-xs font-bold px-3 min-h-[40px] rounded-xl"
                  >
                    {lang === 'hi' ? 'सरकारी पोर्टल खोलें' : 'Open Portal'} <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                )}
              </div>

              {/* 1-Click Copy Citizen Fields */}
              <div className="grid sm:grid-cols-2 gap-2.5">
                {[
                  { key: 'name', label: 'Citizen Name', val: selectedOrder.citizen_name },
                  { key: 'phone', label: 'Mobile', val: selectedOrder.citizen_phone },
                  { key: 'district', label: 'District / State', val: `${selectedOrder.district || '-'}, ${selectedOrder.state_code}` },
                  { key: 'utr', label: 'UPI UTR', val: selectedOrder.upi_utr || 'Not entered' },
                ].map((f) => (
                  <div key={f.key} className="flex items-center justify-between bg-[#F8FAFC] px-3 py-2 rounded-xl border border-[#E2E8F0]">
                    <div className="truncate pr-2">
                      <div className="text-[11px] text-[#475569]">{f.label}</div>
                      <div className="text-sm font-semibold text-[#0F172A] truncate">{f.val}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => copyField(f.key, f.val)}
                      className="p-2 rounded-lg hover:bg-white text-[#1D4ED8]"
                      title="Copy"
                    >
                      {copiedKey === f.key ? <Check className="w-4 h-4 text-[#15803D]" /> : <Copy className="w-4 h-4" />}
                    </button>
                  </div>
                ))}
              </div>

              {selectedOrder.notes_hi && (
                <div className="bg-[#F8FAFC] p-3 rounded-xl border border-[#E2E8F0] text-sm">
                  <strong>Notes:</strong> {selectedOrder.notes_hi}
                </div>
              )}

              {/* Signed URL Documents */}
              <div className="space-y-2">
                <div className="text-xs font-bold text-[#475569] uppercase">
                  Citizen Documents (5-min Signed URLs)
                </div>
                <div className="flex flex-wrap gap-2">
                  {(selectedOrder.documents || []).map((d) => (
                    <a
                      key={d.id}
                      href={api.resolveUrl(d.signed_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 bg-blue-50 border border-blue-200 text-[#1D4ED8] text-xs font-semibold px-3 py-2 rounded-xl"
                    >
                      <Download className="w-3.5 h-3.5" /> {d.doc_type.replace(/_/g, ' ')}
                    </a>
                  ))}
                  {(!selectedOrder.documents || selectedOrder.documents.length === 0) && (
                    <span className="text-xs text-[#475569]">No documents uploaded.</span>
                  )}
                </div>
              </div>

              {/* Agent Actions */}
              <div className="flex flex-wrap gap-2 pt-2 border-t border-[#E2E8F0]">
                <button
                  type="button"
                  onClick={() => handleVerifyPayment(selectedOrder.tracking_code, true)}
                  className="bg-[#15803D] hover:bg-green-800 text-white text-xs font-bold px-3.5 min-h-[44px] rounded-xl inline-flex items-center gap-1.5"
                >
                  <CheckCircle2 className="w-4 h-4" /> Verify UTR Payment
                </button>
                <button
                  type="button"
                  onClick={() => handleVerifyPayment(selectedOrder.tracking_code, false)}
                  className="bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold px-3.5 min-h-[44px] rounded-xl inline-flex items-center gap-1.5"
                >
                  Reject Payment
                </button>
                <button
                  type="button"
                  onClick={() => handleRequestOtp(selectedOrder.tracking_code)}
                  className="bg-[#EA580C] hover:bg-orange-700 text-white text-xs font-bold px-3.5 min-h-[44px] rounded-xl inline-flex items-center gap-1.5"
                >
                  <MessageCircle className="w-4 h-4" /> Notify Citizen (Portal OTP)
                </button>
              </div>

              {/* Status Update & Receipt Upload */}
              <div className="bg-[#F8FAFC] p-3.5 rounded-xl border border-[#E2E8F0] space-y-3">
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    placeholder={lang === 'hi' ? 'नागरिक के लिए अपडेट संदेश...' : 'Status message for citizen...'}
                    value={statusMsg}
                    onChange={(e) => setStatusMsg(e.target.value)}
                    className="flex-1 min-w-[200px] rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm bg-white"
                  />
                  <select
                    value={selectedOrder.status}
                    onChange={(e) => handleStatusUpdate(selectedOrder.tracking_code, e.target.value)}
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm font-semibold bg-white"
                  >
                    <option value="SUBMITTED">SUBMITTED</option>
                    <option value="DOCS_CHECKED">DOCS_CHECKED</option>
                    <option value="FILLING">FILLING</option>
                    <option value="OTP_REQUIRED">OTP_REQUIRED</option>
                    <option value="COMPLETED">COMPLETED</option>
                    <option value="REJECTED">REJECTED</option>
                  </select>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <label className="cursor-pointer bg-white border border-[#15803D] text-[#15803D] font-bold px-4 min-h-[44px] rounded-xl text-xs inline-flex items-center gap-1.5">
                    <Upload className="w-4 h-4" />
                    {lang === 'hi' ? 'सरकारी रसीद अपलोड (PDF/JPG)' : 'Upload Official Receipt (PDF/JPG)'}
                    <input
                      type="file"
                      accept=".pdf,.jpg,.jpeg,.png"
                      onChange={(e) => handleReceiptUpload(selectedOrder.tracking_code, e.target.files?.[0])}
                      className="hidden"
                    />
                  </label>
                  {selectedOrder.receipt && (
                    <span className="text-xs font-semibold text-[#15803D]">
                      ✅ {selectedOrder.receipt.filename}
                    </span>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div className="bg-white p-8 rounded-2xl border border-[#E2E8F0] text-center text-[#475569]">
              {lang === 'hi' ? 'विवरण देखने के लिए बाईं ओर से ऑर्डर चुनें।' : 'Select an order on the left to view details.'}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
