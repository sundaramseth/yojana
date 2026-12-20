import { useEffect, useState } from 'react';
import imageCompression from 'browser-image-compression';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Eye,
  FileSearch,
  FolderLock,
  Lock,
  ShieldCheck,
  Trash2,
  Upload,
} from 'lucide-react';
import { api } from '../api';
import DocumentExtractionModal from './DocumentExtractionModal';

const FALLBACK_CATEGORIES = [
  { key: 'aadhaar_card', label_hi: 'आधार कार्ड (Aadhaar)', label_en: 'Aadhaar Card', ocr_supported: true },
  { key: 'pan_card', label_hi: 'पैन कार्ड (PAN)', label_en: 'PAN Card', ocr_supported: true },
  { key: 'income_certificate', label_hi: 'आय प्रमाण पत्र', label_en: 'Income Certificate', ocr_supported: true },
  { key: 'caste_certificate', label_hi: 'जाति प्रमाण पत्र', label_en: 'Caste Certificate', ocr_supported: true },
  { key: 'domicile_certificate', label_hi: 'निवास प्रमाण पत्र', label_en: 'Domicile Certificate', ocr_supported: true },
  { key: 'ration_card', label_hi: 'राशन कार्ड', label_en: 'Ration Card', ocr_supported: true },
  { key: 'bank_passbook', label_hi: 'बैंक पासबुक', label_en: 'Bank Passbook', ocr_supported: true },
  { key: 'passport_photo', label_hi: 'पासपोर्ट फोटो', label_en: 'Photograph', ocr_supported: false },
  { key: 'signature', label_hi: 'हस्ताक्षर', label_en: 'Signature', ocr_supported: false },
  { key: 'educational_certificate', label_hi: 'शैक्षणिक प्रमाण पत्र', label_en: 'Educational Certificates', ocr_supported: true },
  { key: 'other', label_hi: 'अन्य सहायक दस्तावेज़', label_en: 'Other Supporting Docs', ocr_supported: true },
];

export default function DocumentVault({ userToken, lang = 'hi', vaultDocs, onRefreshVault }) {
  const [categories, setCategories] = useState(FALLBACK_CATEGORIES);
  const [selectedCat, setSelectedCat] = useState('aadhaar_card');
  const [filterCat, setFilterCat] = useState('all');
  const [retentionDays, setRetentionDays] = useState(180);
  const [ocrConsent, setOcrConsent] = useState(false);
  const [uploadStatus, setUploadStatus] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [pendingDuplicateFile, setPendingDuplicateFile] = useState(null);
  const [uploading, setUploading] = useState(false);

  const [reviewDoc, setReviewDoc] = useState(null);
  const [previewDoc, setPreviewDoc] = useState(null);
  const [verifiedFields, setVerifiedFields] = useState([]);

  const loadVerifiedProfile = () => {
    if (!userToken) return;
    api.userVerifiedProfile(userToken).then(setVerifiedFields).catch(() => {});
  };

  useEffect(() => {
    api.getVaultCategories().then((cats) => {
      if (Array.isArray(cats) && cats.length > 0) setCategories(cats);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    loadVerifiedProfile();
  }, [userToken, vaultDocs]);

  const doUpload = async (rawFile, allowDuplicate = false) => {
    setUploading(true);
    setUploadError('');
    setPendingDuplicateFile(null);
    setUploadStatus(lang === 'hi' ? 'फाइल जाँची व कम्प्रैस हो रही है...' : 'Validating & compressing...');
    try {
      let finalFile = rawFile;
      const isImage =
        rawFile.type.startsWith('image/') || /\.(jpe?g|png|webp)$/i.test(rawFile.name || '');
      if (isImage) {
        try {
          const maxDim = selectedCat === 'passport_photo' || selectedCat === 'signature' ? 700 : 1800;
          const blob = await imageCompression(rawFile, {
            maxSizeMB: 0.65,
            maxWidthOrHeight: maxDim,
            useWebWorker: false,
          });
          const ext = rawFile.type === 'image/png' ? 'png' : rawFile.type === 'image/webp' ? 'webp' : 'jpg';
          const safeName =
            rawFile.name && /\.(jpe?g|png|webp)$/i.test(rawFile.name)
              ? rawFile.name
              : `${selectedCat}.${ext}`;
          finalFile = new File([blob], safeName, { type: blob.type || rawFile.type || 'image/jpeg' });
        } catch {
          finalFile = rawFile;
        }
      }

      setUploadStatus(
        ocrConsent
          ? lang === 'hi' ? 'अपलोड व लोकल OCR चल रहा है...' : 'Uploading & running local OCR...'
          : lang === 'hi' ? 'सुरक्षित वॉल्ट में सेव हो रहा है...' : 'Uploading to encrypted vault...'
      );
      const added = await api.userUploadVaultDoc(selectedCat, finalFile, userToken, {
        category: selectedCat,
        retentionDays,
        ocrConsent,
        autoExtract: ocrConsent,
        allowDuplicate,
      });
      setUploadStatus(lang === 'hi' ? '✅ सफलतापूर्वक सेव हो गया!' : '✅ Uploaded successfully!');
      await onRefreshVault();
      loadVerifiedProfile();
      if (added?.extraction_summary?.field_count > 0) {
        setReviewDoc(added);
      }
      setTimeout(() => setUploadStatus(''), 3000);
    } catch (err) {
      if (err.status === 409 && err.code === 'DUPLICATE_DOCUMENT') {
        setUploadError(err.message);
        setPendingDuplicateFile(rawFile);
      } else {
        setUploadError(err.message);
      }
      setUploadStatus('');
    } finally {
      setUploading(false);
    }
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) doUpload(file, false);
  };

  const handleDelete = async (docId) => {
    if (!confirm(lang === 'hi' ? 'यह डॉक्यूमेंट और इसका OCR डेटा हटाएं?' : 'Delete this document and its extracted data?')) return;
    try {
      await api.userDeleteVaultDoc(docId, userToken);
      await onRefreshVault();
      loadVerifiedProfile();
    } catch (err) {
      alert(err.message);
    }
  };

  const handlePreview = async (vd) => {
    try {
      const fresh = await api.userPreviewVaultDoc(vd.id, userToken);
      setPreviewDoc({ ...vd, signed_url: fresh.signed_url });
    } catch {
      setPreviewDoc(vd);
    }
  };

  const handleRetentionChange = async (docId, days) => {
    try {
      await api.userUpdateVaultRetention(docId, days, userToken);
      await onRefreshVault();
    } catch (err) {
      alert(err.message);
    }
  };

  const visibleDocs = vaultDocs.filter(
    (d) => filterCat === 'all' || (d.category || d.doc_type) === filterCat
  );

  const catLabel = (key) => {
    const c = categories.find((x) => x.key === key);
    return c ? (lang === 'hi' ? c.label_hi : c.label_en) : key.replace(/_/g, ' ');
  };

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="font-bold text-base text-[#0F172A] flex items-center gap-2">
              <FolderLock className="w-5 h-5 text-[#1D4ED8]" />
              {lang === 'hi'
                ? 'मेरा सुरक्षित डॉक्यूमेंट वॉल्ट (Document Intelligence)'
                : 'My Secure Document Vault & OCR Intelligence'}
            </h3>
            <p className="text-xs text-[#475569] mt-0.5">
              {lang === 'hi'
                ? 'JPG, PNG, WEBP या PDF (Max 5 MB) • एक बार अपलोड करें, जाँच कर हर योजना में पुनः उपयोग करें।'
                : 'JPG, PNG, WEBP or PDF (Max 5 MB) • Upload once, verify extracted fields, reuse everywhere.'}
            </p>
          </div>
          <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2.5 py-1 rounded-full bg-green-50 text-[#15803D] border border-green-200">
            <ShieldCheck className="w-3.5 h-3.5" /> Local OCR • Masked IDs
          </span>
        </div>

        {/* Upload Bar */}
        <div className="bg-[#F8FAFC] p-4 rounded-xl border border-[#E2E8F0] space-y-3">
          <div className="grid sm:grid-cols-3 gap-2.5">
            <select
              value={selectedCat}
              onChange={(e) => setSelectedCat(e.target.value)}
              className="rounded-xl border border-[#E2E8F0] bg-white px-3 min-h-[44px] text-xs font-semibold"
            >
              {categories.map((c) => (
                <option key={c.key} value={c.key}>
                  {lang === 'hi' ? c.label_hi : c.label_en}
                </option>
              ))}
            </select>

            <select
              value={retentionDays}
              onChange={(e) => setRetentionDays(Number(e.target.value))}
              className="rounded-xl border border-[#E2E8F0] bg-white px-3 min-h-[44px] text-xs"
            >
              <option value={30}>{lang === 'hi' ? '30 दिन तक सुरक्षित' : 'Retain 30 days'}</option>
              <option value={90}>{lang === 'hi' ? '90 दिन तक सुरक्षित' : 'Retain 90 days'}</option>
              <option value={180}>{lang === 'hi' ? '180 दिन तक सुरक्षित' : 'Retain 180 days'}</option>
              <option value={365}>{lang === 'hi' ? '365 दिन तक सुरक्षित' : 'Retain 365 days'}</option>
            </select>

            <label
              className={`cursor-pointer inline-flex items-center justify-center gap-2 bg-[#1D4ED8] hover:bg-blue-800 text-white font-bold px-4 min-h-[44px] rounded-xl text-xs transition ${
                uploading ? 'opacity-60 pointer-events-none' : ''
              }`}
            >
              <Upload className="w-4 h-4" />
              {uploading
                ? lang === 'hi' ? 'प्रोसेस हो रहा है...' : 'Uploading...'
                : lang === 'hi' ? 'वॉल्ट में अपलोड करें' : 'Upload to Vault'}
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,application/pdf,.jpg,.jpeg,.png,.webp,.pdf"
                onChange={handleFileChange}
                className="hidden"
              />
            </label>
          </div>

          <label className="flex items-start gap-2 text-xs text-[#0F172A] cursor-pointer">
            <input
              type="checkbox"
              checked={ocrConsent}
              onChange={(e) => setOcrConsent(e.target.checked)}
              className="mt-0.5 w-4 h-4"
            />
            <span>
              {lang === 'hi'
                ? 'मैं इस दस्तावेज़ से लोकल Tesseract OCR द्वारा जानकारी निकालने की सहमति देता/देती हूँ (पूरा दस्तावेज़ Google Gemini को नहीं भेजा जाएगा)।'
                : 'I consent to local Tesseract OCR extraction for this document (full identity documents are never sent to Gemini).'}
            </span>
          </label>

          {uploadStatus && (
            <div className="text-xs font-bold text-[#15803D]">{uploadStatus}</div>
          )}

          {uploadError && (
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-950 flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="w-4 h-4 text-[#EA580C] shrink-0" />
                {uploadError}
              </span>
              {pendingDuplicateFile && (
                <button
                  type="button"
                  onClick={() => doUpload(pendingDuplicateFile, true)}
                  className="bg-[#EA580C] text-white font-bold px-3 py-1.5 rounded-lg text-[11px]"
                >
                  {lang === 'hi' ? 'फिर भी अपलोड करें' : 'Upload Anyway'}
                </button>
              )}
            </div>
          )}
        </div>

        {/* Category Filter Pills */}
        {vaultDocs.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => setFilterCat('all')}
              className={`px-3 py-1 rounded-full text-xs font-semibold border ${
                filterCat === 'all'
                  ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                  : 'bg-white text-[#475569] border-[#E2E8F0]'
              }`}
            >
              {lang === 'hi' ? `सभी (${vaultDocs.length})` : `All (${vaultDocs.length})`}
            </button>
            {[...new Set(vaultDocs.map((d) => d.category || d.doc_type))].map((ck) => (
              <button
                key={ck}
                type="button"
                onClick={() => setFilterCat(ck)}
                className={`px-3 py-1 rounded-full text-xs font-semibold border ${
                  filterCat === ck
                    ? 'bg-[#1D4ED8] text-white border-[#1D4ED8]'
                    : 'bg-white text-[#475569] border-[#E2E8F0]'
                }`}
              >
                {catLabel(ck)}
              </button>
            ))}
          </div>
        )}

        {/* Documents Grid */}
        {visibleDocs.length === 0 ? (
          <div className="text-xs text-[#475569] bg-[#F8FAFC] p-5 rounded-xl border border-dashed border-[#E2E8F0] text-center">
            {lang === 'hi'
              ? 'वॉल्ट में कोई दस्तावेज़ नहीं है। आधार, PAN, आय/जाति/निवास प्रमाण पत्र या मार्कशीट यहाँ सुरक्षित रखें।'
              : 'No documents in this category yet. Upload Aadhaar, PAN, certificates, photo, or signature once to reuse.'}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {visibleDocs.map((vd) => {
              const ex = vd.extraction_summary;
              return (
                <div
                  key={vd.id}
                  className="p-3.5 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] flex flex-col justify-between gap-2.5"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#1D4ED8] truncate">
                        {catLabel(vd.category || vd.doc_type)}
                      </span>
                      {vd.is_encrypted && (
                        <span className="inline-flex items-center gap-0.5 text-[10px] font-bold px-1.5 py-0.5 rounded bg-green-100 text-[#15803D]">
                          <Lock className="w-2.5 h-2.5" /> ENC
                        </span>
                      )}
                    </div>
                    <div className="text-xs font-medium text-[#0F172A] truncate">{vd.filename}</div>
                    <div className="text-[11px] text-[#475569]">
                      {vd.file_size_kb} KB • {vd.upload_status}
                      {vd.expires_at ? ` • Exp ${new Date(vd.expires_at).toLocaleDateString('en-IN')}` : ''}
                    </div>
                    {ex && (
                      <div
                        className={`text-[11px] font-bold inline-flex items-center gap-1 px-2 py-0.5 rounded-full ${
                          ex.status === 'CONFIRMED'
                            ? 'bg-green-100 text-[#15803D]'
                            : ex.needs_review_count > 0
                            ? 'bg-amber-100 text-amber-900'
                            : 'bg-blue-100 text-[#1D4ED8]'
                        }`}
                      >
                        <CheckCircle2 className="w-3 h-3" />
                        {ex.status === 'CONFIRMED'
                          ? lang === 'hi' ? 'सत्यापित' : 'Verified'
                          : `${ex.confirmed_count}/${ex.field_count} verified`}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[#E2E8F0]">
                    <button
                      type="button"
                      onClick={() => setReviewDoc(vd)}
                      className="flex-1 inline-flex items-center justify-center gap-1 bg-[#1D4ED8] hover:bg-blue-800 text-white text-[11px] font-bold px-2.5 min-h-[34px] rounded-lg"
                    >
                      <FileSearch className="w-3.5 h-3.5" />
                      {ex ? (lang === 'hi' ? 'समीक्षा' : 'Review') : (lang === 'hi' ? 'OCR' : 'Extract')}
                    </button>
                    <button
                      type="button"
                      onClick={() => handlePreview(vd)}
                      title="Preview"
                      className="p-2 rounded-lg bg-white border border-[#E2E8F0] text-[#1D4ED8] hover:border-[#1D4ED8]"
                    >
                      <Eye className="w-3.5 h-3.5" />
                    </button>
                    <a
                      href={api.resolveUrl(vd.signed_url)}
                      target="_blank"
                      rel="noreferrer"
                      title="Download"
                      className="p-2 rounded-lg bg-white border border-[#E2E8F0] text-[#15803D] hover:border-[#15803D]"
                    >
                      <Download className="w-3.5 h-3.5" />
                    </a>
                    <button
                      type="button"
                      onClick={() => handleDelete(vd.id)}
                      title="Delete"
                      className="p-2 rounded-lg bg-white border border-[#E2E8F0] text-rose-600 hover:border-rose-400"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>

                  <select
                    value={vd.retention_days || 180}
                    onChange={(e) => handleRetentionChange(vd.id, Number(e.target.value))}
                    className="w-full rounded-lg border border-[#E2E8F0] bg-white px-2 py-1 text-[10px] text-[#475569]"
                  >
                    <option value={30}>{lang === 'hi' ? 'रिटेंशन: 30 दिन' : 'Retention: 30 days'}</option>
                    <option value={90}>{lang === 'hi' ? 'रिटेंशन: 90 दिन' : 'Retention: 90 days'}</option>
                    <option value={180}>{lang === 'hi' ? 'रिटेंशन: 180 दिन' : 'Retention: 180 days'}</option>
                    <option value={365}>{lang === 'hi' ? 'रिटेंशन: 365 दिन' : 'Retention: 365 days'}</option>
                  </select>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Verified Reusable Information (with Source Document Provenance) */}
      {verifiedFields.length > 0 && (
        <div className="bg-green-50/60 border border-green-200 rounded-2xl p-4 space-y-3">
          <div className="font-bold text-sm text-[#15803D] flex items-center gap-2">
            <ShieldCheck className="w-4 h-4" />
            {lang === 'hi'
              ? 'आपकी सत्यापित जानकारी (योजना आवेदनों में पुनः उपयोग के लिए)'
              : 'Your Verified Reusable Information (Field-Level Provenance)'}
          </div>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2">
            {verifiedFields.map((vf) => (
              <div
                key={vf.field_name}
                className="bg-white rounded-xl border border-green-200 p-2.5 text-xs"
              >
                <div className="text-[10px] font-bold uppercase text-[#475569]">
                  {vf.field_name.replace(/_/g, ' ')}
                </div>
                <div className="font-bold text-[#0F172A] truncate mt-0.5">{vf.display_value}</div>
                <div className="text-[10px] text-[#15803D] truncate mt-0.5">
                  Source: {vf.source_filename} ({vf.verification_status})
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Extraction Review Modal */}
      {reviewDoc && (
        <DocumentExtractionModal
          doc={reviewDoc}
          userToken={userToken}
          lang={lang}
          onClose={() => setReviewDoc(null)}
          onUpdated={() => {
            onRefreshVault();
            loadVerifiedProfile();
          }}
        />
      )}

      {/* Quick Preview Modal */}
      {previewDoc && (
        <div className="fixed inset-0 z-50 bg-slate-900/70 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-4 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between gap-2">
              <div className="font-bold text-sm truncate">{previewDoc.filename}</div>
              <button
                type="button"
                onClick={() => setPreviewDoc(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-sm font-bold"
              >
                ✕
              </button>
            </div>
            {previewDoc.content_type?.startsWith('image/') ? (
              <img
                src={`${api.resolveUrl(previewDoc.signed_url)}${previewDoc.signed_url.includes('?') ? '&inline=1' : '?inline=1'}`}
                alt={previewDoc.filename}
                className="max-h-[70vh] mx-auto rounded-lg object-contain"
              />
            ) : (
              <iframe
                src={`${api.resolveUrl(previewDoc.signed_url)}${previewDoc.signed_url.includes('?') ? '&inline=1' : '?inline=1'}`}
                title={previewDoc.filename}
                className="w-full h-[70vh] rounded-lg border"
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
