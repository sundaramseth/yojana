import { useEffect, useState } from 'react';
import {
  Bot,
  CheckCircle2,
  Download,
  FileText,
  FolderLock,
  IndianRupee,
  LogOut,
  Save,
  Trash2,
  Upload,
  User,
  UserPlus,
} from 'lucide-react';
import { api } from '../api';

const STATUS_LABELS = {
  SUBMITTED: { hi: 'दर्ज हुआ', en: 'Submitted', cls: 'bg-blue-50 text-[#1D4ED8] border-blue-200' },
  DOCS_CHECKED: { hi: 'कागज़ जांचे गए', en: 'Docs Checked', cls: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  FILLING: { hi: 'फॉर्म भरा जा रहा', en: 'In Progress', cls: 'bg-orange-50 text-[#EA580C] border-orange-200' },
  OTP_REQUIRED: { hi: 'OTP जरूरी', en: 'OTP Needed', cls: 'bg-amber-50 text-amber-800 border-amber-200' },
  COMPLETED: { hi: 'पूरा हुआ', en: 'Completed', cls: 'bg-green-50 text-[#15803D] border-green-200' },
  REJECTED: { hi: 'रद्द', en: 'Rejected', cls: 'bg-rose-50 text-rose-700 border-rose-200' },
};

const PAY_BADGES = {
  PAID: { hi: 'भुगतान वेरिफाइड', en: 'Paid & Verified', cls: 'bg-green-50 text-[#15803D] border-green-200' },
  VERIFICATION_PENDING: { hi: 'UTR वेरिफिकेशन पेंडिंग', en: 'Verification Pending', cls: 'bg-amber-50 text-amber-800 border-amber-200' },
  PENDING: { hi: 'पेमेंट बाकी', en: 'Payment Pending', cls: 'bg-rose-50 text-rose-700 border-rose-200' },
  NOT_REQUIRED: { hi: 'फ्री (₹0)', en: 'Free (₹0)', cls: 'bg-slate-100 text-[#475569] border-slate-200' },
};

const VAULT_DOC_TYPES = [
  { key: 'aadhaar_card', hi: 'आधार कार्ड', en: 'Aadhaar Card' },
  { key: 'passport_photo', hi: 'पासपोर्ट फोटो', en: 'Passport Photo' },
  { key: 'previous_marksheet', hi: 'मार्कशीट', en: 'Marksheet' },
  { key: 'income_certificate', hi: 'आय प्रमाण पत्र', en: 'Income Cert' },
  { key: 'caste_certificate', hi: 'जाति प्रमाण पत्र', en: 'Caste Cert' },
  { key: 'domicile_certificate', hi: 'निवास प्रमाण पत्र', en: 'Domicile Cert' },
  { key: 'bank_passbook', hi: 'बैंक पासबुक', en: 'Bank Passbook' },
  { key: 'samagra_id', hi: 'समग्र आईडी', en: 'Samagra ID' },
];

export default function UserProfile({
  userToken,
  currentUser,
  lang,
  t,
  onAuthSuccess,
  onLogout,
  onOpenAiAssistant,
  onGoToTrack,
}) {
  const [authTab, setAuthTab] = useState('login');
  const [authError, setAuthError] = useState('');
  const [authBusy, setAuthBusy] = useState(false);

  const [loginForm, setLoginForm] = useState({ phone: '', pin: '' });
  const [regForm, setRegForm] = useState({
    name: '',
    phone: '',
    pin: '',
    state_code: 'UP',
    district: '',
    age: '',
    gender: 'all',
    occupation: 'all',
    annual_income_inr: '',
  });

  const [stats, setStats] = useState({
    total_orders: 0,
    manual_count: 0,
    ai_assisted_count: 0,
    completed_count: 0,
    paid_total_inr: 0,
  });
  const [orders, setOrders] = useState([]);
  const [vaultDocs, setVaultDocs] = useState([]);
  const [vaultDocType, setVaultDocType] = useState('aadhaar_card');
  const [uploadingVault, setUploadingVault] = useState(false);
  const [loadingProfile, setLoadingProfile] = useState(false);

  const [editForm, setEditForm] = useState({
    name: '',
    state_code: 'UP',
    district: '',
    age: '',
    gender: 'all',
    occupation: 'all',
    annual_income_inr: '',
  });
  const [savingProfile, setSavingProfile] = useState(false);
  const [savedMsg, setSavedMsg] = useState('');

  const loadAccountData = async (token) => {
    if (!token) return;
    setLoadingProfile(true);
    try {
      const [meRes, ordRes, vRes] = await Promise.all([
        api.userMe(token),
        api.userMyOrders(token),
        api.userListVault(token).catch(() => []),
      ]);
      setStats(meRes.stats || {});
      setOrders(ordRes || []);
      setVaultDocs(vRes || []);
      const u = meRes.user;
      setEditForm({
        name: u.name || '',
        state_code: u.state_code || 'UP',
        district: u.district || '',
        age: u.age ?? '',
        gender: u.gender || 'all',
        occupation: u.occupation || 'all',
        annual_income_inr: u.annual_income_inr ?? '',
      });
    } catch {
      onLogout();
    } finally {
      setLoadingProfile(false);
    }
  };

  useEffect(() => {
    if (userToken) loadAccountData(userToken);
  }, [userToken]);

  const handleLogin = async (e) => {
    e.preventDefault();
    setAuthError('');
    setAuthBusy(true);
    try {
      const res = await api.userLogin(loginForm.phone.trim(), loginForm.pin.trim());
      setStats(res.stats || {});
      onAuthSuccess(res.access_token, res.user);
    } catch (err) {
      setAuthError(err.message);
    } finally {
      setAuthBusy(false);
    }
  };

  const handleRegister = async (e) => {
    e.preventDefault();
    setAuthError('');
    setAuthBusy(true);
    try {
      const res = await api.userRegister({
        name: regForm.name.trim(),
        phone: regForm.phone.trim(),
        pin: regForm.pin.trim(),
        state_code: regForm.state_code,
        district: regForm.district.trim() || null,
        age: regForm.age !== '' ? Number(regForm.age) : null,
        gender: regForm.gender,
        occupation: regForm.occupation,
        annual_income_inr:
          regForm.annual_income_inr !== '' ? Number(regForm.annual_income_inr) : null,
        preferred_language: lang,
      });
      setStats(res.stats || {});
      onAuthSuccess(res.access_token, res.user);
    } catch (err) {
      setAuthError(err.message);
    } finally {
      setAuthBusy(false);
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setSavingProfile(true);
    setSavedMsg('');
    try {
      const res = await api.userUpdate(
        {
          name: editForm.name.trim(),
          state_code: editForm.state_code,
          district: editForm.district.trim() || null,
          age: editForm.age !== '' ? Number(editForm.age) : null,
          gender: editForm.gender,
          occupation: editForm.occupation,
          annual_income_inr:
            editForm.annual_income_inr !== '' ? Number(editForm.annual_income_inr) : null,
        },
        userToken
      );
      setStats(res.stats || {});
      onAuthSuccess(userToken, res.user);
      setSavedMsg(lang === 'hi' ? 'प्रोफाइल सेव हो गया!' : 'Profile saved!');
      setTimeout(() => setSavedMsg(''), 2500);
    } catch (err) {
      alert(err.message);
    } finally {
      setSavingProfile(false);
    }
  };

  const handleVaultUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingVault(true);
    try {
      const added = await api.userUploadVaultDoc(vaultDocType, file, userToken);
      setVaultDocs((prev) => [added, ...prev]);
    } catch (err) {
      alert(err.message);
    } finally {
      setUploadingVault(false);
      e.target.value = '';
    }
  };

  const handleVaultDelete = async (docId) => {
    if (!confirm(lang === 'hi' ? 'यह डॉक्यूमेंट वॉल्ट से हटाएं?' : 'Delete from vault?')) return;
    try {
      await api.userDeleteVaultDoc(docId, userToken);
      setVaultDocs((prev) => prev.filter((d) => d.id !== docId));
    } catch (err) {
      alert(err.message);
    }
  };

  // ================= LOGGED OUT VIEW =================
  if (!userToken || !currentUser) {
    return (
      <div className="max-w-lg mx-auto bg-white rounded-2xl border border-[#E2E8F0] p-6 shadow-sm space-y-5">
        <div className="text-center">
          <div className="w-12 h-12 rounded-2xl bg-blue-50 text-[#1D4ED8] flex items-center justify-center mx-auto mb-3">
            <User className="w-6 h-6" />
          </div>
          <h2 className="text-xl font-bold text-[#0F172A]">{t('profileTitle')}</h2>
          <p className="text-sm text-[#475569] mt-1">
            {lang === 'hi'
              ? 'बिना SMS OTP के, सिर्फ मोबाइल नंबर और 4-अंक PIN से लॉगिन करें।'
              : 'No SMS OTP needed — login with your mobile number and 4-digit PIN.'}
          </p>
        </div>

        <div className="grid grid-cols-2 gap-2 p-1 bg-[#F8FAFC] rounded-xl border border-[#E2E8F0]">
          <button
            type="button"
            onClick={() => {
              setAuthTab('login');
              setAuthError('');
            }}
            className={`min-h-[44px] rounded-lg text-sm font-bold transition ${
              authTab === 'login' ? 'bg-[#1D4ED8] text-white' : 'text-[#475569]'
            }`}
          >
            {t('profileLoginTab')}
          </button>
          <button
            type="button"
            onClick={() => {
              setAuthTab('register');
              setAuthError('');
            }}
            className={`min-h-[44px] rounded-lg text-sm font-bold transition ${
              authTab === 'register' ? 'bg-[#1D4ED8] text-white' : 'text-[#475569]'
            }`}
          >
            {t('profileRegisterTab')}
          </button>
        </div>

        {authError && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm">
            {authError}
          </div>
        )}

        {authTab === 'login' ? (
          <form onSubmit={handleLogin} className="space-y-3.5">
            <input
              required
              type="tel"
              minLength={10}
              placeholder={lang === 'hi' ? '10-अंक का मोबाइल नंबर' : '10-digit mobile'}
              value={loginForm.phone}
              onChange={(e) => setLoginForm({ ...loginForm, phone: e.target.value })}
              className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
            />
            <input
              required
              type="password"
              minLength={4}
              placeholder={lang === 'hi' ? '4-अंक का PIN / पासवर्ड' : '4-digit PIN'}
              value={loginForm.pin}
              onChange={(e) => setLoginForm({ ...loginForm, pin: e.target.value })}
              className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
            />
            <button
              disabled={authBusy}
              type="submit"
              className="w-full bg-[#EA580C] hover:bg-orange-700 disabled:opacity-60 text-white font-bold min-h-[48px] rounded-xl text-base"
            >
              {authBusy ? '...' : t('profileLoginTab')}
            </button>
          </form>
        ) : (
          <form onSubmit={handleRegister} className="space-y-3.5">
            <div className="grid sm:grid-cols-2 gap-3">
              <input
                required
                type="text"
                placeholder={lang === 'hi' ? 'पूरा नाम *' : 'Full Name *'}
                value={regForm.name}
                onChange={(e) => setRegForm({ ...regForm, name: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
              />
              <input
                required
                type="tel"
                minLength={10}
                placeholder={lang === 'hi' ? 'मोबाइल नंबर *' : 'Mobile Number *'}
                value={regForm.phone}
                onChange={(e) => setRegForm({ ...regForm, phone: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
              />
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <input
                required
                type="password"
                minLength={4}
                placeholder={lang === 'hi' ? '4-अंक का PIN बनाएं *' : 'Create 4-digit PIN *'}
                value={regForm.pin}
                onChange={(e) => setRegForm({ ...regForm, pin: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base"
              />
              <select
                value={regForm.state_code}
                onChange={(e) => setRegForm({ ...regForm, state_code: e.target.value })}
                className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-base bg-white"
              >
                <option value="UP">उत्तर प्रदेश (UP)</option>
                <option value="MP">मध्य प्रदेश (MP)</option>
              </select>
            </div>
            <button
              disabled={authBusy}
              type="submit"
              className="w-full inline-flex items-center justify-center gap-2 bg-[#EA580C] hover:bg-orange-700 disabled:opacity-60 text-white font-bold min-h-[48px] rounded-xl text-base"
            >
              <UserPlus className="w-4 h-4" />
              {authBusy ? '...' : t('profileRegisterTab')}
            </button>
          </form>
        )}
      </div>
    );
  }

  // ================= LOGGED IN VIEW =================
  return (
    <div className="space-y-6">
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-sm flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-[#1D4ED8] text-white flex items-center justify-center font-bold text-lg">
            {(currentUser.name || 'U').slice(0, 1)}
          </div>
          <div>
            <h2 className="text-xl font-bold text-[#0F172A]">{currentUser.name}</h2>
            <p className="text-xs text-[#475569]">
              {currentUser.phone} • {currentUser.state_code}
              {currentUser.district ? ` (${currentUser.district})` : ''}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-1.5 px-4 min-h-[42px] rounded-xl border border-[#E2E8F0] text-sm font-bold text-[#475569] hover:text-rose-700 hover:border-rose-200"
        >
          <LogOut className="w-4 h-4" /> {t('logoutBtn')}
        </button>
      </div>

      {/* 4 Stat Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 shadow-sm">
          <div className="text-xs font-bold text-[#475569]">
            {lang === 'hi' ? 'कुल आवेदन' : 'Total Orders'}
          </div>
          <div className="text-2xl font-bold text-[#1D4ED8] mt-1">
            {stats.total_orders || 0}
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 shadow-sm">
          <div className="text-xs font-bold text-[#475569]">
            {lang === 'hi' ? 'खुद भरे (₹0)' : 'Manual (₹0)'}
          </div>
          <div className="text-2xl font-bold text-[#0F172A] mt-1">
            {stats.manual_count || 0}
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 shadow-sm">
          <div className="text-xs font-bold text-[#475569]">
            {lang === 'hi' ? 'AI सहायक (₹50)' : 'AI Assisted (₹50)'}
          </div>
          <div className="text-2xl font-bold text-[#EA580C] mt-1">
            {stats.ai_assisted_count || 0}
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 shadow-sm">
          <div className="text-xs font-bold text-[#475569]">
            {lang === 'hi' ? 'वेरिफाइड भुगतान' : 'Verified Paid'}
          </div>
          <div className="text-2xl font-bold text-[#15803D] mt-1 inline-flex items-center">
            <IndianRupee className="w-5 h-5" />
            {stats.paid_total_inr || 0}
          </div>
        </div>
      </div>

      {/* Document Vault Section */}
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="font-bold text-base text-[#0F172A] flex items-center gap-2">
              <FolderLock className="w-5 h-5 text-[#1D4ED8]" />
              {lang === 'hi'
                ? 'मेरा डॉक्यूमेंट वॉल्ट (एक बार सेव करें, हर फॉर्म में उपयोग करें)'
                : 'My Document Vault (Upload once, reuse everywhere)'}
            </h3>
            <p className="text-xs text-[#475569]">
              JPG, PNG, WEBP या PDF (Max 5 MB)
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={vaultDocType}
              onChange={(e) => setVaultDocType(e.target.value)}
              className="rounded-xl border border-[#E2E8F0] px-3 min-h-[42px] text-xs bg-[#F8FAFC]"
            >
              {VAULT_DOC_TYPES.map((d) => (
                <option key={d.key} value={d.key}>
                  {lang === 'hi' ? d.hi : d.en}
                </option>
              ))}
            </select>
            <label className="cursor-pointer inline-flex items-center gap-1.5 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[42px] rounded-xl text-xs">
              <Upload className="w-4 h-4" />
              {uploadingVault ? '...' : lang === 'hi' ? 'वॉल्ट में अपलोड करें' : 'Add to Vault'}
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"
                onChange={handleVaultUpload}
                className="hidden"
              />
            </label>
          </div>
        </div>

        {vaultDocs.length === 0 ? (
          <div className="text-xs text-[#475569] bg-[#F8FAFC] p-4 rounded-xl border border-dashed border-[#E2E8F0] text-center">
            {lang === 'hi'
              ? 'वॉल्ट खाली है। आधार, फोटो या मार्कशीट यहाँ सेव रखें ताकि आवेदन करते समय दोबारा अपलोड न करना पड़े।'
              : 'Your vault is empty. Save Aadhaar, Photo, or Marksheet here to reuse across applications.'}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {vaultDocs.map((vd) => (
              <div
                key={vd.id}
                className="p-3 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <div className="text-xs font-bold text-[#0F172A] truncate">
                    {vd.doc_type.replace(/_/g, ' ')}
                  </div>
                  <div className="text-[11px] text-[#475569] truncate">
                    {vd.filename} • {vd.file_size_kb} KB
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <a
                    href={api.resolveUrl(vd.signed_url)}
                    target="_blank"
                    rel="noreferrer"
                    className="p-1.5 rounded-lg bg-white border text-[#1D4ED8]"
                  >
                    <Download className="w-3.5 h-3.5" />
                  </a>
                  <button
                    type="button"
                    onClick={() => handleVaultDelete(vd.id)}
                    className="p-1.5 rounded-lg bg-white border text-rose-600"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Saved Personal Info Form */}
        <form
          onSubmit={handleSaveProfile}
          className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-sm space-y-3.5 h-fit"
        >
          <div className="font-bold text-base text-[#0F172A]">
            {lang === 'hi' ? 'मेरी जानकारी (ऑटो-फिल के लिए)' : 'Saved Info (for Auto-Fill)'}
          </div>
          <input
            required
            type="text"
            value={editForm.name}
            onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
            className="w-full rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm"
          />
          <div className="grid grid-cols-2 gap-2.5">
            <select
              value={editForm.state_code}
              onChange={(e) => setEditForm({ ...editForm, state_code: e.target.value })}
              className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm bg-white"
            >
              <option value="UP">UP</option>
              <option value="MP">MP</option>
            </select>
            <input
              type="text"
              placeholder={lang === 'hi' ? 'जिला' : 'District'}
              value={editForm.district}
              onChange={(e) => setEditForm({ ...editForm, district: e.target.value })}
              className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            <input
              type="number"
              min="0"
              max="120"
              placeholder={lang === 'hi' ? 'उम्र' : 'Age'}
              value={editForm.age}
              onChange={(e) => setEditForm({ ...editForm, age: e.target.value })}
              className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm"
            />
            <select
              value={editForm.gender}
              onChange={(e) => setEditForm({ ...editForm, gender: e.target.value })}
              className="rounded-xl border border-[#E2E8F0] px-3 min-h-[44px] text-sm bg-white"
            >
              <option value="all">{lang === 'hi' ? 'लिंग' : 'Gender'}</option>
              <option value="female">{lang === 'hi' ? 'महिला' : 'Female'}</option>
              <option value="male">{lang === 'hi' ? 'पुरुष' : 'Male'}</option>
              <option value="other">{lang === 'hi' ? 'अन्य' : 'Other'}</option>
            </select>
          </div>
          <button
            disabled={savingProfile}
            type="submit"
            className="w-full inline-flex items-center justify-center gap-2 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold min-h-[46px] rounded-xl text-sm"
          >
            <Save className="w-4 h-4" />
            {savingProfile ? '...' : lang === 'hi' ? 'जानकारी सेव करें' : 'Save Profile'}
          </button>
          {savedMsg && (
            <div className="text-xs font-bold text-[#15803D] flex items-center gap-1 justify-center">
              <CheckCircle2 className="w-4 h-4" /> {savedMsg}
            </div>
          )}
        </form>

        {/* Applications & Receipts History */}
        <div className="lg:col-span-2 space-y-3">
          <div className="font-bold text-base text-[#0F172A]">
            {lang === 'hi'
              ? `मेरे आवेदन और रसीदें (${orders.length})`
              : `My Applications & Receipts (${orders.length})`}
          </div>

          {loadingProfile ? (
            <div className="bg-white rounded-2xl border border-[#E2E8F0] p-8 text-center text-sm text-[#475569]">
              Loading...
            </div>
          ) : orders.length === 0 ? (
            <div className="bg-white rounded-2xl border border-[#E2E8F0] p-8 text-center text-sm text-[#475569]">
              {lang === 'hi' ? 'अभी तक कोई आवेदन नहीं है।' : 'No applications yet.'}
            </div>
          ) : (
            orders.map((ord) => {
              const badge = STATUS_LABELS[ord.status] || {
                hi: ord.status,
                en: ord.status,
                cls: 'bg-slate-100 text-slate-700 border-slate-200',
              };
              const payBadge = PAY_BADGES[ord.payment_status] || PAY_BADGES.PENDING;
              return (
                <div
                  key={ord.tracking_code}
                  className="bg-white rounded-2xl border border-[#E2E8F0] p-4 shadow-sm space-y-3"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="text-xs font-mono font-bold text-[#1D4ED8]">
                        {ord.tracking_code}
                      </div>
                      <div className="font-bold text-base text-[#0F172A]">
                        {lang === 'hi'
                          ? ord.scheme_name_hi || ord.scheme_id
                          : ord.scheme_name_en || ord.scheme_id}
                      </div>
                    </div>
                    <span className={`text-xs font-bold px-2.5 py-1 rounded-full border ${badge.cls}`}>
                      {lang === 'hi' ? badge.hi : badge.en}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className={`px-2.5 py-0.5 rounded-full border font-semibold ${payBadge.cls}`}>
                      {lang === 'hi' ? payBadge.hi : payBadge.en}
                      {ord.upi_utr ? ` (UTR: ${ord.upi_utr})` : ''}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-[#475569] font-semibold">
                      {lang === 'hi'
                        ? `कागज़ अपलोड: ${ord.documents?.length || 0}`
                        : `Docs: ${ord.documents?.length || 0}`}
                    </span>
                  </div>

                  <div className="flex flex-wrap gap-2 pt-2 border-t border-[#E2E8F0]">
                    {ord.mode === 'AGENT_PAID' && ord.payment_status === 'PENDING' && (
                      <button
                        type="button"
                        onClick={() => onGoToTrack(ord)}
                        className="inline-flex items-center gap-1.5 bg-[#15803D] hover:bg-green-800 text-white font-bold px-3.5 min-h-[40px] rounded-xl text-xs"
                      >
                        <IndianRupee className="w-3.5 h-3.5" />
                        {lang === 'hi' ? `₹${ord.fee_inr} पेमेंट पूरा करें` : `Complete ₹${ord.fee_inr} Payment`}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onOpenAiAssistant(ord.scheme_id, ord.tracking_code)}
                      className="inline-flex items-center gap-1.5 bg-[#EA580C] hover:bg-orange-700 text-white font-bold px-3.5 min-h-[40px] rounded-xl text-xs"
                    >
                      <Bot className="w-4 h-4" /> {t('openAiAssistant')}
                    </button>
                    <button
                      type="button"
                      onClick={() => onGoToTrack(ord)}
                      className="inline-flex items-center gap-1.5 bg-blue-50 hover:bg-blue-100 text-[#1D4ED8] border border-blue-200 font-bold px-3.5 min-h-[40px] rounded-xl text-xs"
                    >
                      <FileText className="w-4 h-4" /> {t('navTrack')}
                    </button>
                    {ord.receipt?.signed_url ? (
                      <a
                        href={api.resolveUrl(ord.receipt.signed_url)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 bg-[#15803D] text-white font-bold px-3.5 min-h-[40px] rounded-xl text-xs"
                      >
                        <Download className="w-4 h-4" /> {t('downloadReceipt')}
                      </a>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-3 min-h-[40px] rounded-xl bg-slate-50 border border-[#E2E8F0] text-[11px] text-[#475569]">
                        {lang === 'hi' ? 'रसीद: प्रोसेसिंग में' : 'Receipt: Pending'}
                      </span>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
