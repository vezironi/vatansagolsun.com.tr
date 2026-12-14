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
    window.addEventListener("resize", function () { if (window.innerWidth > 960) ayarla(false); });
  }

  // (1b) Komut paleti (cmdk tarzı). Navbardaki arama kutusu, Ctrl/⌘+K ya da "/" ile açılır.
  // Boşken sayfalar arasında hızlı geçiş sunar; yazınca tüm yıllarda şehit arar (/api/sehitler)
  // ve eşleşen sayfaları da listeler. Sonuçlar paletin içinde gösterilir, sayfa kaydırılmaz.
  var tetik = document.querySelector(".ara-tetik");
  var komut = document.getElementById("komut");
  if (tetik && komut) {
    var girdi = komut.querySelector("input");
    var liste = document.getElementById("komut-liste");
    var durum = komut.querySelector(".komut-durum");
    var ADET = 8, GECIKME = 200, EN_AZ = 2;
    var bekleme = null, istek = null, etkin = -1, oncekiOdak = null;

    var kisaYol = tetik.querySelector(".ara-tetik-kisa");
    if (kisaYol && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) kisaYol.textContent = "⌘K";

    var IKON = {
      ev: '<path d="M4 11 12 4l8 7"/><path d="M6 10v10h12V10"/>',
      takvim: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
      banner: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h10M7 14h6"/>',
      webhook: '<circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><circle cx="12" cy="6" r="2.5"/><path d="M8.5 17h7M10.8 8.2l-3.6 6.6M13.2 8.2l3.6 6.6"/>',
      bilgi: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/>',
      bayrak: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
      kod: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4"/>',
      kisi: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c1-3.5 3.8-5 7-5s6 1.5 7 5"/>',
      liste: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>'
    };
    var SAYFALAR = [
      { ad: "Ana Sayfa", url: "/", ikon: "ev", anahtar: "giris bugun liste" },
      { ad: "Yıl Dönümleri", url: "/yil-donumleri", ikon: "takvim", anahtar: "tarih gun anma" },
      { ad: "Bannerlar", url: "/bannerlar", ikon: "banner", anahtar: "rozet gomulu" },
      { ad: "Webhooks", url: "/webhooks", ikon: "webhook", anahtar: "discord bildirim" },
      { ad: "Hakkında", url: "/hakkinda", ikon: "bilgi", anahtar: "proje" },
      { ad: "Hatalı kayıt bildir", url: "/bildir", ikon: "bayrak", anahtar: "duzelt eksik yanlis" },
      { ad: "API belgeleri", url: "/api/belgeler", ikon: "kod", anahtar: "gelistirici" }
    ];

    // Türkçe harfleri sadeleştirir ("Şaban" ~ "saban"); karakter sayısı değişmez, vurgulama için önemli.
    var HARF = "çğıöşüâîû", SADE = "cgiosuaiu";
    var sade = function (s) {
      return s.toLocaleLowerCase("tr").replace(/[çğıöşüâîû]/g, function (c) { return SADE[HARF.indexOf(c)]; });
    };
    var sayiMetni = function (n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "."); };
    var tarihMetni = function (k) {
      if (k.tarih_hassasiyeti === "tam" && k.sehadet_tarihi) {
        var p = k.sehadet_tarihi.split("-");
        return p[2] + "." + p[1] + "." + p[0];
      }
      return k.sehadet_yili ? String(k.sehadet_yili) : "";
    };
    var el = function (etiket, sinif, metin) {
      var e = document.createElement(etiket);
      if (sinif) e.className = sinif;
      if (metin) e.textContent = metin;
      return e;
    };
    // Eşleşen parçayı <mark> ile işaretler (metin düğümleriyle; HTML enjeksiyonu yok).
    var vurgula = function (hedef, metin, q) {
      var i = q ? sade(metin).indexOf(sade(q)) : -1;
      if (i < 0) { hedef.textContent = metin; return; }
      hedef.appendChild(document.createTextNode(metin.slice(0, i)));
      hedef.appendChild(el("mark", "", metin.slice(i, i + q.length)));
      hedef.appendChild(document.createTextNode(metin.slice(i + q.length)));
    };

    var ogeler = function () { return liste.querySelectorAll(".komut-oge"); };
    var etkinYap = function (i, kaydir) {
      var hepsi = ogeler();
      if (!hepsi.length) { etkin = -1; girdi.removeAttribute("aria-activedescendant"); return; }
      etkin = (i + hepsi.length) % hepsi.length;
      hepsi.forEach(function (a, j) {
        a.classList.toggle("etkin", j === etkin);
        a.setAttribute("aria-selected", j === etkin ? "true" : "false");
      });
      girdi.setAttribute("aria-activedescendant", hepsi[etkin].id);
      if (kaydir) hepsi[etkin].scrollIntoView({ block: "nearest" });
    };

    var oge = function (o) {
      var a = el("a", "komut-oge");
      a.href = o.url; a.setAttribute("role", "option"); a.setAttribute("aria-selected", "false");
      var ikon = el("span", "komut-oge-ikon");
      ikon.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + IKON[o.ikon] + "</svg>";
      var metin = el("span", "komut-oge-metin");
      var ad = el("span", "komut-oge-ad" + (o.serif ? " serif" : ""));
      vurgula(ad, o.ad, o.q);
      metin.appendChild(ad);
      if (o.bilgi) metin.appendChild(el("span", "komut-oge-bilgi", o.bilgi));
      a.appendChild(ikon); a.appendChild(metin);
      if (o.sag) a.appendChild(el("span", "komut-oge-sag", o.sag));
      return a;
    };

    // Listeyi baştan çizer. sehitler: API yanıtı ya da null (henüz yok / aranmıyor).
    var ciz = function (q, sehitler) {
      liste.textContent = "";
      var gruplar = [];
      if (sehitler && sehitler.kayitlar.length) {
        gruplar.push({ baslik: "Şehitler", ogeler: sehitler.kayitlar.map(function (k) {
          return { ad: k.gorunen_ad, url: k.url, ikon: "kisi", serif: true, q: q,
                   bilgi: [k.gorev, k.memleket].filter(Boolean).join(" · "), sag: tarihMetni(k) };
        }) });
      }
      var sq = sade(q);
      var sayfalar = SAYFALAR.filter(function (s) { return !sq || sade(s.ad + " " + s.anahtar).indexOf(sq) >= 0; });
      if (sayfalar.length) {
        gruplar.push({ baslik: "Sayfalar", ogeler: sayfalar.map(function (s) {
          return { ad: s.ad, url: s.url, ikon: s.ikon, q: q };
        }) });
      }
      var no = 0;
      gruplar.forEach(function (g) {
        var grup = el("div", "", "");
        grup.setAttribute("role", "group");
        var baslik = el("div", "komut-grup", g.baslik);
        baslik.id = "komut-grup-" + g.baslik;
        grup.setAttribute("aria-labelledby", baslik.id);
        grup.appendChild(baslik);
        g.ogeler.forEach(function (o) { var a = oge(o); a.id = "komut-oge-" + no++; grup.appendChild(a); });
        liste.appendChild(grup);
      });
      etkinYap(0, false);
    };

    var durumYaz = function (q, sehitler) {
      durum.textContent = "";
      if (!q) { durum.textContent = "Bir şehidimizin adını, ilini ya da görevini yazın; tüm yıllarda aranır."; return; }
      if (q.length < EN_AZ) { durum.textContent = "En az " + EN_AZ + " harf yazın."; return; }
      if (!sehitler) return;
      if (!sehitler.kayitlar.length) { durum.textContent = "“" + q + "” için şehit kaydı bulunamadı."; return; }
      if (sehitler.toplam > sehitler.kayitlar.length) {
        durum.textContent = "Toplam " + sayiMetni(sehitler.toplam) + " kayıttan ilk " + sehitler.kayitlar.length + " gösteriliyor. ";
        var hepsi = el("a", "", "Tümünü listele");
        hepsi.href = "/?yil=tumu&q=" + encodeURIComponent(q);
        durum.appendChild(hepsi);
      } else {
        durum.textContent = sayiMetni(sehitler.toplam) + " şehit kaydı bulundu.";
      }
    };

    var ara = function () {
      var q = girdi.value.trim();
      if (istek) { istek.abort(); istek = null; }
      if (q.length < EN_AZ) { ciz(q, null); durumYaz(q, null); return; }
      istek = new AbortController();
      fetch("/api/sehitler?adet=" + ADET + "&q=" + encodeURIComponent(q), { signal: istek.signal })
        .then(function (r) {
          if (r.status === 429) throw new Error("sinir");
          if (!r.ok) throw new Error("hata");
          return r.json();
        })
        .then(function (veri) {
          if (girdi.value.trim() !== q) return;
          ciz(q, veri);
          durumYaz(q, veri);
        })
        .catch(function (e) {
          if (e.name === "AbortError") return;
          durum.textContent = e.message === "sinir"
            ? "Çok hızlı arama yapıldı, birkaç saniye sonra tekrar deneyin."
            : "Arama şu an yapılamadı.";
        });
    };

    var acikMi = function () { return !komut.hidden; };
    var ac = function () {
      if (acikMi()) return;
      oncekiOdak = document.activeElement;
      if (menu && menu.classList.contains("acik")) { menu.classList.remove("acik"); if (dugme) dugme.setAttribute("aria-expanded", "false"); }
      komut.hidden = false;
      document.documentElement.classList.add("komut-acik");
      tetik.setAttribute("aria-expanded", "true");
      girdi.focus();
      girdi.select();
      ara();
    };
    var kapat = function () {
      if (!acikMi()) return;
      komut.hidden = true;
      document.documentElement.classList.remove("komut-acik");
      tetik.setAttribute("aria-expanded", "false");
      if (istek) { istek.abort(); istek = null; }
      (oncekiOdak && document.contains(oncekiOdak) ? oncekiOdak : tetik).focus();
    };

    tetik.setAttribute("aria-expanded", "false");
    tetik.addEventListener("click", ac);
    komut.addEventListener("click", function (e) { if (e.target.closest("[data-kapat]")) kapat(); });
    liste.addEventListener("mousemove", function (e) {
      var a = e.target.closest(".komut-oge");
      if (!a) return;
      var i = Array.prototype.indexOf.call(ogeler(), a);
      if (i !== etkin) etkinYap(i, false);
    });
    girdi.addEventListener("input", function () {
      clearTimeout(bekleme);
      var q = girdi.value.trim();
      ciz(q, null);  // sayfa eşleşmeleri hemen; şehitler gelince yeniden çizilir
      durumYaz(q, null);
      if (q.length >= EN_AZ) { durum.textContent = "Aranıyor…"; bekleme = setTimeout(ara, GECIKME); }
    });
    girdi.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); etkinYap(etkin + 1, true); }
      else if (e.key === "ArrowUp") { e.preventDefault(); etkinYap(etkin - 1, true); }
      else if (e.key === "Enter") {
        e.preventDefault();
        var hepsi = ogeler();
        if (hepsi.length) window.location.href = hepsi[etkin >= 0 ? etkin : 0].href;
      } else if (e.key === "Tab") { e.preventDefault(); }  // odak paletin içinde kalır
    });

    var yaziAlani = function (h) {
      // açık bir seçim listesinde harfle atlama (secim.js) bozulmasın
      return h && (h.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(h.tagName) || !!h.closest('[role="listbox"]'));
    };
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (acikMi()) kapat(); else ac();
      } else if (e.key === "/" && !acikMi() && !yaziAlani(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        ac();
      } else if (e.key === "Escape" && acikMi()) {
        e.preventDefault();
        e.stopImmediatePropagation();
        kapat();
      }
    }, true);
  }


  // (1b2) data-otomatik formlar: bir seçim değişince form kendiliğinden gönderilir ("Göster" düğmesi gizlenir).
  document.querySelectorAll("form[data-otomatik]").forEach(function (form) {
    form.classList.add("js-otomatik");
    form.addEventListener("change", function (e) {
      if (e.target.tagName !== "SELECT") return;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
  });

  // (1b3) Destek kartı (telefon): "Destek ol" hapına dokununca tam kart açılır; dışarı dokununca ya da Esc ile kapanır.
  var destek = document.querySelector(".destek");
  var destekAc = destek && destek.querySelector(".destek-ac");
  if (destekAc) {
    var destekAyarla = function (acik) {
      destek.classList.toggle("acik", acik);
      destekAc.setAttribute("aria-expanded", acik ? "true" : "false");
    };
    destekAc.addEventListener("click", function (e) {
      e.stopPropagation();
      destekAyarla(!destek.classList.contains("acik"));
    });
    document.addEventListener("click", function (e) {
      if (destek.classList.contains("acik") && !destek.contains(e.target)) destekAyarla(false);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && destek.classList.contains("acik")) { destekAyarla(false); destekAc.focus(); }
    });
  }

  // (1c) Yıl dönümü kartları: kaynaktaki fotoğraf açılmazsa yer tutucu (ay yıldız + siluet) gösterilir.
  var fotoYok = function (img) {
    if (!img || img.tagName !== "IMG" || !img.parentNode || !img.parentNode.classList || !img.parentNode.classList.contains("tcard-foto")) return;
    img.parentNode.classList.add("yok");
    img.remove();
  };
  document.addEventListener("error", function (e) { fotoYok(e.target); }, true);
  // betik (defer) yüklenmeden önce hata vermiş olanlar
  document.querySelectorAll(".tcard-foto img").forEach(function (img) {
    if (img.complete && !img.naturalWidth) fotoYok(img);
  });

})();
