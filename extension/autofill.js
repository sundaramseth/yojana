(() => {
  const profile = window.__YOJANA_PROFILE__;
  if (!profile) return 0;

  const stateFull =
    profile.state_code === 'UP'
      ? 'Uttar Pradesh'
      : profile.state_code === 'MP'
      ? 'Madhya Pradesh'
      : profile.state_code || '';

  const FIELD_RULES = [
    {
      value: profile.name,
      keywords: ['applicant name', 'full name', 'name of applicant', 'beneficiary name', 'आवेदक', 'पूरा नाम', 'fname', 'fullname'],
    },
    {
      value: profile.phone,
      keywords: ['mobile', 'phone', 'contact', 'मोबाइल', 'दूरभाष', 'tel'],
    },
    {
      value: profile.district,
      keywords: ['district', 'zila', 'city', 'जिला', 'शहर'],
    },
    {
      value: stateFull,
      keywords: ['state', 'राज्य'],
    },
    {
      value: profile.age != null ? String(profile.age) : '',
      keywords: ['age', 'उम्र', 'आयु'],
    },
    {
      value: profile.annual_income_inr != null ? String(profile.annual_income_inr) : '',
      keywords: ['income', 'आय'],
    },
    {
      value: profile.gender && profile.gender !== 'all' ? profile.gender : '',
      keywords: ['gender', 'sex', 'लिंग'],
    },
    {
      value: profile.occupation && profile.occupation !== 'all' ? profile.occupation : '',
      keywords: ['occupation', 'profession', 'पेशा', 'व्यवसाय'],
    },
  ];

  // NEVER touch security/authentication fields!
  const BLOCKED_KEYWORDS = ['otp', 'captcha', 'password', 'pin', 'cvv', 'mpin', 'ओटीपी', 'कैप्चा', 'पासवर्ड'];

  function getFieldDescriptor(el) {
    let labelText = '';
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) labelText += ' ' + lbl.textContent;
    }
    const parentLabel = el.closest('label');
    if (parentLabel) labelText += ' ' + parentLabel.textContent;

    return [
      el.name || '',
      el.id || '',
      el.placeholder || '',
      el.getAttribute('aria-label') || '',
      labelText,
    ]
      .join(' ')
      .toLowerCase();
  }

  function triggerEvents(el) {
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('blur', { bubbles: true }));
  }

  let filledCount = 0;
  const elements = Array.from(document.querySelectorAll('input, textarea, select'));

  for (const el of elements) {
    if (el.disabled || el.readOnly) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.type || '').toLowerCase();
    if (['hidden', 'password', 'file', 'submit', 'button', 'checkbox', 'radio', 'image', 'reset'].includes(type)) {
      continue;
    }

    const desc = getFieldDescriptor(el);
    if (BLOCKED_KEYWORDS.some((bk) => desc.includes(bk))) continue;

    for (const rule of FIELD_RULES) {
      if (!rule.value) continue;
      if (!rule.keywords.some((kw) => desc.includes(kw))) continue;

      if (tag === 'select') {
        const target = String(rule.value).toLowerCase();
        const opt = Array.from(el.options).find(
          (o) =>
            o.value.toLowerCase().includes(target) ||
            o.textContent.toLowerCase().includes(target)
        );
        if (opt && el.value !== opt.value) {
          el.value = opt.value;
          triggerEvents(el);
          el.style.outline = '2px solid #15803d';
          filledCount++;
        }
      } else {
        if (!el.value || el.value.trim() === '') {
          el.value = String(rule.value);
          triggerEvents(el);
          el.style.outline = '2px solid #15803d';
          filledCount++;
        }
      }
      break;
    }
  }

  // Show clean floating banner reminding user to enter CAPTCHA/OTP and Submit
  const oldBanner = document.getElementById('yojana-sahayak-banner');
  if (oldBanner) oldBanner.remove();

  const banner = document.createElement('div');
  banner.id = 'yojana-sahayak-banner';
  banner.style.cssText =
    'position:fixed;top:14px;right:14px;z-index:2147483647;background:#1d4ed8;color:#fff;padding:12px 16px;border-radius:12px;font-family:system-ui,sans-serif;font-size:13px;box-shadow:0 10px 25px rgba(0,0,0,0.2);max-width:300px;line-height:1.4;';
  const strong = document.createElement('strong');
  strong.textContent = filledCount > 0 ? '✅ Yojana Sahayak AI: ' : 'Yojana Sahayak AI: ';
  banner.appendChild(strong);
  const msg = document.createTextNode(
    filledCount > 0
      ? `${filledCount} फील्ड्स ऑटो-फिल हुए। कृपया जानकारी जाँचें, CAPTCHA / OTP खुद डालें और Submit करें।`
      : 'इस पेज पर ऑटो-फिल करने लायक कोई खाली बॉक्स नहीं मिला।'
  );
  banner.appendChild(msg);
  const closeBtn = document.createElement('button');
  closeBtn.textContent = '×';
  closeBtn.style.cssText =
    'position:absolute;top:4px;right:8px;background:none;border:none;color:#fff;font-size:16px;cursor:pointer;';
  closeBtn.onclick = () => banner.remove();
  banner.appendChild(closeBtn);
  document.body.appendChild(banner);

  return filledCount;
})();
