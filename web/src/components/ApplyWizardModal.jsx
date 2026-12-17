import { useState } from 'react';
import imageCompression from 'browser-image-compression';
import { QRCodeSVG } from 'qrcode.react';
import {
  Bot,
  CheckCircle2,
  ExternalLink,
  FileText,
  IndianRupee,
  Mic,
  MicOff,
  ShieldCheck,
  Upload,
  X,
  MessageCircle,
} from 'lucide-react';
import { api } from '../api';
import AiAssistantPanel from './AiAssistantPanel';

export default function ApplyWizardModal({
  scheme,
  currentUser = null,
  lang,
  t,
  onClose,
  onGoToTrack,
}) {
  const [step, setStep] = useState(1); // 1: Choose Mode | 2: Info & Docs | 3: Pay & AI Assistant
  const [mode, setMode] = useState('AGENT_PAID'); // SELF_FREE | AGENT_PAID
  const [form, setForm] = useState({
    citizen_name: currentUser?.name || '',
    citizen_phone: currentUser?.phone || '',
    district: currentUser?.district || '',
    notes_hi: '',
    dpdp_consent: false,
  });
  const [pendingDocs, setPendingDocs] = useState([]); // { docType, file, previewUrl, sizeKb }
  const [selectedDocType, setSelectedDocType] = useState(
    scheme.required_documents?.[0] || 'aadhaar_card'
  );
  const [compressing, setCompressing] = useState(false);
  const [listening, setListening] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const [createdOrder, setCreatedOrder] = useState(null);
  const [utrInput, setUtrInput] = useState('');
  const [confirmingUtr, setConfirmingUtr] = useState(false);
  const [showAi, setShowAi] = useState(false);

  const handleFilePick = async (e) => {
    const rawFile = e.target.files?.[0];
    if (!rawFile) return;

    let finalFile = rawFile;
    if (rawFile.type.startsWith('image/')) {
      setCompressing(true);
      try {
        finalFile = await imageCompression(rawFile, {
          maxSizeMB: 0.45,
          maxWidthOrHeight: 1600,
          useWebWorker: true,
        });
      } catch {
        finalFile = rawFile;
      } finally {
        setCompressing(false);
      }
    }

    const previewUrl = finalFile.type.startsWith('image/')
      ? URL.createObjectURL(finalFile)
      : null;
    setPendingDocs((prev) => [
      ...prev,
      {
        docType: selectedDocType,
        file: finalFile,
        previewUrl,
        sizeKb: Math.max(1, Math.round(finalFile.size / 1024)),
      },
    ]);
    e.target.value = '';
  };

  const handleVoiceNote = () => {
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      alert(t('voiceUnsupported'));
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.lang = lang === 'hi' ? 'hi-IN' : 'en-IN';
    recognition.interimResults = false;
    setListening(true);

    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || '';
      setForm((prev) => ({
        ...prev,
        notes_hi: prev.notes_hi ? `${prev.notes_hi} ${transcript}` : transcript,
      }));
      setListening(false);
    };
    recognition.onerror = () => setListening(false);
    recognition.onend = () => setListening(false);
    recognition.start();
  };

  const handleCreateOrder = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      let order = await api.createOrder({
        scheme_id: scheme.id,
        citizen_name: form.citizen_name,
        citizen_phone: form.citizen_phone,
        state_code: scheme.state_code || currentUser?.state_code || 'UP',
        district: form.district || null,
        mode,
        notes_hi: form.notes_hi || null,
        dpdp_consent: form.dpdp_consent,
      });

      for (const item of pendingDocs) {
        order = await api.uploadDocument(
          order.tracking_code,
          item.docType,
          item.file
        );
      }
      setCreatedOrder(order);
      setStep(3);
      if (mode === 'SELF_FREE') {
        setShowAi(true);
      }
    } catch (err) {
      alert(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmUtr = async (e) => {
    e.preventDefault();
    if (!createdOrder || !utrInput.trim()) return;
    setConfirmingUtr(true);
    try {
      const updated = await api.confirmPayment(
        createdOrder.tracking_code,
        utrInput.trim()
      );
      setCreatedOrder(updated);
      setUtrInput('');
      setShowAi(true);
    } catch (err) {
      alert(err.message);
    } finally {
      setConfirmingUtr(false);
    }
  };

  const schemeName = lang === 'hi' ? scheme.name_hi : scheme.name_en;
  const schemeBenefit = lang === 'hi' ? scheme.benefit_hi : scheme.benefit_en;

  const profileForAi = {
    name: form.citizen_name || currentUser?.name,
    phone: form.citizen_phone || currentUser?.phone,
    state_code: scheme.state_code || currentUser?.state_code,
    district: form.district || currentUser?.district,
    age: currentUser?.age,
    gender: currentUser?.gender,
    annual_income_inr: currentUser?.annual_income_inr,
    occupation: currentUser?.occupation,
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-3 sm:p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[92vh] overflow-y-auto p-5 sm:p-6 shadow-2xl border border-[#E2E8F0] relative">
        <button
          onClick={onClose}
          aria-label="Close"
          className="absolute right-4 top-4 p-2 rounded-full text-slate-500 hover:bg-slate-100"
        >
          <X className="w-5 h-5" />
        </button>

        {/* Scheme Header */}
        <div className="pr-8 mb-4">
          <span className="inline-block text-xs font-semibold px-2.5 py-0.5 rounded-full bg-blue-50 text-[#1D4ED8] border border-blue-200">
            {scheme.state_code} • {scheme.category}
          </span>
          <h2 className="text-xl font-bold text-[#0F172A] mt-1.5">{schemeName}</h2>
          <p className="text-sm font-bold text-[#15803D] mt-0.5">{schemeBenefit}</p>
        </div>

        {/* 3-Step Stepper */}
        <div className="grid grid-cols-3 gap-2 mb-6">
          {[
            { num: 1, label: t('step1Title') },
            { num: 2, label: t('step2Title') },
            { num: 3, label: t('step3Title') },
          ].map((item) => (
            <div
              key={item.num}
              className={`text-center py-2 px-2 rounded-xl text-xs font-bold border ${
                step === item.num
                  ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                  : step > item.num
                  ? 'bg-green-50 text-[#15803D] border-green-200'
                  : 'bg-slate-50 text-[#475569] border-[#E2E8F0]'
              }`}
            >
              {item.label}
            </div>
          ))}
        </div>

        {/* STEP 1: CHOOSE MODE */}
        {step === 1 && (
          <div className="space-y-5">
            <div className="grid sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setMode('SELF_FREE')}
                className={`p-4 rounded-2xl border-2 text-left transition min-h-[110px] ${
                  mode === 'SELF_FREE'
                    ? 'border-[#1D4ED8] bg-blue-50/70'
                    : 'border-[#E2E8F0] hover:bg-slate-50'
                }`}
              >
                <div className="font-bold text-base text-[#0F172A] flex items-center gap-2">
                  <FileText className="w-5 h-5 text-[#1D4ED8]" /> {t('selfFree')}
                </div>
                <p className="text-sm text-[#475569] mt-1">
                  {lang === 'hi'
                    ? 'आसान स्टेप-बाय-स्टेप गाइड और सीधा .gov.in लिंक।'
                    : 'Step-by-step checklist & direct .gov.in official link.'}
                </p>
              </button>

              <button
                type="button"
                onClick={() => setMode('AGENT_PAID')}
                className={`p-4 rounded-2xl border-2 text-left transition min-h-[110px] ${
                  mode === 'AGENT_PAID'
                    ? 'border-[#EA580C] bg-orange-50/70'
                    : 'border-[#E2E8F0] hover:bg-slate-50'
                }`}
              >
                <div className="font-bold text-base text-[#0F172A] flex items-center gap-2">
                  <Bot className="w-5 h-5 text-[#EA580C]" /> {t('agentPaid')}
                </div>
                <p className="text-sm text-[#475569] mt-1">
                  {lang === 'hi'
                    ? 'लाइव AI सहायक: 1-क्लिक कॉपी डेटा, आवाज़ में गाइड और रसीद ट्रैकिंग।'
                    : 'Live AI Assistant: 1-click copy fields, voice guide & receipt tracking.'}
                </p>
              </button>
            </div>

            {/* Eligibility & Required Docs Checklist */}
            <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3 text-sm">
              <div>
                <div className="font-bold text-[#0F172A]">
                  {lang === 'hi' ? 'पात्रता:' : 'Eligibility:'}
                </div>
                <p className="text-[#475569]">
                  {lang === 'hi' ? scheme.eligibility_text_hi : scheme.eligibility_text_en}
                </p>
              </div>
              <div>
                <div className="font-bold text-[#0F172A] mb-1">
                  {lang === 'hi' ? 'जरूरी डॉक्यूमेंट्स:' : 'Required Documents:'}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {(scheme.required_documents || []).map((doc) => (
                    <span
                      key={doc}
                      className="text-xs bg-white border border-[#E2E8F0] px-2.5 py-1 rounded-lg text-[#0F172A]"
                    >
                      {doc.replace(/_/g, ' ')}
                    </span>
                  ))}
                </div>
              </div>
            </div>

            {mode === 'SELF_FREE' && (
              <div className="p-4 rounded-xl border border-blue-200 bg-blue-50/50 space-y-2">
                <div className="font-bold text-sm text-[#1D4ED8]">
                  {lang === 'hi' ? 'खुद भरने के आसान स्टेप्स:' : 'Self-Fill Steps:'}
                </div>
                <ol className="list-decimal pl-5 text-sm text-[#0F172A] space-y-1">
                  {(scheme.self_fill_steps_hi || []).map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ol>
                <div className="pt-2">
                  <a
                    href={scheme.official_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-2 bg-[#1D4ED8] hover:bg-blue-800 text-white font-semibold px-4 min-h-[48px] rounded-xl text-sm"
                  >
                    {t('officialSource')} <ExternalLink className="w-4 h-4" />
                  </a>
                </div>
              </div>
            )}

            <button
              type="button"
              onClick={() => setStep(2)}
              className="w-full bg-[#EA580C] hover:bg-orange-700 text-white font-bold min-h-[48px] rounded-xl text-base transition"
            >
              {lang === 'hi'
                ? 'आगे बढ़ें (जानकारी व डॉक्यूमेंट) →'
                : 'Continue to Info & Docs →'}
            </button>
          </div>
        )}

        {/* STEP 2: BASIC INFO + COMPRESSED DOC UPLOAD + VOICE NOTE */}
        {step === 2 && (
          <form onSubmit={handleCreateOrder} className="space-y-4">
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-sm font-medium text-[#0F172A] mb-1">
                  {lang === 'hi' ? 'पूरा नाम *' : 'Full Name *'}
                </label>
                <input
                  required
                  type="text"
                  placeholder={lang === 'hi' ? 'जैसे: रमेश कुमार' : 'e.g. Ramesh Kumar'}
                  value={form.citizen_name}
                  onChange={(e) => setForm({ ...form, citizen_name: e.target.value })}
                  className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-[#0F172A] mb-1">
                  {lang === 'hi'
                    ? 'मोबाइल नंबर (WhatsApp) *'
                    : 'Mobile Number (WhatsApp) *'}
                </label>
                <input
                  required
                  type="tel"
                  minLength={10}
                  placeholder="10-digit mobile"
                  value={form.citizen_phone}
                  onChange={(e) => setForm({ ...form, citizen_phone: e.target.value })}
                  className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-[#0F172A] mb-1">
                {lang === 'hi' ? 'जिला / शहर' : 'District / City'}
              </label>
              <input
                type="text"
                placeholder={
                  lang === 'hi' ? 'जैसे: लखनऊ / भोपाल' : 'e.g. Lucknow / Bhopal'
                }
                value={form.district}
                onChange={(e) => setForm({ ...form, district: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
              />
            </div>

            {/* Notes with Voice Input */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-sm font-medium text-[#0F172A]">
                  {lang === 'hi'
                    ? 'पता या जरूरी बात (वॉइस से भी बोल सकते हैं)'
                    : 'Address or Notes (Voice supported)'}
                </label>
                <button
                  type="button"
                  onClick={handleVoiceNote}
                  className={`inline-flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded-lg border ${
                    listening
                      ? 'bg-rose-50 text-rose-700 border-rose-300'
                      : 'bg-blue-50 text-[#1D4ED8] border-blue-200'
                  }`}
                >
                  {listening ? (
                    <MicOff className="w-3.5 h-3.5" />
                  ) : (
                    <Mic className="w-3.5 h-3.5" />
                  )}
                  {listening ? t('voiceListening') : t('voiceBtn')}
                </button>
              </div>
              <textarea
                rows={2}
                value={form.notes_hi}
                onChange={(e) => setForm({ ...form, notes_hi: e.target.value })}
                placeholder={
                  lang === 'hi'
                    ? 'जैसे: मेरा आधार मोबाइल से लिंक है...'
                    : 'Any extra details...'
                }
                className="w-full rounded-xl border border-[#E2E8F0] p-3 text-base"
              />
            </div>

            {/* Document Upload (Client-side compressed) */}
            {mode === 'AGENT_PAID' && (
              <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3">
                <div className="font-bold text-sm text-[#0F172A]">
                  {lang === 'hi'
                    ? 'डॉक्यूमेंट्स अपलोड करें (ऑटो-कम्प्रैस < 500KB)'
                    : 'Upload Documents (Auto-compressed < 500KB)'}
                </div>
                <div className="flex flex-wrap gap-2">
                  <select
                    value={selectedDocType}
                    onChange={(e) => setSelectedDocType(e.target.value)}
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-sm bg-white"
                  >
                    {(scheme.required_documents || ['aadhaar_card']).map((d) => (
                      <option key={d} value={d}>
                        {d.replace(/_/g, ' ')}
                      </option>
                    ))}
                  </select>
                  <label className="flex-1 min-w-[180px] cursor-pointer bg-white border-2 border-dashed border-[#1D4ED8] rounded-xl px-4 min-h-[48px] flex items-center justify-center gap-2 text-sm font-semibold text-[#1D4ED8] hover:bg-blue-50">
                    <Upload className="w-4 h-4" />
                    {compressing
                      ? t('compressingImg')
                      : lang === 'hi'
                      ? 'फोटो / PDF चुनें'
                      : 'Pick Photo / PDF'}
                    <input
                      type="file"
                      accept=".jpg,.jpeg,.png,.webp,.pdf"
                      capture="environment"
                      onChange={handleFilePick}
                      className="hidden"
                    />
                  </label>
                </div>

                {pendingDocs.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                    {pendingDocs.map((item, idx) => (
                      <div
                        key={idx}
                        className="flex items-center gap-2 bg-white p-2 rounded-lg border border-[#E2E8F0] text-xs"
                      >
                        {item.previewUrl ? (
                          <img
                            src={item.previewUrl}
                            alt={item.docType}
                            className="w-10 h-10 object-cover rounded"
                          />
                        ) : (
                          <FileText className="w-8 h-8 text-[#1D4ED8]" />
                        )}
                        <div className="flex-1 truncate">
                          <div className="font-semibold truncate">
                            {item.docType.replace(/_/g, ' ')}
                          </div>
                          <div className="text-[#475569]">{item.sizeKb} KB</div>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            setPendingDocs((prev) => prev.filter((_, i) => i !== idx))
                          }
                          className="text-rose-600 p-1"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* DPDP Privacy Consent */}
            <label className="flex items-start gap-2.5 text-sm text-[#0F172A] bg-green-50 p-3.5 rounded-xl border border-green-200 cursor-pointer">
              <input
                type="checkbox"
                required
                checked={form.dpdp_consent}
                onChange={(e) => setForm({ ...form, dpdp_consent: e.target.checked })}
                className="mt-1 w-4 h-4"
              />
              <span className="flex items-start gap-1.5">
                <ShieldCheck className="w-5 h-5 text-[#15803D] shrink-0 mt-0.5" />
                <span>{t('dpdpBadge')}</span>
              </span>
            </label>

            <div className="flex gap-3">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="px-4 min-h-[48px] rounded-xl border border-[#E2E8F0] font-semibold text-sm text-[#475569]"
              >
                ← {lang === 'hi' ? 'पीछे' : 'Back'}
              </button>
              <button
                disabled={submitting || compressing}
                type="submit"
                className="flex-1 bg-[#EA580C] hover:bg-orange-700 disabled:opacity-60 text-white font-bold min-h-[48px] rounded-xl text-base transition"
              >
                {submitting
                  ? lang === 'hi'
                    ? 'सेव हो रहा है...'
                    : 'Submitting...'
                  : mode === 'AGENT_PAID'
                  ? lang === 'hi'
                    ? 'आगे बढ़ें (₹50 UPI पेमेंट) →'
                    : 'Proceed to ₹50 UPI Pay →'
                  : lang === 'hi'
                  ? 'मुफ्त ट्रैकिंग कोड बनाएं →'
                  : 'Save Free Tracking ID →'}
              </button>
            </div>
          </form>
        )}

        {/* STEP 3: PAY ₹50 & LAUNCH AI ASSISTANT */}
        {step === 3 && createdOrder && (
          <div className="space-y-4">
            <div className="bg-green-50 border border-green-200 p-4 rounded-2xl space-y-2">
              <div className="flex items-center gap-2 text-[#15803D] font-bold text-lg">
                <CheckCircle2 className="w-6 h-6" />
                {lang === 'hi' ? 'आवेदन सफलतापूर्वक दर्ज हुआ!' : 'Application Created!'}
              </div>
              <div className="text-sm text-[#0F172A]">
                {lang === 'hi' ? 'आपका ट्रैकिंग कोड:' : 'Your Tracking ID:'}{' '}
                <strong className="font-mono text-base bg-white px-2.5 py-1 rounded-lg border border-green-300">
                  {createdOrder.tracking_code}
                </strong>
              </div>
            </div>

            {createdOrder.mode === 'AGENT_PAID' &&
              createdOrder.payment_status === 'PENDING' && (
                <div className="bg-[#F8FAFC] p-4 rounded-2xl border border-[#E2E8F0] space-y-4">
                  <div className="font-bold text-base text-[#0F172A] flex items-center gap-1.5">
                    <IndianRupee className="w-4 h-4 text-[#EA580C]" />
                    {lang === 'hi'
                      ? `₹${createdOrder.fee_inr} UPI पेमेंट करें (QR स्कैन करें या बटन दबाएं)`
                      : `Pay ₹${createdOrder.fee_inr} via UPI (Scan QR or Tap Button)`}
                  </div>
                  {createdOrder.upi_intent_url && (
                    <div className="flex flex-wrap items-center gap-4">
                      <div className="p-2.5 bg-white border border-[#E2E8F0] rounded-xl">
                        <QRCodeSVG value={createdOrder.upi_intent_url} size={130} />
                      </div>
                      <div className="flex-1 space-y-2.5">
                        <a
                          href={createdOrder.upi_intent_url}
                          className="inline-flex items-center justify-center bg-[#15803D] hover:bg-green-800 text-white font-bold text-sm px-5 min-h-[48px] rounded-xl w-full sm:w-auto"
                        >
                          {lang === 'hi'
                            ? 'UPI App से Pay करें (GPay / PhonePe)'
                            : 'Pay with UPI App'}
                        </a>
                        <p className="text-xs text-[#475569]">
                          {lang === 'hi'
                            ? 'पेमेंट के बाद 12-अंक का UTR नंबर नीचे डालें — AI सहायक तुरंत शुरू हो जाएगा:'
                            : 'Enter your 12-digit UTR below after payment to activate AI Assistant:'}
                        </p>
                      </div>
                    </div>
                  )}

                  <form onSubmit={handleConfirmUtr} className="flex flex-wrap gap-2">
                    <input
                      required
                      type="text"
                      placeholder={
                        lang === 'hi' ? '12-अंक का UTR नंबर' : '12-digit UTR number'
                      }
                      value={utrInput}
                      onChange={(e) => setUtrInput(e.target.value)}
                      className="flex-1 min-w-[200px] rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base bg-white"
                    />
                    <button
                      disabled={confirmingUtr}
                      type="submit"
                      className="bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-5 min-h-[48px] rounded-xl text-sm"
                    >
                      {confirmingUtr
                        ? '...'
                        : lang === 'hi'
                        ? 'UTR कन्फर्म करें'
                        : 'Confirm UTR'}
                    </button>
                  </form>
                </div>
              )}

            {createdOrder.payment_status === 'PAID' && (
              <div className="p-4 rounded-xl bg-green-50 border border-green-200 text-sm font-semibold text-[#15803D]">
                ✅{' '}
                {lang === 'hi'
                  ? `₹50 पेमेंट दर्ज हो गया (UTR: ${createdOrder.upi_utr})। AI सहायक अब सक्रिय है!`
                  : `₹50 payment recorded (UTR: ${createdOrder.upi_utr}). AI Assistant is now active!`}
              </div>
            )}

            {showAi && (
              <AiAssistantPanel
                schemeId={scheme.id}
                trackingCode={createdOrder.tracking_code}
                profile={profileForAi}
                lang={lang}
                t={t}
              />
            )}

            <div className="flex flex-wrap gap-3 pt-1">
              <a
                href={`https://wa.me/?text=${encodeURIComponent(
                  `Yojana Sahayak Tracking ID: ${createdOrder.tracking_code} (${schemeName})`
                )}`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 bg-[#15803D] text-white font-semibold px-4 min-h-[48px] rounded-xl text-sm"
              >
                <MessageCircle className="w-4 h-4" />
                {lang === 'hi' ? 'WhatsApp पर सेव करें' : 'Save on WhatsApp'}
              </a>
              <button
                type="button"
                onClick={() => onGoToTrack(createdOrder)}
                className="flex-1 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[48px] rounded-xl text-sm"
              >
                {lang === 'hi' ? 'लाइव स्टेटस देखें →' : 'View Live Status →'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
