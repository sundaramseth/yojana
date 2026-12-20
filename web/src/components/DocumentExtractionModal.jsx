import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  History,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../api';

const FIELD_LABELS = {
  full_name: { hi: 'पूरा नाम', en: 'Full Name' },
  date_of_birth: { hi: 'जन्म तिथि', en: 'Date of Birth' },
  gender: { hi: 'लिंग', en: 'Gender' },
  address: { hi: 'पता', en: 'Address' },
  state: { hi: 'राज्य', en: 'State' },
  district: { hi: 'जिला', en: 'District' },
  pin_code: { hi: 'पिन कोड', en: 'PIN Code' },
  certificate_number: { hi: 'प्रमाण पत्र संख्या', en: 'Certificate No.' },
  issue_date: { hi: 'जारी दिनांक', en: 'Issue Date' },
  expiry_date: { hi: 'वैधता / समाप्ति तिथि', en: 'Expiry Date' },
  annual_income_inr: { hi: 'वार्षिक आय (₹)', en: 'Annual Income (₹)' },
  caste_category: { hi: 'जाति / वर्ग', en: 'Caste / Category' },
  ration_card_number: { hi: 'राशन कार्ड संख्या', en: 'Ration Card No.' },
  ifsc_code: { hi: 'IFSC कोड', en: 'IFSC Code' },
  aadhaar_masked: { hi: 'आधार संख्या (मास्क्ड)', en: 'Aadhaar (Masked)' },
  pan_masked: { hi: 'PAN संख्या (मास्क्ड)', en: 'PAN (Masked)' },
  account_masked: { hi: 'बैंक खाता (मास्क्ड)', en: 'Account No. (Masked)' },
};

const MANUAL_FIELD_OPTIONS = [
  'full_name',
  'date_of_birth',
  'gender',
  'address',
  'state',
  'district',
  'pin_code',
  'certificate_number',
  'issue_date',
  'expiry_date',
  'annual_income_inr',
  'caste_category',
  'ifsc_code',
  'ration_card_number',
];

function labelFor(fieldName, lang) {
  const m = FIELD_LABELS[fieldName];
  return m ? (lang === 'hi' ? m.hi : m.en) : fieldName.replace(/_/g, ' ');
}

export default function DocumentExtractionModal({
  doc,
  userToken,
  lang = 'hi',
  onClose,
  onUpdated,
}) {
  const [extraction, setExtraction] = useState(null);
  const [loading, setLoading] = useState(true);
  const [runningOcr, setRunningOcr] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [draftValues, setDraftValues] = useState({});
  const [openHistory, setOpenHistory] = useState({});
  const [newFieldKey, setNewFieldKey] = useState('full_name');
  const [newFieldVal, setNewFieldVal] = useState('');

  const previewUrl = doc?.signed_url
    ? `${api.resolveUrl(doc.signed_url)}${doc.signed_url.includes('?') ? '&inline=1' : '?inline=1'}`
    : '';

  const hydrateDrafts = (ext) => {
    const map = {};
    (ext?.fields || []).forEach((f) => {
      map[f.field_name] = f.display_value || '';
    });
    setDraftValues(map);
  };

  const loadExtraction = async () => {
    setLoading(true);
    setError('');
    try {
      const ext = await api.userGetVaultExtraction(doc.id, userToken);
      setExtraction(ext);
      hydrateDrafts(ext);
    } catch (err) {
      if (err.status === 404) {
        setExtraction(null);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (doc?.id) loadExtraction();
  }, [doc?.id]);

  const handleRunLocalOcr = async () => {
    setRunningOcr(true);
    setError('');
    try {
      const ext = await api.userExtractVaultDoc(doc.id, userToken, true);
      setExtraction(ext);
      hydrateDrafts(ext);
      onUpdated?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setRunningOcr(false);
    }
  };

  const handleConfirmSingle = async (field) => {
    setSaving(true);
    setError('');
    try {
      const val = draftValues[field.field_name];
      const ext = await api.userReviewVaultExtraction(
        doc.id,
        {
          fields: [
            {
              field_name: field.field_name,
              value: val !== field.display_value ? val : undefined,
              confirm: true,
            },
          ],
          confirm_all: false,
        },
        userToken
      );
      setExtraction(ext);
      hydrateDrafts(ext);
      onUpdated?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmAll = async () => {
    setSaving(true);
    setError('');
    try {
      const changed = (extraction?.fields || [])
        .filter((f) => draftValues[f.field_name] !== f.display_value)
        .map((f) => ({
          field_name: f.field_name,
          value: draftValues[f.field_name],
          confirm: true,
        }));
      const ext = await api.userReviewVaultExtraction(
        doc.id,
        { fields: changed, confirm_all: true },
        userToken
      );
      setExtraction(ext);
      hydrateDrafts(ext);
      onUpdated?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleAddManualField = async (e) => {
    e.preventDefault();
    if (!newFieldVal.trim()) return;
    setSaving(true);
    setError('');
    try {
      const ext = await api.userReviewVaultExtraction(
        doc.id,
        {
          fields: [{ field_name: newFieldKey, value: newFieldVal.trim(), confirm: true }],
          confirm_all: false,
        },
        userToken
      );
      setExtraction(ext);
      hydrateDrafts(ext);
      setNewFieldVal('');
      onUpdated?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/65 flex items-center justify-center p-3 sm:p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-5xl w-full max-h-[92vh] overflow-y-auto shadow-2xl border border-[#E2E8F0]">
        {/* Header */}
        <div className="bg-[#1D4ED8] text-white px-5 py-4 flex items-center justify-between gap-3 sticky top-0 z-10">
          <div>
            <h3 className="font-bold text-lg">
              {lang === 'hi'
                ? 'डॉक्यूमेंट OCR समीक्षा व सत्यापन'
                : 'Document OCR Review & Verification'}
            </h3>
            <p className="text-xs text-blue-100 truncate">
              {doc.filename} • {doc.category?.replace(/_/g, ' ')}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-white/15"
            aria-label="Close"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 grid lg:grid-cols-12 gap-5">
          {/* Left: Private Signed Preview */}
          <div className="lg:col-span-5 space-y-3">
            <div className="text-xs font-bold uppercase text-[#475569]">
              {lang === 'hi' ? 'सुरक्षित प्रीव्यू (5-मिनट Signed URL)' : 'Private Preview (5-min Signed URL)'}
            </div>
            <div className="border border-[#E2E8F0] rounded-xl overflow-hidden bg-slate-50 min-h-[260px] flex items-center justify-center">
              {doc.content_type?.startsWith('image/') ? (
                <img
                  src={previewUrl}
                  alt={doc.filename}
                  className="max-h-[420px] w-full object-contain"
                />
              ) : doc.content_type === 'application/pdf' ? (
                <iframe
                  src={previewUrl}
                  title={doc.filename}
                  className="w-full h-[420px]"
                />
              ) : (
                <div className="text-xs text-[#475569] p-6">Preview unavailable</div>
              )}
            </div>
            <div className="bg-green-50 border border-green-200 rounded-xl p-3 text-xs text-green-950 flex items-start gap-2">
              <ShieldCheck className="w-4 h-4 text-[#15803D] shrink-0 mt-0.5" />
              <span>
                {lang === 'hi'
                  ? 'प्राइवेसी सुरक्षा: OCR लोकल Tesseract इंजन पर चलता है। आधार/PAN/खाता संख्या हमेशा मास्क्ड और एन्क्रिप्टेड रहती है, और Google Gemini को पूरा दस्तावेज़ नहीं भेजा जाता।'
                  : 'Privacy guarantee: OCR runs locally using Tesseract. Aadhaar/PAN/account numbers remain masked & encrypted, and full documents are never sent to Gemini.'}
              </span>
            </div>
          </div>

          {/* Right: Extracted Fields & User Confirmation */}
          <div className="lg:col-span-7 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold text-[#475569]">
                {extraction ? (
                  <>
                    Engine: <span className="font-mono text-[#0F172A]">{extraction.engine}</span> • Confidence:{' '}
                    <span className="font-bold text-[#0F172A]">{Math.round(extraction.overall_confidence * 100)}%</span> • Status:{' '}
                    <span className="font-bold text-[#1D4ED8]">{extraction.status}</span>
                  </>
                ) : (
                  lang === 'hi' ? 'अभी तक OCR नहीं चला है।' : 'No OCR extraction yet.'
                )}
              </div>
              <button
                type="button"
                disabled={runningOcr}
                onClick={handleRunLocalOcr}
                className="inline-flex items-center gap-1.5 bg-[#1D4ED8] hover:bg-blue-800 disabled:opacity-60 text-white text-xs font-bold px-3.5 min-h-[38px] rounded-lg"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${runningOcr ? 'animate-spin' : ''}`} />
                {runningOcr
                  ? lang === 'hi' ? 'स्कैन हो रहा है...' : 'Scanning...'
                  : extraction
                  ? lang === 'hi' ? 'दोबारा OCR चलाएं' : 'Re-run Local OCR'
                  : lang === 'hi' ? 'लोकल OCR चलाएं' : 'Run Local OCR'}
              </button>
            </div>

            {error && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-semibold">
                {error}
              </div>
            )}

            {extraction?.warnings?.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-950 text-xs space-y-1">
                {extraction.warnings.map((w, i) => (
                  <div key={i} className="flex items-start gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 text-[#EA580C] shrink-0 mt-0.5" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            {loading ? (
              <div className="py-10 text-center text-sm text-[#475569]">Loading extraction...</div>
            ) : (
              <>
                {extraction?.fields?.length > 0 && (
                  <div className="space-y-2.5">
                    {extraction.fields.map((f) => {
                      const lowConf = f.confidence < 0.75;
                      const isVerified = f.verification_status !== 'UNVERIFIED';
                      const hist = f.correction_history || [];
                      return (
                        <div
                          key={f.id}
                          className={`p-3 rounded-xl border space-y-2 ${
                            isVerified
                              ? 'bg-green-50/50 border-green-300'
                              : lowConf
                              ? 'bg-amber-50/50 border-amber-300'
                              : 'bg-[#F8FAFC] border-[#E2E8F0]'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span className="text-xs font-bold text-[#0F172A]">
                                {labelFor(f.field_name, lang)}
                              </span>
                              {f.is_sensitive && (
                                <span className="inline-flex items-center gap-1 text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-200 text-slate-800">
                                  <Lock className="w-2.5 h-2.5" /> Masked
                                </span>
                              )}
                              {lowConf && !isVerified && (
                                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-200 text-amber-950">
                                  Low Confidence
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-2 text-[11px]">
                              <span className="text-[#475569] font-mono">
                                {Math.round(f.confidence * 100)}%
                              </span>
                              <span
                                className={`font-bold px-2 py-0.5 rounded-full ${
                                  isVerified
                                    ? 'bg-green-100 text-[#15803D]'
                                    : 'bg-slate-200 text-[#475569]'
                                }`}
                              >
                                {f.verification_status}
                              </span>
                            </div>
                          </div>

                          <div className="flex gap-2">
                            <input
                              type="text"
                              value={draftValues[f.field_name] ?? ''}
                              onChange={(e) =>
                                setDraftValues((prev) => ({
                                  ...prev,
                                  [f.field_name]: e.target.value,
                                }))
                              }
                              className="flex-1 rounded-lg border border-[#E2E8F0] bg-white px-3 min-h-[38px] text-sm"
                            />
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => handleConfirmSingle(f)}
                              className="inline-flex items-center gap-1 px-3 min-h-[38px] rounded-lg bg-[#15803D] hover:bg-green-800 disabled:opacity-60 text-white text-xs font-bold"
                            >
                              <Check className="w-3.5 h-3.5" />
                              {lang === 'hi' ? 'पुष्टि' : 'Confirm'}
                            </button>
                          </div>

                          {hist.length > 0 && (
                            <div className="pt-1">
                              <button
                                type="button"
                                onClick={() =>
                                  setOpenHistory((prev) => ({ ...prev, [f.id]: !prev[f.id] }))
                                }
                                className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1D4ED8] hover:underline"
                              >
                                <History className="w-3 h-3" />
                                {lang === 'hi' ? `सुधार इतिहास (${hist.length})` : `Correction history (${hist.length})`}
                              </button>
                              {openHistory[f.id] && (
                                <div className="mt-1.5 space-y-1 text-[11px] text-[#475569] bg-white p-2 rounded-lg border border-[#E2E8F0]">
                                  {hist.map((h) => (
                                    <div key={h.id}>
                                      {h.previous_masked || '—'} → <strong className="text-[#0F172A]">{h.new_masked}</strong>{' '}
                                      ({new Date(h.changed_at).toLocaleString(lang === 'hi' ? 'hi-IN' : 'en-IN')})
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}

                    <button
                      type="button"
                      disabled={saving}
                      onClick={handleConfirmAll}
                      className="w-full inline-flex items-center justify-center gap-1.5 bg-[#15803D] hover:bg-green-800 disabled:opacity-60 text-white font-bold min-h-[44px] rounded-xl text-sm"
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      {lang === 'hi' ? 'सभी जानकारी की पुष्टि करें' : 'Confirm All Fields'}
                    </button>
                  </div>
                )}

                {/* Manual Add Missing Field */}
                <form
                  onSubmit={handleAddManualField}
                  className="bg-[#F8FAFC] p-3.5 rounded-xl border border-[#E2E8F0] space-y-2"
                >
                  <div className="text-xs font-bold text-[#0F172A]">
                    {lang === 'hi' ? 'कोई छूटी जानकारी स्वयं जोड़ें:' : 'Add a missing verified field manually:'}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <select
                      value={newFieldKey}
                      onChange={(e) => setNewFieldKey(e.target.value)}
                      className="rounded-lg border border-[#E2E8F0] bg-white px-2.5 min-h-[40px] text-xs"
                    >
                      {MANUAL_FIELD_OPTIONS.map((k) => (
                        <option key={k} value={k}>
                          {labelFor(k, lang)}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      placeholder={lang === 'hi' ? 'सटीक मान लिखें' : 'Enter verified value'}
                      value={newFieldVal}
                      onChange={(e) => setNewFieldVal(e.target.value)}
                      className="flex-1 min-w-[160px] rounded-lg border border-[#E2E8F0] bg-white px-3 min-h-[40px] text-xs"
                    />
                    <button
                      type="submit"
                      disabled={saving || !newFieldVal.trim()}
                      className="inline-flex items-center gap-1 px-3 min-h-[40px] rounded-lg bg-[#EA580C] hover:bg-orange-700 disabled:opacity-50 text-white text-xs font-bold"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      {lang === 'hi' ? 'जोड़ें' : 'Add'}
                    </button>
                  </div>
                </form>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
