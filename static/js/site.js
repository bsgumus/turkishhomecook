/* Turkish Home Cook — küçük etkileşimler (kütüphane yok) */
(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function toast(text) {
    var box = $(".toast");
    if (!box) return;
    box.textContent = text;
    box.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { box.hidden = true; }, 2200);
  }

  // Tarif adımları: biten adıma dokununca soluklaşır
  $$(".step").forEach(function (step) {
    step.addEventListener("click", function (event) {
      if (event.target.closest("a")) return;
      step.classList.toggle("done");
    });
  });

  // Yazdır
  var printButton = $("[data-print]");
  if (printButton) printButton.addEventListener("click", function () { window.print(); });

  // Ekran açık kalsın (Screen Wake Lock)
  var wakeButton = $("[data-wake]");
  if (wakeButton && "wakeLock" in navigator) {
    var lock = null;
    var wanted = false;
    var setState = function (on) { wakeButton.setAttribute("aria-pressed", on ? "true" : "false"); };
    var request = function () {
      return navigator.wakeLock.request("screen").then(function (sentinel) {
        lock = sentinel;
        setState(true);
        lock.addEventListener("release", function () { if (!wanted) setState(false); });
      }).catch(function () {
        // Bazı tarayıcılar (uygulama içi tarayıcılar vb.) izin vermez: okura söyle
        if (wanted && wakeButton.dataset.denied) toast(wakeButton.dataset.denied);
        wanted = false;
        setState(false);
      });
    };
    wakeButton.hidden = false;
    wakeButton.addEventListener("click", function () {
      wanted = !wanted;
      if (wanted) { request(); }
      else { if (lock) lock.release(); lock = null; setState(false); }
    });
    document.addEventListener("visibilitychange", function () {
      if (wanted && document.visibilityState === "visible") request();
    });
  }

  // Paylaş: telefonda paylaşım menüsü, bilgisayarda bağlantıyı kopyala
  var shareButton = $("[data-share]");
  if (shareButton) {
    shareButton.addEventListener("click", function () {
      var data = { title: document.title, url: location.href };
      if (navigator.share) { navigator.share(data).catch(function () {}); return; }
      if (navigator.clipboard) {
        navigator.clipboard.writeText(location.href).then(function () { toast(shareButton.dataset.copied); });
      }
    });
  }

  // Tarif arama (tüm tarifler sayfası)
  var input = $("[data-filter]");
  if (input) {
    var items = $$("[data-search]");
    var empty = $("[data-empty]");
    var fold = function (text) {
      return text.toLocaleLowerCase("tr").replace(/ı/g, "i").normalize("NFKD").replace(/[̀-ͯ]/g, "");
    };
    var run = function () {
      var terms = fold(input.value.trim()).split(/\s+/).filter(Boolean);
      var shown = 0;
      items.forEach(function (item) {
        var ok = terms.every(function (term) { return item.dataset.search.indexOf(term) !== -1; });
        item.hidden = !ok;
        if (ok) shown += 1;
      });
      if (empty) empty.hidden = shown > 0;
      var url = new URL(location.href);
      if (input.value.trim()) url.searchParams.set("q", input.value.trim()); else url.searchParams.delete("q");
      history.replaceState(null, "", url.pathname + url.search + url.hash);
    };
    var query = new URLSearchParams(location.search).get("q");
    if (query) input.value = query;
    input.addEventListener("input", run);
    input.form.addEventListener("submit", function (event) { event.preventDefault(); run(); input.blur(); });
    if (query) run();
    if (location.hash === "#ara") input.focus();
  }
})();
