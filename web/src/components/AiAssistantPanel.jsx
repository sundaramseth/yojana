import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Check,
  CheckSquare,
  Copy,
  Send,
  ExternalLink,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { api } from '../api';

export default function AiAssistantPanel({
  schemeId,
  trackingCode = null,
  profile = null,
  userToken = '',
  lang = 'hi',
  t,
  onClose,
}) {
  const [plan, setPlan] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [copiedIdx, setCopiedIdx] = useState(null);
  const [speaking, setSpeaking] = useState(false);
  const [chatInput, setChatInput] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const [messages, setMessages] = useState([]);

  useEffect(() => {
    let active = true;
    const loadPlan = async () => {
      setLoading(true);
      setError('');
      try {
        const res = await api.aiPrepareForm(
          {
            scheme_id: schemeId,
            tracking_code: trackingCode || undefined,
            citizen_name: profile?.name || profile?.citizen_name || undefined,
            citizen_phone: profile?.phone || profile?.citizen_phone || undefined,
            state_code: profile?.state_code || undefined,
            district: profile?.district || undefined,
            age: profile?.age ? Number(profile.age) : undefined,
            gender: profile?.gender || undefined,
            annual_income_inr: profile?.annual_income_inr
              ? Number(profile.annual_income_inr)
              : undefined,
            occupation: profile?.occupation || undefined,
            lang,
          },
          { token: userToken }
        );
        if (active) setPlan(res);
      } catch (e) {
        if (active) setError(e.message || 'AI सहायक लोड नहीं हो सका।');
      } finally {
        if (active) setLoading(false);
      }
    };
    loadPlan();
    return () => {
      active = false;
      if (typeof window !== 'undefined' && window.speechSynthesis) {
        window.speechSynthesis.cancel();
      }
    };
  }, [schemeId, trackingCode, lang]);

  const handleChatSubmit = async (e) => {
    e.preventDefault();
    const q = chatInput.trim();
    if (!q || chatBusy) return;
    setMessages((prev) => [...prev, { role: 'user', text: q }]);
    setChatInput('');
    setChatBusy(true);
    try {
      const res = await api.aiChat({
        scheme_id: schemeId,
        message: q,
        missing_docs: plan?.document_checklist || [],
        profile: profile || {},
        lang,
      });
      setMessages((prev) => [...prev, { role: 'ai', text: res.reply }]);
    } catch (err) {
      setMessages((prev) => [...prev, { role: 'ai', text: err.message }]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleCopy = async (text, idx) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(null), 1600);
    } catch {
      alert(lang === 'hi' ? 'कॉपी नहीं हो सका, मैनुअली सेलेक्ट करें।' : 'Copy failed.');
    }
  };

  const toggleVoice = () => {
    if (typeof window === 'undefined' || !window.speechSynthesis || !plan) {
      alert(
        lang === 'hi'
          ? 'इस ब्राउज़र में आवाज़ में पढ़ने की सुविधा उपलब्ध नहीं है।'
          : 'Voice playback is not supported in this browser.'
      );
      return;
    }
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(plan.voice_script_hi);
    utter.lang = 'hi-IN';
    utter.rate = 0.95;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utter);
  };

  return (
    <div className="bg-white rounded-2xl border border-[#E2E8F0] shadow-lg overflow-hidden">
      {/* Header */}
      <div className="bg-[#1D4ED8] text-white px-5 py-4 flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="p-2 bg-white/15 rounded-xl shrink-0">
            <Bot className="w-6 h-6" />
          </div>
          <div>
            <h3 className="font-bold text-lg leading-snug">
              {t('aiAssistantTitle')}
            </h3>
            {plan && (
              <p className="text-xs text-blue-100 mt-0.5">{plan.scheme_name}</p>
            )}
          </div>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="p-1.5 rounded-lg hover:bg-white/15 text-white"
          >
            <X className="w-5 h-5" />
          </button>
        )}
      </div>

      <div className="p-5 space-y-5">
        {loading && (
          <div className="py-10 text-center text-[#475569] text-sm">
            {lang === 'hi'
              ? 'AI सहायक आपके फॉर्म की सभी जानकारी तैयार कर रहा है...'
              : 'AI Assistant is preparing your copy-ready form guide...'}
          </div>
        )}

        {error && (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm">
            {error}
          </div>
        )}

        {!loading && plan && (
          <>
            {/* Honest CAPTCHA / OTP Compliance Notice */}
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-xs sm:text-sm text-amber-950 flex items-start gap-2.5">
              <AlertTriangle className="w-5 h-5 text-[#EA580C] shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-bold">
                  {lang === 'hi'
                    ? 'महत्वपूर्ण जानकारी (CAPTCHA और Aadhaar OTP)'
                    : 'Important Notice (CAPTCHA & Aadhaar OTP)'}
                </div>
                <p>
                  {lang === 'hi'
                    ? plan.captcha_otp_note_hi
                    : plan.captcha_otp_note_en}
                </p>
              </div>
            </div>

            {/* Website-Only Guided Mode Info (No Chrome Extension Required) */}
            <div className="bg-green-50 border border-green-300 rounded-xl p-3.5 text-xs sm:text-sm text-green-950 space-y-1">
              <div className="font-bold">
                {lang === 'hi'
                  ? '🌐 वेबसाइट-ओनली गाइडेड मोड (कोई एक्सटेंशन ज़रूरी नहीं)'
                  : '🌐 Website-Only Guided Mode (No Browser Extension Needed)'}
              </div>
              <p className="text-xs">
                {lang === 'hi'
                  ? 'नीचे से आधिकारिक .gov.in पोर्टल खोलें और हर बॉक्स के आगे "Copy" दबाकर सीधे फॉर्म में पेस्ट करें। सुरक्षित रूप से CAPTCHA, Aadhaar OTP और final Submit हमेशा आप स्वयं करेंगे।'
                  : 'Open the official .gov.in portal and use the 1-click "Copy" buttons below to complete the form directly in your browser. You always enter CAPTCHA/OTP and perform final Submit yourself.'}
              </p>
            </div>

            {/* Action Bar: Voice Read-Aloud + Direct .gov.in Portal */}
            <div className="flex flex-wrap gap-2.5">
              <button
                type="button"
                onClick={toggleVoice}
                className={`inline-flex items-center justify-center gap-2 px-4 min-h-[48px] rounded-xl font-bold text-sm border transition ${
                  speaking
                    ? 'bg-rose-50 text-rose-700 border-rose-300'
                    : 'bg-blue-50 text-[#1D4ED8] border-blue-200 hover:bg-blue-100'
                }`}
              >
                {speaking ? (
                  <>
                    <VolumeX className="w-4 h-4" /> {t('aiStopBtn')}
                  </>
                ) : (
                  <>
                    <Volume2 className="w-4 h-4" /> {t('aiListenBtn')}
                  </>
                )}
              </button>

              <a
                href={plan.official_url}
                target="_blank"
                rel="noreferrer"
                className="flex-1 min-w-[200px] inline-flex items-center justify-center gap-2 bg-[#15803D] hover:bg-green-800 text-white font-bold px-4 min-h-[48px] rounded-xl text-sm transition"
              >
                {t('officialSource')} <ExternalLink className="w-4 h-4" />
              </a>
            </div>

            {/* Pre-filled Copy-Ready Fields */}
            <div>
              <div className="flex items-center justify-between mb-2.5">
                <h4 className="font-bold text-sm text-[#0F172A]">
                  {lang === 'hi'
                    ? '1-क्लिक कॉपी के लिए तैयार जानकारी'
                    : 'Ready-to-Copy Form Fields'}
                </h4>
                <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-[#475569]">
                  {plan.powered_by?.toLowerCase().includes('gemini') ? 'Gemini AI' : 'Smart Guide'}
                </span>
              </div>
              <div className="grid sm:grid-cols-2 gap-2.5">
                {plan.prepared_fields.map((field, idx) => (
                  <div
                    key={idx}
                    className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="text-[11px] font-bold text-[#475569]">
                        {field.label}
                      </div>
                      <div className="text-sm font-bold text-[#0F172A] truncate">
                        {field.value}
                      </div>
                      {field.hint && (
                        <div className="text-[11px] text-[#475569] mt-0.5">
                          {field.hint}
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopy(field.value, idx)}
                      className="shrink-0 inline-flex items-center gap-1 px-3 min-h-[38px] rounded-lg border border-[#E2E8F0] bg-white hover:border-[#1D4ED8] text-xs font-bold text-[#1D4ED8]"
                    >
                      {copiedIdx === idx ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-[#15803D]" />
                          <span className="text-[#15803D]">{t('aiCopiedBtn')}</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5" /> {t('aiCopyBtn')}
                        </>
                      )}
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* Document Checklist */}
            <div className="bg-green-50/60 border border-green-200 rounded-xl p-4 space-y-2">
              <div className="font-bold text-sm text-[#15803D] flex items-center gap-1.5">
                <CheckSquare className="w-4 h-4" />
                {lang === 'hi'
                  ? 'फॉर्म भरने से पहले ये कागज़ तैयार रखें'
                  : 'Keep These Documents Ready'}
              </div>
              <div className="flex flex-wrap gap-2">
                {plan.document_checklist.map((doc, idx) => (
                  <span
                    key={idx}
                    className="text-xs font-semibold bg-white border border-green-200 px-3 py-1.5 rounded-lg text-[#0F172A]"
                  >
                    {doc.replace(/_/g, ' ')}
                  </span>
                ))}
              </div>
            </div>

            {/* Interactive AI Chat */}
            <div className="bg-blue-50/50 border border-blue-200 rounded-xl p-4 space-y-3">
              <div className="font-bold text-sm text-[#1D4ED8] flex items-center gap-1.5">
                <Bot className="w-4 h-4" />
                {lang === 'hi'
                  ? 'AI से सवाल पूछें (डॉक्यूमेंट / पात्रता / फॉर्म मदद)'
                  : 'Ask AI (Docs / Eligibility / Form Help)'}
              </div>

              {messages.length > 0 && (
                <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                  {messages.map((m, idx) => (
                    <div
                      key={idx}
                      className={`p-2.5 rounded-xl text-xs sm:text-sm ${
                        m.role === 'user'
                          ? 'bg-[#1D4ED8] text-white ml-8'
                          : 'bg-white text-[#0F172A] border border-[#E2E8F0] mr-6'
                      }`}
                    >
                      {m.text}
                    </div>
                  ))}
                </div>
              )}

              <form onSubmit={handleChatSubmit} className="flex gap-2">
                <input
                  type="text"
                  placeholder={
                    lang === 'hi'
                      ? 'जैसे: मेरे पास आय प्रमाण पत्र नहीं है, क्या करूँ?'
                      : 'Ask any question about this scheme...'
                  }
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  className="flex-1 rounded-xl border border-[#E2E8F0] bg-white px-3 min-h-[44px] text-sm"
                />
                <button
                  type="submit"
                  disabled={chatBusy}
                  className="bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[44px] rounded-xl inline-flex items-center gap-1 text-xs"
                >
                  <Send className="w-4 h-4" />
                  {chatBusy ? '...' : lang === 'hi' ? 'भेजें' : 'Send'}
                </button>
              </form>
            </div>

            {/* Step-by-Step Guided Instructions */}
            <div>
              <h4 className="font-bold text-sm text-[#0F172A] mb-2">
                {lang === 'hi'
                  ? 'आसान स्टेप-बाय-स्टेप गाइड (2 मिनट में फॉर्म भरें)'
                  : 'Step-by-Step Guided Filing'}
              </h4>
              <ol className="space-y-2">
                {plan.guided_steps.map((step, idx) => (
                  <li
                    key={idx}
                    className="flex items-start gap-2.5 text-sm text-[#0F172A] bg-[#F8FAFC] p-3 rounded-xl border border-[#E2E8F0]"
                  >
                    <span className="w-6 h-6 rounded-full bg-[#1D4ED8] text-white text-xs font-bold flex items-center justify-center shrink-0 mt-0.5">
                      {idx + 1}
                    </span>
                    <span>{step}</span>
                  </li>
                ))}
              </ol>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
