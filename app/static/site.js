(function () {
  "use strict";

  // (1) Liste: yıl çipleri, sayfa numaraları ve arama etiketinin "kaldır" bağlantısı sayfayı
  // yeniden yüklemeden çalışır; yıl şeridi, sayım ve tablo yerinde değişir, kaydırma yeri korunur.
  var sonuclar = document.getElementById("sonuclar");
  if (sonuclar && window.fetch && window.DOMParser) {
    var serit = document.getElementById("yillar");
    var listeUst = document.getElementById("liste-ust");
    var denetleyici = null;

    // gecmis: "push" (tıklama) ya da null (geri/ileri; adres zaten değişmiş).
    var yukle = function (adres, gecmis, sonra) {
      if (denetleyici) denetleyici.abort();  // eski yanıt yenisinin üstüne yazmasın
      denetleyici = window.AbortController ? new AbortController() : null;
      sonuclar.classList.add("yukleniyor");
      var kaydirma = serit ? serit.scrollLeft : 0;
      fetch(adres, { signal: denetleyici && denetleyici.signal })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (html) {
          var yeni = new DOMParser().parseFromString(html, "text/html");
          ["yillar", "yil-ipucu", "sayim", "sonuclar"].forEach(function (id) {
            var kaynak = yeni.getElementById(id), hedef = document.getElementById(id);
            if (kaynak && hedef) hedef.innerHTML = kaynak.innerHTML;
          });
          if (gecmis === "push") history.pushState(null, "", adres);
          if (serit) { serit.style.scrollBehavior = "auto"; serit.scrollLeft = kaydirma; serit.style.scrollBehavior = ""; }
          sonuclar.classList.remove("yukleniyor");
          document.dispatchEvent(new CustomEvent("liste-yenilendi"));
          if (sonra) sonra();
        })
        .catch(function (e) {
          if (e.name === "AbortError") return;
          window.location.href = adres;  // bir şey ters giderse klasik sayfa yüklemesi
        });
    };

    var yerinde = function (e) {
      return !(e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey);
    };
    document.addEventListener("click", function (e) {
      var a = e.target.closest("#yillar a, #sonuclar .pager a, #sayim a.arama-cip");
      if (!a || !yerinde(e)) return;
      e.preventDefault();
      var sayfaDegisti = !!a.closest(".pager");
      if (a.classList.contains("on") && a.closest("#yillar")) return;
      if (a.closest("#yillar")) {
        serit.querySelectorAll(".yil-cip.on").forEach(function (c) { c.classList.remove("on"); c.removeAttribute("aria-current"); });
        a.classList.add("on");
      }
      yukle(a.getAttribute("href"), "push", function () {
        if (sayfaDegisti) {
          var hedef = listeUst || sonuclar;
          if (hedef.getBoundingClientRect().top < 0) hedef.scrollIntoView({ behavior: "smooth", block: "start" });
        } else {
          var secili = serit && serit.querySelector(".yil-cip.on");
          if (secili) secili.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "nearest" });
        }
      });
    });
    window.addEventListener("popstate", function () {
      yukle(location.pathname + location.search, null);
    });
  }

  // (1b) Yıl şeridi: seçili yıl görünür alana gelir; taşma varsa oklar ve kenar solması gösterilir.
  var cerceve = document.querySelector(".yil-cerceve");
  var yilSerit = document.getElementById("yillar");
  if (cerceve && yilSerit) {
    var okSol = cerceve.querySelector(".yil-ok-sol"), okSag = cerceve.querySelector(".yil-ok-sag");
    var okGuncelle = function () {
      var sol = yilSerit.scrollLeft > 4;
      var sag = yilSerit.scrollLeft + yilSerit.clientWidth < yilSerit.scrollWidth - 4;
      okSol.classList.toggle("gorunur", sol);
      okSag.classList.toggle("gorunur", sag);
    };
    var seciliyiOrtala = function () {
      var secili = yilSerit.querySelector(".yil-cip.on");
      if (!secili) return;
      var s = yilSerit.getBoundingClientRect(), c = secili.getBoundingClientRect();
      yilSerit.style.scrollBehavior = "auto";
      yilSerit.scrollLeft += (c.left - s.left) - (s.width - c.width) / 2;
      yilSerit.style.scrollBehavior = "";
    };
    okSol.addEventListener("click", function () { yilSerit.scrollBy({ left: -yilSerit.clientWidth * 0.7 }); });
    okSag.addEventListener("click", function () { yilSerit.scrollBy({ left: yilSerit.clientWidth * 0.7 }); });
    yilSerit.addEventListener("scroll", okGuncelle, { passive: true });
    window.addEventListener("resize", okGuncelle);
    document.addEventListener("liste-yenilendi", okGuncelle);
    seciliyiOrtala();
    okGuncelle();
  }

  // (2) Modal
  var modal = document.getElementById("modal");
  if (!modal) return;

  function metin(parent, etiket, ad, deger) {
    var e = document.createElement(etiket);
    e.textContent = deger;
    if (ad) e.className = ad;
    parent.appendChild(e);
    return e;
  }

  function tarihMetni(k) {
    if (k.tarih_hassasiyeti === "tam" && k.sehadet_tarihi) {
      var p = k.sehadet_tarihi.split("-");
      return p[2] + "." + p[1] + "." + p[0];
    }
    if (k.tarih_hassasiyeti === "yil" && k.sehadet_yili) return String(k.sehadet_yili);
    return "";
  }

  var AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
  function uzunTarih(k) {
    if (k.tarih_hassasiyeti === "tam" && k.sehadet_tarihi) {
      var p = k.sehadet_tarihi.split("-");
      return parseInt(p[2], 10) + " " + AYLAR[parseInt(p[1], 10) - 1] + " " + p[0];
    }
    return tarihMetni(k);
  }

  var IKON = {
    takvim: '<rect x="4" y="5" width="16" height="15" rx="2.5"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    konum: '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11Z"/><circle cx="12" cy="10" r="2.3"/>',
    ev: '<path d="M4 11 12 4l8 7"/><path d="M6 10v10h12V10"/>',
    kisi: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c1-3.5 3.8-5 7-5s6 1.5 7 5"/>',
    yildiz: '<path d="m12 4 2.3 4.8 5.2.7-3.8 3.6.9 5.2L12 15.8 7.4 18.3l.9-5.2-3.8-3.6 5.2-.7Z"/>',
    rozet: '<path d="M12 3 5 6v5.5c0 4.3 3 7.9 7 9.5 4-1.6 7-5.2 7-9.5V6Z"/><path d="m9.2 12 2 2 3.8-4"/>',
    kurum: '<path d="M4 20h16M5 20V10l7-5 7 5v10M9 20v-5h6v5"/>'
  };

  var mFoto = document.getElementById("m-foto");
  var mPortre = document.getElementById("m-portre");

  function doldur(k) {
    document.getElementById("m-ad").textContent = k.gorunen_ad;
    var fark = document.getElementById("m-fark");
    var yil = k.sehadet_yili;
    if (yil) {
      var f = new Date().getFullYear() - yil;
      fark.textContent = f <= 0 ? "Bu yıl" : f + " yıl önce";
    } else fark.textContent = "";

    // bilgi kutucukları ikişerli: tarih + yer, görev + kurum, memleket + baba adı, dönem
    var dl = document.getElementById("m-dl");
    dl.textContent = "";
    [["takvim", "Şehadet tarihi", uzunTarih(k)], ["konum", "Şehadet yeri", k.sehadet_yeri],
     ["rozet", "Görev", k.gorev], ["kurum", "Kurum", k.kurum],
     ["ev", "Memleket", k.memleket], ["kisi", "Baba adı", k.baba_adi], ["yildiz", "Dönem", k.donem]]
      .forEach(function (s) {
        if (!s[2]) return;
        var kutu = document.createElement("div");
        kutu.className = "m-kutu";
        var ikon = document.createElement("span");
        ikon.className = "m-kutu-ikon";
        ikon.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + IKON[s[0]] + "</svg>";
        var govde = document.createElement("div");
        metin(govde, "dt", "", s[1]);
        metin(govde, "dd", "", s[2]);
        kutu.appendChild(ikon); kutu.appendChild(govde);
        dl.appendChild(kutu);
      });
    dl.hidden = !dl.children.length;

    mFoto.hidden = true;
    mFoto.removeAttribute("src");
    mPortre.classList.add("yok");
    if (k.fotograf_url && /^https?:\/\//i.test(k.fotograf_url)) {
      mFoto.alt = k.gorunen_ad;
      mFoto.src = k.fotograf_url;  // yüklenince görünür; hata verirse ay yıldız kalır
    }
    var olay = document.getElementById("m-olay");
    olay.querySelector("p").textContent = k.sehadet_olayi || "";
    olay.hidden = !k.sehadet_olayi;
    var kaynak = document.getElementById("m-kaynak");
    kaynak.textContent = "";
    if (k.kaynaklar && k.kaynaklar.length) {
      kaynak.appendChild(document.createTextNode("Kaynak: "));
      k.kaynaklar.forEach(function (ks, i) {
        if (i) kaynak.appendChild(document.createTextNode(", "));
        if (ks.url && /^https?:\/\//i.test(ks.url)) {
          var a = metin(kaynak, "a", "", ks.kaynak_adi);
          a.href = ks.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        } else {
          kaynak.appendChild(document.createTextNode(ks.kaynak_adi));
        }
      });
    }
    document.getElementById("m-link").href = k.url;
  }

  mFoto.addEventListener("load", function () {
    if (!mFoto.getAttribute("src")) return;
    mFoto.hidden = false;
    mPortre.classList.remove("yok");
  });
  mFoto.addEventListener("error", function () { mFoto.hidden = true; mPortre.classList.add("yok"); });

  var oncekiOdak = null, istekNo = 0;
  var kapatDugme = modal.querySelector(".x");
  function acikMi() { return !modal.hidden; }
  function ac(id, tetik) {
    var no = ++istekNo;
    fetch("/api/sehitler/" + encodeURIComponent(id))
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (k) {
        if (no !== istekNo) return;  // arada başka bir kayıt istendi
        doldur(k);
        if (!acikMi()) oncekiOdak = tetik || document.activeElement;
        modal.hidden = false;
        modal.querySelector(".modal").scrollTop = 0;
        document.documentElement.classList.add("modal-acik");
        kapatDugme.focus({ preventScroll: true });
      })
      .catch(function () { window.location.href = "/sehit/x-" + encodeURIComponent(id); });
  }
  function kapat() {
    if (!acikMi()) return;
    modal.hidden = true;
    document.documentElement.classList.remove("modal-acik");
    if (oncekiOdak && document.contains(oncekiOdak)) oncekiOdak.focus({ preventScroll: true });
  }


  // olay yetkilendirme: yerinde yenilenen satırlar da modal açar. Satırdaki isim bağlantısı
  // (klavye ve yeni sekme için) düz tıklamada sayfaya gitmez, modalı açar.
  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("tr[data-id], .tcard[data-id]");
    if (!el) return;
    var baglanti = e.target.closest("a[href]");
    if (baglanti && (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)) return;
    if (baglanti) e.preventDefault();
    ac(el.getAttribute("data-id"), el.matches("a[href]") ? el : el.querySelector("a[href]"));
  });
  modal.addEventListener("click", function (e) { if (e.target === modal) kapat(); });
  modal.querySelector(".x").addEventListener("click", kapat);
  document.addEventListener("keydown", function (e) {
    if (!acikMi()) return;
    if (e.key === "Escape") { kapat(); return; }
    if (e.key !== "Tab") return;
    // odak pencerenin içinde döner
    var odaklar = [].filter.call(modal.querySelectorAll("a[href], button"), function (el) { return el.offsetParent !== null; });
    if (!odaklar.length) return;
    var ilk = odaklar[0], son = odaklar[odaklar.length - 1];
    if (e.shiftKey && document.activeElement === ilk) { e.preventDefault(); son.focus(); }
    else if (!e.shiftKey && document.activeElement === son) { e.preventDefault(); ilk.focus(); }
    else if (!modal.contains(document.activeElement)) { e.preventDefault(); ilk.focus(); }
  });
})();
