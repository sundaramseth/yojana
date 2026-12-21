import { useEffect, useState } from 'react';
import imageCompression from 'browser-image-compression';
import { QRCodeSVG } from 'qrcode.react';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ExternalLink,
  FileText,
  FolderLock,
  IndianRupee,
  Mic,
  MicOff,
  ShieldCheck,
  Upload,
  X,
  MessageCircle,
} from 'lucide-react';
import { api } from '../api';
import { loadRazorpayScript } from '../utils/razorpay';
import AiAssistantPanel from './AiAssistantPanel';

const DOC_META = {
  aadhaar_front: { hi: 'आधार कार्ड (आगे का हिस्सा / Front)', en: 'Aadhaar Card (Front Side)', dim: '≤ 1600px • JPG/PNG/WEBP/PDF' },
  aadhaar_back: { hi: 'आधार कार्ड (पीछे का हिस्सा / Back)', en: 'Aadhaar Card (Back Side)', dim: '≤ 1600px • JPG/PNG/WEBP/PDF' },
  aadhaar_card: { hi: 'आधार कार्ड', en: 'Aadhaar Card', dim: '≤ 1600px • JPG/PNG/PDF' },
  passport_photo: { hi: 'पासपोर्ट साइज़ फोटो', en: 'Passport Size Photo', dim: 'Auto 400×500px • JPG/PNG' },
  previous_marksheet: { hi: 'पिछली मार्कशीट', en: 'Previous Marksheet', dim: '≤ 1600px • JPG/PNG/PDF' },
  income_certificate: { hi: 'आय प्रमाण पत्र', en: 'Income Certificate', dim: '≤ 1600px • JPG/PNG/PDF' },
  caste_certificate: { hi: 'जाति प्रमाण पत्र', en: 'Caste Certificate', dim: '≤ 1600px • JPG/PNG/PDF' },
  domicile_certificate: { hi: 'निवास प्रमाण पत्र', en: 'Domicile Certificate', dim: '≤ 1600px • JPG/PNG/PDF' },
  bank_passbook: { hi: 'बैंक पासबुक', en: 'Bank Passbook', dim: '≤ 1600px • JPG/PNG/PDF' },
  samagra_id: { hi: 'समग्र आईडी', en: 'Samagra ID', dim: '≤ 1600px • JPG/PNG/PDF' },
  pan_card: { hi: 'पैन कार्ड', en: 'PAN Card', dim: '≤ 1600px • JPG/PNG/PDF' },
  ration_card: { hi: 'राशन कार्ड', en: 'Ration Card', dim: '≤ 1600px • JPG/PNG/PDF' },
  ration_card_or_samagra: { hi: 'राशन कार्ड या समग्र आईडी', en: 'Ration Card or Samagra ID', dim: '≤ 1600px • JPG/PNG/PDF' },
  education_marksheets: { hi: 'शिक्षा मार्कशीट', en: 'Education Marksheets', dim: '≤ 1600px • JPG/PNG/PDF' },
  land_khatauni: { hi: 'भूमि खतौनी / खसरा', en: 'Land Khatauni / Record', dim: '≤ 1600px • JPG/PNG/PDF' },
  address_proof: { hi: 'पता प्रमाण पत्र', en: 'Address Proof', dim: '≤ 1600px • JPG/PNG/PDF' },
  signature: { hi: 'हस्ताक्षर', en: 'Signature', dim: '≤ 1000px • JPG/PNG' },
};

const NON_FILE_REQUIREMENTS = new Set(['mobile_number', 'mobile', 'phone_number', 'phone', 'email']);

function getDocLabel(docKey, lang) {
  const meta = DOC_META[docKey];
  if (meta) return { title: lang === 'hi' ? meta.hi : meta.en, dim: meta.dim };
  return { title: docKey.replace(/_/g, ' '), dim: 'JPG/PNG/WEBP/PDF' };
}

export default function ApplyWizardModal({
  scheme,
  userToken = '',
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

  // Per-slot docs: { [docType]: { file, previewUrl, sizeKb, fromVaultId? } }
  const [slotDocs, setSlotDocs] = useState({});
  const [vaultDocs, setVaultDocs] = useState([]);
  const [compressingDoc, setCompressingDoc] = useState('');
  const [aiDocConsent, setAiDocConsent] = useState(false);
  const [listening, setListening] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const [createdOrder, setCreatedOrder] = useState(null);
  const [payConfig, setPayConfig] = useState(null);
  const [utrInput, setUtrInput] = useState('');
  const [utrError, setUtrError] = useState('');
  const [confirmingUtr, setConfirmingUtr] = useState(false);
  const [showAi, setShowAi] = useState(false);
  const [razorpayBusy, setRazorpayBusy] = useState(false);

  const rawReqDocs = scheme.required_documents?.length
    ? scheme.required_documents
    : ['aadhaar_card'];
  const requiredDocs = rawReqDocs
    .filter((d) => !NON_FILE_REQUIREMENTS.has(String(d || '').trim().toLowerCase()))
    .flatMap((d) => (d === 'aadhaar_card' ? ['aadhaar_front', 'aadhaar_back'] : [d]));

  useEffect(() => {
    api.getPaymentConfig().then(setPayConfig).catch(() => {});
    if (userToken) {
      api.userListVault(userToken).then(setVaultDocs).catch(() => {});
    }
  }, [userToken]);

  useEffect(() => {
    return () => {
      Object.values(slotDocs).forEach((item) => {
        if (item?.previewUrl?.startsWith('blob:')) {
          URL.revokeObjectURL(item.previewUrl);
        }
      });
    };
  }, []);

  const handleRunAiDocCheck = (docType, file) => {
    if (!aiDocConsent || !file) return;
    setSlotDocs((prev) =>
      prev[docType]
        ? { ...prev, [docType]: { ...prev[docType], aiChecking: true, aiCheck: null } }
        : prev
    );
    api
      .aiVerifyDocument(docType, file, true)
      .then((res) => {
        setSlotDocs((prev) =>
          prev[docType]
            ? { ...prev, [docType]: { ...prev[docType], aiChecking: false, aiCheck: res } }
            : prev
        );
      })
      .catch(() => {
        setSlotDocs((prev) =>
          prev[docType]
            ? { ...prev, [docType]: { ...prev[docType], aiChecking: false, aiCheck: null } }
            : prev
        );
      });
  };

  const handleSlotFilePick = async (docType, e) => {
    const rawFile = e.target.files?.[0];
    if (!rawFile) return;

    let finalFile = rawFile;
    const isImage =
      rawFile.type.startsWith('image/') ||
      /\.(jpe?g|png|webp)$/i.test(rawFile.name || '');

    if (isImage) {
      setCompressingDoc(docType);
      try {
        const maxDim = docType.includes('photo') ? 500 : 1600;
        const compressedBlob = await imageCompression(rawFile, {
          maxSizeMB: 0.45,
          maxWidthOrHeight: maxDim,
          useWebWorker: false,
        });
        const cleanExt = rawFile.type === 'image/png' ? 'png' : rawFile.type === 'image/webp' ? 'webp' : 'jpg';
        const safeName = rawFile.name && /\.(jpe?g|png|webp)$/i.test(rawFile.name)
          ? rawFile.name
          : `${docType}.${cleanExt}`;
        finalFile = new File([compressedBlob], safeName, {
          type: compressedBlob.type || rawFile.type || 'image/jpeg',
        });
      } catch {
        finalFile = rawFile;
      } finally {
        setCompressingDoc('');
      }
    }

    const oldPreview = slotDocs[docType]?.previewUrl;
    if (oldPreview?.startsWith('blob:')) {
      URL.revokeObjectURL(oldPreview);
    }

    const previewUrl = isImage ? URL.createObjectURL(finalFile) : null;
    setSlotDocs((prev) => ({
      ...prev,
      [docType]: {
        docType,
        file: finalFile,
        filename: finalFile.name,
        previewUrl,
        sizeKb: Math.max(1, Math.round(finalFile.size / 1024)),
        aiChecking: Boolean(isImage && aiDocConsent),
        aiCheck: null,
      },
    }));
    e.target.value = '';

    // DPDP privacy: only call external AI vision after explicit opt-in consent
    if (isImage && aiDocConsent) {
      handleRunAiDocCheck(docType, finalFile);
    }
  };

  const handleSelectFromVault = (docType, vdoc) => {
    setSlotDocs((prev) => ({
      ...prev,
      [docType]: {
        docType,
        filename: vdoc.filename,
        sizeKb: vdoc.file_size_kb,
        fromVaultId: vdoc.id,
        previewUrl: vdoc.content_type?.startsWith('image/') ? api.resolveUrl(vdoc.signed_url) : null,
      },
    }));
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
      const resolvedState =
        scheme.state_code === 'UP' || scheme.state_code === 'MP'
          ? scheme.state_code
          : currentUser?.state_code === 'MP'
          ? 'MP'
          : 'UP';

      let order = await api.createOrder(
        {
          scheme_id: scheme.id,
          citizen_name: form.citizen_name,
          citizen_phone: form.citizen_phone,
          state_code: resolvedState,
          district: form.district || null,
          mode,
          notes_hi: form.notes_hi || null,
          dpdp_consent: form.dpdp_consent,
        },
        userToken
      );

      const authCtx = { token: userToken, orderToken: order.order_token || '' };

      // Upload every attached slot doc & save to Vault once if authenticated
      const existingVaultTypes = new Set(vaultDocs.map((v) => v.doc_type));
      for (const item of Object.values(slotDocs)) {
        if (item.fromVaultId && userToken) {
          order = await api.attachVaultDoc(order.tracking_code, item.fromVaultId, userToken);
        } else if (item.file) {
          order = await api.uploadDocument(order.tracking_code, item.docType, item.file, authCtx);
          if (userToken && !existingVaultTypes.has(item.docType)) {
            await api.userUploadVaultDoc(item.docType, item.file, userToken).catch(() => {});
            existingVaultTypes.add(item.docType);
          }
        }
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

  const handleRazorpayPay = async () => {
    if (!createdOrder) return;
    setUtrError('');
    setRazorpayBusy(true);
    const authCtx = { token: userToken, orderToken: createdOrder.order_token || '' };
    try {
      const ok = await loadRazorpayScript();
      if (!ok || !window.Razorpay) {
        throw new Error(
          lang === 'hi'
            ? 'Razorpay लोड नहीं हो सका। कृपया नीचे दिए गए UPI QR से पेमेंट करें।'
            : 'Could not load Razorpay Checkout. Please use the UPI QR below.'
        );
      }
      const orderData = await api.razorpayCreateOrder(createdOrder.tracking_code, authCtx);
      const rzp = new window.Razorpay({
        key: orderData.key_id,
        amount: orderData.amount_paise,
        currency: orderData.currency,
        name: payConfig?.merchant_name || 'Yojana Sahayak',
        description: `${schemeName} (${createdOrder.tracking_code})`,
        order_id: orderData.order_id,
        prefill: {
          name: form.citizen_name || currentUser?.name || '',
          contact: form.citizen_phone || currentUser?.phone || '',
        },
        theme: { color: '#1D4ED8' },
        handler: async (response) => {
          try {
            const verified = await api.razorpayVerify(
              {
                tracking_code: createdOrder.tracking_code,
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature,
              },
              authCtx
            );
            setCreatedOrder({ ...verified, order_token: createdOrder.order_token });
            setShowAi(true);
          } catch (err) {
            setUtrError(err.message);
          }
        },
        modal: {
          ondismiss: () => setRazorpayBusy(false),
        },
      });
      rzp.on('payment.failed', (resp) => {
        setUtrError(resp?.error?.description || 'Payment failed.');
      });
      rzp.open();
    } catch (err) {
      setUtrError(err.message);
    } finally {
      setRazorpayBusy(false);
    }
  };

  const handleConfirmUtr = async (e) => {
    e.preventDefault();
    setUtrError('');
    const digits = utrInput.replace(/\D/g, '');
    if (digits.length !== 12) {
      setUtrError(
        lang === 'hi'
          ? 'कृपया ठीक 12-अंक का सही UPI UTR / RRN नंबर डालें (उदाहरण: 412345678901)।'
          : 'Please enter a valid 12-digit numeric UPI UTR / RRN number.'
      );
      return;
    }
    setConfirmingUtr(true);
    try {
      const updated = await api.confirmPayment(createdOrder.tracking_code, digits, {
        token: userToken,
        orderToken: createdOrder.order_token || '',
      });
      setCreatedOrder({ ...updated, order_token: createdOrder.order_token });
      setUtrInput('');
    } catch (err) {
      setUtrError(err.message);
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

  const missingCount = requiredDocs.filter((d) => !slotDocs[d]).length;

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
                    ? 'डॉक्यूमेंट वॉल्ट + लाइव AI सहायक + रसीद ट्रैकिंग।'
                    : 'Document vault + live AI Assistant + receipt tracking.'}
                </p>
              </button>
            </div>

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
                  {lang === 'hi' ? `जरूरी डॉक्यूमेंट्स (${requiredDocs.length}):` : `Required Documents (${requiredDocs.length}):`}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {requiredDocs.map((doc) => (
                    <span
                      key={doc}
                      className="text-xs bg-white border border-[#E2E8F0] px-2.5 py-1 rounded-lg text-[#0F172A]"
                    >
                      {getDocLabel(doc, lang).title}
                    </span>
                  ))}
                </div>
              </div>
            </div>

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

        {/* STEP 2: BASIC INFO + PER-DOCUMENT UPLOAD SLOTS + VAULT */}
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
                  value={form.citizen_name}
                  onChange={(e) => setForm({ ...form, citizen_name: e.target.value })}
                  className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-[#0F172A] mb-1">
                  {lang === 'hi' ? 'मोबाइल नंबर (WhatsApp) *' : 'Mobile Number *'}
                </label>
                <input
                  required
                  type="tel"
                  minLength={10}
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
                value={form.district}
                onChange={(e) => setForm({ ...form, district: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
              />
            </div>

            {/* Individual Required Document Slots */}
            <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="font-bold text-sm text-[#0F172A]">
                  {lang === 'hi'
                    ? `डॉक्यूमेंट अपलोड (${requiredDocs.length - missingCount}/${requiredDocs.length} तैयार)`
                    : `Document Slots (${requiredDocs.length - missingCount}/${requiredDocs.length} ready)`}
                </div>
                {userToken && (
                  <span className="text-[11px] font-semibold text-[#15803D] inline-flex items-center gap-1">
                    <FolderLock className="w-3.5 h-3.5" />
                    {lang === 'hi' ? 'वॉल्ट में ऑटो-सेव' : 'Auto-saved to Vault'}
                  </span>
                )}
              </div>

              <div className="space-y-2.5">
                {requiredDocs.map((docKey) => {
                  const meta = getDocLabel(docKey, lang);
                  const attached = slotDocs[docKey];
                  const matchingVault = vaultDocs.find(
                    (v) =>
                      v.doc_type === docKey ||
                      (docKey.startsWith('aadhaar_') && v.category === 'aadhaar_card') ||
                      (docKey === 'previous_marksheet' && v.category === 'educational_certificate') ||
                      (docKey === 'samagra_id' && v.category === 'ration_card')
                  );

                  return (
                    <div
                      key={docKey}
                      className={`p-3 rounded-xl border bg-white ${
                        attached ? 'border-green-300' : 'border-[#E2E8F0]'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-[#0F172A]">
                            {meta.title}
                          </div>
                          <div className="text-[11px] text-[#475569]">{meta.dim}</div>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          {matchingVault && !attached && (
                            <button
                              type="button"
                              onClick={() => handleSelectFromVault(docKey, matchingVault)}
                              className="inline-flex items-center gap-1 px-3 min-h-[38px] rounded-lg bg-green-50 border border-green-200 text-xs font-bold text-[#15803D]"
                            >
                              <FolderLock className="w-3.5 h-3.5" />
                              {lang === 'hi' ? 'वॉल्ट से चुनें' : 'Use from Vault'}
                            </button>
                          )}

                          <label className="cursor-pointer inline-flex items-center gap-1.5 px-3 min-h-[38px] rounded-lg bg-blue-50 border border-blue-200 text-xs font-bold text-[#1D4ED8] hover:bg-blue-100">
                            <Upload className="w-3.5 h-3.5" />
                            {compressingDoc === docKey
                              ? t('compressingImg')
                              : attached
                              ? lang === 'hi'
                                ? 'बदलें'
                                : 'Change'
                              : lang === 'hi'
                              ? 'फाइल चुनें'
                              : 'Upload'}
                            <input
                              type="file"
                              accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"
                              onChange={(e) => handleSlotFilePick(docKey, e)}
                              className="hidden"
                            />
                          </label>
                        </div>
                      </div>

                      {attached && (
                        <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center gap-2.5 text-xs">
                          {attached.previewUrl ? (
                            <img
                              src={attached.previewUrl}
                              alt={meta.title}
                              className="w-10 h-10 object-cover rounded border"
                            />
                          ) : (
                            <FileText className="w-8 h-8 text-[#1D4ED8]" />
                          )}
                          <div className="flex-1 truncate">
                            <div className="font-semibold text-[#15803D] truncate">
                              ✅ {attached.filename}
                            </div>
                            <div className="text-[#475569]">
                              {attached.sizeKb} KB
                              {attached.fromVaultId ? ' • Vault' : ''}
                            </div>
                            {attached.aiChecking && (
                              <div className="text-[11px] font-semibold text-[#1D4ED8] mt-0.5">
                                {lang === 'hi' ? 'AI डॉक्यूमेंट जाँच रहा है...' : 'AI verifying document...'}
                              </div>
                            )}
                            {attached.aiCheck && (
                              <div
                                className={`text-[11px] font-semibold mt-0.5 ${
                                  attached.aiCheck.checked
                                    ? attached.aiCheck.valid
                                      ? 'text-[#15803D]'
                                      : 'text-rose-700'
                                    : 'text-amber-800'
                                }`}
                              >
                                {attached.aiCheck.checked
                                  ? attached.aiCheck.valid
                                    ? `✅ AI सत्यापित: ${attached.aiCheck.message_hi}`
                                    : `⚠️ ${attached.aiCheck.message_hi}`
                                  : `ℹ️ ${attached.aiCheck.message_hi}`}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              setSlotDocs((prev) => {
                                const copy = { ...prev };
                                delete copy[docKey];
                                return copy;
                              })
                            }
                            className="text-rose-600 p-1"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Notes with Voice Input */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-sm font-medium text-[#0F172A]">
                  {lang === 'hi' ? 'अतिरिक्त जानकारी (वॉइस)' : 'Notes (Voice)'}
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
                  {listening ? <MicOff className="w-3.5 h-3.5" /> : <Mic className="w-3.5 h-3.5" />}
                  {listening ? t('voiceListening') : t('voiceBtn')}
                </button>
              </div>
              <textarea
                rows={2}
                value={form.notes_hi}
                onChange={(e) => setForm({ ...form, notes_hi: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] p-3 text-base"
              />
            </div>

            <label className="flex items-start gap-2.5 text-xs sm:text-sm text-[#0F172A] bg-blue-50/60 p-3 rounded-xl border border-blue-200 cursor-pointer">
              <input
                type="checkbox"
                checked={aiDocConsent}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setAiDocConsent(checked);
                  if (checked) {
                    api
                      .recordConsent({ purpose: 'AI_DOCUMENT_CHECK', granted: true }, userToken)
                      .catch(() => {});
                    Object.values(slotDocs).forEach((item) => {
                      if (item?.file && item.file.type?.startsWith('image/') && !item.aiCheck) {
                        handleRunAiDocCheck(item.docType, item.file);
                      }
                    });
                  }
                }}
                className="mt-1 w-4 h-4"
              />
              <span>
                {lang === 'hi'
                  ? 'वैकल्पिक: मैं अपनी फोटो की गुणवत्ता जाँचने के लिए AI डॉक्यूमेंट चेक की सहमति देता/देती हूँ। (डिफ़ॉल्ट बंद)'
                  : 'Optional: I consent to AI quality verification of uploaded document images. (Off by default)'}
              </span>
            </label>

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
                disabled={submitting || Boolean(compressingDoc)}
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

        {/* STEP 3: STRICT PAYMENT VERIFICATION & AI ASSISTANT */}
        {step === 3 && createdOrder && (
          <div className="space-y-4">
            {createdOrder.duplicate_reused && (
              <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-950 text-xs sm:text-sm flex items-start gap-2">
                <AlertTriangle className="w-5 h-5 text-[#EA580C] shrink-0 mt-0.5" />
                <span>
                  {lang === 'hi'
                    ? 'आपका इस योजना के लिए पहले से एक सक्रिय आवेदन मौजूद है — डुप्लीकेट आवेदन नहीं बनाया गया। आप उसी को आगे बढ़ा रहे हैं।'
                    : 'You already have an active application for this scheme — duplicate creation was prevented.'}
                </span>
              </div>
            )}

            <div className="bg-green-50 border border-green-200 p-4 rounded-2xl space-y-2">
              <div className="flex items-center gap-2 text-[#15803D] font-bold text-lg">
                <CheckCircle2 className="w-6 h-6" />
                {lang === 'hi' ? 'आवेदन तैयार है!' : 'Application Ready!'}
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
                      ? `₹${createdOrder.fee_inr} पेमेंट करें`
                      : `Pay ₹${createdOrder.fee_inr}`}
                  </div>

                  {payConfig?.razorpay_enabled && (
                    <div className="space-y-2 pb-3 border-b border-[#E2E8F0]">
                      <button
                        type="button"
                        disabled={razorpayBusy}
                        onClick={handleRazorpayPay}
                        className="w-full inline-flex items-center justify-center gap-2 bg-[#15803D] hover:bg-green-800 disabled:opacity-60 text-white font-bold px-5 min-h-[52px] rounded-xl text-base shadow-sm transition"
                      >
                        <IndianRupee className="w-5 h-5" />
                        {razorpayBusy
                          ? lang === 'hi'
                            ? 'Razorpay खुल रहा है...'
                            : 'Opening Razorpay...'
                          : lang === 'hi'
                          ? `₹${createdOrder.fee_inr} ऑनलाइन पे करें (Auto-Verify UPI)`
                          : `Pay ₹${createdOrder.fee_inr} Online (Auto-Verify UPI)`}
                      </button>
                      <p className="text-[11px] text-[#475569] text-center">
                        {lang === 'hi'
                          ? 'पेमेंट होते ही ऑटो-वेरिफाई हो जाएगा और AI सहायक तुरंत सक्रिय हो जाएगा।'
                          : 'Payment auto-verifies instantly and activates the AI Assistant.'}
                      </p>
                    </div>
                  )}

                  {!payConfig?.razorpay_enabled && (
                    <div className="text-xs bg-amber-50 border border-amber-200 rounded-lg p-2.5 text-amber-950">
                      {lang === 'hi'
                        ? 'स्टैटिक UPI QR पेमेंट ऑटो-डिटेक्ट नहीं होता। पेमेंट के बाद ठीक 12-अंक का UTR नंबर डालें — वेरिफिकेशन के बाद स्टेटस PAID होगा। (ऑटो-पेमेंट के लिए Render में Razorpay Keys जोड़ें।)'
                        : 'Static UPI QR cannot auto-detect payments. Enter your exact 12-digit UTR — status stays Pending Verification until confirmed.'}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-4">
                    <div className="p-2.5 bg-white border border-[#E2E8F0] rounded-xl">
                      {payConfig?.merchant_qr_url ? (
                        <img
                          src={payConfig.merchant_qr_url}
                          alt="UPI QR"
                          className="w-36 h-36 object-contain"
                        />
                      ) : createdOrder.upi_intent_url ? (
                        <QRCodeSVG value={createdOrder.upi_intent_url} size={135} />
                      ) : null}
                    </div>
                    <div className="flex-1 space-y-2">
                      {createdOrder.upi_intent_url && (
                        <a
                          href={createdOrder.upi_intent_url}
                          className="inline-flex items-center justify-center bg-[#15803D] hover:bg-green-800 text-white font-bold text-sm px-5 min-h-[48px] rounded-xl w-full sm:w-auto"
                        >
                          {lang === 'hi'
                            ? 'UPI App खोलें (GPay / PhonePe)'
                            : 'Open UPI App (GPay / PhonePe)'}
                        </a>
                      )}
                      {payConfig?.upi_id && (
                        <div className="text-xs text-[#475569] font-mono">
                          UPI ID: {payConfig.upi_id}
                        </div>
                      )}
                    </div>
                  </div>

                  <form onSubmit={handleConfirmUtr} className="space-y-2">
                    <div className="flex flex-wrap gap-2">
                      <input
                        required
                        type="text"
                        inputMode="numeric"
                        maxLength={12}
                        placeholder={
                          lang === 'hi'
                            ? '12-अंक का numeric UTR नंबर'
                            : '12-digit numeric UTR'
                        }
                        value={utrInput}
                        onChange={(e) => {
                          setUtrInput(e.target.value.replace(/\D/g, ''));
                          setUtrError('');
                        }}
                        className="flex-1 min-w-[200px] rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base bg-white font-mono"
                      />
                      <button
                        disabled={confirmingUtr}
                        type="submit"
                        className="bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-5 min-h-[48px] rounded-xl text-sm"
                      >
                        {confirmingUtr ? '...' : lang === 'hi' ? 'UTR सबमिट करें' : 'Submit UTR'}
                      </button>
                    </div>
                    {utrError && (
                      <div className="text-xs font-bold text-rose-700">{utrError}</div>
                    )}
                  </form>
                </div>
              )}

            {createdOrder.payment_status === 'VERIFICATION_PENDING' && (
              <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-sm text-amber-950 space-y-2">
                <div className="font-bold">
                  ⏳{' '}
                  {lang === 'hi'
                    ? `UTR (${createdOrder.upi_utr}) दर्ज हो गया — पेमेंट वेरिफिकेशन पेंडिंग है।`
                    : `UTR (${createdOrder.upi_utr}) submitted — verification pending.`}
                </div>
                <p className="text-xs">
                  {lang === 'hi'
                    ? 'गलत या डुप्लीकेट UTR रिजेक्ट हो जाएगा। तब तक आप नीचे AI गाइड देख सकते हैं।'
                    : 'Invalid or duplicate UTRs are rejected. You can still preview the AI guide below.'}
                </p>
                <button
                  type="button"
                  onClick={() => setShowAi(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 min-h-[40px] rounded-xl bg-[#EA580C] text-white font-bold text-xs"
                >
                  <Bot className="w-4 h-4" /> {t('openAiAssistant')}
                </button>
              </div>
            )}

            {createdOrder.payment_status === 'PAID' && (
              <div className="p-4 rounded-xl bg-green-50 border border-green-200 text-sm font-semibold text-[#15803D]">
                ✅{' '}
                {lang === 'hi'
                  ? `₹${createdOrder.fee_inr} पेमेंट वेरिफाई हो गया (Ref: ${createdOrder.upi_utr})।`
                  : `₹${createdOrder.fee_inr} payment verified (Ref: ${createdOrder.upi_utr}).`}
              </div>
            )}

            {showAi && (
              <AiAssistantPanel
                schemeId={scheme.id}
                trackingCode={createdOrder.tracking_code}
                profile={profileForAi}
                userToken={userToken}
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
