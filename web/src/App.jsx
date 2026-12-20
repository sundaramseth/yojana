import { useEffect, useState } from 'react';
import {
  ArrowRight,
  ExternalLink,
  Languages,
  Search,
  ShieldAlert,
  Sparkles,
  User,
} from 'lucide-react';
import { api } from './api';
import hi from './i18n/hi.json';
import en from './i18n/en.json';
import ApplyWizardModal from './components/ApplyWizardModal';
import TrackSection from './components/TrackSection';
import UserProfile from './components/UserProfile';
import AiAssistantPanel from './components/AiAssistantPanel';
import AgentDashboard from './components/AgentDashboard';

const CATEGORIES = [
  { id: 'all', hi: 'सभी', en: 'All' },
  { id: 'women', hi: 'महिला', en: 'Women' },
  { id: 'pension', hi: 'पेंशन', en: 'Pension' },
  { id: 'student', hi: 'छात्रवृत्ति', en: 'Student' },
  { id: 'farmer', hi: 'किसान', en: 'Farmer' },
  { id: 'ration', hi: 'राशन', en: 'Ration' },
  { id: 'employment', hi: 'रोजगार', en: 'Jobs' },
  { id: 'health', hi: 'स्वास्थ्य', en: 'Health' },
  { id: 'housing', hi: 'आवास', en: 'Housing' },
];

export default function App() {
  const [lang, setLang] = useState(() => localStorage.getItem('yojana_lang') || 'hi');
  const dict = lang === 'hi' ? hi : en;
  const t = (k) => dict[k] || k;

  const [activeTab, setActiveTab] = useState(() =>
    typeof window !== 'undefined' && window.location.pathname.startsWith('/admin')
      ? 'admin'
      : 'citizen'
  ); // citizen | track | profile | admin
  const [stateFilter, setStateFilter] = useState('UP'); // UP | MP | ALL
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  const [schemes, setSchemes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Quick 3-question eligibility finder
  const [eligForm, setEligForm] = useState({
    age: '',
    gender: 'all',
    occupation: 'all',
    income: '',
  });
  const [eligActive, setEligActive] = useState(false);

  const [selectedScheme, setSelectedScheme] = useState(null);
  const [trackedInitialOrder, setTrackedInitialOrder] = useState(null);

  // User Profile Auth (Zero-SMS Phone + PIN JWT)
  const [userToken, setUserToken] = useState(() => localStorage.getItem('yojana_user_jwt') || '');
  const [currentUser, setCurrentUser] = useState(null);

  // Standalone AI Assistant modal (launched from Profile or Orders)
  const [aiModalTarget, setAiModalTarget] = useState(null); // { schemeId, trackingCode }

  useEffect(() => {
    if (!userToken) {
      setCurrentUser(null);
      return;
    }
    api
      .userMe(userToken)
      .then((res) => {
        setCurrentUser(res.user);
        if (res.user?.state_code && stateFilter === 'UP' && res.user.state_code === 'MP') {
          setStateFilter('MP');
        }
      })
      .catch(() => {
        localStorage.removeItem('yojana_user_jwt');
        setUserToken('');
        setCurrentUser(null);
      });
  }, [userToken]);

  const handleAuthSuccess = (token, user) => {
    localStorage.setItem('yojana_user_jwt', token);
    setUserToken(token);
    setCurrentUser(user);
  };

  const handleLogout = () => {
    if (userToken) {
      api.userLogout(userToken).catch(() => {});
    }
    localStorage.removeItem('yojana_user_jwt');
    setUserToken('');
    setCurrentUser(null);
  };

  const toggleLanguage = () => {
    const next = lang === 'hi' ? 'en' : 'hi';
    setLang(next);
    localStorage.setItem('yojana_lang', next);
  };

  const fetchSchemes = async (overrides = {}) => {
    setLoading(true);
    setError('');
    try {
      const data = await api.getSchemes({
        state: overrides.state ?? stateFilter,
        category: overrides.category ?? categoryFilter,
        age: overrides.age,
        gender: overrides.gender,
        income: overrides.income,
        occupation: overrides.occupation,
      });
      setSchemes(data);
    } catch (e) {
      setError(e.message || 'API connection error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchSchemes({ state: stateFilter, category: categoryFilter });
    setEligActive(false);
  }, [stateFilter, categoryFilter]);

  const handleEligibilitySearch = (e) => {
    e.preventDefault();
    setEligActive(true);
    fetchSchemes({
      state: stateFilter,
      category: categoryFilter,
      age: eligForm.age,
      gender: eligForm.gender,
      income: eligForm.income,
      occupation: eligForm.occupation,
    });
  };

  const filteredSchemes = schemes.filter((s) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      s.name_hi.toLowerCase().includes(q) ||
      s.name_en.toLowerCase().includes(q) ||
      s.benefit_hi.toLowerCase().includes(q) ||
      s.benefit_en.toLowerCase().includes(q)
    );
  });

  return (
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] text-[#0F172A]">
      {/* Mandatory Non-Government Disclaimer */}
      <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-950 flex items-center justify-center gap-2 text-center">
        <ShieldAlert className="w-4 h-4 shrink-0 text-[#EA580C]" />
        <span>{t('disclaimer')}</span>
      </div>

      {/* Top Trust Bar */}
      <header className="bg-[#1D4ED8] text-white shadow-sm sticky top-0 z-20">
        <div className="max-w-6xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-xl font-bold tracking-tight">{t('appName')}</div>
            <div className="text-xs text-blue-100">{t('appTagline')}</div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={toggleLanguage}
              className="inline-flex items-center gap-1.5 bg-blue-800/80 hover:bg-blue-900 text-white px-3 min-h-[40px] rounded-xl text-xs font-bold border border-blue-500"
            >
              <Languages className="w-4 h-4" />
              {lang === 'hi' ? 'English' : 'हिंदी'}
            </button>

            <button
              onClick={() => setActiveTab('citizen')}
              className={`px-3.5 min-h-[40px] rounded-xl text-sm font-bold transition ${
                activeTab === 'citizen'
                  ? 'bg-white text-[#1D4ED8]'
                  : 'bg-blue-800/70 text-white hover:bg-blue-900'
              }`}
            >
              {t('navCitizen')}
            </button>
            <button
              onClick={() => setActiveTab('track')}
              className={`px-3.5 min-h-[40px] rounded-xl text-sm font-bold transition ${
                activeTab === 'track'
                  ? 'bg-white text-[#1D4ED8]'
                  : 'bg-blue-800/70 text-white hover:bg-blue-900'
              }`}
            >
              {t('navTrack')}
            </button>
            <button
              onClick={() => setActiveTab('profile')}
              className={`inline-flex items-center gap-1.5 px-3.5 min-h-[40px] rounded-xl text-sm font-bold transition ${
                activeTab === 'profile'
                  ? 'bg-white text-[#1D4ED8]'
                  : 'bg-blue-800/70 text-white hover:bg-blue-900'
              }`}
            >
              <User className="w-4 h-4" />
              {currentUser ? currentUser.name.split(' ')[0] : t('navProfile')}
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 py-6">
        {error && (
          <div className="mb-4 p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm">
            {error}
          </div>
        )}

        {/* ================= CITIZEN HOME ================= */}
        {activeTab === 'citizen' && (
          <div className="space-y-6">
            {/* Hero + 2-Tap State Selector */}
            <section className="bg-white rounded-2xl border border-[#E2E8F0] p-5 sm:p-6 shadow-sm space-y-5">
              <div>
                <h1 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                  {t('heroTitle')}
                </h1>
                <p className="text-base text-[#475569] mt-1">{t('heroSubtitle')}</p>
              </div>

              <div>
                <div className="text-xs font-bold uppercase text-[#475569] mb-2">
                  {t('selectState')}
                </div>
                <div className="grid grid-cols-3 gap-2.5 max-w-xl">
                  {[
                    { id: 'UP', label: t('stateUP') },
                    { id: 'MP', label: t('stateMP') },
                    { id: 'ALL', label: t('stateAll') },
                  ].map((st) => (
                    <button
                      key={st.id}
                      onClick={() => setStateFilter(st.id)}
                      className={`min-h-[48px] px-3 rounded-xl font-bold text-sm border-2 transition ${
                        stateFilter === st.id
                          ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                          : 'bg-[#F8FAFC] text-[#0F172A] border-[#E2E8F0] hover:border-[#1D4ED8]'
                      }`}
                    >
                      {st.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 3-Question Eligibility Finder */}
              <form
                onSubmit={handleEligibilitySearch}
                className="pt-4 border-t border-[#E2E8F0]"
              >
                <div className="flex items-center justify-between flex-wrap gap-2 mb-3">
                  <div className="text-sm font-bold text-[#0F172A] flex items-center gap-1.5">
                    <Sparkles className="w-4 h-4 text-[#EA580C]" /> {t('eligTitle')}
                  </div>
                  {eligActive && (
                    <button
                      type="button"
                      onClick={() => {
                        setEligActive(false);
                        setEligForm({
                          age: '',
                          gender: 'all',
                          occupation: 'all',
                          income: '',
                        });
                        fetchSchemes({ state: stateFilter, category: categoryFilter });
                      }}
                      className="text-xs font-bold text-[#1D4ED8] underline"
                    >
                      {t('resetSchemesBtn')}
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                  <input
                    type="number"
                    min="0"
                    max="120"
                    placeholder={t('ageLabel')}
                    value={eligForm.age}
                    onChange={(e) => setEligForm({ ...eligForm, age: e.target.value })}
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-sm bg-[#F8FAFC]"
                  />
                  <select
                    value={eligForm.gender}
                    onChange={(e) => setEligForm({ ...eligForm, gender: e.target.value })}
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-sm bg-[#F8FAFC]"
                  >
                    <option value="all">{t('genderLabel')}: All</option>
                    <option value="female">
                      {lang === 'hi' ? 'महिला (Female)' : 'Female'}
                    </option>
                    <option value="male">
                      {lang === 'hi' ? 'पुरुष (Male)' : 'Male'}
                    </option>
                  </select>
                  <select
                    value={eligForm.occupation}
                    onChange={(e) =>
                      setEligForm({ ...eligForm, occupation: e.target.value })
                    }
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-sm bg-[#F8FAFC]"
                  >
                    <option value="all">{t('occLabel')}: All</option>
                    <option value="student">
                      {lang === 'hi' ? 'छात्र (Student)' : 'Student'}
                    </option>
                    <option value="farmer">
                      {lang === 'hi' ? 'किसान (Farmer)' : 'Farmer'}
                    </option>
                    <option value="unemployed">
                      {lang === 'hi' ? 'बेरोजगार / युवा' : 'Job Seeker'}
                    </option>
                  </select>
                  <input
                    type="number"
                    min="0"
                    step="10000"
                    placeholder={t('incomeLabel')}
                    value={eligForm.income}
                    onChange={(e) => setEligForm({ ...eligForm, income: e.target.value })}
                    className="rounded-xl border border-[#E2E8F0] px-3 min-h-[48px] text-sm bg-[#F8FAFC]"
                  />
                  <button
                    type="submit"
                    className="col-span-2 sm:col-span-1 bg-[#EA580C] hover:bg-orange-700 text-white font-bold min-h-[48px] px-4 rounded-xl text-sm transition"
                  >
                    {t('findSchemesBtn')}
                  </button>
                </div>
              </form>
            </section>

            {/* Category Pills + Search */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-2">
                {CATEGORIES.map((c) => (
                  <button
                    key={c.id}
                    onClick={() => setCategoryFilter(c.id)}
                    className={`px-3.5 py-2 rounded-full text-xs sm:text-sm font-semibold border transition ${
                      categoryFilter === c.id
                        ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                        : 'bg-white text-[#475569] border-[#E2E8F0] hover:border-[#1D4ED8]'
                    }`}
                  >
                    {lang === 'hi' ? c.hi : c.en}
                  </button>
                ))}
              </div>

              <div className="relative w-full sm:w-72">
                <Search className="w-4 h-4 text-[#475569] absolute left-3.5 top-3.5" />
                <input
                  type="text"
                  placeholder={t('searchPlaceholder')}
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full pl-10 pr-3 min-h-[44px] rounded-xl border border-[#E2E8F0] bg-white text-sm"
                />
              </div>
            </div>

            {/* Schemes Grid */}
            {loading ? (
              <div className="text-center py-12 text-[#475569]">Loading schemes...</div>
            ) : filteredSchemes.length === 0 ? (
              <div className="text-center py-12 bg-white rounded-2xl border border-[#E2E8F0] text-[#475569]">
                {lang === 'hi'
                  ? 'कोई योजना नहीं मिली। फ़िल्टर बदलकर देखें।'
                  : 'No matching schemes found.'}
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {filteredSchemes.map((s) => (
                  <div
                    key={s.id}
                    className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-sm hover:shadow-md transition flex flex-col justify-between"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-blue-50 text-[#1D4ED8] border border-blue-200">
                          {s.state_code} • {s.category}
                        </span>
                        <span className="text-xs font-semibold text-[#475569] bg-slate-100 px-2.5 py-1 rounded-lg">
                          ₹0 / ₹{s.agent_fee_inr}
                        </span>
                      </div>

                      <h3 className="text-lg font-bold text-[#0F172A]">
                        {lang === 'hi' ? s.name_hi : s.name_en}
                      </h3>
                      <div className="text-sm font-bold text-[#15803D] mt-1">
                        {lang === 'hi' ? s.benefit_hi : s.benefit_en}
                      </div>
                      <p className="text-sm text-[#475569] mt-2 mb-3">
                        {lang === 'hi' ? s.eligibility_text_hi : s.eligibility_text_en}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[#E2E8F0]">
                      <a
                        href={s.official_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs font-semibold text-[#1D4ED8] hover:underline inline-flex items-center gap-1"
                      >
                        {t('officialSource')} <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                      <button
                        onClick={() => setSelectedScheme(s)}
                        className="bg-[#EA580C] hover:bg-orange-700 text-white font-bold px-4 min-h-[48px] rounded-xl text-sm inline-flex items-center gap-1.5 transition"
                      >
                        {t('applyBtn')} <ArrowRight className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ================= TRACK SECTION ================= */}
        {activeTab === 'track' && (
          <TrackSection initialOrder={trackedInitialOrder} userToken={userToken} lang={lang} t={t} />
        )}

        {/* ================= USER PROFILE ================= */}
        {activeTab === 'profile' && (
          <UserProfile
            userToken={userToken}
            currentUser={currentUser}
            lang={lang}
            t={t}
            onAuthSuccess={handleAuthSuccess}
            onLogout={handleLogout}
            onOpenAiAssistant={(schemeId, trackingCode) =>
              setAiModalTarget({ schemeId, trackingCode })
            }
            onGoToTrack={(order) => {
              setTrackedInitialOrder(order);
              setActiveTab('track');
            }}
          />
        )}

        {/* ================= AGENT / ADMIN PORTAL (/admin) ================= */}
        {activeTab === 'admin' && <AgentDashboard lang={lang} t={t} />}
      </main>

      {selectedScheme && (
        <ApplyWizardModal
          scheme={selectedScheme}
          userToken={userToken}
          currentUser={currentUser}
          lang={lang}
          t={t}
          onClose={() => setSelectedScheme(null)}
          onGoToTrack={(order) => {
            setTrackedInitialOrder(order);
            setSelectedScheme(null);
            setActiveTab('track');
          }}
        />
      )}

      {aiModalTarget && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-3 sm:p-4 overflow-y-auto">
          <div className="max-w-2xl w-full max-h-[92vh] overflow-y-auto">
            <AiAssistantPanel
              schemeId={aiModalTarget.schemeId}
              trackingCode={aiModalTarget.trackingCode}
              profile={currentUser}
              userToken={userToken}
              lang={lang}
              t={t}
              onClose={() => setAiModalTarget(null)}
            />
          </div>
        </div>
      )}

      <footer className="bg-white border-t border-[#E2E8F0] py-4 px-4 text-center text-xs text-[#475569]">
        {t('disclaimer')}
      </footer>
    </div>
  );
}
