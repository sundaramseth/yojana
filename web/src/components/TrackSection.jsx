import { useState } from 'react';
import imageCompression from 'browser-image-compression';
import {
  CheckCircle2,
  Clock,
  Download,
  History,
  Search,
  Trash2,
  Upload,
} from 'lucide-react';
import { api } from '../api';

const TIMELINE_STEPS = [
  { key: 'SUBMITTED', hi: 'आवेदन प्राप्त', en: 'Submitted' },
  { key: 'DOCS_CHECKED', hi: 'डॉक्यूमेंट चेक', en: 'Docs Verified' },
  { key: 'FILLING', hi: 'फॉर्म भरा जा रहा है', en: 'Filling Form' },
  { key: 'OTP_REQUIRED', hi: 'OTP बाकी', en: 'OTP Needed' },
  { key: 'COMPLETED', hi: 'रसीद तैयार', en: 'Receipt Ready' },
];

const STEP_INDEX = {
  SUBMITTED: 0,
  DOCS_CHECKED: 1,
  FILLING: 2,
  OTP_REQUIRED: 3,
  COMPLETED: 4,
  REJECTED: 0,
};

export default function TrackSection({ initialOrder, lang, t }) {
  const [phone, setPhone] = useState(initialOrder?.citizen_phone || '');
  const [code, setCode] = useState(initialOrder?.tracking_code || '');
  const [order, setOrder] = useState(initialOrder || null);
  const [history, setHistory] = useState([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const [docType, setDocType] = useState('aadhaar_card');
  const [uploading, setUploading] = useState(false);

  const handleLookup = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const data = await api.citizenLookup(phone, code);
      setOrder(data);
    } catch (err) {
      setOrder(null);
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleFetchHistory = async () => {
    if (!phone || phone.trim().length < 10) {
      setError(lang === 'hi' ? 'कृपया 10 अंकों का मोबाइल नंबर डालें।' : 'Please enter a 10-digit phone number.');
      return;
    }
    setError('');
    try {
      const list = await api.getCitizenOrders(phone);
      setHistory(list);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleDocUpload = async (e) => {
    const rawFile = e.target.files?.[0];
    if (!rawFile || !order) return;
    setUploading(true);
    try {
      let finalFile = rawFile;
      if (rawFile.type.startsWith('image/')) {
        finalFile = await imageCompression(rawFile, { maxSizeMB: 0.45, maxWidthOrHeight: 1600, useWebWorker: true });
      }
      const updated = await api.uploadDocument(order.tracking_code, docType, finalFile);
      setOrder(updated);
    } catch (err) {
      alert(err.message);
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const handleDeleteDocs = async () => {
    if (!order) return;
    if (!confirm(lang === 'hi' ? 'क्या आप अपने अपलोड किए गए डॉक्यूमेंट्स डिलीट करना चाहते हैं?' : 'Delete your uploaded documents?')) {
      return;
    }
    try {
      const updated = await api.deleteDocuments(order.tracking_code);
      setOrder(updated);
    } catch (err) {
      alert(err.message);
    }
  };

  const currentIdx = order ? (STEP_INDEX[order.status] ?? 0) : 0;

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 sm:p-6 shadow-sm space-y-4">
        <h2 className="text-xl font-bold text-[#0F172A]">{t('trackTitle')}</h2>
        <form onSubmit={handleLookup} className="grid sm:grid-cols-3 gap-3">
          <input
            required
            type="tel"
            placeholder={t('phonePlaceholder')}
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
          />
          <input
            required
            type="text"
            placeholder={t('trackPlaceholder')}
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base uppercase font-mono"
          />
          <button
            disabled={loading}
            type="submit"
            className="bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[48px] rounded-xl text-base flex items-center justify-center gap-2"
          >
            <Search className="w-4 h-4" /> {loading ? '...' : t('lookupBtn')}
          </button>
        </form>

        <div className="flex items-center justify-between flex-wrap gap-2">
          <button
            type="button"
            onClick={handleFetchHistory}
            className="text-sm font-semibold text-[#1D4ED8] hover:underline flex items-center gap-1.5"
          >
            <History className="w-4 h-4" /> {t('myOrdersBtn')}
          </button>
          {error && <span className="text-sm text-rose-600 font-medium">{error}</span>}
        </div>

        {/* Order History Summary List */}
        {history.length > 0 && (
          <div className="pt-3 border-t border-[#E2E8F0] space-y-2">
            <div className="text-xs font-bold text-[#475569] uppercase">
              {lang === 'hi' ? 'आपके पिछले आवेदन:' : 'Your Recent Applications:'}
            </div>
            <div className="grid sm:grid-cols-2 gap-2">
              {history.map((h) => (
                <button
                  key={h.tracking_code}
                  type="button"
                  onClick={async () => {
                    setCode(h.tracking_code);
                    try {
                      const full = await api.citizenLookup(phone, h.tracking_code);
                      setOrder(full);
                      setError('');
                    } catch (err) {
                      setError(err.message);
                    }
                  }}
                  className="text-left p-3 rounded-xl border border-[#E2E8F0] hover:border-[#1D4ED8] bg-[#F8FAFC] transition"
                >
                  <div className="font-mono text-xs font-bold text-[#1D4ED8]">{h.tracking_code}</div>
                  <div className="font-semibold text-sm text-[#0F172A] truncate">
                    {lang === 'hi' ? h.scheme_name_hi : h.scheme_name_en}
                  </div>
                  <div className="text-xs text-[#475569] mt-0.5">{h.status}</div>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Detailed Order Card + Flipkart-Style Visual Timeline */}
      {order && (
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 sm:p-6 shadow-sm space-y-6">
          <div className="flex items-start justify-between flex-wrap gap-3">
            <div>
              <div className="font-mono text-xs font-bold text-[#1D4ED8] bg-blue-50 inline-block px-2.5 py-1 rounded-lg">
                {order.tracking_code}
              </div>
              <h3 className="text-xl font-bold text-[#0F172A] mt-1.5">
                {lang === 'hi' ? order.scheme_name_hi : order.scheme_name_en}
              </h3>
              <p className="text-sm text-[#475569]">
                {order.citizen_name} • {order.district || order.state_code}
              </p>
            </div>
            <span className="text-xs font-bold px-3 py-1.5 rounded-full bg-green-50 text-[#15803D] border border-green-200">
              {order.status}
            </span>
          </div>

          {/* 5-Step Visual Progress Bar */}
          <div className="grid grid-cols-5 gap-1 sm:gap-2">
            {TIMELINE_STEPS.map((st, idx) => {
              const done = idx <= currentIdx && order.status !== 'REJECTED';
              return (
                <div key={st.key} className="flex flex-col items-center text-center">
                  <div
                    className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-bold border-2 ${
                      done
                        ? 'bg-[#15803D] text-white border-[#15803D]'
                        : 'bg-slate-100 text-[#475569] border-[#E2E8F0]'
                    }`}
                  >
                    {done ? <CheckCircle2 className="w-4 h-4" /> : idx + 1}
                  </div>
                  <span className={`text-[11px] sm:text-xs mt-1.5 font-semibold ${done ? 'text-[#15803D]' : 'text-[#475569]'}`}>
                    {lang === 'hi' ? st.hi : st.en}
                  </span>
                </div>
              );
            })}
          </div>

          {/* Official Receipt Download */}
          {order.receipt && (
            <div className="bg-green-50 border border-green-200 p-4 rounded-2xl flex items-center justify-between flex-wrap gap-3">
              <div>
                <div className="font-bold text-base text-[#15803D]">
                  🎉 {lang === 'hi' ? 'सरकारी रसीद तैयार है!' : 'Official Receipt is Ready!'}
                </div>
                <div className="text-xs text-[#475569]">{order.receipt.filename}</div>
              </div>
              <a
                href={api.resolveUrl(order.receipt.signed_url)}
                target="_blank"
                rel="noreferrer"
                className="bg-[#15803D] hover:bg-green-800 text-white font-bold px-4 min-h-[48px] rounded-xl text-sm inline-flex items-center gap-2"
              >
                <Download className="w-4 h-4" /> {t('downloadReceipt')}
              </a>
            </div>
          )}

          {/* Uploaded Documents + Add + DPDP Delete */}
          <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="font-bold text-sm text-[#0F172A]">
                {lang === 'hi' ? `अपलोड किए गए डॉक्यूमेंट्स (${order.documents?.length || 0})` : `Uploaded Documents (${order.documents?.length || 0})`}
              </div>
              {order.documents?.length > 0 && (
                <button
                  type="button"
                  onClick={handleDeleteDocs}
                  className="text-xs text-rose-700 font-semibold hover:underline flex items-center gap-1"
                >
                  <Trash2 className="w-3.5 h-3.5" /> {t('deleteDocsBtn')}
                </button>
              )}
            </div>

            {order.documents?.length > 0 && (
              <div className="grid sm:grid-cols-2 gap-2">
                {order.documents.map((d) => (
                  <a
                    key={d.id}
                    href={api.resolveUrl(d.signed_url)}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center justify-between bg-white px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#1D4ED8] hover:border-[#1D4ED8]"
                  >
                    <span className="truncate">{d.doc_type.replace(/_/g, ' ')} ({d.filename})</span>
                    <Download className="w-3.5 h-3.5 shrink-0 ml-2" />
                  </a>
                ))}
              </div>
            )}

            <div className="flex flex-wrap gap-2 pt-1">
              <select
                value={docType}
                onChange={(e) => setDocType(e.target.value)}
                className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-xs bg-white"
              >
                <option value="aadhaar_card">Aadhaar Card</option>
                <option value="bank_passbook">Bank Passbook</option>
                <option value="income_certificate">Income Certificate</option>
                <option value="samagra_id">Samagra / Ration Card</option>
                <option value="other">Other</option>
              </select>
              <label className="cursor-pointer bg-white border border-[#1D4ED8] text-[#1D4ED8] font-semibold px-4 min-h-[44px] rounded-xl text-xs inline-flex items-center gap-1.5">
                <Upload className="w-3.5 h-3.5" />
                {uploading ? '...' : lang === 'hi' ? 'डॉक्यूमेंट जोड़ें' : 'Add Document'}
                <input
                  type="file"
                  accept=".jpg,.jpeg,.png,.webp,.pdf"
                  onChange={handleDocUpload}
                  className="hidden"
                />
              </label>
            </div>
          </div>

          {/* Activity Logs */}
          <div className="space-y-2">
            <div className="text-xs font-bold text-[#475569] uppercase">
              {lang === 'hi' ? 'अपडेट टाइमलाइन' : 'Timeline Logs'}
            </div>
            {(order.logs || []).map((log, idx) => (
              <div key={idx} className="flex items-start gap-2.5 text-sm bg-[#F8FAFC] p-3 rounded-xl border border-[#E2E8F0]">
                <Clock className="w-4 h-4 text-[#1D4ED8] mt-0.5 shrink-0" />
                <div>
                  <div className="text-[#0F172A]">{log.message_hi}</div>
                  <div className="text-xs text-[#475569] mt-0.5">
                    {new Date(log.created_at).toLocaleString('hi-IN')}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
