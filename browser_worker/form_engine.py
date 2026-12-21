"""Phase 6 — Reusable Playwright Form Detector & Verified Autofill Engine.

Handles:
- Text / tel / email / number / textarea inputs
- Dropdowns (<select>)
- Radio button groups (input[type="radio"] grouped by name)
- Checkboxes (input[type="checkbox"])
- Date fields (input[type="date"] & text date inputs)
- File upload fields (input[type="file"] with immediate temp-file cleanup)
- Multi-step form detection & safe Next/Previous navigation
- Required-field detection & portal validation message extraction
- Fallback detection (anti-bot / access denied / unsupported interaction)

NEVER circumvents CAPTCHA, OTP, anti-bot walls, or final-submit approval gates.
"""

from __future__ import annotations

import base64
import os
import re
import tempfile
from typing import Any, Dict, List, Optional

from playwright.sync_api import Error as PlaywrightError, Page

ENHANCED_INSPECT_JS = """
() => {
  const isVisible = (el) => {
    if (!el || !el.isConnected) return false;
    if (typeof el.checkVisibility === 'function') {
      return el.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true });
    }
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const style = window.getComputedStyle(cur);
      if (style.display === 'none' || style.visibility === 'hidden') return false;
      cur = cur.parentElement;
    }
    return true;
  };

  const getLabel = (el) => {
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText.trim()) return lbl.innerText.trim();
    }
    const parentLbl = el.closest('label');
    if (parentLbl && parentLbl.innerText.trim()) return parentLbl.innerText.trim();
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();
    if (el.getAttribute('placeholder')) return el.getAttribute('placeholder').trim();
    if (el.innerText && el.tagName.toLowerCase() === 'button') return el.innerText.trim();
    if (el.value && (el.type === 'submit' || el.type === 'button')) return String(el.value).trim();
    return el.name || el.id || '';
  };

  const els = Array.from(document.querySelectorAll('input, select, textarea, button')).slice(0, 120);
  const fields = [];
  const radioGroups = new Map();
  const nextButtons = [];
  const prevButtons = [];

  els.forEach((el, idx) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || (tag === 'button' ? 'button' : 'text')).toLowerCase();
    if (type === 'hidden') return;
    if (!isVisible(el)) return;

    const id = el.id || '';
    const name = el.getAttribute('name') || '';
    const label = getLabel(el).slice(0, 140);
    const reqByStar = label.includes('*');
    const required = Boolean(el.required || el.getAttribute('aria-required') === 'true' || reqByStar);
    const validationMsg = (typeof el.validationMessage === 'string' && el.validationMessage)
      ? el.validationMessage.slice(0, 200)
      : '';
    const isInvalid = el.getAttribute('aria-invalid') === 'true' || (el.matches && el.matches(':invalid') && el.dataset.touched === 'true');

    // Group radio buttons by name
    if (tag === 'input' && type === 'radio' && name) {
      if (!radioGroups.has(name)) {
        const fs = el.closest('fieldset');
        const legend = fs ? fs.querySelector('legend') : null;
        radioGroups.set(name, {
          field_id: name,
          selector: `input[type="radio"][name="${CSS.escape(name)}"]`,
          tag: 'input',
          input_type: 'radio',
          control_type: 'radio',
          name,
          label: (legend ? legend.innerText.trim() : name).slice(0, 140),
          placeholder: '',
          required,
          disabled: Boolean(el.disabled),
          value: '',
          checked: false,
          options: [],
          validation_message: validationMsg,
          is_invalid: Boolean(isInvalid),
          accept: '',
        });
      }
      const grp = radioGroups.get(name);
      const optLabel = getLabel(el).slice(0, 80) || el.value;
      grp.options.push({ value: el.value, text: optLabel });
      if (el.checked) {
        grp.value = el.value;
        grp.checked = true;
      }
      if (required) grp.required = true;
      return;
    }

    const selector = id
      ? `#${CSS.escape(id)}`
      : name
        ? `${tag}[name="${CSS.escape(name)}"]`
        : `[data-ys-idx="${idx}"]`;
    if (!id && !name) {
      el.setAttribute('data-ys-idx', String(idx));
    }

    let controlType = tag === 'select' ? 'select' : tag === 'textarea' ? 'textarea' : type;
    if (controlType === 'text') {
      const ph = (el.getAttribute('placeholder') || '').toLowerCase();
      if (ph.includes('dd/mm/yyyy') || ph.includes('yyyy-mm-dd') || label.toLowerCase().includes('date of birth')) {
        controlType = 'date';
      }
    }

    const opts = tag === 'select'
      ? Array.from(el.options).slice(0, 80).map(o => ({ value: o.value, text: (o.text || '').trim() }))
      : [];

    let val = '';
    let checked = false;
    let fileNames = [];
    if (type === 'checkbox') {
      checked = Boolean(el.checked);
      val = checked ? 'true' : 'false';
    } else if (type === 'file') {
      fileNames = el.files ? Array.from(el.files).map(f => f.name) : [];
      val = fileNames.join(', ');
    } else if (tag === 'button' || type === 'submit' || type === 'button') {
      val = '';
      const low = (label + ' ' + id + ' ' + name).toLowerCase();
      if (/(^|\\s)(next|continue|proceed|save & next|आगे|अगला)(\\s|$)/.test(low) && !low.includes('final')) {
        nextButtons.push({ field_id: id || name || `btn_${idx}`, selector, label });
      }
      if (/(^|\\s)(prev|previous|back|पीछे)(\\s|$)/.test(low)) {
        prevButtons.push({ field_id: id || name || `btn_${idx}`, selector, label });
      }
    } else {
      val = String(el.value || '').slice(0, 250);
    }

    fields.push({
      field_id: id || name || `${tag}_${idx}`,
      selector,
      tag,
      input_type: type,
      control_type: controlType,
      name,
      label,
      placeholder: (el.getAttribute('placeholder') || '').slice(0, 80),
      required,
      disabled: Boolean(el.disabled),
      value: val,
      checked,
      file_names: fileNames,
      accept: el.getAttribute('accept') || '',
      options: opts,
      validation_message: validationMsg,
      is_invalid: Boolean(isInvalid),
    });
  });

  // Append grouped radio controls
  radioGroups.forEach((grp) => fields.push(grp));

  // Extract visible validation / error alert messages
  const valNodes = Array.from(
    document.querySelectorAll('[role="alert"], .error, .invalid-feedback, .field-error, .validation-error')
  ).filter(isVisible).slice(0, 20);
  const validationMessages = valNodes
    .map(n => (n.innerText || '').trim().slice(0, 200))
    .filter(Boolean);

  // Detect multi-step metadata
  const bodyText = (document.body && document.body.innerText ? document.body.innerText : '')
    .replace(/\\s+/g, ' ')
    .trim()
    .slice(0, 1400);
  const stepMatch = bodyText.match(/step\\s*(\\d+)\\s*(?:of|\\/)\\s*(\\d+)/i);
  const activeStepHeading = document.querySelector('[data-step], .step-active, .active-step, h2');

  return {
    url: location.href,
    title: document.title || '',
    visible_text_preview: bodyText,
    fields,
    validation_messages: validationMessages,
    step_info: {
      is_multi_step: Boolean(stepMatch || nextButtons.length > 0 || prevButtons.length > 0),
      current_step: stepMatch ? Number(stepMatch[1]) : null,
      total_steps: stepMatch ? Number(stepMatch[2]) : null,
      step_heading: activeStepHeading ? (activeStepHeading.innerText || '').trim().slice(0, 120) : '',
      next_buttons: nextButtons,
      prev_buttons: prevButtons,
    },
  };
}
"""

_BLOCK_PATTERNS = (
    "access denied",
    "you have been blocked",
    "bot detected",
    "automated access is not permitted",
    "unusual traffic",
    "ray id",
    "forbidden (403)",
    "cloudflare",
)


def detect_fallback_required(title: str, visible_text: str) -> Optional[str]:
    """Detect portal blocks or unsupported anti-bot restrictions (never bypass!)."""
    blob = f"{title or ''} {visible_text or ''}".lower()
    for pat in _BLOCK_PATTERNS:
        if pat in blob:
            return f"Portal appears to restrict automated access ('{pat}'). Stopping automation and switching to Guided Manual Mode."
    return None


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def fill_text_field(page: Page, selector: str, value: str, timeout_ms: int) -> Dict[str, Any]:
    loc = page.locator(selector).first
    loc.fill(value, timeout=timeout_ms)
    actual = loc.input_value(timeout=timeout_ms)
    ok = actual.strip() == value.strip()
    return {"expected": value, "actual": actual, "verified": ok, "status": "VERIFIED" if ok else "MISMATCH"}


def select_dropdown(page: Page, selector: str, value: str, timeout_ms: int) -> Dict[str, Any]:
    loc = page.locator(selector).first
    try:
        loc.select_option(value=value, timeout=timeout_ms)
    except PlaywrightError:
        loc.select_option(label=value, timeout=timeout_ms)
    actual = loc.input_value(timeout=timeout_ms)
    actual_label = loc.evaluate(
        "el => el.options && el.selectedIndex >= 0 ? (el.options[el.selectedIndex].text || '') : ''",
        timeout=timeout_ms,
    )
    ok = _norm(actual) == _norm(value) or _norm(actual_label) == _norm(value)
    return {
        "expected": value,
        "actual": actual,
        "actual_label": actual_label,
        "verified": ok,
        "status": "VERIFIED" if ok else "MISMATCH",
    }


def select_radio(page: Page, selector: str, value: str, timeout_ms: int) -> Dict[str, Any]:
    group = page.locator(selector)
    count = group.count()
    target = None
    for i in range(count):
        cand = group.nth(i)
        v = cand.get_attribute("value") or ""
        lbl = cand.evaluate(
            """el => {
                if (el.id) {
                    const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                    if (l) return l.innerText.trim();
                }
                const p = el.closest('label');
                return p ? p.innerText.trim() : '';
            }""",
            timeout=timeout_ms,
        )
        if _norm(v) == _norm(value) or _norm(lbl) == _norm(value):
            target = cand
            break
    if target is None:
        return {"expected": value, "actual": "", "verified": False, "status": "ERROR", "error": f"Radio option '{value}' not found."}
    target.check(timeout=timeout_ms)
    checked = target.is_checked(timeout=timeout_ms)
    actual_v = target.get_attribute("value") or ""
    return {"expected": value, "actual": actual_v, "verified": bool(checked), "status": "VERIFIED" if checked else "MISMATCH"}


def set_checkbox(page: Page, selector: str, desired: bool, timeout_ms: int) -> Dict[str, Any]:
    loc = page.locator(selector).first
    if desired:
        loc.check(timeout=timeout_ms)
    else:
        loc.uncheck(timeout=timeout_ms)
    actual = bool(loc.is_checked(timeout=timeout_ms))
    ok = actual == bool(desired)
    return {"expected": bool(desired), "actual": actual, "verified": ok, "status": "VERIFIED" if ok else "MISMATCH"}


def fill_date_field(page: Page, selector: str, value: str, timeout_ms: int) -> Dict[str, Any]:
    loc = page.locator(selector).first
    loc.fill(value, timeout=timeout_ms)
    actual = loc.input_value(timeout=timeout_ms)
    ok = actual.strip() == value.strip()
    return {"expected": value, "actual": actual, "verified": ok, "status": "VERIFIED" if ok else "MISMATCH"}


def upload_document_file(
    page: Page,
    selector: str,
    *,
    filename: str,
    content_base64: str,
    timeout_ms: int,
) -> Dict[str, Any]:
    safe_base = os.path.basename(filename or "document.pdf")
    safe_base = re.sub(r"[^A-Za-z0-9._-]+", "_", safe_base)[:80] or "document.pdf"
    raw = base64.b64decode(content_base64)
    if len(raw) > 5 * 1024 * 1024:
        return {"verified": False, "status": "ERROR", "error": "File exceeds 5 MB upload limit."}

    tmp_dir = tempfile.mkdtemp(prefix="ys_upload_")
    tmp_path = os.path.join(tmp_dir, safe_base)
    try:
        with open(tmp_path, "wb") as f:
            f.write(raw)
        loc = page.locator(selector).first
        loc.set_input_files(tmp_path, timeout=timeout_ms)
        names = loc.evaluate("el => el.files ? Array.from(el.files).map(f => f.name) : []", timeout=timeout_ms)
        ok = any(safe_base in n for n in names)
        return {
            "expected": safe_base,
            "actual": ", ".join(names),
            "verified": ok,
            "status": "VERIFIED" if ok else "MISMATCH",
        }
    finally:
        # Always purge temporary decrypted file immediately!
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            if os.path.exists(tmp_dir):
                os.rmdir(tmp_dir)
        except OSError:
            pass
