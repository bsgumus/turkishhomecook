/* Tarif Paneli — arayüz (kütüphane yok). Sunucu: panel.py */
"use strict";
(() => {
  const TOKEN = document.querySelector('meta[name="panel-token"]').content;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const COLORS = {
    red: "#A3312A", indigo: "#2B4371", saffron: "#B47D16", walnut: "#7A5234",
    olive: "#5B6A2E", turquoise: "#1E726E", orange: "#BF5428", rose: "#A23B5B",
  };
  const FIELDS = {
    tr: [
      { key: "description", label: "Kısa açıklama", rows: 2, limit: 155, help: "Kartlarda ve Google’da görünür." },
      { key: "intro", label: "Giriş", rows: 4, help: "Yemeği tanıtan birkaç cümle; hikâyenizi de buraya yazabilirsiniz." },
      { key: "ingredients", label: "Malzemeler", rows: 9,
        help: "Her satıra bir malzeme. Grup başlığı için satırı # ile başlatın.",
        placeholder: "1,5 su bardağı kırmızı mercimek\n1 adet kuru soğan, ince doğranmış\n# Üzeri için\n2 yemek kaşığı tereyağı" },
      { key: "method", label: "Hazırlanışı", rows: 9,
        help: "Her satıra bir adım; satır uzun olabilir, Enter yeni adım açar.",
        placeholder: "Mercimeği suyu berraklaşana kadar yıkayın.\nSoğanı tereyağında 5 dakika kavurun." },
      { key: "tips", label: "Püf noktaları", rows: 4, help: "İsteğe bağlı; her satıra bir ipucu." },
      { key: "yield", label: "Miktar", input: true, help: "İsteğe bağlı, adetle ölçülenler için (ör. yaklaşık 24 adet)." },
      { key: "extras", label: "Ek bölümler", rows: 4, advanced: true,
        help: "İsteğe bağlı, Markdown: “## Servis önerisi” gibi başlıklı bölümler." },
    ],
    en: [
      { key: "title", label: "Başlık (yemeğin Türkçe adı)", input: true, help: "Genelde Türkçe sayfadakiyle aynı kalır." },
      { key: "subtitle", label: "İngilizce adı", input: true, placeholder: "Red Lentil Soup" },
      { key: "pronunciation", label: "Okunuşu", input: true, placeholder: "mehr-jee-mek chor-bah-suh" },
      { key: "description", label: "Kısa açıklama", rows: 2, limit: 155 },
      { key: "intro", label: "Giriş", rows: 4 },
      { key: "ingredients", label: "Malzemeler", rows: 9, help: "Her satıra bir malzeme; grup başlığı # ile.",
        placeholder: "280 g (1¼ cups) red lentils\n# For the topping\n2 tbsp butter" },
      { key: "method", label: "Hazırlanışı", rows: 9, help: "Her satıra bir adım." },
      { key: "tips", label: "Püf noktaları", rows: 4 },
      { key: "yield", label: "Miktar", input: true, placeholder: "about 24 pieces" },
      { key: "extras", label: "Ek bölümler", rows: 4, advanced: true },
    ],
  };
  const CLAUDE_PROMPT = `Translate the Turkish home-cooking recipe below for the English pages of turkishhomecook.com.
Reply with ONLY a Markdown document in exactly this shape, with no comments before or after it:

---
title: <the Turkish dish name, unchanged>
subtitle: <English name of the dish>
pronunciation: <simple hyphenated syllables, lowercase, e.g. mehr-jee-mek chor-bah-suh>
description: <one or two sentences, at most 155 characters>
yield: <only if the Turkish recipe has one>
---

<intro paragraph(s)>

## Ingredients

- ...
### <group heading, only where the Turkish recipe has one>
- ...

## Method

1. ...

## Tips

- ...

Rules: British English. Keep exactly the same ingredients, steps and tips; add or remove nothing. Measures metric first, with US cups in brackets where helpful (1 su bardağı = 200 ml, 1 çay bardağı = 100 ml, 1 cup = 240 ml); tbsp and tsp; ovens as "180°C (160°C fan)". On first mention keep Turkish ingredient names in italics with a short explanation, e.g. *pul biber* (Turkish chilli flakes). Use "Türkiye" for the country.

TURKISH RECIPE:`;

  const state = { meta: null, recipes: [], current: null, dirty: false, pendingPhoto: null,
                  previewLang: "tr", slugTouched: false, git: null };

  // ── yardımcılar ──────────────────────────────────────────────────────────────
  async function api(path, { method = "GET", json, body, headers = {} } = {}) {
    const options = { method, headers: { "X-Panel-Token": TOKEN, ...headers } };
    if (json !== undefined) {
      options.body = JSON.stringify(json);
      options.headers["Content-Type"] = "application/json";
    } else if (body !== undefined) {
      options.body = body;
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      throw new Error("Panel sunucusuna ulaşılamadı; Terminal penceresi kapanmış olabilir.");
    }
    let data = {};
    try { data = await response.json(); } catch (error) { /* yanıt JSON değil */ }
    if (!response.ok || data.error) throw new Error(data.error || `Sunucu hatası (${response.status})`);
    return data;
  }

  function toast(text, kind = "") {
    const box = $("#toast");
    box.textContent = text;
    box.className = `toast ${kind}`;
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.hidden = true; }, kind === "error" ? 7000 : 3500);
  }

  function busy(on) {
    document.body.classList.toggle("busy", on);
    $("#saveBtn").disabled = on;
    $("#publishBtn").disabled = on || !hasPending();
  }

  const TR_MAP = { "ç": "c", "ğ": "g", "ı": "i", "İ": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u",
                   "Ç": "c", "Ğ": "g", "Ö": "o", "Ş": "s", "Ü": "u", "Â": "a", "Î": "i", "Û": "u", "I": "i" };
  const fold = (text) => String(text || "").replace(/[çğıİöşüâîûÇĞÖŞÜÂÎÛI]/g, (ch) => TR_MAP[ch])
    .toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");
  const slugify = (text) => fold(text).replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  const field = (id) => document.getElementById(id);
  const getValue = (id) => (field(id) ? field(id).value : "");
  const setValue = (id, value) => { if (field(id)) field(id).value = value == null ? "" : value; };
  const hasPending = () => !!(state.git && (state.git.changes.length || state.git.ahead));

  // ── form kurulumu ────────────────────────────────────────────────────────────
  function buildLangFields() {
    for (const lang of ["tr", "en"]) {
      const container = lang === "tr" ? $("#lang-tr") : $("#lang-en-fields");
      const advanced = document.createElement("details");
      advanced.className = "adv";
      advanced.innerHTML = "<summary>Gelişmiş</summary>";
      for (const spec of FIELDS[lang]) {
        const label = document.createElement("label");
        label.className = "field";
        label.append(document.createTextNode(spec.label));
        const control = document.createElement(spec.input ? "input" : "textarea");
        control.id = `${lang}-${spec.key}`;
        control.lang = lang;
        control.spellcheck = true;
        if (!spec.input) control.rows = spec.rows || 3;
        if (spec.placeholder) control.placeholder = spec.placeholder;
        label.append(control);
        if (spec.help) {
          const help = document.createElement("span");
          help.className = "help";
          help.textContent = spec.help;
          label.append(help);
        }
        if (spec.limit) {
          const count = document.createElement("span");
          count.className = "count";
          count.dataset.limit = spec.limit;
          count.dataset.for = control.id;
          label.append(count);
          control.addEventListener("input", updateCounts);
        }
        (spec.advanced ? advanced : container).append(label);
      }
      container.append(advanced);
    }
  }

  function updateCounts() {
    for (const count of $$(".count")) {
      const length = getValue(count.dataset.for).trim().length;
      const limit = Number(count.dataset.limit);
      count.textContent = `${length}/${limit}`;
      count.classList.toggle("over", length > limit);
    }
  }

  function updateEnBadge() {
    $("#enBadge").textContent = $("#en-enabled").checked ? "" : "(yok)";
    $("#lang-en-fields").classList.toggle("muted", !$("#en-enabled").checked);
  }

  function updateSlug() {
    const current = state.current;
    if (!current) return;
    if (!current.isNew) {
      $("#slugText").textContent = current.slug;
      $("#slugText").hidden = false;
      $("#f-slug").hidden = true;
      $("#slugEdit").hidden = true;
      return;
    }
    if (!state.slugTouched) {
      const base = slugify($("#f-title").value);
      let slug = base;
      let n = 2;
      while (slug && state.recipes.some((r) => r.slug === slug)) slug = `${base}-${n++}`;
      $("#f-slug").value = slug;
    }
    $("#slugText").textContent = $("#f-slug").value || "…";
    $("#slugText").hidden = state.slugTouched;
    $("#f-slug").hidden = !state.slugTouched;
    $("#slugEdit").hidden = state.slugTouched;
  }

  function fillForm(recipe) {
    const shared = recipe.shared;
    $("#f-title").value = (recipe.tr && recipe.tr.title) || (recipe.en && recipe.en.title) || "";
    $("#f-category").value = shared.category || state.meta.categories[0].key;
    $("#f-difficulty").value = shared.difficulty || "easy";
    $("#f-date").value = shared.date || state.meta.today;
    for (const key of ["prep", "cook", "rest", "serves"]) $(`#f-${key}`).value = shared[key] || "";
    $("#f-veg").checked = shared.tags.includes("vegetarian");
    $("#f-vegan").checked = shared.tags.includes("vegan");
    $("#f-draft").checked = !!shared.draft;
    for (const lang of ["tr", "en"]) {
      for (const spec of FIELDS[lang]) setValue(`${lang}-${spec.key}`, recipe[lang] ? recipe[lang][spec.key] : "");
    }
    $("#en-enabled").checked = !!recipe.en;
    $("#en-title").placeholder = $("#f-title").value;
    showPhoto(recipe.photo);
    updateSlug();
    updateCounts();
    updateEnBadge();
  }

  function collect() {
    const tags = [];
    if ($("#f-veg").checked) tags.push("vegetarian");
    if ($("#f-vegan").checked) tags.push("vegan");
    const shared = {
      category: $("#f-category").value, difficulty: $("#f-difficulty").value, date: $("#f-date").value,
      prep: $("#f-prep").value, cook: $("#f-cook").value, rest: $("#f-rest").value, serves: $("#f-serves").value,
      tags, draft: $("#f-draft").checked, image: (state.current && state.current.shared.image) || "",
    };
    const tr = { title: $("#f-title").value };
    const en = {};
    for (const spec of FIELDS.tr) tr[spec.key] = getValue(`tr-${spec.key}`);
    for (const spec of FIELDS.en) en[spec.key] = getValue(`en-${spec.key}`);
    return { shared, tr, en, en_enabled: $("#en-enabled").checked };
  }

  function markDirty() {
    if (!state.current) return;
    state.dirty = true;
    $("#saveState").textContent = "Kaydedilmemiş değişiklikler var";
    $("#saveState").classList.add("dirty");
  }

  function markClean() {
    state.dirty = false;
    $("#saveState").textContent = "";
    $("#saveState").classList.remove("dirty");
  }

  function showMessages(warnings = [], errors = []) {
    const list = $("#messages");
    list.innerHTML = "";
    for (const [text, cls] of [...errors.map((t) => [t, "error"]), ...warnings.map((t) => [t, ""])]) {
      const item = document.createElement("li");
      item.className = cls;
      item.textContent = text.replace(/^recipes\/[^:]+:\s*/, "");
      list.append(item);
    }
  }

  function confirmDiscard() {
    return !state.dirty || confirm("Kaydedilmemiş değişiklikler var. Bunları bırakıp devam edilsin mi?");
  }

  // ── liste ────────────────────────────────────────────────────────────────────
  async function refreshList() {
    const data = await api("/api/recipes");
    state.recipes = data.recipes;
    renderList();
  }

  function renderList() {
    const query = fold($("#search").value.trim());
    const list = $("#recipeList");
    list.innerHTML = "";
    for (const recipe of state.recipes) {
      if (query && !fold(`${recipe.title} ${recipe.subtitle || ""} ${recipe.slug}`).includes(query)) continue;
      const category = state.meta.categories.find((c) => c.key === recipe.category);
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.style.setProperty("--c", COLORS[category && category.color] || "#D8C9B6");
      if (state.current && !state.current.isNew && state.current.slug === recipe.slug) button.classList.add("on");
      button.innerHTML = '<span class="dot"></span><span class="name"></span><span class="sub"></span>';
      button.querySelector(".name").textContent = recipe.title;
      const sub = button.querySelector(".sub");
      const add = (text, cls) => {
        const span = document.createElement("span");
        if (cls !== undefined) span.className = `badge ${cls}`;
        span.textContent = text;
        sub.append(span);
      };
      if (category) add(category.name);
      if (recipe.error) add("Dosyada hata", "change");
      if (recipe.draft) add("Taslak", "draft");
      if (recipe.has_tr && !recipe.has_en) add("EN yok", "");
      if (recipe.change) add(recipe.change === "yeni" ? "Yayınlanmadı" : "Değişti", "change");
      button.addEventListener("click", () => openRecipe(recipe.slug));
      item.append(button);
      list.append(item);
    }
    if (!list.children.length) {
      list.innerHTML = '<li class="sidebar-note">Tarif bulunamadı.</li>';
    }
  }

  // ── tarif aç / yeni / kaydet / sil ──────────────────────────────────────────
  function showForm() {
    $("#emptyState").hidden = true;
    $("#form").hidden = false;
    $("#deleteBtn").textContent = state.current.isNew ? "Vazgeç" : "Tarifi sil";
  }

  function showEmpty() {
    state.current = null;
    $("#form").hidden = true;
    $("#emptyState").hidden = false;
    history.replaceState(null, "", location.pathname);
    setPreview();
    renderList();
  }

  async function openRecipe(slug) {
    if (!confirmDiscard()) return;
    try {
      const recipe = await api(`/api/recipes/${encodeURIComponent(slug)}`);
      state.current = { ...recipe, isNew: false };
      state.pendingPhoto = null;
      showForm();
      fillForm(recipe);
      markClean();
      showMessages();
      selectTab("tr");
      setPreview();
      renderList();
      history.replaceState(null, "", `#${slug}`);
      $(".editor").scrollTop = 0;
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function newRecipe() {
    if (!confirmDiscard()) return;
    state.current = {
      isNew: true, slug: "", photo: null, paths: {}, tr: null, en: null,
      shared: { category: state.meta.categories[0].key, difficulty: "easy", date: state.meta.today, tags: [],
                draft: false, image: "", prep: "", cook: "", rest: "", serves: 4 },
    };
    state.pendingPhoto = null;
    state.slugTouched = false;
    showForm();
    fillForm(state.current);
    markClean();
    showMessages();
    selectTab("tr");
    setPreview();
    renderList();
    history.replaceState(null, "", location.pathname);
    $(".editor").scrollTop = 0;
    $("#f-title").focus();
  }

  const photoHeaders = (file) => ({
    "X-Filename": encodeURIComponent(file.name || "foto.jpg"),
    "Content-Type": file.type || "application/octet-stream",
  });

  async function save(event) {
    if (event) event.preventDefault();
    const current = state.current;
    if (!current) return;
    const data = collect();
    if (!data.tr.title.trim()) {
      toast("Tarifin adını yazın.", "error");
      $("#f-title").focus();
      return;
    }
    const slug = current.isNew ? $("#f-slug").value.trim() : current.slug;
    if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(slug)) {
      toast("Adres yalnız küçük harf, rakam ve tire içerebilir (ör. etli-nohut).", "error");
      return;
    }
    busy(true);
    $("#saveState").textContent = "Kaydediliyor…";
    try {
      let result = await api(`/api/recipes/${slug}`, { method: "PUT", json: { ...data, is_new: current.isNew } });
      if (state.pendingPhoto) {
        const file = state.pendingPhoto;
        state.pendingPhoto = null;
        result = await api(`/api/recipes/${slug}/photo`, { method: "POST", body: file, headers: photoHeaders(file) });
      }
      state.current = { ...result.recipe, isNew: false };
      state.slugTouched = false;
      showForm();
      fillForm(state.current);
      markClean();
      showMessages(result.warnings, result.errors);
      history.replaceState(null, "", `#${slug}`);
      await refreshList();
      setPreview();
      refreshGit();
      if (result.errors.length) toast("Kaydedildi, ama tarifte düzeltilmesi gereken bir şey var (aşağıda).", "error");
      else toast("Kaydedildi ✓ Sağda sitedeki hâlini görebilirsiniz.");
    } catch (error) {
      $("#saveState").textContent = state.dirty ? "Kaydedilmemiş değişiklikler var" : "";
      toast(error.message, "error");
    } finally {
      busy(false);
    }
  }

  async function deleteRecipe() {
    const current = state.current;
    if (!current) return;
    if (current.isNew) {
      if (!confirmDiscard()) return;
      markClean();
      showEmpty();
      return;
    }
    const title = $("#f-title").value || current.slug;
    if (!confirm(`“${title}” silinsin mi?\n\nTarif klasörü “silinenler” klasörüne taşınır. Siteden kalkması için ardından Yayınla’ya basın.`)) return;
    try {
      await api(`/api/recipes/${current.slug}`, { method: "DELETE" });
      markClean();
      showEmpty();
      await refreshList();
      await refreshGit();
      const published = state.git && state.git.changes.some((c) => c.slug === current.slug);
      toast(published ? "Silindi. Siteden kalkması için Yayınla’ya basın." : "Silindi.");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  // ── fotoğraf ─────────────────────────────────────────────────────────────────
  function showPhoto(url, name) {
    const img = $("#photoImg");
    const empty = $("#photoEmpty");
    const title = empty.querySelector("strong");
    if (url) {
      img.onerror = () => {
        img.hidden = true;
        empty.hidden = false;
        title.textContent = name ? `Seçildi: ${name}` : "Fotoğraf";
      };
      img.src = url;
      img.hidden = false;
      empty.hidden = true;
      $("#photoDrop").classList.add("has-photo");
      $("#photoActions").hidden = false;
    } else {
      img.hidden = true;
      img.removeAttribute("src");
      empty.hidden = false;
      title.textContent = "Fotoğrafı buraya sürükleyin";
      $("#photoDrop").classList.remove("has-photo");
      $("#photoActions").hidden = true;
    }
  }

  async function handlePhoto(file) {
    if (!file || !state.current) return;
    if (state.current.isNew) {
      state.pendingPhoto = file;
      showPhoto(URL.createObjectURL(file), file.name);
      markDirty();
      toast("Fotoğraf, tarifi kaydettiğinizde eklenecek.");
      return;
    }
    busy(true);
    $("#saveState").textContent = "Fotoğraf işleniyor…";
    try {
      const result = await api(`/api/recipes/${state.current.slug}/photo`,
                               { method: "POST", body: file, headers: photoHeaders(file) });
      state.current.photo = result.recipe.photo;
      state.current.shared.image = result.recipe.shared.image;
      showPhoto(result.recipe.photo);
      showMessages(result.warnings, result.errors);
      setPreview();
      refreshGit();
      refreshList();
      toast("Fotoğraf eklendi ✓ Konum bilgisi silindi.");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      busy(false);
      $("#saveState").textContent = state.dirty ? "Kaydedilmemiş değişiklikler var" : "";
    }
  }

  async function removePhoto() {
    if (!state.current) return;
    if (state.current.isNew) {
      state.pendingPhoto = null;
      showPhoto(null);
      return;
    }
    if (!confirm("Fotoğraf kaldırılsın mı? (silinenler klasörüne taşınır)")) return;
    try {
      const result = await api(`/api/recipes/${state.current.slug}/photo`, { method: "DELETE" });
      state.current.photo = null;
      state.current.shared.image = result.recipe.shared.image;
      showPhoto(null);
      setPreview();
      refreshGit();
      refreshList();
      toast("Fotoğraf kaldırıldı.");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  // ── önizleme ve sekmeler ─────────────────────────────────────────────────────
  function setPreview() {
    const current = state.current;
    const lang = state.previewLang;
    const path = current && !current.isNew && current.paths ? current.paths[lang] : null;
    const available = path && current[lang];
    const frame = $("#preview");
    const empty = $("#previewEmpty");
    if (available) {
      frame.src = `${path}?t=${Date.now()}`;
      $("#previewOpen").href = path;
      empty.hidden = true;
    } else {
      frame.src = "about:blank";
      $("#previewOpen").href = lang === "en" ? "/" : "/tr/";
      empty.hidden = false;
      empty.textContent = current && !current.isNew && lang === "en"
        ? "Bu tarifin İngilizce sürümü henüz yok."
        : "Kaydettiğinizde tarif burada sitedeki hâliyle görünür.";
    }
  }

  function selectPreviewLang(lang) {
    state.previewLang = lang;
    $$(".seg button").forEach((b) => b.classList.toggle("on", b.dataset.preview === lang));
    setPreview();
  }

  function selectTab(lang) {
    $$(".tab").forEach((tab) => {
      const on = tab.dataset.tab === lang;
      tab.classList.toggle("on", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    $("#lang-tr").hidden = lang !== "tr";
    $("#lang-en").hidden = lang !== "en";
    if (state.previewLang !== lang) selectPreviewLang(lang);
  }

  // ── çeviri (Claude) ──────────────────────────────────────────────────────────
  async function copyForClaude() {
    const data = collect();
    if (!data.tr.title.trim() || !(data.tr.ingredients.trim() || data.tr.method.trim())) {
      toast("Önce Türkçe tarifi yazın.", "error");
      return;
    }
    try {
      const result = await api("/api/export", { method: "POST", json: { lang: "tr", shared: data.shared, fields: data.tr } });
      await navigator.clipboard.writeText(`${CLAUDE_PROMPT}\n\n${result.markdown}`);
      toast("Kopyalandı. Claude’a yapıştırın; yanıtı “Çeviriyi yapıştır” ile ekleyin.");
    } catch (error) {
      toast(error.message || "Kopyalanamadı.", "error");
    }
  }

  async function applyTranslation() {
    const text = $("#pasteText").value.trim();
    if (!text) return;
    try {
      const result = await api("/api/parse", { method: "POST", json: { markdown: text } });
      for (const spec of FIELDS.en) {
        if (result.fields[spec.key]) setValue(`en-${spec.key}`, result.fields[spec.key]);
      }
      if (!getValue("en-title").trim()) setValue("en-title", $("#f-title").value);
      $("#en-enabled").checked = true;
      markDirty();
      updateCounts();
      updateEnBadge();
      selectTab("en");
      toast("Çeviri forma eklendi. Gözden geçirip Kaydet’e basın.");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  // ── yayınlama ────────────────────────────────────────────────────────────────
  async function refreshGit() {
    try {
      state.git = await api("/api/git");
      const count = state.git.changes.length;
      const status = $("#gitStatus");
      if (count) status.textContent = `${count} tarif yayınlanmayı bekliyor`;
      else if (state.git.ahead) status.textContent = "Gönderilmeyi bekleyen kayıt var";
      else status.textContent = "Her şey yayında ✓";
      status.classList.toggle("pending", hasPending());
      $("#publishBtn").disabled = !hasPending();
    } catch (error) {
      $("#gitStatus").textContent = "";
    }
  }

  async function openPublish() {
    if (state.dirty && !confirm("Kaydedilmemiş değişiklikler yayına girmez. Önce Kaydet’e basmak ister misiniz?\n\nTamam: kaydetmeden devam et · İptal: geri dön")) return;
    await refreshGit();
    if (!hasPending()) {
      toast("Yayınlanacak değişiklik yok.");
      return;
    }
    const titles = Object.fromEntries(state.recipes.map((r) => [r.slug, r.title]));
    const list = $("#publishList");
    list.innerHTML = "";
    for (const change of state.git.changes) {
      const item = document.createElement("li");
      item.textContent = `${titles[change.slug] || change.slug} — ${change.kind}`;
      list.append(item);
    }
    if (!state.git.changes.length) list.innerHTML = "<li>Daha önce kaydedilip gönderilmemiş değişiklikler</li>";
    $("#publishMessage").value = "";
    $("#publishDialog").showModal();
  }

  async function publish() {
    busy(true);
    toast("GitHub’a gönderiliyor…");
    try {
      await api("/api/publish", { method: "POST", json: { message: $("#publishMessage").value } });
      toast("Gönderildi ✓ Site 1-2 dakika içinde güncellenir.");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      busy(false);
      await refreshGit();
      refreshList();
    }
  }

  // ── başlat ───────────────────────────────────────────────────────────────────
  function bind() {
    $("#newBtn").addEventListener("click", newRecipe);
    $("#search").addEventListener("input", renderList);
    $("#form").addEventListener("submit", save);
    $("#form").addEventListener("input", markDirty);
    $("#form").addEventListener("change", markDirty);
    $("#f-title").addEventListener("input", () => {
      updateSlug();
      $("#en-title").placeholder = $("#f-title").value;
    });
    $("#slugEdit").addEventListener("click", () => {
      state.slugTouched = true;
      updateSlug();
      $("#f-slug").focus();
    });
    $("#f-slug").addEventListener("input", () => {
      $("#f-slug").value = $("#f-slug").value.toLowerCase().replace(/[^a-z0-9-]/g, "");
    });
    $("#deleteBtn").addEventListener("click", deleteRecipe);
    $("#en-enabled").addEventListener("change", updateEnBadge);
    $$(".tab").forEach((tab) => tab.addEventListener("click", () => selectTab(tab.dataset.tab)));
    $$(".seg button").forEach((b) => b.addEventListener("click", () => selectPreviewLang(b.dataset.preview)));
    $("#togglePreview").addEventListener("click", () => {
      const hidden = $("#layout").classList.toggle("no-preview");
      $("#togglePreview").textContent = hidden ? "Önizlemeyi göster" : "Önizlemeyi gizle";
    });

    const drop = $("#photoDrop");
    const input = $("#photoInput");
    drop.addEventListener("click", (event) => {
      if (!drop.classList.contains("has-photo") || event.target.id === "photoPick") input.click();
    });
    drop.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); input.click(); }
    });
    $("#photoChange").addEventListener("click", () => input.click());
    $("#photoRemove").addEventListener("click", removePhoto);
    input.addEventListener("change", () => {
      handlePhoto(input.files[0]);
      input.value = "";
    });
    drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("drag"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
    drop.addEventListener("drop", (event) => {
      event.preventDefault();
      drop.classList.remove("drag");
      handlePhoto(event.dataTransfer.files[0]);
    });
    // Sayfanın başka yerine bırakılan dosya tarayıcıda açılmasın
    window.addEventListener("dragover", (event) => event.preventDefault());
    window.addEventListener("drop", (event) => event.preventDefault());

    $("#copyClaude").addEventListener("click", copyForClaude);
    $("#pasteOpen").addEventListener("click", () => {
      $("#pasteText").value = "";
      $("#pasteDialog").showModal();
    });
    $("#pasteDialog").addEventListener("close", () => {
      if ($("#pasteDialog").returnValue === "ok") applyTranslation();
    });
    $("#publishBtn").addEventListener("click", openPublish);
    $("#publishDialog").addEventListener("close", () => {
      if ($("#publishDialog").returnValue === "ok") publish();
    });

    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        if (state.current) save();
      }
    });
    window.addEventListener("beforeunload", (event) => {
      if (state.dirty) { event.preventDefault(); event.returnValue = ""; }
    });
    window.addEventListener("focus", refreshGit);
    window.addEventListener("hashchange", () => {
      const wanted = decodeURIComponent(location.hash.replace(/^#/, ""));
      const open = state.current && !state.current.isNew ? state.current.slug : null;
      if (wanted && wanted !== open && state.recipes.some((r) => r.slug === wanted)) openRecipe(wanted);
    });
  }

  async function init() {
    buildLangFields();
    bind();
    try {
      state.meta = await api("/api/meta");
    } catch (error) {
      toast(error.message, "error");
      return;
    }
    const select = $("#f-category");
    for (const category of state.meta.categories) {
      const option = document.createElement("option");
      option.value = category.key;
      option.textContent = category.name;
      select.append(option);
    }
    await refreshList();
    refreshGit();
    const wanted = decodeURIComponent(location.hash.replace(/^#/, ""));
    if (wanted && state.recipes.some((r) => r.slug === wanted)) openRecipe(wanted);
  }

  init();
})();
