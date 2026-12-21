import { useEffect, useState } from 'react';
import imageCompression from 'browser-image-compression';
import { QRCodeSVG } from 'qrcode.react';
import {
  Bot,
  CheckCircle2,
  Clock,
  Download,
  History,
  IndianRupee,
  Search,
  Trash2,
  Upload,
} from 'lucide-react';
import { api } from '../api';
import { loadRazorpayScript } from '../utils/razorpay';
import AiAssistantPanel from './AiAssistantPanel';
import BrowserSessionPanel from './BrowserSessionPanel';
import OrderSupportAndReceipt from './OrderSupportAndReceipt';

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

export default function TrackSection({ initialOrder, userToken = '', lang, t }) {
  const [phone, setPhone] = useState(initialOrder?.citizen_phone || '');
  const [code, setCode] = useState(initialOrder?.tracking_code || '');
  const [order, setOrder] = useState(initialOrder || null);
  const [history, setHistory] = useState([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const [docType, setDocType] = useState('aadhaar_front');
  const [uploading, setUploading] = useState(false);

  const [payConfig, setPayConfig] = useState(null);
  const [utrInput, setUtrInput] = useState('');
  const [payError, setPayError] = useState('');
  const [paySuccess, setPaySuccess] = useState('');
  const [submittingUtr, setSubmittingUtr] = useState(false);
  const [razorpayBusy, setRazorpayBusy] = useState(false);
  const [schemeReqDocs, setSchemeReqDocs] = useState([]);
  const [schemeSteps, setSchemeSteps] = useState([]);
  const [showAiPanel, setShowAiPanel] = useState(false);

  useEffect(() => {
    api.getPaymentConfig().then(setPayConfig).catch(() => {});
  }, []);

  useEffect(() => {
    if (initialOrder) {
      setOrder(initialOrder);
      setPhone(initialOrder.citizen_phone || '');
      setCode(initialOrder.tracking_code || '');
    }
  }, [initialOrder]);

  const handleLookup = async (e) => {
    e.preventDefault();
    setError('');
    setPayError('');
    setPaySuccess('');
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
      setError(
        lang === 'hi'
          ? 'कृपया 10 अंकों का मोबाइल नंबर डालें।'
          : 'Please enter a 10-digit phone number.'
      );
      return;
    }
    setError('');
    try {
      const list = await api.getCitizenOrders(phone, userToken);
      setHistory(list);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleRazorpayPay = async () => {
    if (!order) return;
    setPayError('');
    setPaySuccess('');
    setRazorpayBusy(true);
    const authCtx = { token: userToken, orderToken: order.order_token || '' };
    try {
      const ok = await loadRazorpayScript();
      if (!ok || !window.Razorpay) {
        throw new Error(
          lang === 'hi'
            ? 'Razorpay लोड नहीं हो सका। कृपया नीचे UPI QR का उपयोग करें।'
            : 'Could not load Razorpay. Please use the UPI QR below.'
        );
      }
      const orderData = await api.razorpayCreateOrder(order.tracking_code, authCtx);
      const rzp = new window.Razorpay({
        key: orderData.key_id,
        amount: orderData.amount_paise,
        currency: orderData.currency,
        name: payConfig?.merchant_name || 'Yojana Sahayak',
        description: `${order.scheme_name_en || order.scheme_id} (${order.tracking_code})`,
        order_id: orderData.order_id,
        prefill: {
          name: order.citizen_name || '',
          contact: order.citizen_phone || '',
        },
        theme: { color: '#1D4ED8' },
        handler: async (response) => {
          try {
            const verified = await api.razorpayVerify(
              {
                tracking_code: order.tracking_code,
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              },
              authCtx
            );
            setOrder({ ...verified, order_token: order.order_token });
            setPaySuccess(
              lang === 'hi'
                ? 'पेमेंट ऑटो-वेरिफाई हो गया! आपका आवेदन अब आगे बढ़ गया है।'
                : 'Payment auto-verified! Your application is now in progress.'
            );
          } catch (err) {
            setPayError(err.message);
          }
        },
        modal: { ondismiss: () => setRazorpayBusy(false) },
      });
      rzp.on('payment.failed', (resp) => {
        setPayError(resp?.error?.description || 'Payment failed.');
      });
      rzp.open();
    } catch (err) {
      setPayError(err.message);
    } finally {
      setRazorpayBusy(false);
    }
  };

  const handleSubmitUtr = async (e) => {
    e.preventDefault();
    if (!order) return;
    setPayError('');
    setPaySuccess('');
    const digits = utrInput.replace(/\D/g, '');
    if (digits.length !== 12) {
      setPayError(
        lang === 'hi'
          ? 'कृपया ठीक 12-अंक का numeric UPI UTR नंबर डालें (उदाहरण: 412345678901)।'
          : 'Please enter a valid 12-digit numeric UPI UTR number.'
      );
      return;
    }
    setSubmittingUtr(true);
    try {
      const updated = await api.confirmPayment(order.tracking_code, digits, {
        token: userToken,
        orderToken: order.order_token || '',
      });
      setOrder({ ...updated, order_token: order.order_token });
      setUtrInput('');
      setPaySuccess(
        lang === 'hi'
          ? 'UTR सबमिट हो गया! पेमेंट वेरिफिकेशन पेंडिंग है।'
          : 'UTR submitted! Payment verification is pending.'
      );
    } catch (err) {
      setPayError(err.message);
    } finally {
      setSubmittingUtr(false);
    }
  };

  const handleDocUpload = async (e) => {
    const rawFile = e.target.files?.[0];
    if (!rawFile || !order) return;
    setUploading(true);
    try {
      let finalFile = rawFile;
      const isImage =
        rawFile.type.startsWith('image/') || /\.(jpe?g|png|webp)$/i.test(rawFile.name || '');
      if (isImage) {
        const blob = await imageCompression(rawFile, {
          maxSizeMB: 0.45,
          maxWidthOrHeight: 1600,
          useWebWorker: false,
        });
        const ext = rawFile.type === 'image/png' ? 'png' : rawFile.type === 'image/webp' ? 'webp' : 'jpg';
        const safeName = rawFile.name && /\.(jpe?g|png|webp)$/i.test(rawFile.name) ? rawFile.name : `${docType}.${ext}`;
        finalFile = new File([blob], safeName, { type: blob.type || rawFile.type || 'image/jpeg' });
      }
      const updated = await api.uploadDocument(order.tracking_code, docType, finalFile, {
        token: userToken,
        orderToken: order.order_token || '',
      });
      setOrder({ ...updated, order_token: order.order_token });
    } catch (err) {
      alert(err.message);
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const handleDeleteDocs = async () => {
    if (!order) return;
    if (
      !confirm(
        lang === 'hi'
          ? 'क्या आप अपने अपलोड किए गए डॉक्यूमेंट्स डिलीट करना चाहते हैं?'
          : 'Delete your uploaded documents?'
      )
    ) {
      return;
    }
    try {
      const updated = await api.deleteDocuments(order.tracking_code, {
        token: userToken,
        orderToken: order.order_token || '',
      });
      setOrder({ ...updated, order_token: order.order_token });
    } catch (err) {
      alert(err.message);
    }
  };

  useEffect(() => {
    if (!order?.scheme_id) {
      setSchemeReqDocs([]);
      setSchemeSteps([]);
      return;
    }
    const nonFile = new Set(['mobile_number', 'mobile', 'phone_number', 'phone', 'email']);
    api
      .getSchemeDetail(order.scheme_id)
      .then((s) => {
        const raw = s?.required_documents || [];
        const expanded = raw
          .filter((d) => !nonFile.has(String(d || '').trim().toLowerCase()))
          .flatMap((d) => (d === 'aadhaar_card' ? ['aadhaar_front', 'aadhaar_back'] : [d]));
        setSchemeReqDocs(expanded);
        setSchemeSteps(Array.isArray(s?.self_fill_steps_hi) ? s.self_fill_steps_hi : []);
      })
      .catch(() => {
        setSchemeReqDocs([]);
        setSchemeSteps([]);
      });
  }, [order?.scheme_id]);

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
                  <div className="text-xs text-[#475569] mt-0.5">
                    {h.status} • {h.payment_status}
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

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
                  <span
                    className={`text-[11px] sm:text-xs mt-1.5 font-semibold ${
                      done ? 'text-[#15803D]' : 'text-[#475569]'
                    }`}
                  >
                    {lang === 'hi' ? st.hi : st.en}
                  </span>
                </div>
              );
            })}
          </div>

          {/* RESUME / COMPLETE PAYMENT PANEL (when PENDING) */}
          {order.mode === 'AGENT_PAID' && order.payment_status === 'PENDING' && (
            <div className="bg-orange-50/70 border-2 border-[#EA580C] p-4 sm:p-5 rounded-2xl space-y-4">
              <div className="font-bold text-base text-[#0F172A] flex items-center gap-1.5">
                <IndianRupee className="w-5 h-5 text-[#EA580C]" />
                {lang === 'hi'
                  ? `₹${order.fee_inr} पेमेंट बाकी है — यहाँ से पूरा करें`
                  : `Payment of ₹${order.fee_inr} is Pending — Complete Here`}
              </div>

              {payConfig?.razorpay_enabled && (
                <button
                  type="button"
                  disabled={razorpayBusy}
                  onClick={handleRazorpayPay}
                  className="w-full inline-flex items-center justify-center gap-2 bg-[#15803D] hover:bg-green-800 disabled:opacity-60 text-white font-bold px-5 min-h-[50px] rounded-xl text-base shadow-sm"
                >
                  <IndianRupee className="w-5 h-5" />
                  {razorpayBusy
                    ? '...'
                    : lang === 'hi'
                    ? `₹${order.fee_inr} ऑनलाइन पे करें (Auto-Verify UPI)`
                    : `Pay ₹${order.fee_inr} Online (Auto-Verify UPI)`}
                </button>
              )}

              <div className="flex flex-wrap items-center gap-4 pt-1">
                <div className="p-2 bg-white border border-[#E2E8F0] rounded-xl">
                  {payConfig?.merchant_qr_url ? (
                    <img src={payConfig.merchant_qr_url} alt="UPI QR" className="w-28 h-28 object-contain" />
                  ) : order.upi_intent_url ? (
                    <QRCodeSVG value={order.upi_intent_url} size={110} />
                  ) : null}
                </div>
                <div className="flex-1 space-y-2">
                  {order.upi_intent_url && (
                    <a
                      href={order.upi_intent_url}
                      className="inline-flex items-center justify-center bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold text-sm px-4 min-h-[44px] rounded-xl"
                    >
                      {lang === 'hi' ? 'UPI App से Pay करें' : 'Pay via UPI App'}
                    </a>
                  )}
                  <p className="text-xs text-[#475569]">
                    {lang === 'hi'
                      ? 'अगर आप पहले ही QR से पेमेंट कर चुके हैं, तो नीचे अपना 12-अंक का UTR नंबर डालें:'
                      : 'Already paid via QR? Enter your 12-digit UTR number below:'}
                  </p>
                </div>
              </div>

              <form onSubmit={handleSubmitUtr} className="flex flex-wrap gap-2">
                <input
                  required
                  type="text"
                  inputMode="numeric"
                  maxLength={12}
                  placeholder={lang === 'hi' ? '12-अंक का numeric UTR नंबर' : '12-digit numeric UTR'}
                  value={utrInput}
                  onChange={(e) => {
                    setUtrInput(e.target.value.replace(/\D/g, ''));
                    setPayError('');
                  }}
                  className="flex-1 min-w-[200px] rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base bg-white font-mono"
                />
                <button
                  disabled={submittingUtr}
                  type="submit"
                  className="bg-[#EA580C] hover:bg-orange-700 text-white font-bold px-5 min-h-[48px] rounded-xl text-sm"
                >
                  {submittingUtr ? '...' : lang === 'hi' ? 'UTR सबमिट करें' : 'Submit UTR'}
                </button>
              </form>

              {payError && <div className="text-xs font-bold text-rose-700">{payError}</div>}
              {paySuccess && <div className="text-xs font-bold text-[#15803D]">{paySuccess}</div>}
            </div>
          )}

          {order.payment_status === 'VERIFICATION_PENDING' && (
            <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-sm text-amber-950">
              ⏳{' '}
              {lang === 'hi'
                ? `आपका UTR (${order.upi_utr}) दर्ज हो चुका है और पेमेंट वेरिफिकेशन पेंडिंग है। वेरिफाई होते ही फॉर्म आगे बढ़ जाएगा।`
                : `Your UTR (${order.upi_utr}) is submitted and pending verification.`}
            </div>
          )}

          {order.payment_status === 'PAID' && (
            <div className="p-4 rounded-xl bg-green-50 border border-green-200 text-sm font-semibold text-[#15803D]">
              ✅{' '}
              {lang === 'hi'
                ? `₹${order.fee_inr} पेमेंट वेरिफाई हो चुका है (Ref: ${order.upi_utr})।`
                : `₹${order.fee_inr} payment verified (Ref: ${order.upi_utr}).`}
            </div>
          )}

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

          {/* AI Assistant + Scheme Document Checklist */}
          <div className="bg-blue-50/50 border border-blue-200 p-4 rounded-2xl space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-bold text-sm text-[#1D4ED8] flex items-center gap-1.5">
                <Bot className="w-4 h-4" />
                {lang === 'hi' ? 'योजना डॉक्यूमेंट चेकलिस्ट व AI मदद' : 'Document Checklist & AI Help'}
              </div>
              <button
                type="button"
                onClick={() => setShowAiPanel((v) => !v)}
                className="bg-[#EA580C] hover:bg-orange-700 text-white font-bold px-3.5 min-h-[38px] rounded-xl text-xs inline-flex items-center gap-1.5"
              >
                <Bot className="w-4 h-4" />
                {showAiPanel
                  ? lang === 'hi'
                    ? 'AI सहायक छिपाएं'
                    : 'Hide AI Assistant'
                  : lang === 'hi'
                  ? 'AI चैट व गाइड खोलें'
                  : 'Open AI Chat & Guide'}
              </button>
            </div>

            {schemeReqDocs.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {schemeReqDocs.map((docKey) => {
                  const uploaded = (order.documents || []).some(
                    (d) => d.doc_type === docKey || (docKey.startsWith('aadhaar_') && d.doc_type === 'aadhaar_card')
                  );
                  return (
                    <span
                      key={docKey}
                      className={`text-xs font-semibold px-2.5 py-1 rounded-lg border ${
                        uploaded
                          ? 'bg-green-50 text-[#15803D] border-green-300'
                          : 'bg-amber-50 text-amber-900 border-amber-300'
                      }`}
                    >
                      {uploaded ? '✅' : '⚠️'} {docKey.replace(/_/g, ' ')}
                    </span>
                  );
                })}
              </div>
            )}

            {showAiPanel && (
              <div className="pt-2">
                <AiAssistantPanel
                  schemeId={order.scheme_id}
                  trackingCode={order.tracking_code}
                  profile={{
                    name: order.citizen_name,
                    phone: order.citizen_phone,
                    state_code: order.state_code,
                    district: order.district,
                  }}
                  userToken={userToken}
                  lang={lang}
                  t={t}
                />
              </div>
            )}
          </div>

          {/* Phase 5: Website-Controlled Isolated Cloud Browser Session */}
          <BrowserSessionPanel
            trackingCode={order.tracking_code}
            officialUrl={order.official_url || ''}
            guidedSteps={schemeSteps}
            citizenProfile={{
              name: order.citizen_name,
              phone: order.citizen_phone,
              state_code: order.state_code,
              district: order.district,
            }}
            userToken={userToken}
            lang={lang}
          />

          {/* Phase 7: Workflow Status, Pending Actions, ₹50 Receipt, Refunds & Support */}
          <OrderSupportAndReceipt
            order={order}
            userToken={userToken}
            lang={lang}
            onOrderRefresh={() => {
              if (order?.tracking_code) {
                api
                  .trackApplication(order.tracking_code, { token: userToken })
                  .then((fresh) => setOrder(fresh))
                  .catch(() => {});
              }
            }}
          />

          {/* Uploaded Documents + Add + DPDP Delete */}
          <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="font-bold text-sm text-[#0F172A]">
                {lang === 'hi'
                  ? `अपलोड किए गए डॉक्यूमेंट्स (${order.documents?.length || 0})`
                  : `Uploaded Documents (${order.documents?.length || 0})`}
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
                    <span className="truncate">
                      {d.doc_type.replace(/_/g, ' ')} ({d.filename})
                    </span>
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
                <option value="aadhaar_front">Aadhaar Front (आगे का हिस्सा)</option>
                <option value="aadhaar_back">Aadhaar Back (पीछे का हिस्सा)</option>
                <option value="passport_photo">Passport Photo</option>
                <option value="previous_marksheet">Previous Marksheet</option>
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
                  accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"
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
              <div
                key={idx}
                className="flex items-start gap-2.5 text-sm bg-[#F8FAFC] p-3 rounded-xl border border-[#E2E8F0]"
              >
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
