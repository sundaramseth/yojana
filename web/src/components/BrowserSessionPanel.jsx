import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileCheck2,
  Globe,
  KeyRound,
  Lock,
  Monitor,
  Play,
  RefreshCw,
  ShieldAlert,
  Square,
  Wand2,
} from 'lucide-react';
import { api } from '../api';
import ApplicationReviewModal from './ApplicationReviewModal';

const STATUS_BADGES = {
  ACTIVE: { cls: 'bg-green-100 text-green-900 border-green-300', en: 'Active', hi: 'सक्रिय' },
  PAUSED_FOR_OTP: { cls: 'bg-amber-100 text-amber-950 border-amber-400', en: 'OTP Needed', hi: 'OTP आवश्यक' },
  PAUSED_FOR_CAPTCHA: { cls: 'bg-amber-100 text-amber-950 border-amber-400', en: 'CAPTCHA Needed', hi: 'CAPTCHA भरें' },
  AWAITING_USER_ACTION: { cls: 'bg-blue-100 text-blue-900 border-blue-300', en: 'Review & Confirm', hi: 'समीक्षा करें' },
  GUIDED_MANUAL: { cls: 'bg-slate-100 text-slate-800 border-slate-300', en: 'Guided / Manual', hi: 'गाइडेड / मैनुअल' },
  CLOSED: { cls: 'bg-slate-100 text-slate-600 border-slate-300', en: 'Closed', hi: 'बंद' },
  EXPIRED: { cls: 'bg-rose-50 text-rose-800 border-rose-300', en: 'Expired', hi: 'समाप्त' },
  ERROR: { cls: 'bg-rose-50 text-rose-800 border-rose-300', en: 'Error', hi: 'त्रुटि' },
};

export default function BrowserSessionPanel({
  trackingCode,
  officialUrl = '',
  guidedSteps = [],
  citizenProfile = null,
  userToken = '',
  lang = 'hi',
}) {
  const [session, setSession] = useState(null);
  const [snapshot, setSnapshot] = useState(null);
  const [screenshotUrl, setScreenshotUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [workerConfigured, setWorkerConfigured] = useState(true);
  const [apiGuidedSteps, setApiGuidedSteps] = useState([]);
  const [copiedKey, setCopiedKey] = useState('');

  // User takeover inputs (never persisted to localStorage!)
  const [inputValues, setInputValues] = useState({});
  const [submitApproval, setSubmitApproval] = useState(false);
  const [reviewData, setReviewData] = useState(null);
  const blobUrlRef = useRef('');

  const handleCopy = async (key, val) => {
    if (!val) return;
    try {
      await navigator.clipboard.writeText(String(val));
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(''), 1500);
    } catch {
      // Clipboard API may be blocked in insecure contexts
    }
  };

  const replaceScreenshotUrl = useCallback((blob) => {
    if (blobUrlRef.current) {
      URL.revokeObjectURL(blobUrlRef.current);
      blobUrlRef.current = '';
    }
    if (blob) {
      const next = URL.createObjectURL(blob);
      blobUrlRef.current = next;
      setScreenshotUrl(next);
    } else {
      setScreenshotUrl('');
    }
  }, []);

  useEffect(() => {
    return () => {
      if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
    };
  }, []);

  const fetchVisualState = useCallback(
    async (sid) => {
      try {
        const [insp, blob] = await Promise.all([
          api.browserInspect(sid, trackingCode, { token: userToken }),
          api.browserScreenshotBlob(sid, trackingCode, { token: userToken }).catch(() => null),
        ]);
        if (insp?.session) setSession(insp.session);
        if (insp?.snapshot) setSnapshot(insp.snapshot);
        if (blob) replaceScreenshotUrl(blob);
      } catch (e) {
        setError(e.message || 'Could not refresh browser session.');
      }
    },
    [trackingCode, userToken, replaceScreenshotUrl]
  );

  // Load any existing active session for this application
  useEffect(() => {
    if (!trackingCode) return;
    api
      .browserListOrderSessions(trackingCode, { token: userToken })
      .then((res) => {
        setWorkerConfigured(Boolean(res?.worker_configured));
        const active = (res?.sessions || []).find(
          (s) => !['CLOSED', 'EXPIRED', 'ERROR'].includes(s.status)
        );
        if (active) {
          setSession(active);
          if (active.execution_mode === 'CLOUD_ASSISTED') {
            fetchVisualState(active.session_id);
          }
        }
      })
      .catch(() => {});
  }, [trackingCode, userToken, fetchVisualState]);

  const handleStart = async (requestedMode = 'CLOUD_ASSISTED') => {
    setLoading(true);
    setError('');
    setNotice('');
    try {
      const res = await api.browserStartSession(
        { tracking_code: trackingCode, requested_mode: requestedMode },
        { token: userToken }
      );
      setSession(res.session);
      setSnapshot(res.snapshot || null);
      if (Array.isArray(res.guided_steps) && res.guided_steps.length > 0) {
        setApiGuidedSteps(res.guided_steps);
      }
      setSubmitApproval(false);
      setInputValues({});
      if (res.worker_used && res.session?.session_id) {
        const blob = await api
          .browserScreenshotBlob(res.session.session_id, trackingCode, { token: userToken })
          .catch(() => null);
        if (blob) replaceScreenshotUrl(blob);
      } else {
        replaceScreenshotUrl(null);
        setNotice(
          lang === 'hi'
            ? 'गाइडेड/मैनुअल मोड तैयार है — नीचे दिए गए चरण और 1-क्लिक Copy बटन उपयोग करें।'
            : 'Guided/Manual mode is ready — use the checklist and 1-click Copy fields below.'
        );
      }
    } catch (e) {
      setError(e.message || 'Failed to start cloud browser session.');
    } finally {
      setLoading(false);
    }
  };

  const handleClose = async () => {
    if (!session?.session_id) return;
    setLoading(true);
    setError('');
    try {
      const res = await api.browserCloseSession(session.session_id, trackingCode, { token: userToken });
      setSession(res.session);
      setSnapshot(null);
      setInputValues({});
      setSubmitApproval(false);
      replaceScreenshotUrl(null);
      setNotice(
        lang === 'hi'
          ? 'सेशन बंद कर दिया गया और अस्थायी ब्राउज़र डेटा हटा दिया गया।'
          : 'Session closed and isolated browser context purged.'
      );
    } catch (e) {
      setError(e.message || 'Failed to close session.');
    } finally {
      setLoading(false);
    }
  };

  const handleSendUserInput = async (field) => {
    const val = inputValues[field.selector] || '';
    if (!val.trim() || !session?.session_id) return;
    const blob = `${field.field_id} ${field.name} ${field.label}`.toLowerCase();
    const inputKind = blob.includes('otp')
      ? 'OTP'
      : blob.includes('captcha')
      ? 'CAPTCHA'
      : 'MANUAL_CORRECTION';
    setLoading(true);
    setError('');
    setNotice('');
    try {
      const res = await api.browserSubmitUserInput(
        session.session_id,
        { selector: field.selector, value: val, input_kind: inputKind },
        trackingCode,
        { token: userToken }
      );
      setSession(res.session);
      setSnapshot(res.snapshot);
      // Immediately clear sensitive value from client memory/state
      setInputValues((prev) => ({ ...prev, [field.selector]: '' }));
      const png = await api
        .browserScreenshotBlob(session.session_id, trackingCode, { token: userToken })
        .catch(() => null);
      if (png) replaceScreenshotUrl(png);
      setNotice(
        lang === 'hi'
          ? `${inputKind} सीधे आपके सुरक्षित सेशन में भेज दिया गया।`
          : `${inputKind} sent directly into your isolated session (not stored).`
      );
    } catch (e) {
      setError(e.message || 'Failed to apply input.');
    } finally {
      setLoading(false);
    }
  };

  const handleClickControl = async (field) => {
    if (!session?.session_id) return;
    if (field.is_submit_control && !submitApproval) {
      setError(
        lang === 'hi'
          ? 'अंतिम सबमिट करने से पहले कृपया स्वीकृति चेकबॉक्स चुनें।'
          : 'Please tick the explicit approval checkbox before submitting.'
      );
      return;
    }
    setLoading(true);
    setError('');
    setNotice('');
    try {
      const res = await api.browserClickAction(
        session.session_id,
        { selector: field.selector, explicit_user_approval: Boolean(field.is_submit_control && submitApproval) },
        trackingCode,
        { token: userToken }
      );
      setSession(res.session);
      setSnapshot(res.snapshot);
      setSubmitApproval(false);
      const png = await api
        .browserScreenshotBlob(session.session_id, trackingCode, { token: userToken })
        .catch(() => null);
      if (png) replaceScreenshotUrl(png);
      setNotice(lang === 'hi' ? 'एक्शन पूरा हुआ — स्क्रीनशॉट अपडेट किया गया।' : 'Action completed — screen refreshed.');
    } catch (e) {
      setError(e.message || 'Action failed.');
    } finally {
      setLoading(false);
    }
  };

  const isLive =
    session &&
    session.execution_mode === 'CLOUD_ASSISTED' &&
    !['CLOSED', 'EXPIRED', 'ERROR'].includes(session.status);
  const badge = STATUS_BADGES[session?.status] || STATUS_BADGES.GUIDED_MANUAL;
  const editableFields = (snapshot?.fields || []).filter((f) => f.tag !== 'button' && !['submit', 'button'].includes(f.input_type));
  const actionButtons = (snapshot?.fields || []).filter((f) => f.tag === 'button' || ['submit', 'button'].includes(f.input_type));

  return (
    <div className="bg-white border border-blue-200 rounded-2xl p-4 sm:p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-bold text-sm sm:text-base text-[#1D4ED8]">
          <Monitor className="w-5 h-5" />
          {lang === 'hi'
            ? 'क्लाउड ब्राउज़र सेशन (बिना किसी एक्सटेंशन के)'
            : 'Cloud Browser Session (No Extension Needed)'}
        </div>
        {session && (
          <span className={`text-xs font-bold px-2.5 py-1 rounded-full border ${badge.cls}`}>
            {lang === 'hi' ? badge.hi : badge.en}
          </span>
        )}
      </div>

      <p className="text-xs text-[#475569] flex items-start gap-2">
        <Lock className="w-4 h-4 shrink-0 text-[#15803D] mt-0.5" />
        <span>
          {lang === 'hi'
            ? 'प्रत्येक आवेदन का ब्राउज़र सेशन पूरी तरह अलग (isolated) है। OTP या CAPTCHA कभी भी WhatsApp पर साझा न करें — ज़रूरत पड़ने पर नीचे सुरक्षित रूप से खुद दर्ज करें।'
            : 'Each application runs in a strictly isolated browser context (no shared cookies). Never share OTPs on WhatsApp — enter OTP/CAPTCHA directly here only when prompted.'}
        </span>
      </p>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-800 flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 shrink-0" />
          {error}
        </div>
      )}
      {notice && (
        <div className="p-3 rounded-xl bg-green-50 border border-green-200 text-xs font-semibold text-[#15803D] flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          {notice}
        </div>
      )}

      {/* Action Controls */}
      <div className="flex flex-wrap gap-2">
        {!isLive ? (
          <>
            <button
              type="button"
              disabled={loading || !workerConfigured}
              title={
                !workerConfigured
                  ? lang === 'hi'
                    ? 'लाइव क्लाउड ब्राउज़र वर्कर अभी इस सर्वर पर कॉन्फ़िगर नहीं है'
                    : 'Cloud browser worker is not deployed on this API server'
                  : undefined
              }
              onClick={() => handleStart('CLOUD_ASSISTED')}
              className="inline-flex items-center gap-1.5 bg-[#1D4ED8] hover:bg-blue-800 disabled:bg-slate-300 disabled:text-slate-600 disabled:cursor-not-allowed text-white font-bold px-4 min-h-[42px] rounded-xl text-xs"
            >
              <Play className="w-4 h-4" />
              {loading
                ? '...'
                : !workerConfigured
                ? lang === 'hi'
                  ? 'क्लाउड ब्राउज़र (वर्कर ऑफ़लाइन)'
                  : 'Cloud Browser (Worker Offline)'
                : lang === 'hi'
                ? 'क्लाउड ब्राउज़र शुरू करें'
                : 'Start Cloud Browser'}
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => handleStart('GUIDED_MANUAL')}
              className="inline-flex items-center gap-1.5 bg-[#15803D] hover:bg-green-800 text-white font-bold px-4 min-h-[42px] rounded-xl text-xs"
            >
              <Globe className="w-4 h-4" />
              {lang === 'hi' ? 'गाइडेड/मैनुअल मोड खोलें' : 'Start Guided / Manual Mode'}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              disabled={loading}
              onClick={async () => {
                setLoading(true);
                setError('');
                setNotice('');
                try {
                  const res = await api.automationAutofill(session.session_id, trackingCode, { token: userToken });
                  if (res.snapshot) setSnapshot(res.snapshot);
                  if (res.fallback_required) {
                    setError(res.fallback_reason || 'Portal blocked automation — switching to Guided Manual mode.');
                  } else {
                    setNotice(
                      lang === 'hi'
                        ? `सत्यापित ऑटो-फ़िल पूरा: ${res.verified_count || 0} फ़ील्ड भरे गए।`
                        : `Verified autofill: ${res.verified_count || 0} field(s) filled & verified.`
                    );
                  }
                  const png = await api.browserScreenshotBlob(session.session_id, trackingCode, { token: userToken }).catch(() => null);
                  if (png) replaceScreenshotUrl(png);
                } catch (e) {
                  setError(e.message || 'Autofill failed.');
                } finally {
                  setLoading(false);
                }
              }}
              className="inline-flex items-center gap-1.5 bg-[#15803D] hover:bg-green-800 text-white font-bold px-4 min-h-[40px] rounded-xl text-xs"
            >
              <Wand2 className="w-4 h-4" />
              {lang === 'hi' ? 'ऑटो-फ़िल करें' : 'Auto-Fill Verified'}
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={async () => {
                setLoading(true);
                setError('');
                try {
                  const ver = await api.automationVerify(session.session_id, trackingCode, { token: userToken });
                  setReviewData(ver);
                } catch (e) {
                  setError(e.message || 'Verification failed.');
                } finally {
                  setLoading(false);
                }
              }}
              className="inline-flex items-center gap-1.5 bg-[#EA580C] hover:bg-orange-700 text-white font-bold px-4 min-h-[40px] rounded-xl text-xs"
            >
              <FileCheck2 className="w-4 h-4" />
              {lang === 'hi' ? '3-तरफ़ा समीक्षा' : 'Review & Approve'}
            </button>
            {snapshot?.step_info?.next_buttons?.length > 0 && (
              <button
                type="button"
                disabled={loading}
                onClick={async () => {
                  setLoading(true);
                  setError('');
                  try {
                    const res = await api.automationStep(session.session_id, 'next', trackingCode, { token: userToken });
                    if (res.snapshot) setSnapshot(res.snapshot);
                    const png = await api.browserScreenshotBlob(session.session_id, trackingCode, { token: userToken }).catch(() => null);
                    if (png) replaceScreenshotUrl(png);
                  } catch (e) {
                    setError(e.message || 'Could not move to next step.');
                  } finally {
                    setLoading(false);
                  }
                }}
                className="inline-flex items-center gap-1.5 bg-slate-800 hover:bg-slate-900 text-white font-bold px-3.5 min-h-[40px] rounded-xl text-xs"
              >
                {lang === 'hi' ? 'अगला चरण →' : 'Next Step →'}
              </button>
            )}
            <button
              type="button"
              disabled={loading}
              onClick={() => fetchVisualState(session.session_id)}
              className="inline-flex items-center gap-1.5 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[40px] rounded-xl text-xs"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
              {lang === 'hi' ? 'स्क्रीन रिफ्रेश करें' : 'Refresh Screen'}
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={handleClose}
              className="inline-flex items-center gap-1.5 bg-rose-600 hover:bg-rose-700 text-white font-bold px-4 min-h-[40px] rounded-xl text-xs"
            >
              <Square className="w-3.5 h-3.5" />
              {lang === 'hi' ? 'सेशन बंद करें' : 'End Session'}
            </button>
          </>
        )}
      </div>

      {/* Guided Manual Fallback & Step-by-Step Assistant */}
      {(!workerConfigured || session?.execution_mode === 'GUIDED_MANUAL') && (() => {
        const activeSteps =
          (apiGuidedSteps && apiGuidedSteps.length > 0 ? apiGuidedSteps : guidedSteps) || [];
        const portalLink = officialUrl || session?.current_url || '';
        const copyItems = citizenProfile
          ? [
              { key: 'name', label: lang === 'hi' ? 'आवेदक का नाम' : 'Full Name', val: citizenProfile.name },
              { key: 'phone', label: lang === 'hi' ? 'मोबाइल नंबर' : 'Mobile', val: citizenProfile.phone },
              { key: 'district', label: lang === 'hi' ? 'जिला' : 'District', val: citizenProfile.district },
              { key: 'state', label: lang === 'hi' ? 'राज्य' : 'State', val: citizenProfile.state_code },
            ].filter((x) => x.val)
          : [];
        return (
          <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-950 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-bold text-sm">
                {lang === 'hi' ? 'गाइडेड / मैनुअल मोड सक्रिय है' : 'Guided / Manual Mode Active'}
              </div>
              {portalLink && (
                <a
                  href={portalLink}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-3.5 min-h-[36px] rounded-xl text-xs"
                >
                  {lang === 'hi' ? 'आधिकारिक पोर्टल खोलें' : 'Open Official Portal'}
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
            </div>

            {!workerConfigured && (
              <p className="text-[11px] text-amber-900/90">
                {lang === 'hi'
                  ? 'नोट: लाइव क्लाउड ब्राउज़र के लिए अलग browser_worker कंटेनर (1–2 GB RAM, BROWSER_WORKER_URL + BROWSER_WORKER_SECRET) आवश्यक है। तब तक आप नीचे दिए गए गाइडेड स्टेप्स और 1-क्लिक Copy बटन से सुरक्षित रूप से आवेदन पूरा कर सकते हैं।'
                  : 'Note: Live Cloud Browser requires a separate browser_worker container (1–2 GB RAM, BROWSER_WORKER_URL + BROWSER_WORKER_SECRET). Meanwhile, complete your application safely using the guided steps and 1-click Copy fields below.'}
              </p>
            )}

            {copyItems.length > 0 && (
              <div className="grid sm:grid-cols-2 gap-2">
                {copyItems.map((item) => (
                  <div
                    key={item.key}
                    className="flex items-center justify-between bg-white px-3 py-2 rounded-lg border border-amber-200"
                  >
                    <div className="truncate pr-2">
                      <div className="text-[10px] text-[#475569]">{item.label}</div>
                      <div className="font-semibold text-[#0F172A] truncate">{item.val}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopy(item.key, item.val)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-blue-50 text-[#1D4ED8] font-bold hover:bg-blue-100 shrink-0"
                    >
                      {copiedKey === item.key ? <Check className="w-3.5 h-3.5 text-[#15803D]" /> : <Copy className="w-3.5 h-3.5" />}
                      {copiedKey === item.key ? (lang === 'hi' ? 'कॉपी' : 'Copied') : 'Copy'}
                    </button>
                  </div>
                ))}
              </div>
            )}

            {activeSteps.length > 0 ? (
              <ol className="list-decimal list-inside space-y-1 bg-white/80 border border-amber-200 rounded-lg p-3 text-[#0F172A]">
                {activeSteps.map((st, idx) => (
                  <li key={idx} className="leading-relaxed">{st}</li>
                ))}
              </ol>
            ) : (
              <ol className="list-decimal list-inside space-y-1 bg-white/80 border border-amber-200 rounded-lg p-3 text-[#0F172A]">
                <li>{lang === 'hi' ? 'ऊपर "आधिकारिक पोर्टल खोलें" बटन से .gov.in साइट खोलें।' : 'Open the official .gov.in portal using the button above.'}</li>
                <li>{lang === 'hi' ? 'अपनी सत्यापित जानकारी Copy बटन से फॉर्म में भरें।' : 'Paste your verified profile details into the portal form.'}</li>
                <li>{lang === 'hi' ? 'CAPTCHA व आधार OTP स्वयं भरें, समीक्षा कर अंतिम Submit करें और रसीद सुरक्षित रखें।' : 'Complete CAPTCHA/OTP yourself, review before submitting, and save your receipt.'}</li>
              </ol>
            )}
          </div>
        );
      })()}

      {/* Live Cloud Browser Screen & Interactive Controls */}
      {isLive && (
        <div className="space-y-4">
          {snapshot?.title && (
            <div className="text-xs text-[#475569] flex flex-wrap justify-between gap-2 bg-[#F8FAFC] px-3 py-2 rounded-lg border border-[#E2E8F0]">
              <span className="font-semibold truncate">{snapshot.title}</span>
              <span className="font-mono text-[11px]">
                {snapshot.expires_in_seconds ? `TTL: ${Math.floor(snapshot.expires_in_seconds / 60)}m ${snapshot.expires_in_seconds % 60}s` : ''}
              </span>
            </div>
          )}

          {screenshotUrl && (
            <div className="rounded-xl overflow-hidden border border-[#CBD5E1] bg-slate-900">
              <img
                src={screenshotUrl}
                alt={lang === 'hi' ? 'लाइव ब्राउज़र स्क्रीनशॉट' : 'Live cloud browser screenshot'}
                className="w-full h-auto block"
              />
            </div>
          )}

          {/* Accessible Form Fields + Direct OTP / CAPTCHA / Manual Correction */}
          {editableFields.length > 0 && (
            <div className="space-y-2.5">
              <div className="text-xs font-bold text-[#0F172A] flex items-center gap-1.5">
                <KeyRound className="w-4 h-4 text-[#EA580C]" />
                {lang === 'hi'
                  ? 'फ़ॉर्म फ़ील्ड्स (OTP, CAPTCHA व सुधार यहाँ दर्ज करें)'
                  : 'Accessible Form Fields (Enter OTP, CAPTCHA & Corrections)'}
              </div>
              <div className="grid gap-2">
                {editableFields.map((f) => (
                  <div
                    key={f.selector || f.field_id}
                    className={`p-3 rounded-xl border flex flex-wrap items-center gap-2 ${
                      f.is_security_field ? 'bg-amber-50 border-amber-300' : 'bg-[#F8FAFC] border-[#E2E8F0]'
                    }`}
                  >
                    <div className="min-w-[160px] flex-1">
                      <div className="text-xs font-bold text-[#0F172A]">
                        {f.label || f.field_id}
                        {f.is_security_field && (
                          <span className="ml-2 text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-200 text-amber-950">
                            {lang === 'hi' ? 'यूज़र द्वारा भरें' : 'USER ONLY'}
                          </span>
                        )}
                      </div>
                      {f.has_value && (
                        <div className="text-[11px] text-[#475569] font-mono">
                          {lang === 'hi' ? 'वर्तमान:' : 'Current:'} {f.value_masked}
                        </div>
                      )}
                    </div>
                    <input
                      type={f.is_security_field ? 'password' : 'text'}
                      autoComplete="off"
                      placeholder={
                        f.is_security_field
                          ? lang === 'hi'
                            ? 'यहाँ OTP / CAPTCHA दर्ज करें'
                            : 'Enter OTP / CAPTCHA securely'
                          : lang === 'hi'
                          ? 'नया मान लिखें'
                          : 'Enter value / correction'
                      }
                      value={inputValues[f.selector] || ''}
                      onChange={(e) =>
                        setInputValues((prev) => ({ ...prev, [f.selector]: e.target.value }))
                      }
                      className="flex-1 min-w-[170px] rounded-lg border border-[#CBD5E1] px-3 min-h-[38px] text-xs bg-white"
                    />
                    <button
                      type="button"
                      disabled={loading || !(inputValues[f.selector] || '').trim()}
                      onClick={() => handleSendUserInput(f)}
                      className="bg-[#15803D] hover:bg-green-800 disabled:opacity-50 text-white font-bold px-3 min-h-[38px] rounded-lg text-xs"
                    >
                      {lang === 'hi' ? 'दर्ज करें' : 'Send'}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Action / Submit Controls with Mandatory Explicit Approval Checkbox */}
          {actionButtons.length > 0 && (
            <div className="space-y-2.5 pt-2 border-t border-[#E2E8F0]">
              {actionButtons.some((b) => b.is_submit_control) && (
                <label className="flex items-start gap-2 text-xs text-[#0F172A] bg-blue-50 border border-blue-200 p-3 rounded-xl cursor-pointer">
                  <input
                    type="checkbox"
                    checked={submitApproval}
                    onChange={(e) => setSubmitApproval(e.target.checked)}
                    className="mt-0.5 w-4 h-4 accent-[#15803D]"
                  />
                  <span>
                    {lang === 'hi'
                      ? 'मैंने ऊपर स्क्रीनशॉट और सभी फ़ील्ड की जाँच कर ली है। मैं इस पोर्टल पर अंतिम सबमिट करने की स्पष्ट अनुमति देता/देती हूँ।'
                      : 'I have reviewed the live screenshot and all entered fields, and I explicitly approve clicking the final submit button.'}
                  </span>
                </label>
              )}
              <div className="flex flex-wrap gap-2">
                {actionButtons.map((btn) => (
                  <button
                    key={btn.selector || btn.field_id}
                    type="button"
                    disabled={loading || (btn.is_submit_control && !submitApproval)}
                    onClick={() => handleClickControl(btn)}
                    className={`px-4 min-h-[40px] rounded-xl text-xs font-bold disabled:opacity-50 ${
                      btn.is_submit_control
                        ? 'bg-[#EA580C] hover:bg-orange-700 text-white'
                        : 'bg-slate-800 hover:bg-slate-900 text-white'
                    }`}
                  >
                    {btn.label || btn.field_id}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      {reviewData && session && (
        <ApplicationReviewModal
          verification={reviewData}
          sessionId={session.session_id}
          trackingCode={trackingCode}
          userToken={userToken}
          lang={lang}
          onClose={() => setReviewData(null)}
          onApproved={(res) => {
            if (res?.session) setSession(res.session);
            setReviewData(null);
            setNotice(
              lang === 'hi'
                ? 'आपकी स्पष्ट समीक्षा स्वीकृति दर्ज हो गई है। अंतिम सबमिट करने के लिए कृपया नीचे स्वयं सबमिट बटन दबाएँ।'
                : 'Review approval recorded. Final submission still requires your explicit click below.'
            );
          }}
        />
      )}
    </div>
  );
}
