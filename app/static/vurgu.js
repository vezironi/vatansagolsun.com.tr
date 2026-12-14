/* Kod renklendirme (VS Code koyu temasına benzer): bannerlar sayfasındaki kod örnekleri için küçük, bağımlılıksız
 * bir renklendirici. Desteklenen diller: html, vue, svelte, script (HTML işaretlemesi; <script> içi JS olarak),
 * react (JS + JSX), angular (TypeScript; `template:` içindeki HTML de renklenir), json ve python (temel düzeyde).
 *
 * Yalnızca görünümü değiştirir: metin aynen korunur (textContent değişmez), "Kopyala" düz kodu kopyalar.
 * Kullanım: <code data-dil="react">…</code> öğeleri sayfa yüklenince kendiliğinden renklenir.
 */
(function () {
  "use strict";

  var KACIS = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
  function kac(s) { return s.replace(/[&<>"]/g, function (c) { return KACIS[c]; }); }
  function sp(sinif, s) { return s ? '<span class="sk-' + sinif + '">' + kac(s) + "</span>" : ""; }

  var KONTROL = /^(import|export|default|from|return|if|else|for|while|new|as|await|async|of|in)$/;
  var TANIM = /^(function|const|let|var|class|extends|this|true|false|null|undefined|typeof|void|def|None|True|False)$/;

  // src[i] bir tırnaksa dizenin bittiği konumun bir sonrasını döndürür
  function dizeSonu(src, i) {
    var q = src[i], j = i + 1;
    while (j < src.length && src[j] !== q) { if (src[j] === "\\") j++; j++; }
    return Math.min(j + 1, src.length);
  }
  // src[i] === "{" için eşleşen "}" konumu (dizeleri atlar)
  function eslesen(src, i) {
    var d = 0;
    for (var j = i; j < src.length; j++) {
      var c = src[j];
      if (c === '"' || c === "'" || c === "`") { j = dizeSonu(src, j) - 1; continue; }
      if (c === "{") d++;
      else if (c === "}") { d--; if (d === 0) return j; }
    }
    return src.length - 1;
  }

  // Bir etiketin "<" sonrasını (ad + nitelikler + ">") renklendirir. jsx: {ifade} nitelikleri JS olarak.
  function etiket(src, i, jsx) {
    var o = "", n = src.length;
    var kapanan = src[i + 1] === "/";
    o += sp("nok", kapanan ? "</" : "<"); i += kapanan ? 2 : 1;
    var ad = /^[A-Za-z][\w.:-]*/.exec(src.slice(i));
    var adMetni = ad ? ad[0] : "";
    if (ad) { o += sp(jsx && /^[A-Z]/.test(adMetni) ? "tip" : "etiket", adMetni); i += adMetni.length; }
    var kendi = false;
    while (i < n && src[i] !== ">") {
      if (src.startsWith("/>", i)) { kendi = true; break; }
      var c = src[i];
      if (/\s/.test(c)) { o += c; i++; continue; }
      if (c === '"' || c === "'") { var j = dizeSonu(src, i); o += sp("dize", src.slice(i, j)); i = j; continue; }
      if (c === "=") { o += sp("nok", "="); i++; continue; }
      if (c === "{") {
        var k = eslesen(src, i);
        o += sp("nok2", "{") + js(src.slice(i + 1, k)) + sp("nok2", "}"); i = k + 1; continue;
      }
      var a = /^[^\s=>"'\/{]+/.exec(src.slice(i));
      if (a) { o += sp("nitelik", a[0]); i += a[0].length; continue; }
      o += kac(c); i++;
    }
    if (kendi) { o += sp("nok", "/>"); i += 2; }
    else if (i < n) { o += sp("nok", ">"); i++; }
    return { o: o, i: i, ad: adMetni.toLowerCase(), kapanan: kapanan, kendi: kendi };
  }

  function html(src) {
    var o = "", i = 0, n = src.length;
    while (i < n) {
      if (src.startsWith("<!--", i)) {
        var j = src.indexOf("-->", i); j = j < 0 ? n : j + 3;
        o += sp("yorum", src.slice(i, j)); i = j; continue;
      }
      if (src[i] === "<" && /[A-Za-z\/!]/.test(src[i + 1] || "")) {
        var e = etiket(src, i, false);
        o += e.o; i = e.i;
        // <script> ve <style> içeriği
        if (!e.kapanan && !e.kendi && (e.ad === "script" || e.ad === "style")) {
          var son = src.toLowerCase().indexOf("</" + e.ad, i); if (son < 0) son = n;
          o += e.ad === "script" ? js(src.slice(i, son)) : sp("metin", src.slice(i, son)); i = son;
        }
        continue;
      }
      var t = src.indexOf("<", i + 1); if (t < 0) t = n;
      o += sp("metin", src.slice(i, t)); i = t;
    }
    return o;
  }

  // JSX öğesi: açılış etiketinden eşleşen kapanışa kadar (çocuk metin ve {ifade} dahil)
  function jsxOge(src, i) {
    var o = "", n = src.length, derinlik = 0;
    while (i < n) {
      if (src[i] === "<") {
        var e = etiket(src, i, true);
        o += e.o; i = e.i;
        if (e.kapanan) derinlik--; else if (!e.kendi) derinlik++;
        if (derinlik <= 0) break;
      } else if (src[i] === "{") {
        var k = eslesen(src, i);
        o += sp("nok2", "{") + js(src.slice(i + 1, k)) + sp("nok2", "}"); i = k + 1;
      } else {
        var j = i; while (j < n && src[j] !== "<" && src[j] !== "{") j++;
        o += sp("metin", src.slice(i, j)); i = j;
      }
    }
    return { o: o, i: i };
  }

  // JSX'in başlayabileceği yer: bir ifade bekleniyorsa (önceki anlamlı belirteç bunlardan biriyse)
  var JSX_ONCESI = /^(|\(|,|=|:|\?|\{|\[|;|&&|\|\||return|=>)$/;

  function js(src) {
    var o = "", i = 0, n = src.length, onceki = "", sonKelime = "";
    while (i < n) {
      var c = src[i], kalan = src.slice(i), j;
      if (kalan.startsWith("//")) {
        j = src.indexOf("\n", i); j = j < 0 ? n : j;
        o += sp("yorum", src.slice(i, j)); i = j; continue;
      }
      if (kalan.startsWith("/*")) {
        j = src.indexOf("*/", i + 2); j = j < 0 ? n : j + 2;
        o += sp("yorum", src.slice(i, j)); i = j; continue;
      }
      if (c === '"' || c === "'" || c === "`") {
        j = dizeSonu(src, i);
        if (c === "`" && sonKelime === "template" && onceki === ":") {
          // Angular şablonu: içi HTML olarak
          o += sp("dize", "`") + html(src.slice(i + 1, j - 1)) + sp("dize", "`");
        } else {
          // JSON anahtarı ("olay": …) özellik rengiyle; diğer dizeler dize rengiyle
          o += sp(c === "\"" && /^\s*:/.test(src.slice(j)) ? "ozellik" : "dize", src.slice(i, j));
        }
        i = j; onceki = "dize"; continue;
      }
      if (c === "<" && /[A-Za-z>]/.test(src[i + 1] || "") && JSX_ONCESI.test(onceki)) {
        var x = jsxOge(src, i);
        o += x.o; i = x.i; onceki = ">"; continue;
      }
      if (/[A-Za-z_$@]/.test(c)) {
        var w = /^@?[A-Za-z_$][\w$]*/.exec(kalan)[0];
        var sonra = /^\s*(.)/.exec(src.slice(i + w.length));
        var sc = sonra ? sonra[1] : "";
        var sinif = w[0] === "@" ? "fonk"
          : KONTROL.test(w) ? "kontrol"
          : TANIM.test(w) ? "tanim"
          : sc === "(" ? "fonk"
          : sc === ":" ? "ozellik"
          : /^[A-Z]/.test(w) ? "tip"
          : "degisken";
        o += sp(sinif, w); i += w.length; onceki = w; sonKelime = w; continue;
      }
      if (/\d/.test(c)) {
        var s = /^\d[\d._]*/.exec(kalan)[0];
        o += sp("sayi", s); i += s.length; onceki = s; continue;
      }
      if (/\s/.test(c)) { o += c; i++; continue; }
      var p = /^(=>|&&|\|\|)/.exec(kalan);
      p = p ? p[0] : c;
      o += sp("nok2", p); i += p.length; onceki = p;
    }
    return o;
  }

  var DILLER = { react: js, angular: js, json: js, python: js, html: html, vue: html, svelte: html, script: html };

  window.kodVurgula = function (src, dil) { return (DILLER[dil] || html)(src); };

  document.querySelectorAll("code[data-dil]").forEach(function (kod) {
    var metin = kod.textContent;
    try {
      kod.innerHTML = window.kodVurgula(metin, kod.getAttribute("data-dil"));
      if (kod.textContent !== metin) kod.textContent = metin;  // güvence: metin bozulduysa düz göster
    } catch (e) {
      kod.textContent = metin;
    }
  });
})();
