(function () {
  "use strict";

  // (1) Mobil menü: hamburger düğmesi navbarı açar/kapatır.
  var dugme = document.querySelector(".menu-dugme");
  var menu = document.getElementById("ana-menu");
  if (dugme && menu) {
    var ayarla = function (acik) {
      menu.classList.toggle("acik", acik);
      dugme.setAttribute("aria-expanded", acik ? "true" : "false");
    };
    dugme.addEventListener("click", function (e) {
      e.stopPropagation();
      ayarla(!menu.classList.contains("acik"));
    });
    menu.addEventListener("click", function (e) { if (e.target.closest("a")) ayarla(false); });
    document.addEventListener("click", function (e) {
      if (menu.classList.contains("acik") && !menu.contains(e.target)) ayarla(false);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && menu.classList.contains("acik")) { ayarla(false); dugme.focus(); }
    });
    window.addEventListener("resize", function () { if (window.innerWidth > 700) ayarla(false); });
  }

  // (2) Kaydırma çubuğu: kaydırma sürerken görünür, durduktan kısa süre sonra kaybolur.
  var kok = document.documentElement;
  var SURE = 900;
  var zamanlayicilar = new WeakMap();
  document.addEventListener("scroll", function (e) {
    var el = e.target === document ? kok : e.target;
    if (!el.classList) return;
    el.classList.add("kaydiriyor");
    clearTimeout(zamanlayicilar.get(el));
    zamanlayicilar.set(el, setTimeout(function () { el.classList.remove("kaydiriyor"); }, SURE));
  }, { capture: true, passive: true });

  // İmleç sayfanın sağ kenarına (çubuğun üstüne) gelince de göster, tutup sürüklenebilsin.
  var kenarda = false;
  document.addEventListener("mousemove", function (e) {
    var simdi = kok.clientWidth - e.clientX < 18 || e.clientX >= kok.clientWidth;
    if (simdi !== kenarda) { kenarda = simdi; kok.classList.toggle("kenarda", simdi); }
  }, { passive: true });
  document.addEventListener("mouseleave", function () {
    if (kenarda) { kenarda = false; kok.classList.remove("kenarda"); }
  });
})();
