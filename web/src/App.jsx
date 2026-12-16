import { useEffect, useState } from 'react';
import {
  ShieldAlert,
  Search,
  CheckCircle2,
  ExternalLink,
  IndianRupee,
  FileText,
  UserCheck,
  Clock,
  Sparkles,
  MessageCircle,
  ArrowRight,
  X,
  Upload,
  Download,
  Trash2,
  Lock,
} from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { api } from './api';

const STATUS_LABELS = {
  SUBMITTED: { label: 'आवेदन प्राप्त', color: 'bg-slate-100 text-slate-700' },
  DOCS_CHECKED: { label: 'डॉक्यूमेंट चेक हुए', color: 'bg-blue-100 text-blue-800' },
  FORM_IN_PROGRESS: { label: 'फॉर्म भरा जा रहा है', color: 'bg-amber-100 text-amber-800' },
  OTP_REQUIRED: { label: 'OTP वेरिफिकेशन बाकी', color: 'bg-purple-100 text-purple-800' },
  COMPLETED: { label: 'फॉर्म सबमिट / रसीद तैयार', color: 'bg-emerald-100 text-emerald-800' },
  REJECTED: { label: 'अपूर्ण / अस्वीकृत', color: 'bg-rose-100 text-rose-800' },
};

const DOC_TYPES = [
  'आधार कार्ड',
  'बैंक पासबुक',
  'राशन कार्ड',
  'आय / जाति / निवास प्रमाण पत्र',
  'पासपोर्ट साइज फोटो',
  'जमीन खतौनी / 7/12',
  'अन्य दस्तावेज़',
];

export default function App() {
  const [activeTab, setActiveTab] = useState('citizen'); // citizen | track | agent
  const [stateFilter, setStateFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [schemes, setSchemes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Eligibility checker
  const [eligForm, setEligForm] = useState({
    state: 'UP',
    age: 30,
    annual_income_inr: 120000,
    gender: 'FEMALE',
    occupation: 'OTHER',
  });
  const [eligActive, setEligActive] = useState(false);

  // Selected scheme modal
  const [selectedScheme, setSelectedScheme] = useState(null);
  const [applyMode, setApplyMode] = useState('AGENT_PAID'); // SELF_FREE | AGENT_PAID
  const [applyForm, setApplyForm] = useState({
    citizen_name: '',
    citizen_phone: '',
    district: '',
    notes_hi: '',
    dpdp_consent: false,
  });
  const [createdOrder, setCreatedOrder] = useState(null);
  const [utrInput, setUtrInput] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Document Upload inside modal or tracking
  const [docType, setDocType] = useState(DOC_TYPES[0]);
  const [docFile, setDocFile] = useState(null);
  const [uploadingDoc, setUploadingDoc] = useState(false);

  // Live Tracking
  const [trackInput, setTrackInput] = useState('');
  const [trackedOrder, setTrackedOrder] = useState(null);
  const [trackError, setTrackError] = useState('');

  // Agent Dashboard
  const [agentPin, setAgentPin] = useState('');
  const [agentUnlocked, setAgentUnlocked] = useState(false);
  const [agentOrders, setAgentOrders] = useState([]);
  const [agentFilter, setAgentFilter] = useState('ALL');
  const [agentMsg, setAgentMsg] = useState({});
  const [agentAuthError, setAgentAuthError] = useState('');

  const loadSchemes = async (state = stateFilter) => {
    setLoading(true);
    setError('');
    try {
      const data = await api.getSchemes(state);
      setSchemes(data);
      setEligActive(false);
    } catch (e) {
      setError(e.message || 'बैकएंड से कनेक्ट नहीं हो पाया। पक्का करें कि FastAPI सर्वर चल रहा है।');
    } finally {
      setLoading(false);
    }
  };

  const loadAgentOrders = async (status = agentFilter, pin = agentPin) => {
    setAgentAuthError('');
    try {
      const data = await api.getAgentOrders(status, pin);
      setAgentOrders(data);
      setAgentUnlocked(true);
    } catch (e) {
      setAgentUnlocked(false);
      setAgentAuthError(e.message);
    }
  };

  useEffect(() => {
    loadSchemes(stateFilter);
  }, [stateFilter]);

  useEffect(() => {
    if (activeTab === 'agent' && agentUnlocked) {
      loadAgentOrders(agentFilter, agentPin);
    }
  }, [activeTab, agentFilter]);

  const handleEligibilityCheck = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const data = await api.checkEligibility({
        ...eligForm,
        age: Number(eligForm.age),
        annual_income_inr: Number(eligForm.annual_income_inr),
      });
      setSchemes(data);
      setEligActive(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleApplySubmit = async (e) => {
    e.preventDefault();
    if (!selectedScheme) return;
    setSubmitting(true);
    setError('');
    try {
      const order = await api.createApplication({
        scheme_id: selectedScheme.id,
        citizen_name: applyForm.citizen_name,
        citizen_phone: applyForm.citizen_phone,
        state: selectedScheme.state === 'ALL' ? 'UP' : selectedScheme.state,
        district: applyForm.district || null,
        mode: applyMode,
        notes_hi: applyForm.notes_hi || null,
        dpdp_consent: applyForm.dpdp_consent,
      });
      setCreatedOrder(order);
    } catch (err) {
      alert(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleUploadDoc = async (e, targetCode, onUpdated) => {
    e.preventDefault();
    if (!docFile) {
      alert('कृपया पहले कोई फोटो या PDF चुनें।');
      return;
    }
    setUploadingDoc(true);
    try {
      const updated = await api.uploadDocument(targetCode, docType, docFile);
      onUpdated(updated);
      setDocFile(null);
      e.target.reset();
    } catch (err) {
      alert(err.message);
    } finally {
      setUploadingDoc(false);
    }
  };

  const handleConfirmUtr = async (e) => {
    e.preventDefault();
    if (!createdOrder || !utrInput.trim()) return;
    try {
      const updated = await api.confirmPayment(createdOrder.tracking_code, utrInput.trim());
      setCreatedOrder(updated);
      setUtrInput('');
    } catch (err) {
      alert(err.message);
    }
  };

  const handleTrackSearch = async (e) => {
    e.preventDefault();
    setTrackError('');
    setTrackedOrder(null);
    if (!trackInput.trim()) return;
    try {
      const data = await api.trackApplication(trackInput.trim());
      setTrackedOrder(data);
    } catch (err) {
      setTrackError(err.message);
    }
  };

  const handleDeleteDocs = async (trackingCode) => {
    if (!confirm('क्या आप अपने अपलोड किए गए सभी डॉक्यूमेंट्स डिलीट करना चाहते हैं?')) return;
    try {
      const updated = await api.deleteDocuments(trackingCode);
      setTrackedOrder(updated);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleAgentStatusChange = async (code, newStatus) => {
    const customMsg = agentMsg[code]?.trim() || `स्टेटस अपडेट: ${STATUS_LABELS[newStatus]?.label || newStatus}`;
    try {
      await api.updateAgentOrderStatus(
        code,
        {
          status: newStatus,
          message_hi: customMsg,
          agent_name: 'वेरिफाइड साइबर कैफे एजेंट',
        },
        agentPin
      );
      loadAgentOrders(agentFilter, agentPin);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleAgentReceiptUpload = async (code, file) => {
    if (!file) return;
    try {
      await api.uploadAgentReceipt(code, file, agentPin);
      alert('सरकारी रसीद सफलतापूर्वक अपलोड हो गई!');
      loadAgentOrders(agentFilter, agentPin);
    } catch (err) {
      alert(err.message);
    }
  };

  const filteredSchemes = schemes.filter((s) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      s.title_hi.toLowerCase().includes(q) ||
      s.title_en.toLowerCase().includes(q) ||
      s.category.toLowerCase().includes(q)
    );
  });

  return (
    <div className="min-h-screen flex flex-col">
      {/* Mandatory Play Store & Legal Disclaimer Banner */}
      <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-900 flex items-center justify-center gap-2 text-center">
        <ShieldAlert className="w-4 h-4 shrink-0 text-amber-700" />
        <span>
          <strong>अस्वीकरण:</strong> यह कोई सरकारी ऐप या वेबसाइट नहीं है। यह एक प्राइवेट सुविधा (Facilitation) प्लेटफॉर्म है। सभी आधिकारिक फॉर्म लिंक असली <code>.gov.in</code> पोर्टल पर जाते हैं।
        </span>
      </div>

      {/* Header & Navigation */}
      <header className="bg-teal-700 text-white shadow-sm sticky top-0 z-20">
        <div className="max-w-6xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight">योजना सहायक (Yojana Sahayak)</h1>
            <p className="text-xs text-teal-100">खुद भरें (₹0 फ्री) या वेरिफाइड एजेंट से भरवाएं (₹50)</p>
          </div>
          <nav className="flex gap-2">
            <button
              onClick={() => setActiveTab('citizen')}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                activeTab === 'citizen' ? 'bg-white text-teal-800' : 'bg-teal-800/70 text-white hover:bg-teal-800'
              }`}
            >
              योजनाएँ (Citizen)
            </button>
            <button
              onClick={() => setActiveTab('track')}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                activeTab === 'track' ? 'bg-white text-teal-800' : 'bg-teal-800/70 text-white hover:bg-teal-800'
              }`}
            >
              स्टेटस ट्रैक करें
            </button>
            <button
              onClick={() => setActiveTab('agent')}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                activeTab === 'agent' ? 'bg-white text-teal-800' : 'bg-teal-800/70 text-white hover:bg-teal-800'
              }`}
            >
              एजेंट डैशबोर्ड
            </button>
          </nav>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 py-6">
        {error && (
          <div className="mb-4 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-sm">
            {error}
          </div>
        )}

        {/* ================= TAB 1: CITIZEN PORTAL ================= */}
        {activeTab === 'citizen' && (
          <div className="space-y-6">
            {/* Eligibility Checker Card */}
            <section className="bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 shadow-sm">
              <div className="flex items-center justify-between flex-wrap gap-2 mb-3">
                <h2 className="text-base font-bold flex items-center gap-2 text-slate-800">
                  <Sparkles className="w-5 h-5 text-teal-600" />
                  पात्रता जाँचें (30 सेकंड में जानें कौन-सी योजना मिलेगी)
                </h2>
                {eligActive && (
                  <button
                    onClick={() => loadSchemes(stateFilter)}
                    className="text-xs text-teal-700 underline font-medium"
                  >
                    सभी 10 योजनाएँ फिर से दिखाएं
                  </button>
                )}
              </div>
              <form onSubmit={handleEligibilityCheck} className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <div>
                  <label className="block text-xs text-slate-600 mb-1">राज्य (State)</label>
                  <select
                    value={eligForm.state}
                    onChange={(e) => setEligForm({ ...eligForm, state: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                  >
                    <option value="UP">उत्तर प्रदेश (UP)</option>
                    <option value="MH">महाराष्ट्र (MH)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-600 mb-1">उम्र (Age)</label>
                  <input
                    type="number"
                    min="0"
                    max="120"
                    value={eligForm.age}
                    onChange={(e) => setEligForm({ ...eligForm, age: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-600 mb-1">वार्षिक आय (₹)</label>
                  <input
                    type="number"
                    min="0"
                    step="10000"
                    value={eligForm.annual_income_inr}
                    onChange={(e) => setEligForm({ ...eligForm, annual_income_inr: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-600 mb-1">लिंग (Gender)</label>
                  <select
                    value={eligForm.gender}
                    onChange={(e) => setEligForm({ ...eligForm, gender: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                  >
                    <option value="FEMALE">महिला (Female)</option>
                    <option value="MALE">पुरुष (Male)</option>
                    <option value="OTHER">अन्य (Other)</option>
                  </select>
                </div>
                <div className="flex items-end col-span-2 sm:col-span-1">
                  <button
                    type="submit"
                    className="w-full bg-teal-700 hover:bg-teal-800 text-white font-semibold py-2 px-3 rounded-lg text-sm transition"
                  >
                    योजना खोजें
                  </button>
                </div>
              </form>
            </section>

            {/* State Filter + Search */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-2">
                {[
                  { id: 'ALL', label: 'सभी (10)' },
                  { id: 'UP', label: 'उत्तर प्रदेश (5)' },
                  { id: 'MH', label: 'महाराष्ट्र (5)' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    onClick={() => setStateFilter(tab.id)}
                    className={`px-3.5 py-1.5 rounded-full text-sm font-medium border transition ${
                      stateFilter === tab.id
                        ? 'bg-teal-700 text-white border-teal-700'
                        : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-100'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
              <div className="relative w-full sm:w-72">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  placeholder="योजना का नाम खोजें..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 bg-white text-sm"
                />
              </div>
            </div>

            {/* Schemes Grid */}
            {loading ? (
              <div className="text-center py-12 text-slate-500">योजनाएँ लोड हो रही हैं...</div>
            ) : filteredSchemes.length === 0 ? (
              <div className="text-center py-12 bg-white rounded-xl border border-slate-200 text-slate-600">
                कोई योजना नहीं मिली। फ़िल्टर बदलकर देखें।
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {filteredSchemes.map((s) => (
                  <div
                    key={s.id}
                    className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm hover:shadow-md transition flex flex-col justify-between"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-teal-50 text-teal-800 border border-teal-200">
                          {s.state === 'UP' ? 'उत्तर प्रदेश' : 'महाराष्ट्र'} • {s.category}
                        </span>
                        <span className="text-xs font-bold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded">
                          खुद: ₹0 | एजेंट: ₹{s.agent_fee_inr}
                        </span>
                      </div>
                      <h3 className="text-lg font-bold text-slate-900">{s.title_hi}</h3>
                      <p className="text-xs text-slate-500 mb-2">{s.title_en}</p>
                      <p className="text-sm text-slate-700 mb-3">{s.short_desc_hi}</p>
                      <div className="text-xs text-slate-600 mb-4">
                        <strong>जरूरी डॉक्यूमेंट्स:</strong> {s.required_docs_hi.slice(0, 3).join(', ')}
                        {s.required_docs_hi.length > 3 ? '...' : ''}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100">
                      <a
                        href={s.official_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs text-slate-600 hover:text-teal-700 flex items-center gap-1 underline"
                      >
                        आधिकारिक पोर्टल (.gov.in) <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                      <button
                        onClick={() => {
                          setSelectedScheme(s);
                          setCreatedOrder(null);
                          setApplyMode('AGENT_PAID');
                        }}
                        className="bg-teal-700 hover:bg-teal-800 text-white text-sm font-semibold px-4 py-2 rounded-lg flex items-center gap-1.5 transition"
                      >
                        आवेदन करें <ArrowRight className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ================= TAB 2: LIVE TRACKING ================= */}
        {activeTab === 'track' && (
          <div className="max-w-2xl mx-auto bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
            <h2 className="text-lg font-bold mb-1">अपने आवेदन का लाइव स्टेटस देखें</h2>
            <p className="text-xs text-slate-500 mb-4">आवेदन करते समय मिला ट्रैकिंग कोड (जैसे YS-A1B2C3) डालें।</p>
            <form onSubmit={handleTrackSearch} className="flex gap-2 mb-5">
              <input
                type="text"
                placeholder="YS-XXXXXX"
                value={trackInput}
                onChange={(e) => setTrackInput(e.target.value.toUpperCase())}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
              />
              <button
                type="submit"
                className="bg-teal-700 hover:bg-teal-800 text-white font-semibold px-4 py-2 rounded-lg text-sm"
              >
                ट्रैक करें
              </button>
            </form>

            {trackError && <p className="text-sm text-rose-600 mb-3">{trackError}</p>}

            {trackedOrder && (
              <div className="border-t border-slate-200 pt-4 space-y-5">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div>
                    <div className="text-xs text-slate-500">ट्रैकिंग कोड: {trackedOrder.tracking_code}</div>
                    <h3 className="font-bold text-slate-900">{trackedOrder.scheme_title_hi}</h3>
                    <div className="text-xs text-slate-600">आवेदक: {trackedOrder.citizen_name}</div>
                  </div>
                  <span
                    className={`text-xs font-semibold px-3 py-1 rounded-full ${
                      STATUS_LABELS[trackedOrder.status]?.color || 'bg-slate-100'
                    }`}
                  >
                    {STATUS_LABELS[trackedOrder.status]?.label || trackedOrder.status}
                  </span>
                </div>

                {/* Official Receipt Download */}
                {trackedOrder.receipt && (
                  <div className="bg-emerald-50 border border-emerald-200 p-4 rounded-xl flex items-center justify-between flex-wrap gap-3">
                    <div>
                      <div className="font-bold text-sm text-emerald-900">🎉 सरकारी रसीद तैयार है!</div>
                      <div className="text-xs text-emerald-700">{trackedOrder.receipt.filename}</div>
                    </div>
                    <a
                      href={api.getDownloadUrl(trackedOrder.receipt.download_url)}
                      target="_blank"
                      rel="noreferrer"
                      className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold px-4 py-2 rounded-lg flex items-center gap-1.5"
                    >
                      <Download className="w-4 h-4" /> रसीद डाउनलोड करें
                    </a>
                  </div>
                )}

                {/* Uploaded Documents & DPDP Delete */}
                <div className="bg-slate-50 p-4 rounded-xl border border-slate-200 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold text-slate-700 uppercase">अपलोड किए गए डॉक्यूमेंट्स ({trackedOrder.documents?.length || 0})</h4>
                    {trackedOrder.documents?.length > 0 && (
                      <button
                        onClick={() => handleDeleteDocs(trackedOrder.tracking_code)}
                        className="text-xs text-rose-700 hover:underline flex items-center gap-1 font-medium"
                      >
                        <Trash2 className="w-3.5 h-3.5" /> मेरे डॉक्यूमेंट्स डिलीट करें (DPDP)
                      </button>
                    )}
                  </div>
                  {trackedOrder.documents?.length > 0 && (
                    <ul className="text-xs space-y-1">
                      {trackedOrder.documents.map((d) => (
                        <li key={d.id} className="flex items-center justify-between bg-white px-3 py-1.5 rounded border">
                          <span>{d.doc_type} — {d.filename}</span>
                          <a
                            href={api.getDownloadUrl(d.download_url)}
                            target="_blank"
                            rel="noreferrer"
                            className="text-teal-700 underline"
                          >
                            देखें
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}

                  {/* Add more documents */}
                  <form
                    onSubmit={(e) => handleUploadDoc(e, trackedOrder.tracking_code, setTrackedOrder)}
                    className="flex flex-wrap gap-2 pt-1"
                  >
                    <select
                      value={docType}
                      onChange={(e) => setDocType(e.target.value)}
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                    >
                      {DOC_TYPES.map((dt) => (
                        <option key={dt} value={dt}>{dt}</option>
                      ))}
                    </select>
                    <input
                      type="file"
                      accept=".jpg,.jpeg,.png,.webp,.pdf"
                      onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                      className="text-xs flex-1"
                    />
                    <button
                      disabled={uploadingDoc}
                      type="submit"
                      className="bg-teal-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg flex items-center gap-1"
                    >
                      <Upload className="w-3.5 h-3.5" /> {uploadingDoc ? 'अपलोड...' : 'अपलोड करें'}
                    </button>
                  </form>
                </div>

                {/* Timeline Logs */}
                <div className="space-y-2">
                  <h4 className="text-xs font-bold text-slate-700 uppercase">अपडेट टाइमलाइन</h4>
                  {trackedOrder.logs.map((log, i) => (
                    <div key={i} className="flex items-start gap-2.5 text-sm bg-slate-50 p-2.5 rounded-lg">
                      <Clock className="w-4 h-4 text-teal-600 mt-0.5 shrink-0" />
                      <div>
                        <p className="text-slate-800">{log.message_hi}</p>
                        <p className="text-[11px] text-slate-400">
                          {new Date(log.created_at).toLocaleString('hi-IN')}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* ================= TAB 3: AGENT DASHBOARD ================= */}
        {activeTab === 'agent' && (
          <div className="space-y-4">
            {!agentUnlocked ? (
              <div className="max-w-md mx-auto bg-white p-6 rounded-2xl border border-slate-200 shadow-sm space-y-4">
                <div className="flex items-center gap-2 text-slate-900 font-bold text-lg">
                  <Lock className="w-5 h-5 text-teal-700" /> एजेंट डैशबोर्ड लॉगिन
                </div>
                <p className="text-xs text-slate-600">
                  नागरिकों के डॉक्यूमेंट्स और नंबर सुरक्षित रखने के लिए एजेंट पिन डालें (डिफ़ॉल्ट पिन: <code>1234</code>)।
                </p>
                {agentAuthError && <p className="text-xs text-rose-600">{agentAuthError}</p>}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    loadAgentOrders(agentFilter, agentPin);
                  }}
                  className="flex gap-2"
                >
                  <input
                    type="password"
                    required
                    placeholder="Agent PIN"
                    value={agentPin}
                    onChange={(e) => setAgentPin(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                  <button
                    type="submit"
                    className="bg-teal-700 hover:bg-teal-800 text-white font-semibold px-4 py-2 rounded-lg text-sm"
                  >
                    खोलें
                  </button>
                </form>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-2xl border border-slate-200">
                  <div>
                    <h2 className="text-lg font-bold flex items-center gap-2">
                      <UserCheck className="w-5 h-5 text-teal-700" />
                      एजेंट डैशबोर्ड (₹50 पेड ऑर्डर्स)
                    </h2>
                    <p className="text-xs text-slate-500">
                      हर सफल फॉर्म पर एजेंट को ₹25–₹30 और प्लेटफॉर्म को ₹20–₹25।
                    </p>
                  </div>
                  <select
                    value={agentFilter}
                    onChange={(e) => setAgentFilter(e.target.value)}
                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="ALL">सभी ऑर्डर्स</option>
                    <option value="SUBMITTED">नए (SUBMITTED)</option>
                    <option value="DOCS_CHECKED">डॉक्यूमेंट चेक</option>
                    <option value="FORM_IN_PROGRESS">फॉर्म जारी</option>
                    <option value="OTP_REQUIRED">OTP बाकी</option>
                    <option value="COMPLETED">पूर्ण (COMPLETED)</option>
                  </select>
                </div>

                {agentOrders.length === 0 ? (
                  <div className="bg-white p-8 rounded-2xl border border-slate-200 text-center text-slate-500">
                    अभी कोई ₹50 एजेंट ऑर्डर नहीं है।
                  </div>
                ) : (
                  <div className="space-y-3">
                    {agentOrders.map((order) => (
                      <div
                        key={order.id}
                        className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-3"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-xs font-bold bg-slate-100 px-2 py-0.5 rounded">
                                {order.tracking_code}
                              </span>
                              <span
                                className={`text-xs font-semibold px-2 py-0.5 rounded ${
                                  order.payment_status === 'PAID'
                                    ? 'bg-emerald-100 text-emerald-800'
                                    : 'bg-amber-100 text-amber-800'
                                }`}
                              >
                                पेमेंट: {order.payment_status} {order.upi_utr ? `(UTR: ${order.upi_utr})` : ''}
                              </span>
                            </div>
                            <h3 className="font-bold text-slate-900 mt-1">{order.scheme_title_hi}</h3>
                            <p className="text-sm text-slate-700">
                              नागरिक: <strong>{order.citizen_name}</strong> ({order.citizen_phone}) •{' '}
                              {order.district || order.state}
                            </p>
                            {order.notes_hi && (
                              <p className="text-xs text-slate-600 mt-1">नोट: {order.notes_hi}</p>
                            )}
                          </div>

                          <div className="flex flex-wrap gap-2">
                            <a
                              href={`https://wa.me/91${order.citizen_phone.replace(/\D/g, '').slice(-10)}?text=${encodeURIComponent(
                                `नमस्ते ${order.citizen_name}, मैं योजना सहायक एजेंट बोल रहा हूँ। आपके आवेदन (${order.tracking_code}) के लिए संपर्क किया है।`
                              )}`}
                              target="_blank"
                              rel="noreferrer"
                              className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg flex items-center gap-1"
                            >
                              <MessageCircle className="w-3.5 h-3.5" /> WhatsApp OTP चैट
                            </a>
                            {order.official_url && (
                              <a
                                href={order.official_url}
                                target="_blank"
                                rel="noreferrer"
                                className="bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold px-3 py-1.5 rounded-lg flex items-center gap-1"
                              >
                                पोर्टल खोलें <ExternalLink className="w-3.5 h-3.5" />
                              </a>
                            )}
                          </div>
                        </div>

                        {/* Citizen Uploaded Docs for Agent */}
                        <div className="bg-slate-50 p-3 rounded-xl text-xs space-y-2">
                          <div className="font-bold text-slate-700">
                            नागरिक के डॉक्यूमेंट्स ({order.documents?.length || 0}):
                          </div>
                          {order.documents?.length > 0 ? (
                            <div className="flex flex-wrap gap-2">
                              {order.documents.map((d) => (
                                <a
                                  key={d.id}
                                  href={api.getDownloadUrl(d.download_url)}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="bg-white border border-slate-300 hover:border-teal-600 px-2.5 py-1 rounded-lg flex items-center gap-1 text-teal-800 font-medium"
                                >
                                  <Download className="w-3 h-3" /> {d.doc_type}
                                </a>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-500">अभी कोई डॉक्यूमेंट अपलोड नहीं हुआ।</span>
                          )}

                          {/* Agent Receipt Upload */}
                          <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-200">
                            <span className="font-semibold text-slate-700">सरकारी रसीद अपलोड (PDF/JPG):</span>
                            <input
                              type="file"
                              accept=".pdf,.jpg,.jpeg,.png"
                              onChange={(e) => handleAgentReceiptUpload(order.tracking_code, e.target.files?.[0])}
                              className="text-xs"
                            />
                            {order.receipt && (
                              <span className="text-emerald-700 font-semibold">✅ अपलोड हो चुकी है ({order.receipt.filename})</span>
                            )}
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                          <input
                            type="text"
                            placeholder="नागरिक के लिए अपडेट संदेश लिखें..."
                            value={agentMsg[order.tracking_code] || ''}
                            onChange={(e) =>
                              setAgentMsg({ ...agentMsg, [order.tracking_code]: e.target.value })
                            }
                            className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                          />
                          <select
                            value={order.status}
                            onChange={(e) => handleAgentStatusChange(order.tracking_code, e.target.value)}
                            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold bg-slate-50"
                          >
                            {Object.entries(STATUS_LABELS).map(([key, val]) => (
                              <option key={key} value={key}>
                                {val.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </main>

      {/* ================= SCHEME DETAIL & APPLY MODAL ================= */}
      {selectedScheme && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl relative">
            <button
              onClick={() => setSelectedScheme(null)}
              className="absolute right-4 top-4 text-slate-400 hover:text-slate-700"
            >
              <X className="w-5 h-5" />
            </button>

            <span className="text-xs font-semibold text-teal-700">
              {selectedScheme.state === 'UP' ? 'उत्तर प्रदेश' : 'महाराष्ट्र'} • {selectedScheme.category}
            </span>
            <h2 className="text-xl font-bold text-slate-900 mt-1">{selectedScheme.title_hi}</h2>
            <p className="text-sm text-slate-600 mt-1 mb-4">{selectedScheme.short_desc_hi}</p>

            {!createdOrder ? (
              <>
                <div className="grid grid-cols-2 gap-3 mb-5">
                  <button
                    type="button"
                    onClick={() => setApplyMode('SELF_FREE')}
                    className={`p-3 rounded-xl border text-left transition ${
                      applyMode === 'SELF_FREE'
                        ? 'border-teal-600 bg-teal-50 ring-1 ring-teal-600'
                        : 'border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    <div className="font-bold text-sm text-slate-900 flex items-center gap-1.5">
                      <FileText className="w-4 h-4 text-teal-700" /> खुद भरें (₹0 फ्री)
                    </div>
                    <p className="text-xs text-slate-600 mt-0.5">आसान हिंदी गाइड + सरकारी लिंक</p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setApplyMode('AGENT_PAID')}
                    className={`p-3 rounded-xl border text-left transition ${
                      applyMode === 'AGENT_PAID'
                        ? 'border-teal-600 bg-teal-50 ring-1 ring-teal-600'
                        : 'border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    <div className="font-bold text-sm text-slate-900 flex items-center gap-1.5">
                      <IndianRupee className="w-4 h-4 text-emerald-700" /> एजेंट से भरवाएं (₹50)
                    </div>
                    <p className="text-xs text-slate-600 mt-0.5">वेरिफाइड एजेंट पूरा फॉर्म भरेगा</p>
                  </button>
                </div>

                <div className="grid sm:grid-cols-2 gap-4 mb-5 bg-slate-50 p-4 rounded-xl text-xs">
                  <div>
                    <h4 className="font-bold text-slate-800 mb-1.5">पात्रता (Eligibility):</h4>
                    <ul className="list-disc pl-4 space-y-1 text-slate-700">
                      {selectedScheme.eligibility_hi.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <h4 className="font-bold text-slate-800 mb-1.5">जरूरी डॉक्यूमेंट्स:</h4>
                    <ul className="list-disc pl-4 space-y-1 text-slate-700">
                      {selectedScheme.required_docs_hi.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                {applyMode === 'SELF_FREE' && (
                  <div className="mb-5 p-4 rounded-xl border border-teal-200 bg-teal-50/50 space-y-2">
                    <h4 className="font-bold text-sm text-teal-900">खुद फॉर्म भरने के आसान स्टेप्स:</h4>
                    <ol className="list-decimal pl-5 text-xs text-slate-700 space-y-1">
                      {selectedScheme.self_guide_steps_hi.map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ol>
                    <div className="pt-2">
                      <a
                        href={selectedScheme.official_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold px-4 py-2 rounded-lg"
                      >
                        आधिकारिक पोर्टल पर जाएं (.gov.in) <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    </div>
                  </div>
                )}

                <form onSubmit={handleApplySubmit} className="space-y-3">
                  <div className="grid sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">पूरा नाम *</label>
                      <input
                        required
                        type="text"
                        placeholder="जैसे: रमेश कुमार"
                        value={applyForm.citizen_name}
                        onChange={(e) => setApplyForm({ ...applyForm, citizen_name: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">मोबाइल नंबर (WhatsApp) *</label>
                      <input
                        required
                        type="tel"
                        placeholder="10 अंकों का नंबर"
                        value={applyForm.citizen_phone}
                        onChange={(e) => setApplyForm({ ...applyForm, citizen_phone: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      />
                    </div>
                  </div>
                  <div className="grid sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">जिला (District)</label>
                      <input
                        type="text"
                        placeholder="जैसे: लखनऊ / पुणे"
                        value={applyForm.district}
                        onChange={(e) => setApplyForm({ ...applyForm, district: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-700 mb-1">जरूरी बात / नोट</label>
                      <input
                        type="text"
                        placeholder="जैसे: e-KYC या नया फॉर्म भरवाना है"
                        value={applyForm.notes_hi}
                        onChange={(e) => setApplyForm({ ...applyForm, notes_hi: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      />
                    </div>
                  </div>

                  <label className="flex items-start gap-2 text-xs text-slate-700 bg-slate-50 p-3 rounded-lg border border-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      required
                      checked={applyForm.dpdp_consent}
                      onChange={(e) => setApplyForm({ ...applyForm, dpdp_consent: e.target.checked })}
                      className="mt-0.5"
                    />
                    <span>
                      <strong>DPDP डेटा सहमति:</strong> मैं अपनी स्वेच्छा से फॉर्म भरने की सुविधा के लिए जानकारी साझा कर रहा हूँ। मुझे पता है कि यह एक प्राइवेट प्लेटफॉर्म है और मेरे डॉक्यूमेंट्स 15 दिन बाद ऑटो-डिलीट हो जाएंगे।
                    </span>
                  </label>

                  <button
                    disabled={submitting}
                    type="submit"
                    className="w-full bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white font-bold py-2.5 rounded-xl text-sm transition"
                  >
                    {submitting
                      ? 'सबमिट हो रहा है...'
                      : applyMode === 'AGENT_PAID'
                      ? 'आगे बढ़ें (डॉक्यूमेंट अपलोड + ₹50 UPI)'
                      : 'मुफ्त सेल्फ-फिल ट्रैकिंग सेव करें'}
                  </button>
                </form>
              </>
            ) : (
              /* Order Created View: Document Upload + Scannable UPI QR + UTR Confirm */
              <div className="space-y-4 bg-emerald-50 border border-emerald-200 p-5 rounded-xl">
                <div className="flex items-center gap-2 text-emerald-800 font-bold text-lg">
                  <CheckCircle2 className="w-6 h-6" /> आवेदन दर्ज हुआ!
                </div>
                <p className="text-sm text-slate-700">
                  आपका ट्रैकिंग कोड:{' '}
                  <strong className="font-mono text-base bg-white px-2 py-0.5 rounded border">
                    {createdOrder.tracking_code}
                  </strong>{' '}
                  (इसे सेव कर लें)
                </p>

                {/* Step 1: Upload Documents */}
                <div className="bg-white p-4 rounded-xl border border-emerald-200 space-y-3">
                  <h4 className="text-sm font-bold text-slate-800">
                    स्टेप 1: जरूरी डॉक्यूमेंट्स अपलोड करें ({createdOrder.documents?.length || 0} अपलोड)
                  </h4>
                  {createdOrder.documents?.length > 0 && (
                    <ul className="text-xs space-y-1 text-emerald-800">
                      {createdOrder.documents.map((d) => (
                        <li key={d.id}>✅ {d.doc_type} ({d.filename})</li>
                      ))}
                    </ul>
                  )}
                  <form
                    onSubmit={(e) => handleUploadDoc(e, createdOrder.tracking_code, setCreatedOrder)}
                    className="flex flex-wrap gap-2"
                  >
                    <select
                      value={docType}
                      onChange={(e) => setDocType(e.target.value)}
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                    >
                      {DOC_TYPES.map((dt) => (
                        <option key={dt} value={dt}>{dt}</option>
                      ))}
                    </select>
                    <input
                      type="file"
                      accept=".jpg,.jpeg,.png,.webp,.pdf"
                      onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                      className="text-xs flex-1"
                    />
                    <button
                      disabled={uploadingDoc}
                      type="submit"
                      className="bg-teal-700 text-white text-xs font-bold px-3 py-1.5 rounded-lg flex items-center gap-1"
                    >
                      <Upload className="w-3.5 h-3.5" /> {uploadingDoc ? 'अपलोड...' : 'अपलोड'}
                    </button>
                  </form>
                </div>

                {/* Step 2: UPI QR + Intent + UTR */}
                {createdOrder.mode === 'AGENT_PAID' && createdOrder.payment_status === 'PENDING' && (
                  <div className="bg-white p-4 rounded-xl border border-emerald-200 space-y-3">
                    <p className="text-sm font-bold text-slate-800">
                      स्टेप 2: ₹{createdOrder.fee_inr} UPI पेमेंट करें (QR स्कैन करें या बटन दबाएं)
                    </p>
                    {createdOrder.upi_intent_url && (
                      <div className="flex flex-wrap items-center gap-4">
                        <div className="p-2 bg-white border rounded-xl">
                          <QRCodeSVG value={createdOrder.upi_intent_url} size={120} />
                        </div>
                        <div className="space-y-2 flex-1">
                          <a
                            href={createdOrder.upi_intent_url}
                            className="inline-block bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs px-4 py-2 rounded-lg"
                          >
                            फोन के UPI ऐप से ₹50 पे करें
                          </a>
                          <p className="text-[11px] text-slate-500">
                            पेमेंट के बाद 12-अंक का UTR / Reference नंबर नीचे डालें:
                          </p>
                        </div>
                      </div>
                    )}
                    <form onSubmit={handleConfirmUtr} className="flex gap-2 pt-1">
                      <input
                        required
                        type="text"
                        placeholder="12-अंक का UTR / Ref नंबर डालें"
                        value={utrInput}
                        onChange={(e) => setUtrInput(e.target.value)}
                        className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                      />
                      <button
                        type="submit"
                        className="bg-teal-700 text-white text-xs font-bold px-3 py-1.5 rounded-lg"
                      >
                        कन्फर्म करें
                      </button>
                    </form>
                  </div>
                )}

                {createdOrder.payment_status === 'PAID' && (
                  <div className="text-sm text-emerald-800 font-semibold">
                    ✅ ₹50 पेमेंट कन्फर्म हो गया है (UTR: {createdOrder.upi_utr})। जल्द ही एजेंट आपसे WhatsApp पर संपर्क करेगा।
                  </div>
                )}

                <button
                  onClick={() => {
                    setTrackInput(createdOrder.tracking_code);
                    setTrackedOrder(createdOrder);
                    setSelectedScheme(null);
                    setActiveTab('track');
                  }}
                  className="text-sm font-semibold text-teal-800 underline"
                >
                  लाइव स्टेटस टैब में देखें →
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      <footer className="bg-white border-t border-slate-200 py-4 px-4 text-center text-xs text-slate-500">
        योजना सहायक (प्राइवेट सुविधा प्लेटफॉर्म) • आधिकारिक स्रोत: सभी लिंक संबंधित .gov.in पोर्टल्स से जुड़े हैं।
      </footer>
    </div>
  );
}
