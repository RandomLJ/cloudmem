'use strict';

(function () {
  const STORAGE_KEY = 'cloudmem.lang';
  const SUPPORTED = ['zh', 'en'];
  let lang = readLang();

  function readLang() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return SUPPORTED.includes(saved) ? saved : 'zh';
    } catch {
      return 'zh';
    }
  }

  function saveLang(value) {
    try {
      localStorage.setItem(STORAGE_KEY, value);
    } catch {
      // Language still works for the current page when storage is unavailable.
    }
  }

  function tr(zh, en) {
    if (lang === 'en') return en == null ? zh : en;
    return zh == null ? en : zh;
  }

  function applyStaticTranslations(root = document) {
    root.querySelectorAll('[data-tr-en]').forEach(el => {
      if (!el.hasAttribute('data-tr-zh')) el.setAttribute('data-tr-zh', el.textContent);
      el.textContent = lang === 'en' ? el.getAttribute('data-tr-en') : el.getAttribute('data-tr-zh');
    });
    for (const attr of ['title', 'placeholder', 'aria-label']) {
      const enAttr = 'data-tr-en-' + attr;
      const zhAttr = 'data-tr-zh-' + attr;
      root.querySelectorAll('[' + enAttr + ']').forEach(el => {
        if (!el.hasAttribute(zhAttr)) el.setAttribute(zhAttr, el.getAttribute(attr) || '');
        el.setAttribute(attr, lang === 'en' ? el.getAttribute(enAttr) : el.getAttribute(zhAttr));
      });
    }
  }

  function updateToggle() {
    const btn = document.getElementById('lang-toggle');
    if (!btn) return;
    const targetName = lang === 'en' ? '中文' : 'EN';
    const label = lang === 'en' ? 'Switch to Chinese' : '切换到英文';
    btn.textContent = targetName;
    btn.title = label;
    btn.setAttribute('aria-label', label);
    btn.setAttribute('lang', lang === 'en' ? 'zh-CN' : 'en');
  }

  function applyDocumentLanguage() {
    document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
    applyStaticTranslations();
    updateToggle();
  }

  function setLang(next, options = {}) {
    const normalized = next === 'en' ? 'en' : 'zh';
    if (normalized === lang) {
      applyDocumentLanguage();
      return;
    }
    lang = normalized;
    if (options.persist !== false) saveLang(lang);
    applyDocumentLanguage();
    document.dispatchEvent(new CustomEvent('cloudmem:languagechange', {detail: {lang}}));
  }

  function bindToggle() {
    const btn = document.getElementById('lang-toggle');
    if (!btn || btn.dataset.i18nBound) return;
    btn.dataset.i18nBound = '1';
    btn.addEventListener('click', () => setLang(lang === 'en' ? 'zh' : 'en'));
  }

  function init() {
    applyDocumentLanguage();
    bindToggle();
  }

  window.tr = tr;
  window.getCloudMemLang = () => lang;
  window.setCloudMemLang = setLang;
  window.applyCloudMemI18n = applyDocumentLanguage;
  window.cloudmemI18n = {
    STORAGE_KEY,
    get lang() { return lang; },
    tr,
    setLang,
    apply: applyDocumentLanguage,
    readLang,
  };

  window.addEventListener('storage', event => {
    if (event.key !== STORAGE_KEY) return;
    const next = SUPPORTED.includes(event.newValue) ? event.newValue : 'zh';
    setLang(next, {persist: false});
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
