"""Elindeki kitaplar (PDF, EPUB, DOCX, TXT) -> kitap.json (Türkçe).

Stüdyo'nun metin kodu (app.textsrc, app.duzelt) kullanılır; ondan farklı olarak burada
basılı sayfa numaraları, başlıklar (fihrist için) ve dipnot bağlantıları KORUNUR.

İç işaretler (özel kullanım alanı karakterleri):
  \\ue000n\\ue001  metindeki dipnot numarası (sayfanın dipnotuna bağlanmadan önce)
  \\ue002etiket\\ue003  basılı sayfa başlangıcı (düzeltmeden sonra konuma çevrilir)
  {{n0001}}  bağlanmış dipnot atfı (kitap.json biçimi)
"""
import collections
import hashlib
import io
import os
import html
import re
import statistics as st
import unicodedata
from concurrent.futures import ProcessPoolExecutor

from . import kitap as K
from . import rapor as R  # 0.5.23: kitap raporu (yalnız kayıt)
from . import zeyrek_onarim  # noqa: F401  zeyrek'in kök kümesini bozan hatası (DZ'den önce yüklenmeli)

try:  # Stüdyo'nun kodu (imajda /app/app)
    from app import duzelt as DZ
    from app import textsrc as TS
except ImportError:  # pragma: no cover
    DZ = TS = None

if DZ is not None and not getattr(DZ.gecerli_mi, "_kilitli", False):
    # 0.5.17: iki iş şeridi Zemberek'i aynı anda kullanabilir; çözümleyici iş parçacığı güvenli değil. Bütün çözümleme
    # DZ.gecerli_mi'den geçer (Stüdyo'nun kendi fonksiyonları da onu modül adıyla çağırır)
    import threading as _th
    _zemberek_kilidi = _th.Lock()
    _asil_gecerli_mi = DZ.gecerli_mi

    def _kilitli_gecerli_mi(w):
        with _zemberek_kilidi:
            return _asil_gecerli_mi(w)
    _kilitli_gecerli_mi._kilitli = True
    DZ.gecerli_mi = _kilitli_gecerli_mi

UST = re.compile(r"\ue000(\d{1,3})\ue001")
SAYFA_ISARET = re.compile(r"\ue002([^\ue003]{1,20})\ue003")
END_PUNCT = tuple('.!?:;"”»)]…')
YAPISIK = re.compile(r"(?<=[a-zçğıöşüâîû\.,;:\"”»’')])(\d{1,2})(?=[\s.,;:!?”\"')]|$)")  # 0.5.16: tırnaktan sonra
BOLUM_NO = re.compile(r"^(birinci|ikinci|üçüncü|dördüncü|beşinci|altıncı|yedinci|sekizinci|dokuzuncu|onuncu|"
                      r"\d{1,2}\.?|[ivxlc]{1,6}\.?)\s+(bölüm|kısım|fasıl|bab|kitap|makale|mektup|risale)[.:]?$", re.I)
OCR_DPI = 300


def _gerekli():
    if TS is None or DZ is None:
        raise RuntimeError("Stüdyo'nun metin kodu (app.textsrc, app.duzelt) bulunamadı")


def _harf(s):
    return sum(1 for c in s if c.isalpha())


def _rakam(s):
    return s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))


# ======================= PDF: satırlar =======================
_TR_PARCA = re.compile(r"\s*[a-zA-Zçğıöşüâîû]{0,2}[ıİğĞşŞçÇöÖüÜ][a-zA-Zçğıöşüâîû]{0,2}\s*")


def _katman_satirlari(page):
    rows = []
    bloklar = page.get_text("dict").get("blocks", [])
    # metin sütununun sağ kenarı (uzun satırların ortancası): bunun dışındaki "(17)" parçaları kenar numarasıdır
    uzun = sorted(ln["bbox"][2] for b in bloklar for ln in b.get("lines", [])
                  if len("".join(s.get("text", "") for s in ln.get("spans", []))) > 40)
    sag_kenar = uzun[len(uzun) // 2] if len(uzun) >= 5 else None
    for b in bloklar:
        for ln in b.get("lines", []):
            spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
            if sag_kenar:
                spans = [s for s in spans if not (s["bbox"][0] >= sag_kenar + 2 and
                                                  re.fullmatch(r"\s*\(?\s*\d{1,4}\s*\)?\s*", s["text"]))]
            if not spans:
                continue
            boy = [s["size"] for s in spans if any(c.isalpha() for c in s["text"])]
            h = st.median(boy) if boy else (spans[0]["size"] if spans else 0)
            parca = []
            for k, s in enumerate(spans):
                t = s["text"]
                if k > 0 and _TR_PARCA.fullmatch(t) and h and s["size"] < h * 0.92:
                    parca.append(t.lstrip())  # OCR katmanı: ı/ğ/ş ayrı yazı tipinde, önüne boşluk konmuş
                    continue
                ust = (s.get("flags", 0) & 1) or (h and s["size"] < h * 0.78)
                if k > 0 and ust and re.fullmatch(r"\s*[\d٠-٩]{1,3}\s*", t):
                    parca.append("\ue000" + _rakam(t.strip()) + "\ue001")
                    continue
                if k > 0 and ust and re.fullmatch(r"[\d\s\W]+", t):
                    continue
                parca.append(t)
            metin = TS.norm("".join(parca))
            if not metin:
                continue
            harfli = [s for s in spans if any(c.isalpha() for c in s["text"])]
            kalin = bool(harfli) and all(("bold" in s.get("font", "").lower() or s.get("flags", 0) & 16) for s in harfli)
            x0, y0, x1, y1 = ln["bbox"]
            rows.append({"text": metin, "h": h, "top": y0, "bot": y1, "x0": x0, "x1": x1,
                         "n": len(metin.split()), "kalin": kalin, "blok": b.get("number", 0), "ocr": False})
    return _satir_parcalarini_birlestir(rows)


def _satir_parcalarini_birlestir(rows):
    """Eski OCR katmanı bir satırı aynı yükseklikte iki-üç ayrı satır olarak kaydetmiş olabilir ("…toplumdaki yeri,
    onların" + "İslâm toplumundaki yerini"); ayrı kalırsa paragraf cümle ortasında bölünür. Birleşme şartı: dikeyde en
    az %60 örtüşme, yakın yükseklik (dipnot işareti / içindekiler numarası karışmasın), aradaki boşluk en çok 2,5 harf
    yüksekliği (çift sayfa arası ve içindekilerin sağdaki numarası birleşmesin)."""
    if len(rows) < 2:
        return rows
    out = []
    for r in sorted(rows, key=lambda r: (round((r["top"] + r["bot"]) / 2), r["x0"])):
        es = None
        for o in reversed(out[-6:]):
            ust, alt = max(o["top"], r["top"]), min(o["bot"], r["bot"])
            yuk = min(o["bot"] - o["top"], r["bot"] - r["top"])
            hmax, hmin = max(o["h"], r["h"]), min(o["h"], r["h"]) or 1
            if yuk > 0 and alt - ust >= 0.6 * yuk and hmax / hmin <= 1.33 and (
                    -2 <= r["x0"] - o["x1"] <= 2.5 * hmax or -2 <= o["x0"] - r["x1"] <= 2.5 * hmax):
                es = o
                break
        if es is None:
            out.append(dict(r))
            continue
        sol, sag = (es, r) if es["x0"] <= r["x0"] else (r, es)  # parça sıralamada önce gelse de solda olabilir
        es["text"] = TS.norm(sol["text"] + " " + sag["text"])
        es["x0"] = min(es["x0"], r["x0"])
        es["x1"], es["top"], es["bot"] = max(es["x1"], r["x1"]), min(es["top"], r["top"]), max(es["bot"], r["bot"])
        es["n"] = len(es["text"].split())
        es["kalin"] = es["kalin"] and r["kalin"]
    if len(out) == len(rows):
        return rows
    # birleşme olduysa bir geçiş daha: büyüyen satır, daha önce geçilmiş parçayla ("bir" + "köprüdür, onun") birleşebilir
    return _satir_parcalarini_birlestir(sorted(out, key=lambda r: (r["blok"], r["top"])))


# 0.5.34: Tesseract önbelleği. Anahtar: Tesseract sürümü + çağrı türü + dil + ayar + görüntünün kendisi (kip, boyut, baytlar).
# Aynı görüntü aynı sonucu verdiği için hangi işlevden gelirse gelsin (sayfa OCR'ı, kenar numarası, karışık satır, içindekiler)
# kayıt kullanılır; kod düzeltmesi Tesseract'a giden görüntüyü değiştirirse anahtar da değişir. Kayıtlar
# <OCR_ONBELLEK>/tesseract/<ab>/<özet>.json. OCR_ONBELLEK=0 ya da TESS_ONBELLEK=0 kapatır. Testlerdeki taklitler
# (pytesseract.image_to_data yerine konmuş işlev) önbelleğe girmez ve önbellekten okumaz.
_tess_surum = None


def _tess_surumu():
    global _tess_surum
    if _tess_surum is None:
        try:
            import pytesseract
            _tess_surum = str(pytesseract.get_tesseract_version())
        except Exception:
            _tess_surum = ""
    return _tess_surum


def _tess_onbellek_yolu(tur, img, lang, config):
    if os.environ.get("TESS_ONBELLEK", "1").strip().lower() in ("", "0", "kapali", "kapalı"):
        return None
    kok = os.environ.get("OCR_ONBELLEK", os.path.join(os.environ.get("DATA_DIR", "/data"), "ocr_onbellek"))
    if kok.strip().lower() in ("", "0", "kapali", "kapalı"):
        return None
    surum = _tess_surumu()
    if not surum:
        return None
    try:
        h = hashlib.sha1(f"{surum}|{tur}|{lang}|{config}|{img.mode}|{img.size}|".encode("utf-8"))
        h.update(img.tobytes())
    except Exception:
        return None
    oz = h.hexdigest()
    return os.path.join(kok, "tesseract", oz[:2], oz + ".json")


def _tess_onbellek_oku(yol):
    if not yol:
        return None
    try:
        import json
        with open(yol, encoding="utf-8") as f:
            return json.load(f)["sonuc"]
    except Exception:
        return None


def _tess_onbellek_yaz(yol, sonuc):
    if not yol:
        return
    try:
        import json
        import threading
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        gecici = f"{yol}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump({"sonuc": sonuc}, f, ensure_ascii=False)
        os.replace(gecici, yol)
    except Exception:
        pass  # önbellek yalnız hız içindir


def _tess_data(img, lang=None, config=""):
    """Tesseract image_to_data (sözlük çıktısı) önbellekli. Hata önbelleğe girmez (yukarı atılır)."""
    import pytesseract
    gercek = pytesseract.image_to_data is pytesseract.pytesseract.image_to_data
    yol = _tess_onbellek_yolu("data", img, lang, config) if gercek else None
    d = _tess_onbellek_oku(yol)
    if isinstance(d, dict) and "text" in d:
        return d
    k = {"config": config, "output_type": pytesseract.Output.DICT}
    if lang:
        k["lang"] = lang
    d = pytesseract.image_to_data(img, **k)
    if isinstance(d, dict):
        _tess_onbellek_yaz(yol, d)
    return d


def _tess_string(img, lang=None, config=""):
    """pytesseract.image_to_string önbellekli."""
    import pytesseract
    gercek = pytesseract.image_to_string is pytesseract.pytesseract.image_to_string
    yol = _tess_onbellek_yolu("string", img, lang, config) if gercek else None
    t = _tess_onbellek_oku(yol)
    if isinstance(t, str):
        return t
    k = {"config": config}
    if lang:
        k["lang"] = lang
    t = pytesseract.image_to_string(img, **k)
    if isinstance(t, str):
        _tess_onbellek_yaz(yol, t)
    return t


def _ocr_sayfa(args):
    """Taranmış sayfa: (i, satırlar, genişlik, yükseklik). Satır ölçüleri PDF birimine çevrilir."""
    os.environ["OMP_THREAD_LIMIT"] = "1"
    import fitz
    import pytesseract
    from PIL import Image, ImageOps
    yol, i, dil = args[:3]
    ayar = args[3] if len(args) > 3 else ""
    page = fitz.open(yol)[i]
    olcek = 72 / OCR_DPI
    pix = page.get_pixmap(dpi=OCR_DPI)
    img = ImageOps.autocontrast(Image.open(io.BytesIO(pix.tobytes("png"))).convert("L"))
    try:
        d = _tess_data(img, lang=dil, config=ayar)
    except Exception:
        d = _tess_data(img, config=ayar)
    if not ayar and dil != "ara":
        _arapca_yeniden_oku(img, d)
    rows = _ocr_satirlari(d, olcek, ayar)
    rows += _kenar_numarasi(img, rows, olcek, dil)
    return i, rows, page.rect.width, page.rect.height


_ARAP_HARF = re.compile(r"[\u0621-\u064A\u0671-\u06D3]")
_PARANTEZ = {"(", ")", "[", "]", "©", "®", "«", "»", "((", "))"}
_ara_var = None


def _ara_modeli_var():
    global _ara_var
    if _ara_var is None:
        try:
            import pytesseract
            _ara_var = "ara" in pytesseract.get_languages(config="")
        except Exception:
            _ara_var = False
    return _ara_var


def _arapca_yeniden_oku(img, d):
    """Türkçe kitaptaki Arapça ibare (ayet, hadis; paragraf içinde parantezle de) Türkçe modelle çöpe döner
    ("( © Öte op» Yİ yas )"). Satırda yan yana duran zayıf kelimeler (güven < 65, harfsiz ya da en çok 2 harfli; en az
    2 kelime, en az biri güven < 60) kesilip Arapça modelle yeniden okunur. Kabul şartı: kelimelerin çoğu Arapça harfli,
    en az 4 Arapça harf, Arapça kelimelerin güven ortalaması ≥ 45 ve en az birinin güveni ≥ 80. Kabul edilmezse satır
    olduğu gibi kalır (soluk basılmış Türkçe kelime Arapça sanılmasın). Kenardaki parantez korunur. d yerinde değişir."""
    if not _ara_modeli_var():
        return 0
    import pytesseract
    n = len(d["text"])
    satirlar = {}
    for k in range(n):
        if (d["text"][k] or "").strip():
            satirlar.setdefault((d["block_num"][k], d["par_num"][k], d["line_num"][k]), []).append(k)

    def zayif(k):
        t, g = d["text"][k].strip(), float(d["conf"][k])
        harf = sum(c.isalpha() for c in t)
        return g < 65 or harf == 0 or (harf <= 2 and not t.isdigit())

    degisen = 0
    for ks in satirlar.values():
        ks.sort(key=lambda k: d["left"][k])
        parcalar, cur = [], []
        for k in ks:
            if zayif(k):
                cur.append(k)
            else:
                if cur:
                    parcalar.append(cur)
                cur = []
        if cur:
            parcalar.append(cur)
        for par in parcalar:
            ic = [k for k in par if d["text"][k].strip() not in _PARANTEZ]  # kenardaki parantezler kesite girmez
            while ic and d["text"][ic[0]].strip() in _PARANTEZ:
                ic.pop(0)
            if len(ic) < 2 or not any(float(d["conf"][k]) < 60 for k in ic):
                continue
            # kesit yalnız Arapça parçanın kendi kelimelerine göre (satırın en yüksek kutusuna göre değil): boşluk
            # büyük olursa üst/alt satır kesite girer ve okuma bozulur
            h = st.median(d["height"][k] for k in ic)
            x0, x1 = min(d["left"][k] for k in ic), max(d["left"][k] + d["width"][k] for k in ic)
            y0, y1 = min(d["top"][k] for k in ic), max(d["top"][k] + d["height"][k] for k in ic)
            sy0, sy1 = min(d["top"][k] for k in ks), max(d["top"][k] + d["height"][k] for k in ks)
            sh = max(d["height"][k] for k in ks)
            en_iyi = None
            for kx0, ky0, kx1, ky1 in ((x0 - h // 3, y0 - h // 3, x1 + h // 3, y1 + h // 3),  # dar: parçanın kendisi
                                       (x0 - h * 0.7, y0 - h * 0.7, x1 + h * 0.7, y1 + h * 0.7),
                                       (x0 - sh // 2, sy0 - sh // 2, x1 + sh // 2, sy1 + sh // 2)):  # satır boyu
                # en iyi kesit satırdan satıra değişir (harekeler, üst/alt satıra yakınlık): üçü denenir, en güvenlisi
                kesit = img.crop((max(0, int(kx0)), max(0, int(ky0)), int(kx1), int(ky1)))
                try:
                    a = _tess_data(kesit, lang="ara", config="--psm 7")
                except Exception:
                    continue
                kel = [(t.strip(), float(g)) for t, g in zip(a["text"], a["conf"]) if (t or "").strip()]
                arap = [(t, g) for t, g in kel if _ARAP_HARF.search(t)]
                harf = sum(len(_ARAP_HARF.findall(t)) for t, _ in arap)
                if not arap or len(arap) < 0.6 * len(kel) or harf < 4 or \
                        sum(g for _, g in arap) / len(arap) < 45 or max(g for _, g in arap) < 80:
                    continue
                ort = sum(g for _, g in arap) / len(arap)
                if en_iyi is None or ort > en_iyi[0]:
                    en_iyi = (ort, arap)
            if en_iyi is None:
                continue
            arap = en_iyi[1]
            ayet = " ".join(t for t, _ in arap)
            parantez = any(d["text"][k].strip() in _PARANTEZ for k in par) or \
                any(d["text"][k].strip() in _PARANTEZ for k in ks if k not in par and abs(ks.index(k) - ks.index(par[0])) <= 1)
            ilk = par[0]
            d["text"][ilk] = ("( " + ayet + " )") if parantez else ayet
            d["conf"][ilk] = 99
            d["left"][ilk] = min(d["left"][k] for k in par)
            d["width"][ilk] = max(d["left"][k] + d["width"][k] for k in par) - d["left"][ilk]
            for k in par[1:]:
                d["text"][k] = ""
            for k in ks:  # parçanın hemen dışında kalan tek başına parantez artık metinde
                if k not in par and d["text"][k].strip() in _PARANTEZ and abs(ks.index(k) - ks.index(par[0])) <= len(par):
                    if parantez:
                        d["text"][k] = ""
            degisen += 1
    return degisen


def _ocr_satirlari(d, olcek, ayar=""):
    """Tesseract kelimeleri -> satırlar (PDF birimiyle). Satır içinde 3 harf yüksekliğinden büyük boşlukta satır
    bölünür: Tesseract 5.5 yan yana iki kitap sayfasının (ya da iki sütunun) aynı yükseklikteki satırlarını tek satır
    olarak verebiliyor ("ÖNSÖZ tehlikelidir…"). Normal kelime arası bir harf genişliği kadardır."""
    satir, sira = {}, []
    for k in range(len(d["text"])):
        t = (d["text"][k] or "").strip()
        if not t:
            continue
        key = (d["block_num"][k], d["par_num"][k], d["line_num"][k])
        if key not in satir:
            satir[key] = []
            sira.append(key)
        satir[key].append((d["left"][k], t, d["height"][k], d["top"][k], d["width"][k]))
    rows = []
    for key in sira:
        tum = sorted(satir[key])
        hs = [h for _, t, h, _, _ in tum if any(c.isalpha() for c in t)]
        lh = st.median(hs) if hs else 0
        gruplar = [[tum[0]]]
        for w in tum[1:]:
            onceki = gruplar[-1][-1]
            if lh and w[0] - (onceki[0] + onceki[4]) > 3 * lh:
                gruplar.append([w])
            else:
                gruplar[-1].append(w)
        for ws in gruplar:
            parca = []
            for k, (_, t, h, _, _) in enumerate(ws):
                if k > 0 and lh and h < lh * 0.62 and re.fullmatch(r"[\d]{1,3}", t):
                    parca.append("\ue000" + t + "\ue001")  # küçük (üst simge) dipnot numarası
                elif k > 0 and lh and h < lh * 0.6 and re.fullmatch(r"[\d\W]+", t) and not ayar:
                    continue  # (içindekiler okumasında nokta dizisi korunur)
                else:
                    parca.append((" " if parca else "") + t)
            metin = TS.norm(re.sub(r"(?:^|\s)[|¦]+(?=\s|$)", "", "".join(parca)).strip())  # "|": kalem çizgisi
            if metin:
                rows.append({"text": metin, "h": lh * olcek, "top": min(w[3] for w in ws) * olcek,
                             "bot": max(w[3] + w[2] for w in ws) * olcek, "x0": ws[0][0] * olcek,
                             "x1": max(w[0] + w[4] for w in ws) * olcek, "n": len(metin.split()), "kalin": False,
                             "blok": key[0] * 1000 + key[1], "ocr": True})
    return _satir_parcalarini_birlestir(rows)  # Tesseract'ın parçalı verdiği aynı satır (boşluk ≤ 2,5 harf) birleşir


def _kenar_numarasi(img, rows, olcek, dil):
    """Tesseract tek başına duran sayfa numarasını çoğu zaman görmez: üst ve alt şeritler sadece rakamla okunur.
    Yatay (kitap açık taranmış) sayfada iki kitap sayfası var: her yarı için ayrı aranır."""
    import pytesseract
    W, H = img.size
    yarilar = [(0, W // 2), (W // 2, W)] if W > H * 1.1 else [(0, W)]
    out = []
    for xa, xb in yarilar:
        kenar = [r for r in rows if (r["top"] / olcek < H * 0.12 or r["bot"] / olcek > H * 0.88)
                 and TS.PAGE_NUM.match(r["text"].strip()) and xa <= (r["x0"] + r["x1"]) / 2 / olcek < xb]
        if kenar:
            continue
        bulunan = []
        for y0, y1 in ((0, int(H * 0.10)), (int(H * 0.90), H)):
            serit = img.crop((xa, y0, xb, y1))
            try:
                d = _tess_data(serit, lang=dil, config="--psm 6")
            except Exception:
                continue
            for k, t in enumerate(d["text"]):
                t = (t or "").strip()
                if re.fullmatch(r"\d{1,4}", t) and float(d["conf"][k]) > 60:
                    top = (y0 + d["top"][k]) * olcek
                    bulunan.append({"text": t, "h": d["height"][k] * olcek, "top": top,
                                    "bot": top + d["height"][k] * olcek, "x0": (xa + d["left"][k]) * olcek,
                                    "x1": (xa + d["left"][k] + d["width"][k]) * olcek, "n": 1,
                                    "kalin": False, "blok": -1, "ocr": True})
        out += bulunan[:1]
    return out


def pdf_sayfalari(yol, ilerleme=None):
    """[(satırlar, genişlik, yükseklik, ocr_mu)] ve bilgi sözlüğü."""
    import fitz
    doc = fitz.open(yol)
    n = len(doc)
    sayfalar, ocr = [None] * n, []
    for i, page in enumerate(doc):
        try:
            rows = _katman_satirlari(page)
        except Exception:
            rows = []
        if (sum(_harf(r["text"]) for r in rows) < 40 or _katman_cop(rows)
                or (_ocr_motoru() == "surya" and _katman_kotu(rows))):
            ocr.append(i)  # metin katmanı yok ya da kötü (eski OCR): sayfa yeniden okunur
        else:
            sayfalar[i] = (rows, page.rect.width, page.rect.height, False)
    bilgi = {"sayfa": n, "ocr": 0, "bozuk_katman": False}
    katman = "\n".join(r["text"] for s in sayfalar if s for r in s[0])
    if TS.katman_bozuk_mu(katman):
        bilgi["bozuk_katman"] = True
        sayfalar, ocr = [None] * n, list(range(n))
    if ocr:
        bilgi["ocr"] = len(ocr)
        dil = os.environ.get("OCR_LANG", "tur")
        kalan_ocr = ocr
        if _ocr_motoru() == "surya":
            okunan = _surya_sayfalar(yol, ocr, ilerleme)
            for i, (rows, w, h) in okunan.items():
                sayfalar[i] = (rows, w, h, True)
            kalan_ocr = [i for i in ocr if i not in okunan]  # Surya yoksa ya da hata verdiyse: Tesseract
            bilgi["ocr_motoru"] = "surya" if okunan else "tesseract"
        if kalan_ocr:
            with ProcessPoolExecutor(max_workers=max(1, os.cpu_count() or 1)) as ex:
                for k, (i, rows, w, h) in enumerate(ex.map(_ocr_sayfa, [(yol, i, dil) for i in kalan_ocr], chunksize=1)):
                    sayfalar[i] = (rows, w, h, True)
                    if ilerleme:
                        ilerleme(f"OCR: sayfa {k + 1}/{len(kalan_ocr)}")
    sayfalar, kaynak = _cift_sayfalari_bol(sayfalar)
    bilgi["kaynak_sayfa"] = kaynak  # her sayfa için (PDF'teki sırası, yarısı: None tek sayfa / 0 ilk / 1 ikinci)
    bilgi["cift_sayfa"] = sum(1 for _, y in kaynak if y == 0)
    ilk_yeni = {}
    for j, (i, _) in enumerate(kaynak):
        ilk_yeni.setdefault(i, j)
    bilgi["kapak_resmi"] = _pdf_kapak(doc)
    meta = doc.metadata or {}
    try:  # PDF yer imleri (bookmarks): [[seviye, başlık, sayfa(1'den)], ...]; çift sayfada yeni sıraya çevrilir
        bilgi["yer_imleri"] = [(int(a), TS.norm(b), ilk_yeni[int(c) - 1] + 1) for a, b, c in doc.get_toc(simple=True)
                               if (b or "").strip() and 1 <= int(c) <= n]
    except Exception:
        bilgi["yer_imleri"] = []
    bilgi["baslik"] = (meta.get("title") or "").strip()
    bilgi["yazar"] = (meta.get("author") or "").strip()
    return sayfalar, bilgi


def ocr_gerekir(yol):
    """0.5.17: dosya ağır (OCR) şeridine mi gider: PDF'te yeniden okunacak sayfalardan (metin katmanı olmayan ya da kötü)
    önbellekte olmayanı varsa. EPUB/DOCX/TXT, iyi katmanlı PDF ve sayfaları önbellekte olan PDF hafif şeritte işlenir.
    Karar pdf_sayfalari'nınkiyle aynı; emin olunamazsa ağır şerit (eski davranış)."""
    if not str(yol).lower().endswith(".pdf"):
        return False
    try:
        import fitz
        doc = fitz.open(yol)
        ocr, katman = [], []
        for i, page in enumerate(doc):
            try:
                rows = _katman_satirlari(page)
            except Exception:
                rows = []
            if (sum(_harf(r["text"]) for r in rows) < 40 or _katman_cop(rows)
                    or (_ocr_motoru() == "surya" and _katman_kotu(rows))):
                ocr.append(i)
            else:
                katman += [r["text"] for r in rows]
        if TS.katman_bozuk_mu("\n".join(katman)):
            ocr = list(range(len(doc)))
        if not ocr:
            return False
        if _ocr_motoru() != "surya":
            return True
        klasor, anahtar = _ocr_onbellek_klasoru(yol), _surya_anahtari()
        return any(_onbellek_oku(klasor, i, anahtar) is None for i in ocr)
    except Exception:
        return True


def _ocr_motoru():
    """OCR_MOTORU: "surya" (varsayılan; Türkçe ve Arapçayı aynı satırda okur) ya da "tesseract"."""
    return os.environ.get("OCR_MOTORU", "surya").strip().lower()


def _katman_cop(rows):
    """0.5.22: Sayfanın metin katmanı harf değil sembol mü (Unicode tablosu olmayan yazı tipi: '!"#$%&'(#)*&('): boşluksuz
    karakterlerin yarısından azı harf (en az 100 karakter). Böyle sayfa tek başına yeniden okunur; bütün kitabın katmanını
    bozuk saydırmaz (Kudsi Hadisler: 48 sayfadan biri)."""
    t = "".join("".join(r["text"].split()) for r in rows)
    return len(t) >= 100 and sum(1 for c in t if c.isalpha()) < 0.5 * len(t)


def _katman_kotu(rows):
    """Metin katmanı eski ve kötü bir OCR'dan mı ("tarafmdan", "hir", "varhk"): küçük harfle başlayan kelimelerin
    %30'undan fazlası Zemberek'e göre geçersiz (en az 30 kelime)."""
    kel = re.findall(r"(?<![\w'’])[a-zçğıöşüâîû][a-zçğıöşüâîû]{2,}(?![\w])", " ".join(r["text"] for r in rows))
    if len(kel) < 30:
        return False
    try:
        gecersiz = sum(1 for k in kel if not DZ.gecerli_mi(k))
    except Exception:
        return False
    return gecersiz > 0.3 * len(kel)


_surya = None


def _surya_hazir():
    """Surya modelleri (bir kez yüklenir). Surya kurulu değilse ya da yüklenemezse None."""
    global _surya
    if _surya is None:
        try:
            if os.path.isdir("/data"):
                os.environ.setdefault("MODEL_CACHE_DIR", "/data/modeller/surya")  # modeller kalıcı klasörde
            os.environ.setdefault("TORCH_DEVICE", "cpu")
            import torch
            torch.set_num_threads(max(1, os.cpu_count() or 1))
            from surya.detection import DetectionPredictor
            from surya.recognition import RecognitionPredictor
            _surya = (RecognitionPredictor(), DetectionPredictor())
        except Exception as e:
            print(f"Surya yüklenemedi, Tesseract kullanılacak: {type(e).__name__}: {e}")
            _surya = False
    return _surya or None


_SURYA_DPI = 200


def _surya_satirlari(text_lines, olcek, img=None):
    """Surya satırları -> satır yapısı (PDF birimiyle). <sup>(1)</sup> dipnot işareti olur, <b> kalın bilgisi
    başlık tanımaya gider, öteki biçim işaretleri atılır."""
    rows = []
    for satir in text_lines:
        ham = satir.text or ""
        if img is not None and _AR.search(ham) and _LATIN.search(ham):  # karışık satır: Tesseract konumlarıyla diz
            x0, y0, x1, y1 = satir.bbox
            ham = _karisik_satiri_diz(ham, img.crop((max(0, int(x0) - 4), max(0, int(y0) - 4), int(x1) + 4, int(y1) + 4)))
        t = re.sub(r"<sup>\s*[(\[]?\s*(\d{1,3})\s*[)\]]?\s*</sup>", "\ue000\\1\ue001", ham)
        t = html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", t))
        t = _tekrari_at(_surya_harfleri(TS.norm(t)).strip())
        t = re.sub(r"\s+[(\[]\s*$", "", t)  # 0.5.15: sondaki tek açık parantez kalem işareti
        t = _kalem_isaretleri(t)  # 0.5.16
        t = _surya_uydurma(t)  # 0.5.29: LaTeX artığı ve uydurma İngilizce
        if len(t.strip()) <= 2 and not _LATIN.search(t) and re.fullmatch(r"[\s\u0660-\u0669\u06f0-\u06f9.\u06d4]+", t):
            continue  # "۰": Arapça rakam/nokta kırıntısı
        if not t:
            continue
        x0, y0, x1, y1 = satir.bbox
        kalin = sum(len(m) for m in re.findall(r"<b>(.*?)</b>", ham)) >= 0.8 * len(re.sub(r"<[^>]+>", "", ham))
        rows.append({"text": t, "h": (y1 - y0) * olcek, "top": y0 * olcek, "bot": y1 * olcek, "x0": x0 * olcek,
                     "x1": x1 * olcek, "n": len(t.split()), "kalin": kalin, "blok": 0, "ocr": True})
    cjk = [r for r in rows if _CJK.search(r["text"])]
    if cjk:
        # Surya boş/lekeli bölgede metin uydurabiliyor ("不可 province.", "Contract"): Çince/Japonca harfli satırlar ve
        # uydurma bölgesindeki (ilk Çince satırın biraz üstünden aşağısı) Arapçasız, kelimelerinin yarısı bile geçerli
        # olmayan satırlar atılır; bölgenin üstündeki gerçek satırlar ("1. KITAP") kalır (0.5.13)
        sinir = min(r["top"] for r in cjk) - 2 * max(r["h"] for r in cjk)
        rows = [r for r in rows if not _CJK.search(r["text"]) and
                (r["bot"] < sinir or _AR.search(r["text"]) or (_gecerli_oran(r["text"]) >= 0.5 and _harf(r["text"]) >= 5))]
        # 0.5.14: uydurma bölgesinde 5 harften kısa satır da atılır ("Carl" Zemberek'e göre geçerli bir kelime)
    elif rows and len(rows) <= 3 and sum(_harf(r["text"]) for r in rows) < 40 and \
            not any(_AR.search(r["text"]) or re.fullmatch(r"\W*\d{1,4}\W*", r["text"]) for r in rows) and (
            not any(_gecerli_oran(r["text"]) >= 0.5 for r in rows) or
            (sum(_harf(r["text"]) for r in rows) < 15 and not any(r["text"].isupper() for r in rows))):
        # boş sayfada uydurma ("Carl"): Arapçası, sayfa numarası olmayan birkaç kısa satır; ya geçerli kelimesi yok ya da
        # tamamı 15 harften az ve büyük harfli başlık değil
        rows = []
    rows = _surya_kucuk_parcalar(rows)
    rows = _surya_ayni_satir(rows)
    for r in rows:
        r["surya"] = True  # 0.5.15
    rows.sort(key=lambda r: (r["top"], r["x0"]))
    return _satir_parcalarini_birlestir(rows)


# 0.5.29: Surya boş, lekeli ya da Arapça/tablo bölgesinde uydurabiliyor: LaTeX komutları ("\\bigtriangleup \\|", "\\overline")
# ve İngilizce kalıplar ("the control of the contract of", "THE REŞİDENCE OF A REAL PLATFORM"). Türkçe kitapta İngilizce
# işlev kelimeleriyle dolu (the/of/and…) ASCII kelime dizisi atılır; satırın geri kalanı (Türkçe, Arapça) kalır.
_LATEX = re.compile(r"\\[A-Za-z]+\*?|\\[|{}()\[\],;!]|\$+")
_EN_ISLEV = {"the", "of", "and", "a", "an", "to", "in", "on", "for", "with", "by", "is", "are", "or", "at", "from", "as", "that"}


def _surya_uydurma(t):
    if "\\" in t or "$" in t:
        t = re.sub(r"\s{2,}", " ", _LATEX.sub(" ", t)).strip()
    kel = t.split()
    if len(kel) < 3:
        return t
    sade = [re.sub(r"[^\w]", "", k).lower() for k in kel]
    sil, i = set(), 0
    while i < len(kel):
        j = i
        while j < len(kel) and kel[j].isascii() and (sade[j].isalpha() or re.fullmatch(r"[\d\W]+", kel[j])):
            j += 1                                      # 0.5.30: "1000", "-" dizinin içinde kalır
        harfli = [s for s in sade[i:j] if s.isalpha()]
        if len(harfli) >= 3:
            islev = sum(1 for s in harfli if s in _EN_ISLEV)
            ikili = list(zip(harfli, harfli[1:]))
            tekrar = len(ikili) > len(set(ikili))      # uydurma kendini tekrarlar ("the control of the control of");
            ucluk = any(harfli[k] == harfli[k + 1] == harfli[k + 2] for k in range(len(harfli) - 2))  # "Animal Animal Animal"
            if (tekrar and islev >= 2 and islev / len(harfli) >= 0.3 and ({"the", "of"} & set(harfli))) or \
                    (ucluk and ({"the", "of"} & set(harfli))):  # gerçek alıntı değil
                hk = [k for k in range(i, j) if sade[k].isalpha()]
                sil.update(range(hk[0], hk[-1] + 1))  # baştaki/sondaki rakam ("âyet: 1-2") kalır
        i = j + 1 if j == i else j
    if sil:
        t = " ".join(k for n, k in enumerate(kel) if n not in sil)
    return t


_AR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşüÂÎÛâîû]")
_AYNA = {"(": ")", ")": "(", "[": "]", "]": "[", "«": "»", "»": "«", "﴿": "﴾", "﴾": "﴿"}

# 0.5.11: Surya harf düzeltmeleri. Surya Türkçe "ş" yerine Romence "ș", şapkalı "â" yerine "å"/"ä" yazabiliyor;
# aralıklı başlığın tek harfini Kiril okuyabiliyor ("т AKDIM").
_SURYA_HARF = str.maketrans({"ș": "ş", "Ș": "Ş", "å": "â", "Å": "Â", "ä": "â", "Ä": "Â"})
_KIRIL = re.compile(r"[\u0400-\u04FF]")
_KIRIL_LATIN = str.maketrans({"А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P",
                              "С": "C", "Т": "T", "Х": "X", "І": "I", "а": "a", "е": "e", "о": "o", "р": "p",
                              "с": "c", "у": "y", "х": "x", "т": "t", "і": "i"})
_CJK = re.compile(r"[\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]")


# 0.5.18: silik baskıda "ey" -> "εy" (Yunan epsilon): yalnız Latin harfli kelimenin içindeki Yunan harfi çevrilir
_YUNAN = re.compile(r"[\u0370-\u03FF]")
_YUNAN_LATIN = str.maketrans({"α": "a", "ε": "e", "ο": "o", "ι": "ı", "κ": "k", "ν": "v", "τ": "t", "ρ": "p",
                              "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
                              "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X", "Υ": "Y", "Ζ": "Z"})


def _yunan_harfleri(t):
    return re.sub(r"\S+", lambda m: m.group().translate(_YUNAN_LATIN)
                  if _YUNAN.search(m.group()) and _LATIN.search(m.group()) else m.group(), t)


def _surya_harfleri(t):
    """Surya'nın Türkçe metinde yaptığı harf karışıklıkları. Kiril harfi yalnız Latin ağırlıklı (ya da tek harflik)
    parçada Latin eşine çevrilir."""
    t = t.translate(_SURYA_HARF)
    if _YUNAN.search(t):
        t = _yunan_harfleri(t)
    if _KIRIL.search(t):
        if len(_LATIN.findall(t)) >= len(_KIRIL.findall(t)) or len(t.strip()) <= 2:
            t = t.translate(_KIRIL_LATIN)
            if len(t.strip()) == 1:
                t = t.upper()
    return t


def _gecerli_oran(t):
    """Satırdaki (3+ harfli) kelimelerin Zemberek'e göre geçerli oranı; kelime yoksa 0."""
    kel = re.findall(r"[^\W\d_]{3,}", t)
    if not kel:
        return 0.0
    try:
        return sum(1 for k in kel if DZ.gecerli_mi(k) or DZ._kelime_mi(k)) / len(kel)
    except Exception:
        return 1.0


def _surya_kucuk_parcalar(rows):
    """Surya aynı satırdaki kısa parçayı (aralıklı başlığın ilk harfi "T", madde harfi "A —") ayrı ve daha alçak bir
    satır olarak verebiliyor; yükseklik oranı şartı yüzünden _satir_parcalarini_birlestir onu tutmaz ve parça tek
    başına kalıp silinir. Kısa parça (en çok 4 işaret) dikey ortası komşu satırın içindeyse ve aradaki yatay boşluk bir
    satır yüksekliğinden azsa soldan sağa birleşir. Tek büyük harf, büyük harfli kelimeye bitişik yazılır (TAKDIM)."""
    out = [dict(r) for r in rows]
    degisti = True
    while degisti:
        degisti = False
        for a in out:
            ta = a["text"].strip()
            if not ta or len(ta.replace(" ", "")) > 4:
                continue
            orta = (a["top"] + a["bot"]) / 2
            for b in out:
                tb = b["text"].strip()
                if b is a or len(tb.replace(" ", "")) <= len(ta.replace(" ", "")) or not b["top"] <= orta <= b["bot"]:
                    continue
                hb = b["bot"] - b["top"]
                if a["x1"] <= b["x0"] + 1 and b["x0"] - a["x1"] <= hb:
                    ilk = tb.split()[0]
                    bitisik = len(ta) == 1 and ta.isupper() and ilk.isalpha() and ilk.isupper()
                    b["text"] = ta + ("" if bitisik else " ") + tb
                    b["x0"] = min(a["x0"], b["x0"])
                elif b["x1"] <= a["x0"] + 1 and a["x0"] - b["x1"] <= hb:
                    b["text"] = tb + " " + ta
                    b["x1"] = max(a["x1"], b["x1"])
                else:
                    continue
                b["n"] = len(b["text"].split())
                b["kalin"] = b["kalin"] and a["kalin"]
                out.remove(a)
                degisti = True
                break
            if degisti:
                break
    return out


# 0.5.13: Surya'ya özel kurallar
def _tekrari_at(t):
    """Surya bazen satırın bir bölümünü iki kez yazıyor ("senelerinde İstanbul'da basılan ( … senelerinde İstanbul'da
    basılan ("): 3 ya da daha çok kelimelik dizinin ikinci geçişi atılır."""
    k = t.split()
    for n in range(min(8, len(k) // 2), 2, -1):
        for i in range(len(k) - 2 * n + 1):
            for j in range(i + n, len(k) - n + 1):
                if k[i:i + n] == k[j:j + n] and _LATIN.search(" ".join(k[i:i + n])):
                    return _tekrari_at(" ".join(k[:j] + k[j + n:]))
    return t


def _surya_ayni_satir(rows):
    """Surya aynı satırdaki Arapça ibareyi ve Türkçeyi ayrı satır verebiliyor; Arapça satır yüksek olduğu için
    _satir_parcalarini_birlestir onları birleştirmez ve yukarıdan aşağı sıralamada Arapça öne geçer ("( … )" +
    "olsun) : Allah'ın Resûlü"). Biri Arapçalıysa, dikey ortası ötekinin içinde ve aradaki boşluk bir satır
    yüksekliğinden azsa soldan sağa birleşir (iki sütunlu sayfada sütunlar arası daha geniştir)."""
    out = [dict(r) for r in rows]
    degisti = True
    while degisti:
        degisti = False
        for a in out:
            for b in out:
                if b is a or not (_AR.search(a["text"]) or _AR.search(b["text"])):
                    continue
                if _AR.search(a["text"]) and _AR.search(b["text"]) and not (_LATIN.search(a["text"]) or _LATIN.search(b["text"])):
                    continue
                ya, yb = (a["top"] + a["bot"]) / 2, (b["top"] + b["bot"]) / 2
                if not (b["top"] <= ya <= b["bot"] or a["top"] <= yb <= a["bot"]):
                    continue
                sol, sag = (a, b) if a["x0"] <= b["x0"] else (b, a)
                if not (-2 <= sag["x0"] - sol["x1"] <= max(a["h"], b["h"])):
                    continue
                sol["text"] = sol["text"].rstrip() + " " + sag["text"].lstrip()
                sol["x1"] = max(sol["x1"], sag["x1"])
                sol["top"], sol["bot"] = min(a["top"], b["top"]), max(a["bot"], b["bot"])
                sol["h"] = max(a["h"], b["h"])
                sol["n"] = len(sol["text"].split())
                sol["kalin"] = a["kalin"] and b["kalin"]
                out.remove(sag)
                degisti = True
                break
            if degisti:
                break
    return out


# 0.5.15: Türkçe harfi düşmüş büyük harfli kelime ("BESINCI" -> "BEŞİNCİ"): tek geçerli aday varsa o
_TR_ESLER = {"I": "İ", "S": "Ş", "C": "Ç", "G": "Ğ", "O": "Ö", "U": "Ü", "i": "ı", "s": "ş", "c": "ç", "g": "ğ",
             "o": "ö", "u": "ü"}


def _gecerli_kelime(k):
    try:
        return bool(DZ.gecerli_mi(k) or DZ._kelime_mi(k))
    except Exception:
        return True


_I_TURKCE_BAS = ("ılık", "ılıman", "ılgın", "ırak", "ırk", "ırmak", "ısıt", "ısın", "ısır", "ıslak", "ıslan", "ıslat", "ısmarla", "ısrar",
                 "ıssız", "ışı", "ızgara", "ıhlamur", "ıvır", "ıspanak", "ızdırap")


def _buyuk_I_tercih(k):
    """0.5.38: büyük harfli geçerli kelimede I'lar İ olunca da geçerliyse: kitapta (küçük harfle) sık geçen yazım; kitapta yoksa ve
    ikisi de Türkçe kelime listesinde yoksa Osmanlıca sözlüğündeki ("ILIM" ılım değil İLİM; ILIK, IRAK kalır)."""
    if not k.isupper() or "I" not in k:
        return k
    alt = k.replace("I", "İ")
    if not _gecerli_kelime(alt):
        return k
    a, b = DZ._kucuk(k), DZ._kucuk(alt)
    kelimeler = DZ._sozluk()[0]
    if kelimeler.get(a, 10 ** 6) < kelimeler.get(b, 10 ** 6):
        return k                                       # AYNI: "aynı" listede "ayni"den sık (kitaptaki ı kaybı sayımı yanıltmasın)
    say = _kitap_sayisi() or {}
    if say.get(a, 0) or say.get(b, 0):
        return alt if say.get(b, 0) > say.get(a, 0) else k
    if a in kelimeler or a == "ısı" or a.startswith(_I_TURKCE_BAS):
        return k                                       # Türkçe listede olan ya da ı ile başlayan Türkçe kelime kalır (IRAK, ILIK, IRMAK)
    if kelimeler.get(b, 10 ** 6) < 20000:
        return alt                                     # İLK, İYİ, İSİM (Zemberek "ılk"ı kısaltma sayıyor)
    korunan = _korunan_kelimeler()
    return alt if b in korunan and a not in korunan else k   # ilim علم (Osmanlıca sözlüğünde), ılım değil


def _turkce_kelime_onar(k):
    """Geçersiz kelimede düşmüş Türkçe harfleri dener (en çok 6 yer); geçerli adaylardan en çok harfi düzelten tek
    aday varsa onu döndürür ("BESINCI" -> "BEŞİNCİ")."""
    if len(k) < 3:
        return k
    if _gecerli_kelime(k):
        return _buyuk_I_tercih(k)
    yerler = [i for i, c in enumerate(k) if c in _TR_ESLER][:6]
    if not yerler:
        return k
    import itertools
    adaylar = set()
    for secim in itertools.product((False, True), repeat=len(yerler)):
        if not any(secim):
            continue
        h = list(k)
        for i, deg in zip(yerler, secim):
            if deg:
                h[i] = _TR_ESLER[h[i]]
        a = "".join(h)
        if _gecerli_kelime(a):
            adaylar.add((sum(secim), a))
    if not adaylar:
        return k
    say = _kitap_sayisi()  # 0.5.32: kitabın gövdesinde (küçük harfle) en çok geçen yazım kazanır (CİN, ÇİN değil)
    if say:
        kucuk = [DZ._kucuk(a) for _, a in adaylar]
        puan = sorted(((say.get(kk, 0), a) for kk, (_, a) in zip(kucuk, adaylar)), reverse=True)
        if puan[0][0] > 0 and (len(puan) == 1 or puan[0][0] > puan[1][0]):
            return puan[0][1]
        if puan[0][0] == 0 and len(kucuk) > 1:  # çekimli hâli kitapta yok: kelime ailesi (CİNDEN için "cin…")
            fark = [i for i in range(len(kucuk[0])) if len({kk[i] for kk in kucuk}) > 1]
            n = max(fark[-1] + 1 if fark else 0, 3)
            puan = sorted(((_aile(say, kk[:n]), a) for kk, (_, a) in zip(kucuk, adaylar)), reverse=True)
            if puan[0][0] > 0 and puan[0][0] >= 2 * puan[1][0]:
                return puan[0][1]
    kelimeler = DZ._sozluk()[0]
    bilinen = sorted((kelimeler[DZ._kucuk(a)], a) for _, a in adaylar if DZ._kucuk(a) in kelimeler)
    if bilinen:
        return bilinen[0][1]                           # 0.5.38: Türkçe kelime listesindeki aday (İNSAN; İNŞAN değil)
    en = max(n for n, _ in adaylar)
    enler = [a for n, a in adaylar if n == en]  # Zemberek gevşek: "BESİNCİ" de geçer; en çok harfi düzelten aday
    return enler[0] if len(enler) == 1 else k


def _buyuk_baslik_onar(t):
    """Büyük harfli başlıkta harfi düşmüş kelimeler onarılır (uzunluk aynı kalır: sayfa konumları geçerli)."""
    return re.sub(r"[^\W\d_]{3,}", lambda m: _turkce_kelime_onar(m.group()) if m.group().isupper() else m.group(), t)


# 0.5.16: kalemle çizilmiş köşeli parantezler ve çizgiler Surya'da "∫", "|", "[", "]", "/" olarak okunur
def _kalem_isaretleri(t):
    t = t.replace("∫", " ")
    if "[" not in t:
        t = re.sub(r"(?<=[.,:;!?\"”»)])\s*\]+", "", t)  # "yaptırmak.]", "tamamlar. ]"
        t = re.sub(r"\s+\]+(?=\s|$)", "", t)
    if "]" not in t:
        t = re.sub(r"^\s*\[+\s*(?=[A-ZÇĞİÖŞÜÂÎÛ0-9\"“])", "", t)
    t = re.sub(r"^\s*\|+\s*(?=[A-ZÇĞİÖŞÜÂÎÛ0-9\"“])", "", t)  # "|Üçüncü kısım"
    t = re.sub(r"\s+\|+\s*$", "", t)
    t = re.sub(r"(?<=[^\W\d_])/(?=[.,;:])", "", t)  # "oruç/."
    return re.sub(r"\s{2,}", " ", t).strip()


def _harfli_madde_basligi(t):
    """"A — ZAMAN", "C - RIZIK MESELESİ", "B — İRTİKÂ (Yücelme) TABİRİ": harfle numaralanmış, büyük harfli ara başlık."""
    t = SAYFA_ISARET.sub("", t).strip()
    m = re.match(r"^[A-ZÇĞİÖŞÜ]\s?[—–-]\s?(\S.*)$", t)
    if not m or len(t) > 70 or t.endswith((".", ",", ";")):
        return False
    govde = re.sub(r"\([^()]*\)", " ", m.group(1))
    harf = [c for c in govde if c.isalpha()]
    return len(harf) >= 3 and all(c.isupper() for c in harf)


_AR_PARCA = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\u064B-\u065F﴿﴾]"
                       r"(?:[\s\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\u064B-\u065F﴿﴾:.]*"
                       r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\u064B-\u065F﴿﴾])?")


def _karisik_satiri_diz(metin, kesit=None):
    """Surya, Arapça ile Türkçenin aynı satırda olduğu satırı sağdan sola dizebiliyor ("( فليرتقوا … ) Kur'an-ı
    Kerim'in bir emri olan (") ve kelime kutuları da güvenilmez. Metin Surya'dan, yer Tesseract'tan: satırın görüntüsü
    (kesit) Türkçe okunur, her Türkçe parça ilk kelimeleriyle Tesseract kelimesine eşlenip yeri bulunur; Arapça parça
    Tesseract'ın eşleşmeyen (okuyamadığı) bölgesine konur. Parçalar soldan sağa dizilir, Arapça parça parantez içine
    alınır, kenarda ters kalmış parantez/noktalama ve satır içi tekrar ("(Fussilet 41/10)" iki kez) atılır. Bir parçanın
    yeri bulunamazsa satıra dokunulmaz."""
    if kesit is None or not (_AR.search(metin) and _LATIN.search(metin)):
        return metin
    import difflib
    import pytesseract
    parcalar, son = [], 0  # (tür, yazı)
    for m in _AR_PARCA.finditer(metin):
        if not _AR.search(m.group()):
            continue
        if metin[son:m.start()].strip():
            parcalar.append(("L", metin[son:m.start()]))
        parcalar.append(("A", m.group()))
        son = m.end()
    if metin[son:].strip():
        parcalar.append(("L", metin[son:]))
    if not any(t == "A" for t, _ in parcalar):
        return metin
    try:
        d = _tess_data(kesit, lang="tur", config="--psm 7")
    except Exception:
        return metin
    tk = [(d["left"][k], (d["text"][k] or "").strip()) for k in range(len(d["text"])) if (d["text"][k] or "").strip()]
    gen = [d["width"][k] for k in range(len(d["text"])) if (d["text"][k] or "").strip()]
    # 0.5.14: şapka ve nokta farkı yok sayılır ("Teala" = "Teâlâ", "ADİ" = "adi"); her kelime en iyi adayına eşlenir
    sade = lambda w: "".join(c for c in unicodedata.normalize("NFKD", w.lower().replace("ı", "i"))
                             if c.isalnum() and not unicodedata.combining(c))
    eslesen, yer = set(), []
    parcalar = [(t, y) for t, y in parcalar if t == "A" or re.search(r"[^\W\d_]{2}", y)]  # yalnız işaret: at
    for tur, yazi in parcalar:
        if tur == "A":
            yer.append(None)
            continue
        adaylar = []
        for w in [w for w in yazi.split() if len(sade(w)) >= 2]:
            en_iyi = None
            for k, (x, t) in enumerate(tk):
                if k in eslesen or k in {a for _, a in adaylar} or len(sade(t)) < 2:
                    continue
                oran = difflib.SequenceMatcher(None, sade(w), sade(t)).ratio()
                if oran >= 0.75 and (en_iyi is None or oran > en_iyi[0]):
                    en_iyi = (oran, x, k)
            if en_iyi:
                adaylar.append((en_iyi[1], en_iyi[2]))
        if not adaylar:
            return metin  # Türkçe parçanın yeri bulunamadı: dokunma
        eslesen.update(k for _, k in adaylar)
        yer.append(min(x for x, _ in adaylar))
    bos = [x for k, (x, t) in enumerate(tk) if k not in eslesen]
    if sum(1 for t, _ in parcalar if t == "A") == 1 and eslesen:
        # 0.5.13: tek Arapça parça. Tesseract'ın okuyamadığı kelimeler Türkçenin arasında da kalabilir (ortancayı
        # yanıltır): önce Türkçe kelimelerin kapladığı yerin DIŞINDAKİ eşleşmeyen kelimeler; hiç yoksa satırın
        # mürekkepli kısmında Türkçenin boş bıraktığı en geniş bölge
        dolu = sorted((tk[k][0], tk[k][0] + gen[k]) for k in eslesen)
        disarda = [x for k, (x, t) in enumerate(tk) if k not in eslesen and not any(a - 2 <= x <= b for a, b in dolu)]
        if disarda:
            bos = disarda
        else:
            try:
                kutu = kesit.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()
            except Exception:
                kutu = None
            sol_kenar, sag_kenar = (kutu[0], kutu[2]) if kutu else (0, getattr(kesit, "width", 0))
            aralik, bas = [], sol_kenar
            for a, b in dolu:
                if a > bas:
                    aralik.append((a - bas, (bas + a) / 2))
                bas = max(bas, b)
            if sag_kenar > bas:
                aralik.append((sag_kenar - bas, (bas + sag_kenar) / 2))
            if aralik:
                bos = [max(aralik)[1]]
    for n, (tur, _) in enumerate(parcalar):
        if tur == "A":
            if not bos:
                return metin
            yer[n] = st.median(bos)
    sirali = [p for _, p in sorted(zip(yer, parcalar), key=lambda z: z[0])]
    out = []
    for tur, yazi in sirali:
        yazi = yazi.strip()
        if tur == "A":
            ic = re.sub(r"[()﴿﴾]", " ", yazi).strip(" :.،")  # kenardaki Arapça virgül ve içteki fazla parantez
            ic = re.sub(r"\s+", " ", ic)
            out.append(("﴿ " + ic + " ﴾") if "﴿" in yazi or "﴾" in yazi else ("( " + ic + " )"))
        else:
            yazi = yazi.replace("،", ",")
            for tekrar in set(re.findall(r"\([^()]{2,40}\)", yazi)):  # satır içi tekrar: sonuncusu kalır
                while yazi.count(tekrar) > 1:
                    yazi = yazi.replace(tekrar, "", 1).strip()
            # sağdan sola dizilmenin kenara attığı işaretler: baştaki nokta cümle sonudur (sona), öteki baştaki işaret
            # ve sondaki "(" atılır; eşi olmayan "»" sondan başa "«" olur
            bas = re.match(r"^[\s:.,;)]*", yazi).group()
            yazi = yazi[len(bas):].rstrip(" (")
            if re.match(r"^-[^\W\d_]", yazi) and not yazi.endswith("-"):  # ters dizilmiş satır sonu tiresi: "-diye … tanın"
                yazi = yazi[1:] + "-"
            if "." in bas and not yazi.endswith((".", "»", ")")):
                yazi += "."
            if yazi.endswith("»") and "«" not in yazi:
                yazi = "«" + yazi[:-1].rstrip()
            if yazi.count("(") > yazi.count(")") and yazi.startswith("("):
                yazi = yazi[1:].lstrip()
            elif yazi.count(")") > yazi.count("("):  # ".melekleri)dir (" -> "(melekleri)dir"
                yazi = "(" + yazi
            if yazi:
                out.append(yazi)
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def _surya_anahtari():
    """Önbellek anahtarı: Surya sürümü ve çözünürlük değişirse eski kayıt kullanılmaz."""
    try:
        from importlib.metadata import version
        surum = version("surya-ocr")
    except Exception:
        surum = "?"
    return f"surya-{surum}-dpi{_SURYA_DPI}"


def _ocr_onbellek_klasoru(yol):
    """0.5.12: Surya'nın ham satırları sayfa sayfa saklanır; kod düzeltilip kitap yeniden işlenince OCR tekrarlanmaz.
    Klasör dosyanın İÇERİĞİNİN özetiyle adlandırılır (aynı dosya yeniden yüklense de bulunur). OCR_ONBELLEK=0 kapatır."""
    kok = os.environ.get("OCR_ONBELLEK", os.path.join(os.environ.get("DATA_DIR", "/data"), "ocr_onbellek"))
    if kok.strip().lower() in ("", "0", "kapali", "kapalı"):
        return None
    try:
        h = hashlib.sha1()
        with open(yol, "rb") as f:
            for parca in iter(lambda: f.read(1 << 20), b""):
                h.update(parca)
        return os.path.join(kok, h.hexdigest()[:20])
    except OSError:
        return None


def _onbellek_oku(klasor, i, anahtar):
    """Sayfanın kayıtlı ham satırları [(metin, (x0, y0, x1, y1))] ya da None (yok, bozuk ya da başka sürüm)."""
    if not klasor:
        return None
    try:
        import json
        with open(os.path.join(klasor, f"s{i + 1:04d}.json"), encoding="utf-8") as f:
            kayit = json.load(f)
        if kayit.get("anahtar") != anahtar:
            return None
        return [(str(t), tuple(float(v) for v in b)) for t, b in kayit["satirlar"]]
    except Exception:
        return None


def _onbellek_yaz(klasor, i, anahtar, text_lines, pdf_adi=""):
    """Ham Surya satırları yazılır (geçici dosya + yeniden adlandırma: yarım dosya kalmaz). Yazılamazsa (salt okunur
    klasör, dolu disk) sessizce geçilir: önbellek yalnız hız içindir."""
    if not klasor:
        return
    try:
        import json
        os.makedirs(klasor, exist_ok=True)
        if pdf_adi and not os.path.exists(os.path.join(klasor, "kaynak.txt")):
            with open(os.path.join(klasor, "kaynak.txt"), "w", encoding="utf-8") as f:
                f.write(pdf_adi + "\n")
        kayit = {"anahtar": anahtar, "sayfa": i + 1,
                 "satirlar": [[s.text or "", [round(float(v), 2) for v in s.bbox]] for s in text_lines]}
        hedef = os.path.join(klasor, f"s{i + 1:04d}.json")
        with open(hedef + ".tmp", "w", encoding="utf-8") as f:
            json.dump(kayit, f, ensure_ascii=False)
        os.replace(hedef + ".tmp", hedef)
    except Exception as e:
        print(f"OCR önbelleğine yazılamadı (sayfa {i + 1}): {type(e).__name__}: {e}")


def _surya_sayfalar(yol, sayfalar, ilerleme=None, grup=4):
    """Sayfaları Surya ile okur (tek süreçte, dörder sayfa). {sayfa: (satırlar, genişlik, yükseklik)}; okunamayan
    sayfa sonuçta yer almaz (Tesseract'a kalır). 0.5.12: önbellekteki sayfalar Surya'ya gitmez; ham satırlar
    önbellekten okunup aynı işlemden (_surya_satirlari) geçer, yani kod düzeltmeleri bunlara da uygulanır."""
    if not sayfalar:
        return {}
    import types
    import fitz
    from PIL import Image
    doc = fitz.open(yol)
    olcek = 72 / _SURYA_DPI
    klasor = _ocr_onbellek_klasoru(yol)
    anahtar = _surya_anahtari()

    def resim(i):
        pix = doc[i].get_pixmap(dpi=_SURYA_DPI)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    out, kalan = {}, []
    for i in sayfalar:
        ham = _onbellek_oku(klasor, i, anahtar)
        if ham is None:
            kalan.append(i)
            continue
        satirlar = [types.SimpleNamespace(text=t, bbox=b) for t, b in ham]
        try:  # karışık (Arapça + Türkçe) satır varsa dizme için sayfa resmi gerekir
            img = resim(i) if any(_AR.search(s.text) and _LATIN.search(s.text) for s in satirlar) else None
            out[i] = (_surya_satirlari(satirlar, olcek, img), doc[i].rect.width, doc[i].rect.height)
        except Exception as e:
            print(f"Önbellekteki sayfa {i + 1} işlenemedi, yeniden okunacak: {type(e).__name__}: {e}")
            kalan.append(i)
    onbellekten = len(out)
    if ilerleme and onbellekten:
        ilerleme(f"OCR önbellekten: {onbellekten}/{len(sayfalar)} sayfa")
    if not kalan:
        return out
    model = _surya_hazir()
    if not model:
        return out
    rec, det = model
    ek = f" (önbellekten {onbellekten})" if onbellekten else ""
    for k in range(0, len(kalan), grup):
        parca = kalan[k:k + grup]
        try:
            resimler = [resim(i) for i in parca]
            sonuc = rec(resimler, det_predictor=det, sort_lines=True, math_mode=False)
            for i, s, img in zip(parca, sonuc, resimler):
                _onbellek_yaz(klasor, i, anahtar, s.text_lines, os.path.basename(yol))
                out[i] = (_surya_satirlari(s.text_lines, olcek, img), doc[i].rect.width, doc[i].rect.height)
        except Exception as e:
            print(f"Surya {parca} sayfalarında hata, Tesseract'a kalıyor: {type(e).__name__}: {e}")
        if ilerleme:
            ilerleme(f"OCR (Surya): sayfa {min(k + grup, len(kalan))}/{len(kalan)}{ek}")
    return out


def _cilt_arasi(rows, w, h):
    """Yatay sayfada iki kitap sayfası yan yana mı (kitap açık taranmış): hiçbir satırın üstünden geçmediği, ortaya
    yakın boş dikey şeridin ortası; yoksa None."""
    if w <= h * 1.1:
        return None
    yazili = [r for r in rows if _harf(r["text"]) >= 3]
    if len(yazili) < 6:
        return None
    bos = [g for g in range(int(w * 0.3), int(w * 0.7) + 1)
           if not any(r["x0"] < g - 1 and r["x1"] > g + 1 for r in yazili)]
    seritler, bas = [], None
    for k, g in enumerate(bos):
        if bas is None:
            bas = g
        if k + 1 == len(bos) or bos[k + 1] != g + 1:
            seritler.append((bas, g))
            bas = None
    seritler = [(a, b) for a, b in seritler if b - a >= 6]
    if not seritler:
        return None
    a, b = min(seritler, key=lambda s: abs((s[0] + s[1]) / 2 - w / 2) - (s[1] - s[0]) / 4)
    g = (a + b) / 2
    sol, sag = sum(1 for r in yazili if r["x1"] <= g), sum(1 for r in yazili if r["x0"] >= g)
    return g if sol >= 3 and sag >= 3 else None


def _cift_sayfalari_bol(sayfalar):
    """Kitap açık taranmış (her PDF sayfasında iki kitap sayfası) PDF'lerde her yatay sayfa cilt arasından ikiye
    bölünür; sağ yarının satırları sola kaydırılır. Sıra: Latin yazılı kitapta sol-sağ, Arapça yazılıda sağ-sol.
    Döndürür: (yeni sayfa listesi, [(PDF'teki sırası, yarısı)])."""
    yeni, kaynak = [], []
    for i, (rows, w, h, ocr) in enumerate(sayfalar):
        g = _cilt_arasi(rows, w, h)
        if g is None:
            yeni.append((rows, w, h, ocr))
            kaynak.append((i, None))
            continue
        sira = lambda r: (r["top"], r["x0"])  # tek sütunlu kitap sayfası: yukarıdan aşağı (Tesseract iki sayfanın
        # satırlarını birleştirip bölünmüşse sağ yarının satırları karışık sırada gelir)
        sol = sorted((r for r in rows if (r["x0"] + r["x1"]) / 2 < g), key=sira)
        sag = sorted((dict(r, x0=r["x0"] - g, x1=r["x1"] - g) for r in rows if (r["x0"] + r["x1"]) / 2 >= g), key=sira)
        metin = " ".join(r["text"] for r in rows)
        sagdan = len(re.findall(r"[\u0600-\u06FF]", metin)) > len(re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]", metin))
        yarilar = [(sag, w - g), (sol, g)] if sagdan else [(sol, g), (sag, w - g)]
        for k, (rs, ww) in enumerate(yarilar):
            yeni.append((rs, ww, h, ocr))
            kaynak.append((i, k))
    return yeni, kaynak


def _pdf_kapak(doc):
    """Kitabın kendi kapağı: ilk 3 sayfadan ilk dolu (boş/düz renk olmayan) sayfanın görüntüsü (JPEG)."""
    try:
        from PIL import Image, ImageStat
        for i in range(min(3, len(doc))):
            page = doc[i]
            pix = page.get_pixmap(dpi=max(72, int(72 * 1600 / max(page.rect.height, 1))))
            img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            if max(ImageStat.Stat(img.convert("L")).stddev) < 8:
                continue  # boş ya da düz renk sayfa
            b = io.BytesIO()
            img.save(b, "JPEG", quality=85, optimize=True)
            return (b.getvalue(), "image/jpeg")
    except Exception:
        pass
    return None


def _harf_farki(a, b):
    """İki yazı arasındaki harf farkı (Levenshtein)."""
    onceki = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        simdi = [i]
        for j, cb in enumerate(b, 1):
            simdi.append(min(onceki[j] + 1, simdi[j - 1] + 1, onceki[j - 1] + (ca != cb)))
        onceki = simdi
    return onceki[-1]


def _icindekiler_basligi(t):
    """'İÇİNDEKİLER', 'İçindekiler:', 'FİHRİST' (büyük İ'nin küçültülmesindeki birleşik nokta dahil); bozuk OCR
    ('iONDEKİ LER') en çok 2 harf farkla."""
    t = "".join(c for c in unicodedata.normalize("NFKD", t.strip(" .:")) if not unicodedata.combining(c))
    t = t.lower().replace("ı", "i")
    if t in ("icindekiler", "fihrist", "contents", "table of contents"):
        return True
    sik = re.sub(r"[\W\d_]", "", t)
    return 8 <= len(sik) <= 14 and _harf_farki(sik, "icindekiler") <= 2


def _icindekiler_sayfasi(rows):
    """Basılı içindekiler sayfası mı: başlığında İçindekiler/Fihrist ya da satırlarının çoğu sayfa numarasıyla bitiyor."""
    if not rows:
        return False
    if any((TS.ICINDEKILER.search(r["text"]) and len(r["text"]) < 40) or _icindekiler_basligi(r["text"]) for r in rows[:4]):
        return True
    return len(rows) >= 6 and sum(1 for r in rows if TS.NOKTALI.search(r["text"])) >= 0.6 * len(rows)


# ======================= PDF: sayfa düzeyinde ayıklama =======================
_UST_BILGI_NO = re.compile(r"^(\d{1,4})\s+\S.{0,70}$|^.{1,70}\S\s+(\d{1,4})$")


def _sayfa_no_ve_kenar(rows, h):
    """Basılı sayfa numarasını bulur, sayfa numarası satırlarını çıkarır. (no, kalan satırlar)"""
    no, kalan, tahmin = None, [], None
    # 0.5.15: Surya'da üst bilgi her sayfada farklı okunabilir ("Dinde Kırk Prensip", "Dunde Kirk Prensip") ve tekrar eden
    # satır diye tanınmaz: sayfanın üstündeki numara satırıyla aynı hizadaki kısa satırlar üst bilgidir (kalemle
    # eklenmiş not da dahil). Numara satırının kendisi aşağıda sayfa numarası olarak okunur.
    ust_no = [r for r in rows if r.get("surya") and r["top"] < h * 0.12 and r["h"] >= 6 and
              re.fullmatch(r"\W*\d{1,4}\W*", _rakam(r["text"]))]
    if ust_no:
        n = ust_no[0]
        bant = (n["top"] - (n["bot"] - n["top"]), n["bot"] + (n["bot"] - n["top"]))
        rows = [r for r in rows if r is n or not (r.get("surya") and len(r["text"]) <= 80 and
                                                  bant[0] <= (r["top"] + r["bot"]) / 2 <= bant[1])]
    for r in rows:
        kenar = r["top"] < h * 0.12 or r["bot"] > h * 0.88
        t = _rakam(r["text"].strip())
        if kenar and TS.PAGE_NUM.match(t):
            no = no or re.sub(r"[^\divxlcdm]", "", t.lower())
            continue
        if kenar and r["n"] <= 12:
            m = _UST_BILGI_NO.match(t)
            if m and tahmin is None:
                tahmin = m.group(1) or m.group(2)
        kalan.append(r)
    return no or tahmin, kalan  # 0.5.15: kesin numara satırı öncelikli


def _satir_gruplari(rows):
    """Satırlar yukarıdan aşağı, aynı yükseklikteki parçalar bir grupta: [[satır, …], …]."""
    gruplar = []
    for r in sorted(rows, key=lambda r: r["top"]):
        if gruplar and r["top"] < (gruplar[-1][0]["top"] + gruplar[-1][0]["bot"]) / 2:
            gruplar[-1].append(r)
        else:
            gruplar.append([r])
    return gruplar


def _ust_blok(rows, h, ara_ort):
    """Sayfanın üstünde gövdeden boşlukla ayrılmış kısa satır bloğu (üst bilgi adayı) ya da None. Blok: sayfanın üst %12'sinde
    başlayan en çok 3 grup; altındaki boşluk en az yarım satır ve kitabın olağan satır arası boşluğunun (ara_ort) iki katı."""
    gruplar = _satir_gruplari(rows)
    if len(gruplar) < 4:
        return None
    boylar = sorted(r["bot"] - r["top"] for r in rows)
    satir = boylar[len(boylar) // 2]
    ust = lambda g: min(r["top"] for r in g)
    alt = lambda g: max(r["bot"] for r in g)
    esik = max(0.5 * satir, 2 * ara_ort)
    j = next((j for j in range(min(3, len(gruplar) - 1)) if ust(gruplar[j]) <= h * 0.12
              and ust(gruplar[j + 1]) - alt(gruplar[j]) >= esik), None)
    if j is None:
        return None
    # "_6" / "Kitabu'I-Burhin": numara satırının altındaki kısa üst bilgi de bloğa girer (altında daha büyük boşluk varsa)
    while (j + 2 < len(gruplar) and j < 2 and ust(gruplar[j + 1]) <= h * 0.12 and sum(r["n"] for r in gruplar[j + 1]) <= 6
           and ust(gruplar[j + 2]) - alt(gruplar[j + 1]) > ust(gruplar[j + 1]) - alt(gruplar[j])):
        j += 1
    blok = [r for g in gruplar[:j + 1] for r in g]
    if alt(blok) > h * 0.16 or sum(r["n"] for r in blok) > 15:
        return None
    return blok


def _sayfa_ust_bilgileri(satirlar, sayfalar, nolar):
    """0.5.44 (ana metin planı adım 4, sayfa katmanı): konumla bulunan sayfa üst bilgisi. Sayfanın üstündeki, gövdeden
    boşlukla ayrılmış kısa satır bloğu (_ust_blok) üst bilgidir, eğer (a) içinde o sayfanın basılı numarası varsa
    ("Dinde Kirk Prensip Peygambere iman etmek 41": kitap adı, bölüm adı, numara tek satır okunmuş), ya da (b) yazısı kitabın
    sayfalarının en az %10'unun üst bloğundaki yazıya benziyorsa (OCR her sayfada başka okusa da: "Kitabu'I-Burhin",
    "K i tibu ' I -Burh a n", "Dunle Kirk Prensip"). Her sayfada aynı yerde duran bölüm başlığı (önceki sayfa hep cümle sonuyla
    biter: "3. KUDSİ HADİS") üst bilgi sayılmaz. Kural kitapta en az 5 sayfada tutmazsa hiçbir şey silinmez. Satırlar yerinde
    çıkarılır; silinen sayfa sayısı döner."""
    import difflib
    sikis = lambda t: re.sub(r"[^a-zçğıöşüâîû]", "", unicodedata.normalize("NFC", _rakam(t)).lower())
    ara = sorted(min(r["top"] for r in b) - max(r["bot"] for r in a) for rows in satirlar
                 for gr in [_satir_gruplari(rows)] for a, b in zip(gr, gr[1:]))
    ara_ort = max(0, ara[len(ara) // 2]) if ara else 0
    yazi = lambda blok: " ".join(r["text"] for g in _satir_gruplari(blok) for r in sorted(g, key=lambda r: r["x0"]))

    def numarali(i, m):
        no = nolar[i] if i < len(nolar) else None
        if not no or not str(no).isdigit():
            return False
        t = _rakam(m)
        return bool(re.search(rf"(?:^|[\s•|·\-–—_]){no}(?:[\s•|·\-–—_]|\W*$)", t)) and not re.match(rf"\W*{no}\.\s", t)
    aday = {}
    for i, rows in enumerate(satirlar):
        h = sayfalar[i][2]
        blok = _ust_blok(rows, h, ara_ort)
        if not blok and len(rows) >= 4:   # numaralı üst bilgi kutusu büyük okunmuş olabilir (boşluk az görünür)
            ilk = _satir_gruplari(rows)[0]
            if (min(r["top"] for r in ilk) <= h * 0.12 and max(r["bot"] for r in ilk) <= h * 0.16
                    and sum(r["n"] for r in ilk) <= 15 and numarali(i, yazi(ilk))):
                blok = ilk
        if blok:
            aday[i] = (blok, yazi(blok))
    # benzer yazılar tek kümede (OCR farkları); küme temsilcisi en sık yazı. Sıklık ham sayfalardan sayılır (numara satırıyla
    # aynı hizadaki üst bilgiyi _sayfa_no_ve_kenar zaten çıkarmış olabilir; kitabın üst bilgisi yine tanınsın)
    say = collections.Counter()
    for i, (rows, w, h, _) in enumerate(sayfalar):
        blok = _ust_blok(rows, h, ara_ort)
        if blok:
            say[sikis(yazi(blok))] += 1
    for _, m in aday.values():
        say.setdefault(sikis(m), 0)
    temsil, kume = [], collections.Counter()

    def kumesi(k, ekle=True):
        if len(k) < 5:
            return None
        oran = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()
        for t in temsil:   # baştaki 0-3 harf OCR artığı olabilir ("_AZ Ki li b u 'I-Burhi n"); başları da benzemeli
            if any(oran(k[b:b + len(t) + 2], t) >= 0.75 and oran(k[b:b + 8], t[:8]) >= 0.75   # "Sabır Hakkındadır" ≠ "Kalp …"
                   for b in range(max(1, min(4, len(k) - 4)))):
                return t
        if ekle:
            temsil.append(k)
            return k
        return None
    esle = {}
    for k, c in say.most_common():
        esle[k] = kumesi(k)
        if esle[k]:
            kume[esle[k]] += c
    sik = {t for t, c in kume.items() if c >= max(5, 0.1 * len(satirlar))}
    if sik:
        anahtar = lambda t: esle.get(sikis(t)) or sikis(t)
        sik -= _bolum_acilislari(satirlar, sik, anahtar)
    if sik:   # kitabın üst bilgisi, kutusu büyük okunduğu için boşluğu az görünen sayfada da (Munkız s.73)
        for i, rows in enumerate(satirlar):
            if i in aday or len(rows) < 4:
                continue
            h, ilk = sayfalar[i][2], _satir_gruplari(rows)[0]
            m = yazi(ilk)
            if (min(r["top"] for r in ilk) <= h * 0.12 and max(r["bot"] for r in ilk) <= h * 0.16
                    and sum(r["n"] for r in ilk) <= 15 and kumesi(sikis(m), ekle=False) in sik):
                aday[i] = (ilk, m)
                esle[sikis(m)] = kumesi(sikis(m), ekle=False)
    sil = {i for i, (_, m) in aday.items() if numarali(i, m) or esle.get(sikis(m)) in sik}
    if len(sil) < 5:
        return 0
    for i in sorted(sil):
        blok, m = aday[i]
        satirlar[i][:] = [r for r in satirlar[i] if not any(r is b for b in blok)]
        R.silindi("sayfa üst bilgisi", f"PDF s.{i + 1}: {m}")
    return len(sil)

_CUMLE_SONU = re.compile(r"""[.!?…"”’'»):;]\s*$""")


def _bolum_acilislari(sayfa_satirlari, tekrar, anahtar):
    """0.5.22: Sayfa başında tekrar eden ama üst bilgi olmayan satırlar: her bölümün yeni sayfada başladığı kitapta bölüm
    başlığı ("1. KUDSİ HADİS", "2. KUDSİ HADİS"…) ve açılış cümlesi ("Yüce Allah (c.c) şöyle buyurmaktadır:"). Ayırt edici:
    üst bilgi devam sayfalarında da durur (önceki sayfa çoğu zaman cümle ortasında biter); bölüm açılışı ise yalnız önceki
    sayfanın metni bittiğinde gelir. Önceki sayfanın son gövde satırı (küçük puntolu dipnot hariç) en az %90 cümle sonuyla
    bitiyorsa (en az 5 kez) satır korunur."""
    def son_govde(rows):
        if not rows:
            return None
        boy = sorted(r.get("h", 0) for r in rows)[len(rows) // 2]
        for r in reversed(rows):
            if r.get("h", 0) >= 0.9 * boy and anahtar(r["text"]) not in tekrar:
                return r["text"]
        return None
    say, bitti = collections.Counter(), collections.Counter()
    for j in range(1, len(sayfa_satirlari)):
        for r in sayfa_satirlari[j][:2]:
            k = anahtar(r["text"])
            if k not in tekrar:
                continue
            son = son_govde(sayfa_satirlari[j - 1])
            if son is None:
                continue
            say[k] += 1
            if _CUMLE_SONU.search(son):
                bitti[k] += 1
    return {k for k, c in say.items() if c >= 5 and bitti[k] >= 0.9 * c}


def _tekrar_edenleri_at(sayfa_satirlari):
    """Sayfaların ilk/son satırlarında tekrar eden üst/alt bilgiler (kitap adı, bölüm adı)."""
    anahtar = lambda t: re.sub(r"[\d\W]+", " ", t).strip().lower()
    sayac = collections.Counter()
    for rows in sayfa_satirlari:
        for r in rows[:2] + rows[-2:]:
            if len(r["text"]) < 90:
                sayac[anahtar(r["text"])] += 1
    esik = max(3, int(len(sayfa_satirlari) * 0.3))
    tekrar = {k for k, c in sayac.items() if c >= esik and k}
    tekrar -= _bolum_acilislari(sayfa_satirlari, tekrar, anahtar)
    out = []
    for rows in sayfa_satirlari:
        ilk_son = {id(r) for r in rows[:2] + rows[-2:]}
        kalan = [r for r in rows if not (id(r) in ilk_son and anahtar(r["text"]) in tekrar)]
        for r in rows:
            if id(r) in ilk_son and anahtar(r["text"]) in tekrar:
                R.silindi("üst/alt bilgi satırı", r["text"])
        out.append(kalan)
    return out


def _eksik_numaralari_doldur(nolar):
    """Numarası okunamayan sayfalar: arap rakamlı sayfalardan kayma (basılı - pdf sırası) bulunup doldurulur."""
    kayma = collections.Counter(int(n) - i for i, n in enumerate(nolar) if n and n.isdigit())
    if not kayma:
        return nolar
    k, adet = kayma.most_common(1)[0]
    if adet < 2:
        return nolar
    out = []
    for i, n in enumerate(nolar):
        if n and n.isdigit():
            # yakın sayfalardaki kaymaya göre denetle (kitap ortasında boş/eksik sayfa kaymayı değiştirebilir)
            komsu = [int(m) - j for j, m in enumerate(nolar) if m and m.isdigit() and 0 < abs(j - i) <= 8]
            yerel = collections.Counter(komsu).most_common(1)[0][0] if komsu else k
            if abs(int(n) - i - yerel) > 3:
                n = None  # yanlış okunmuş (ör. 237 yerine 2877)
        out.append(n if n else (str(i + k) if i + k >= 1 else None))
    return out


# ======================= PDF: paragraflar ve başlıklar =======================
def _govde_boyu(sayfa_satirlari, ocr):
    """Gövde yazısının boyu. Katmanda en sık punto; OCR'da (yükseklik harflere göre oynar) ağırlıklı ortanca."""
    rows = [r for rs in sayfa_satirlari for r in rs if r.get("ocr") == ocr and r["n"] >= 4]
    if not rows:
        return None
    if not ocr:
        say = collections.Counter()
        for r in rows:
            say[round(r["h"] * 2) / 2] += len(r["text"])
        return say.most_common(1)[0][0]
    agir = sorted((r["h"], len(r["text"])) for r in rows)
    yari, top = sum(a for _, a in agir) / 2, 0
    for h, a in agir:
        top += a
        if top >= yari:
            return h
    return agir[-1][0]


def _baslik_mi(r, govde, genislik, kalin_oran):
    t = r["text"].strip()
    if len(t) > 90 or len(t) < 2 or t.endswith((",", ";")) or UST.search(re.sub(r"\ue000\d{1,3}\ue001\s*$", "", t)) or \
            re.search(r"[^\W\d_]-$", t):  # 0.5.15; 0.5.16: tireyle biten (kelimesi bölünmüş) satır başlık değil
        return False
    if TS.ICERIK_BASLIK.match(t) or BOLUM_NO.match(t) or _harfli_madde_basligi(t):
        return True
    arapcali = bool(_AR.search(t))  # Arapça harfler satırı yüksek gösterir: büyük punto sanılmasın
    if r["h"] >= govde * (1.4 if r.get("ocr") else 1.15) and not arapcali:
        return True
    ortada = abs((r["x0"] + r["x1"]) / 2 - genislik / 2) < genislik * 0.08 and (r["x1"] - r["x0"]) < genislik * 0.7
    if r["kalin"] and kalin_oran < 0.3 and not t.endswith(".") and (ortada or len(t) < 60):
        return True
    harfler = [c for c in t if c.isalpha()]
    if bool(harfler) and all(c.isupper() for c in harfler) and len(t) <= 50 and ortada:
        return True
    if r.get("ocr") and len(harfler) >= 8 and all(c.isupper() for c in harfler) and 2 <= len(t.split()) <= 6 and \
            len(t) <= 50 and not t.endswith(END_PUNCT) and not _AR.search(t):
        return True  # 0.5.13: "RÜYÂDA GÖRÜLMESİ" (iki satırlı başlığın ikinci satırı, ortalanmamış)
    # OCR: iki yandan da içeride, ortalanmış, noktayla bitmeyen kısa satır
    return bool(r.get("ocr")) and ortada and r["x0"] > genislik * 0.25 and len(t) <= 70 and not t.endswith(END_PUNCT) \
        and r["h"] >= govde * 1.1 and not arapcali


_KENAR_BAS = re.compile(r"^\((\d{1,3})\)\s+(?=\S)")
_KENAR_SON = re.compile(r"(?<=\S)\s+\((\d{1,3})\)\s*$")
_KENAR_TEK = re.compile(r"^\s*\((\d{1,3})\)\s*$")  # tek başına satır: "(9)"


def _kenar_numarasi_dizisi(sayfa_satirlari):
    """OCR katmanı kenar numarasını (aslın sayfa numarası gibi) satırın başına/sonuna yazmışsa ayıklar: "millet- (17)",
    "(18) edilebilen". Güvenlik: satır sınırındaki numaralar kitap boyunca düzenli artan bir dizi oluşturmalı."""
    bulunan = []
    # 0.5.29: gövdeden küçük puntolu satır (dipnot: "(1) Necm sûresi/39") kenar numarası değildir; kitap boyunca artan
    # dipnot numaraları da "dizi" oluşturduğu için siliniyor, dipnotlar numarasız kalıp kayboluyordu (Ey Oğul)
    boylar = sorted(r["h"] for rows in sayfa_satirlari for r in rows if r.get("h") and r["n"] >= 4)
    ana_boy = boylar[len(boylar) // 2] if boylar else 0
    kucuk = lambda r: ana_boy and r.get("h") and r["h"] < ana_boy * 0.9
    for rows in sayfa_satirlari:
        for r in rows:
            if kucuk(r):
                continue
            m = _KENAR_TEK.search(r["text"]) or _KENAR_BAS.search(r["text"]) or _KENAR_SON.search(r["text"])
            if m:
                bulunan.append(int(m.group(1)))
    if len(bulunan) < 8:
        return sayfa_satirlari
    artan = sum(1 for a, b in zip(bulunan, bulunan[1:]) if 0 < b - a <= 3)
    if artan < 0.7 * (len(bulunan) - 1):
        return sayfa_satirlari  # düzenli dizi değil: metnin kendi numaraları olabilir, dokunulmaz
    for rows in sayfa_satirlari:
        for r in rows:
            if kucuk(r):
                continue
            yeni = "" if _KENAR_TEK.search(r["text"]) else _KENAR_SON.sub("", _KENAR_BAS.sub("", r["text"]))
            if yeni != r["text"]:
                r["text"] = yeni
                r["n"] = len(yeni.split())
    return [[r for r in rows if r["text"].strip()] for rows in sayfa_satirlari]


_KENAR_CIPLAK_BAS = re.compile(r"^(\d{1,3})\s+(?=[^\d\s.)\]:;,-])")
_KENAR_CIPLAK_SON = re.compile(r"(?<=[^\W\d_]|[.;:!?)\]\"”’'])\s+(\d{1,3})$")   # dizindeki "65, 89" değil
_KISALTMA_SONU = re.compile(r"(?:^|[\s(\[,;])(?:(?:s|ss|sh|c|no|nr|bk|bkz|bak|vd|vol|p|pp|h|m|ö|öl|ölm)\.|cilt|sayfa)\s*$", re.I)


def _kenar_numaralari_konumla(sayfa_satirlari):
    """0.5.44 (sayfa katmanı): metin sütununun dışına taşan çıplak kenar numarası satırla tek satır okunmuş: "21 olmayan
    unsurlardı" (İslam Hukukuna Giriş: aslın sayfa numaraları sol kenarda; satır sütunun solundan 6 puntodan fazla taşar),
    sağda "… sonuç 21". Numaradan sonra nokta/parantez gelen satır (Bakara düzeni "13.Onlara", madde "1)") dokunulmaz.
    Güvenlik: bulunan numaralar kitap boyunca düzenli artan bir dizi olmalı (en az 8, %70'i 1-3 artar)."""
    bulunan = []
    for rows in sayfa_satirlari:
        govde = [r for r in rows if r["n"] >= 4]
        if len(govde) < 3:
            continue
        sol = sorted(r["x0"] for r in govde)[len(govde) // 2]
        sag = sorted(r["x1"] for r in govde)[len(govde) // 2]
        for r in rows:
            m = _KENAR_CIPLAK_BAS.match(r["text"]) if r["x0"] < sol - 6 else None
            if not m and r["x1"] > sag + 6:
                m = _KENAR_CIPLAK_SON.search(r["text"])
                if m and _KISALTMA_SONU.search(r["text"][:m.start()]):
                    m = None   # 0.5.46: "(bak., s. 123" atfın sayısı kenar numarası değil (İslam Hukuku)
            if m and r["n"] >= 4:
                bulunan.append((r, m, int(m.group(1))))
    if len(bulunan) < 8:
        return 0
    sayi = [b[2] for b in bulunan]
    if sum(1 for a, b in zip(sayi, sayi[1:]) if 0 < b - a <= 3) < 0.7 * (len(sayi) - 1):
        return 0
    for r, m, _ in bulunan:
        eski = r["text"]
        r["text"] = (eski[:m.start()] + eski[m.end():]).strip()
        r["n"] = len(r["text"].split())
        R.silindi("kenar numarası", eski)
    return len(bulunan)


def _kenar_numaralari_at(rows):
    """Metin sütununun dışında (sağ ya da sol kenarda) duran "(17)", "17" gibi numaralar: kenar notu (ör. aslın sayfa
    numarası); metne karışmasın."""
    govde = [r for r in rows if r["n"] >= 4]
    if len(govde) < 3:
        return rows
    sol = min(r["x0"] for r in govde)
    sag = max(r["x1"] for r in govde)
    return [r for r in rows if not (re.fullmatch(r"\(?\s*\d{1,4}\s*\)?", r["text"].strip()) and
                                    (r["x0"] >= sag - 2 or r["x1"] <= sol + 2))]


_ASILI_NO = re.compile(r"^\d{1,3}\s?[.)]")


def _asili_girinti(sayfa_satirlari, govde):
    """0.5.40: numaralı maddeler asılı girintili mi (Bakara meali: "2. Bu, …" sol kenarda, devam satırları numaranın sağında)?
    Kitap boyunca numaralı satırdan sonraki numarasız satırların en az %70'i aynı yerde, numaranın 0,6-4 gövde sağında ve sol kenardaki
    satırların en az %70'i numaralıysa (sol kenar, devam satırları) döner; değilse None (sıradan paragraf girintisine dokunulmaz)."""
    ciftler, sol = collections.Counter(), collections.Counter()
    for rows in sayfa_satirlari:
        for a, b in zip(rows, rows[1:]):
            if _ASILI_NO.match(a["text"]) and not _ASILI_NO.match(b["text"]):
                ciftler[(round(a["x0"]), round(b["x0"]))] += 1
    toplam = sum(ciftler.values())
    if toplam < 5:
        return None
    (a, b), n = ciftler.most_common(1)[0]
    if n < 0.7 * toplam or not (govde * 0.6 < b - a < govde * 4):
        return None
    for rows in sayfa_satirlari:
        for r in rows:
            if abs(r["x0"] - a) < govde * 0.4:
                sol[bool(_ASILI_NO.match(r["text"]))] += 1
    if sol[True] < 0.7 * (sol[True] + sol[False]):
        return None
    return (a, b)


def _sayfa_paragraflari(rows, genislik, govde, kalin_oran, bas_ayri=False, asili=None):
    """Bir sayfanın ana satırları -> [(tür, metin, boy)] (tür 'b' başlık ya da 'p').
    bas_ayri: art arda başlık satırları birleştirilmez (içindekilerden fihrist: hangisinin ne olduğunu o söyler)."""
    rows = _kenar_numaralari_at(rows)
    if not rows:
        return []
    govde_satir = [r for r in rows if abs(r["h"] - govde) < govde * 0.15]
    sol = collections.Counter(round(r["x0"]) for r in govde_satir).most_common(1)[0][0] if govde_satir else min(r["x0"] for r in rows)
    sag = max((r["x1"] for r in govde_satir), default=max(r["x1"] for r in rows))
    araliklar = [b["top"] - a["top"] for a, b in zip(rows, rows[1:]) if 0 < b["top"] - a["top"] < govde * 3]
    aralik = st.median(araliklar) if araliklar else govde * 1.4
    out, cur, onceki = [], [], None
    for r in rows:
        baslik = _baslik_mi(r, govde, genislik, kalin_oran)
        yeni = True
        if onceki is not None and cur:
            if baslik and cur[0][0] == "b" and r["top"] - onceki["top"] < aralik * 2.2 and \
                    abs(r["h"] - onceki["h"]) < (govde * 0.3 if r.get("ocr") else 0.5) and \
                    not (r.get("ocr") and BOLUM_NO.match(onceki["text"].strip())):
                yeni = False  # iki satıra bölünmüş başlık
            elif not baslik and cur[0][0] == "p":
                girinti = r["x0"] > sol + govde * 0.6
                bosluk = r["top"] - onceki["top"] > aralik * 1.55
                kisa_son = onceki["text"].endswith(END_PUNCT) and onceki["x1"] < sag - govde * 2.5
                madde = re.match(r"^\d{1,3}(?:[.)]|\s?[—–-])\s", r["text"])  # "3) ", "4 — " (0.5.13)
                if asili and not madde and _ASILI_NO.match(r["text"]) and abs(r["x0"] - asili[0]) < govde * 0.4:
                    madde = True   # 0.5.40: asılı girintili düzende sol kenardaki numara boşluksuz da madde başı ("13.Onlara")
                if not madde:
                    _m1, _m0 = _ASILI_NO.match(r["text"]), _ASILI_NO.match(cur[0][1]["text"])
                    if _m1 and _m0 and int(re.match(r"\d+", r["text"]).group(0)) == int(re.match(r"\d+", cur[0][1]["text"]).group(0)) + 1:
                        madde = True   # 0.5.40: ardışık numaralı madde, numaradan sonra boşluk yok ("10. Amel…" / "11.Gök…")
                if madde and (_KISALTMA_SONU.search(onceki["text"]) or
                              (r["text"].lstrip()[:5].find(")") > 0 and onceki["text"].count("(") > onceki["text"].count(")"))):
                    madde = False   # 0.5.46: "(bak., s." / "186) doğan": açık parantezi kapatan sayı madde başı değil (İslam Hukuku)
                yeni = girinti or bosluk or kisa_son or bool(madde)
                if asili and yeni and not bosluk and not _ASILI_NO.match(r["text"]) and abs(r["x0"] - asili[1]) < govde * 0.4 \
                        and _ASILI_NO.match(cur[0][1]["text"]):
                    yeni = False   # 0.5.40: asılı girintili numaralı madde (Bakara: "2. Bu, …" / "için bir …"): devam satırı
        if yeni and cur:
            out.append(cur)
            cur = []
        cur.append(("b" if baslik else "p", r))
        onceki = r
    if cur:
        out.append(cur)
    paras = []
    for grup in out:
        tur = grup[0][0]
        if bas_ayri and tur == "b":  # başlık bloğu satır satır: ilki "b", devamı "b+"
            for n, (_, r) in enumerate(grup):
                paras.append(("b" if n == 0 else "b+", r["text"], r["h"]))
            continue
        metin = TS.join_lines("\n".join(r["text"] for _, r in grup))
        paras.append((tur, metin, max(r["h"] for _, r in grup)))
    return paras


# ======================= 0.5.51: sayfa düzeni — resim içindeki yazılar (taslak 27 Ekim, ölçülüp 28 Ekim kuruldu) =======================
# Taranmış kitapta kitaba resim olarak konmuş gazete sayfası, belge, fotoğraf ve altındaki isim etiketi OCR'la okunup ana metne karışıyor
# (Tahrif Hareketleri: Osmanlıca gazete kupürleri, mahkeme kararı, "Hüseyin Câhid Yalçın" fotoğraf altı cümle ortasında). Surya'nın sayfa
# düzeni modeli (imajda var) resim/şekil bölgelerini bulur; içlerindeki satırlar metinden çıkar (rapor: "resim içi yazı"). Resmin olduğu
# sayfada kısa resim altı yazısı (en çok 2 satır, 15 kelime) da çıkar. Sonuç OCR önbelleğinin yanında saklanır (d0001.json…), yeniden
# işlemede model çalışmaz. DUZEN=0 kapatır. Model yoksa ya da sayfa OCR'lı değilse hiçbir şey değişmez.
_DUZEN_YUK = 1024
_duzen = None


def _duzen_hazir():
    global _duzen
    if _duzen is None:
        try:
            if os.path.isdir("/data"):
                os.environ.setdefault("MODEL_CACHE_DIR", "/data/modeller/surya")
            os.environ.setdefault("TORCH_DEVICE", "cpu")
            from surya.layout import LayoutPredictor
            _duzen = LayoutPredictor()
        except Exception as e:
            print(f"Sayfa düzeni modeli yüklenemedi (resim katmanı kapalı): {type(e).__name__}: {e}")
            _duzen = False
    return _duzen or None


def _duzen_anahtari():
    try:
        from importlib.metadata import version
        surum = version("surya-ocr")
    except Exception:
        surum = "?"
    return f"duzen-{surum}-y{_DUZEN_YUK}"


def _duzen_bolgeleri(yol, sayfalar, bilgi, ilerleme=None):
    """{sayfa sırası: [(etiket, x0, y0, x1, y1, güven)]} (PDF birimiyle) yalnız OCR'lı sayfalar için; önbellekte yoksa model çalışır."""
    if os.environ.get("DUZEN", "1") == "0" or not str(yol).lower().endswith(".pdf") or bilgi.get("ocr_motoru") != "surya":
        return {}   # yalnız Surya'yla okunmuş taranmış kitap (Tesseract'la okunan ve metin katmanlı PDF değişmez)
    ocrli = [i for i, s in enumerate(sayfalar) if s[3]]
    if not ocrli:
        return {}
    kaynak = bilgi.get("kaynak_sayfa") or []
    klasor, anahtar = _ocr_onbellek_klasoru(yol), _duzen_anahtari()
    out, eksik = {}, []
    for i in ocrli:
        ks = kaynak[i] if i < len(kaynak) else (i, None)
        if not isinstance(ks, (list, tuple)) or ks[1] is not None:
            continue   # çift sayfa taraması: yarım sayfanın koordinatları ayrı, atlanır
        try:
            import json
            with open(os.path.join(klasor, f"d{ks[0] + 1:04d}.json"), encoding="utf-8") as f:
                k = json.load(f)
            if k.get("anahtar") == anahtar:
                out[i] = [tuple(b) for b in k["bolgeler"]]
                continue
        except Exception:
            pass
        eksik.append((i, ks[0]))
    if not eksik:
        return out
    model = _duzen_hazir()
    if not model:
        return out
    import fitz
    from PIL import Image
    doc = fitz.open(yol)
    for k in range(0, len(eksik), 4):
        parca = eksik[k:k + 4]
        try:
            resimler, olcek = [], []
            for _, p in parca:
                z = _DUZEN_YUK / doc[p].rect.height
                pix = doc[p].get_pixmap(matrix=fitz.Matrix(z, z))
                resimler.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                olcek.append(1 / z)
            for (i, p), r, o in zip(parca, model(resimler), olcek):
                bol = [[b.label] + [round(v * o, 1) for v in b.bbox] + [round(float(b.confidence or 0), 3)] for b in r.bboxes]
                out[i] = [tuple(b) for b in bol]
                if klasor:
                    try:
                        import json
                        os.makedirs(klasor, exist_ok=True)
                        hedef = os.path.join(klasor, f"d{p + 1:04d}.json")
                        with open(hedef + ".tmp", "w", encoding="utf-8") as f:
                            json.dump({"anahtar": anahtar, "sayfa": p + 1, "bolgeler": bol}, f, ensure_ascii=False)
                        os.replace(hedef + ".tmp", hedef)
                    except Exception:
                        pass
        except Exception as e:
            print(f"Sayfa düzeni {[p for _, p in parca]} sayfalarında hata: {type(e).__name__}: {e}")
        if ilerleme:
            ilerleme(f"Sayfa düzeni: {min(k + 4, len(eksik))}/{len(eksik)} sayfa")
    return out


_RESIM = ("Picture", "Figure", "Handwriting")   # 0.5.51: el yazısı belge (Tahrif 1 s.393: mektup) de resimdir


def _resim_satirlari(rows, bolgeler, w, govde_boy=None):
    """0.5.51: resim/şekil bölgesinin içindeki satırlar ve resmin altındaki kısa yazı (sıralar). Bölge gövde metnine benziyorsa
    (içindeki satırların çoğu tam genişlikte, en az 6 kelimelik düz satır) model yanılmış sayılır, dokunulmaz."""
    resimler = [b for b in bolgeler if b[0] in _RESIM]
    if not resimler:
        return set()
    if sum(1 for r in rows if r["bot"] - r["top"] > r["x1"] - r["x0"]) * 2 >= len(rows):
        return set()   # 0.5.51: yan çevrilmiş (yatay basılmış) sayfa: satırlar dikey, düzen kutuları metinle örtüşmez; dokunulmaz
    icinde = lambda r, b, pay=3: b[1] - pay <= (r["x0"] + r["x1"]) / 2 <= b[3] + pay and b[2] - pay <= (r["top"] + r["bot"]) / 2 <= b[4] + pay
    genis = max((r["x1"] - r["x0"] for r in rows), default=0)
    sil = set()
    for b in resimler:
        ic = [k for k, r in enumerate(rows) if icinde(r, b)]
        if not ic:
            continue
        govde = [k for k in ic if rows[k]["n"] >= 6 and rows[k]["x1"] - rows[k]["x0"] >= 0.85 * genis]
        if len(govde) >= 3 and len(govde) >= 0.6 * len(ic):
            continue
        sil.update(ic)
    for b in bolgeler:   # resim altı yazısı: resmin olduğu sayfada kısa "Caption" bölgesi
        if b[0] != "Caption":
            continue
        ic = [k for k, r in enumerate(rows) if icinde(r, b)]
        if ic and len(ic) <= 2 and sum(rows[k]["n"] for k in ic) <= 15:
            sil.update(ic)
    if govde_boy:
        sil |= _kupur_satirlari(rows, bolgeler, w, govde_boy, icinde, sil)
    return sil


# 0.5.55: resim olarak konmuş gazete kupürü (Tahrif 3 son sayfa: "ZAMAN" logosu, "Türkiye, diyalog merkezi olma şansını yakaladı" başlığı,
# küçük puntolu haber metni "Zafer Özcan | İstanbul …"). Sayfa düzeni modeli kupürün yazılarını Text/SectionHeader sayar, Picture değil.
# Kural (yalnız resmi olan sayfada): (1) küçük yazı: resme bitişik, dar (sayfa eninin %60'ından az) bir bölgenin satırları kitabın gövde
# satır boyunun %65'inden küçükse; (2) arada kalan: üstünde ve altında resim (ya da çıkan bölge) olan başlık, ya da en çok 2 satırlık ya da
# küçük yazılı bölge; (2) yalnız sayfada (1) varsa. Gövde boyunda 3+ satırlık paragraf ve Footnote/PageHeader/PageFooter bölgeleri hiç çıkmaz.
_KUPUR_DISI = ("Footnote", "PageHeader", "PageFooter")


def _kupur_satirlari(rows, bolgeler, w, govde_boy, icinde, sil):
    resim = [b for b in bolgeler if b[0] in _RESIM]
    yazi = [b for b in bolgeler if b[0] not in _RESIM and b[0] not in _KUPUR_DISI]
    if not resim or not yazi:
        return set()
    H = max([b[4] for b in bolgeler] + [r["bot"] for r in rows])
    pay = 0.03 * H
    satir = {id(b): [k for k, r in enumerate(rows) if icinde(r, b) and k not in sil] for b in yazi}
    boy = lambda ks: sorted(rows[k]["bot"] - rows[k]["top"] for k in ks)[len(ks) // 2]

    def kucuk(b):
        ks = satir[id(b)]
        return bool(ks) and boy(ks) < 0.65 * govde_boy

    def bitisik(a, b):
        return a[1] - pay <= b[3] and b[1] - pay <= a[3] and a[2] - pay <= b[4] and b[2] - pay <= a[4]

    def ust_alt(b, kume):
        """b'nin hemen üstündeki ve altındaki bölge (x'te örtüşen) kümede mi."""
        def ortusur(a):
            return min(a[3], b[3]) - max(a[1], b[1]) >= 0.3 * min(a[3] - a[1], b[3] - b[1])
        ust = [a for a in bolgeler if a is not b and ortusur(a) and a[4] <= b[2] + pay and b[2] - a[4] <= 2 * pay]
        alt = [a for a in bolgeler if a is not b and ortusur(a) and a[2] >= b[4] - pay and a[2] - b[4] <= 2 * pay]
        return any(id(a) in kume for a in ust) and any(id(a) in kume for a in alt)

    cik = {id(b) for b in resim}
    for b in yazi:
        if kucuk(b) and b[3] - b[1] < 0.6 * w and any(bitisik(b, r) for r in resim):
            cik.add(id(b))
    if len(cik) == len(resim):
        return set()   # küçük yazı yoksa kupür değil: resimler arasındaki bölüm başlığı ("İKİNCİ BÖLÜM", Tahrif 3 s.289) kalır
    degisti = True
    while degisti:
        degisti = False
        for b in yazi:
            ks = satir[id(b)]
            if id(b) in cik or not ks:
                continue
            uygun = b[0] in ("SectionHeader", "Title") or len(ks) <= 2 or kucuk(b)
            if uygun and ust_alt(b, cik):
                cik.add(id(b)); degisti = True
    out = set()
    for b in yazi:
        if id(b) in cik:
            out.update(satir[id(b)])
    return out


# ======================= 0.5.48: dipnot çizgisi (konumla) =======================
def _sayfa_cizgileri(sayfa, en=520):
    """Sayfa resmindeki yatay ince çizgiler: [(y, x0, x1)] sayfa boyuna/enine oranla. Taramada çizgi biraz eğik olabilir:
    3 piksellik şeritte bakılır, küçük boşluklar (enin %1,5'i) birleşir. Çizginin üstü ve altı boş olmalı (yazı satırı değil);
    en az sayfa eninin %15'i uzunluğunda."""
    import fitz
    import numpy as np
    olcek = en / max(1.0, sayfa.rect.width)
    pix = sayfa.get_pixmap(matrix=fitz.Matrix(olcek, olcek), colorspace=fitz.csGRAY, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    koyu = a < 128
    H, W = koyu.shape
    if H < 20 or W < 20:
        return []
    serit = koyu[:-2] | koyu[1:-1] | koyu[2:]
    bosluk = max(2, int(W * 0.015))
    sonuc = []
    for y in np.where(serit.sum(axis=1) >= W * 0.12)[0]:
        d = np.diff(np.concatenate(([0], serit[y].astype(np.int8), [0])))
        bas, son = list(np.where(d == 1)[0]), list(np.where(d == -1)[0])
        diziler = []
        for b_, s_ in zip(bas, son):
            if diziler and b_ - diziler[-1][1] <= bosluk:
                diziler[-1][1] = s_
            else:
                diziler.append([b_, s_])
        x0, x1 = max(diziler, key=lambda z: z[1] - z[0])
        if x1 - x0 < W * 0.12:
            continue
        # şeritte dolu oran yüksek olmalı (yazı satırının kelimeleri boşluklu)
        if serit[y, x0:x1].mean() < 0.85:
            continue
        bos = lambda yy: 0 <= yy < H and koyu[yy, x0:x1].mean() < 0.15
        if bos(y - 2) and bos(y + 5):
            if sonuc and y / H - sonuc[-1][0] < 6.0 / H:
                continue   # aynı çizginin bir sonraki piksel satırı
            sonuc.append((y / H, x0 / W, x1 / W))
    return sonuc


def _dipnot_cizgileri(yol, sayfalar, bilgi):
    """0.5.48 (Tahrif Hareketleri): basılı kitapta dipnotlar gövdeden kısa bir yatay çizgiyle ayrılır. Kitap boyunca en sık
    görülen çizgi boyu (sayfaların en az %3'ünde, en az 8 sayfada aynı boy ±%1,5 ve metnin sol kenarından başlayan) dipnot
    çizgisidir; o sayfalarda çizginin altındaki her satır dipnottur (numarası okunamasa, not önceki sayfadan devam etse,
    sayfanın üst yarısında başlasa da). Çizgisi olmayan kitapta {} döner: eski kurallar aynen çalışır.
    Dönen: {sayfa sırası: çizginin PDF birimiyle yüksekliği}."""
    if os.environ.get("DIPNOT_CIZGISI", "1") == "0" or not str(yol).lower().endswith(".pdf"):
        return {}
    try:
        import fitz
        doc = fitz.open(yol)
    except Exception:
        return {}
    kaynak = bilgi.get("kaynak_sayfa") or []
    adaylar = {}
    for i, (rows, w, h, _) in enumerate(sayfalar):
        ks = kaynak[i] if i < len(kaynak) else (i, None)
        if not isinstance(ks, (list, tuple)) or ks[1] is not None or not (0 <= ks[0] < len(doc)):
            continue   # çift sayfa taraması (yarım sayfa): çizgi aranmaz
        try:
            c = _sayfa_cizgileri(doc[ks[0]])
        except Exception:
            continue
        if c:
            adaylar[i] = c
    n = len(sayfalar)
    boylar = collections.Counter(round(x1 - x0, 2) for c in adaylar.values() for _, x0, x1 in c if x1 - x0 <= 0.6)
    if not boylar:
        return {}
    # en sık boy (komşu yüzdelerle birlikte: 0,36 ve 0,37 aynı çizgi)
    tepe = max(boylar, key=lambda b: sum(boylar.get(round(b + d, 2), 0) for d in (-0.01, 0, 0.01)))
    sonuc = {}
    for i, c in adaylar.items():
        rows, w, h, _ = sayfalar[i]
        dolu = [r for r in rows if r["n"] >= 4]
        sol = min((r["x0"] for r in dolu), default=None)
        for y, x0, x1 in c:
            boy = x1 - x0
            if y < 0.12 or boy > tepe + 0.015 or boy < max(0.12, tepe * 0.4):
                continue
            if sol is not None and abs(x0 * w - sol) > w * 0.04:
                # metnin sol kenarından başlamıyor (ortalanmış süs çizgisi, başlık altı); ancak sol yanı silik çizginin sağ ucu
                # olağan çizginin bittiği yerdeyse kısmi çizgidir (aşağıda not biçimi aranır)
                if not (x0 * w > sol and abs(x1 * w - (sol + tepe * w)) <= w * 0.04):
                    continue
            if boy < tepe - 0.015:   # taramada kısmen silik çizgi: altında not biçimi aranır
                alt = [r for r in rows if r["top"] > y * h]
                ust = [r for r in rows if r["bot"] < y * h and r["n"] >= 3]
                o = lambda rs: sorted(r["h"] for r in rs)[len(rs) // 2]
                if not alt or not (re.match(r"^\s*(?:\ue000)?(?:\d{1,3}|\*{1,3})\b|^\s*[(\[]\d{1,3}[)\]]", alt[0]["text"])
                                   or (ust and o(alt) < o(ust) * 0.97)):
                    continue
            sonuc[i] = y * h
            break
    if len(sonuc) < max(8, 0.03 * n):
        return {}
    return sonuc


def _not_sirasi_guncelle(dip, durum):
    """0.5.48: dipnot numaralarının kitap boyunca sırası (satır başındaki "564 2000'e Doğru…")."""
    for r in dip:
        m = re.match(r"^\s*(?:\ue000)?(\d{1,3})(?:\ue001)?\s*[-–.]?\s+[^\W\d]|^\s*(?:\ue000)?(\d{1,3})(?:\ue001)?\s*[\"“«'‘(]", r["text"])
        if not m:
            continue
        n = int(m.group(1) or m.group(2))
        if durum["son"] < n <= durum["son"] + 6 or (n == 1 and durum["son"] >= 3):
            durum["son"] = n


def _cizgili_sayfa_ayir(rows, i, cizgi, h, g, durum):
    """0.5.48: çizgili kitapta sayfa ayrımı. Çizgisi bulunan sayfada çizgiyle; çizgisi silik/bulunamayan sayfada eski kurallar,
    onlar not bulamazsa kitabın dipnot sırasındaki sonraki numarayla başlayan satır (sayfanın alt %70'inde, sıra en az 5'e
    ulaşmış: "26 Doğuştan Günümüze Büyük İslâm Tarihi…") ve altı dipnottur."""
    if i in cizgi:
        ana, dip = _cizgiyle_ayir(rows, cizgi[i])
    else:
        ana, dip = _dipnot_ayir(rows, h, g)
        if cizgi and not dip and durum["son"] >= 5:
            for k in range(1, len(rows)):
                m = re.match(r"^\s*(?:\ue000)?(\d{1,3})(?:\ue001)?\s*[-–.]?\s+[^\W\d]", rows[k]["text"])
                if m and rows[k]["top"] > h * 0.3 and durum["son"] < int(m.group(1)) <= durum["son"] + 3:
                    ana, dip = rows[:k], rows[k:]
                    break
    if cizgi:
        _not_sirasi_guncelle(dip, durum)
    return ana, dip


def _cizgiyle_ayir(rows, y):
    """0.5.48: çizginin altındaki satırlar dipnot (satırın ortası çizginin altında)."""
    ana = [r for r in rows if (r["top"] + r["bot"]) / 2 < y]
    dip = [r for r in rows if (r["top"] + r["bot"]) / 2 >= y]
    return ana, dip


def _dipnot_ayir(rows, h, govde):
    """Önce Stüdyo'nun punto kuralı; bulunamazsa: alt yarıda büyük boşluktan sonra rakamla başlayan satırlar."""
    if not rows:
        return [], []
    # 0.5.15: "⁴ -Allah teâlânın…", "5-Eski…", "7 - Arş'ın…" (çizginin altında, numara üst simge ya da tireli): sayfanın
    # alt kısmında böyle başlayan ve numarası metinde atıf olarak geçen ilk satır. Üstünde gövdeden küçük puntolu satırlar
    # ve büyük boşluk varsa dipnot bölgesi o boşluktan başlar (önceki sayfadan taşan devam: "bildirilmiştir. (Tahrim, 6)")
    for k in range(1, len(rows)):
        m = _NOT_BASI_TIRE.match(rows[k]["text"])
        if not (m and rows[k]["top"] > h * 0.35):
            continue
        no = m.group(1) or m.group(2)
        once = " ".join(r["text"] for r in rows[:k])
        if not (("\ue000" + no + "\ue001") in once or re.search(r"[^\W\d_][.,;:!?\"”»’')]{0,3}" + no + r"(?!\d)", once)):
            continue
        bas = k
        # 0.5.16: yukarıdaki dipnot devamı: büyük boşluktan sonra, yukarısındaki gövdeden belirgin küçük puntolu blok
        # (tek tek satır yüksekliği değil: Surya'da satır yüksekliği oynar)
        for j in range(k - 1, 0, -1):
            if rows[j]["top"] < h * 0.35:
                break
            if rows[j]["top"] - rows[j - 1]["bot"] > govde * 1.5 and _kucuk_blok(rows[:j], rows[j:k], govde) and \
                    _dar_blok(rows[:k], j, govde) is not False:  # 0.5.35: ara başlık + gövde satırları (s.302) değil
                bas = j
                break
        if rows[bas]["top"] - rows[bas - 1]["bot"] > govde * 0.8:
            return rows[:bas], rows[bas:]
    surya = sum(1 for r in rows if r.get("surya")) > len(rows) / 2
    if surya:
        # 0.5.16: Surya sayfasında Stüdyo'nun punto kuralı kullanılmaz (sayfa sonundaki kısa "dirler." satırını dipnot
        # sanıyordu); yalnız önceki sayfadan taşan devamdan oluşan dipnot: alt kısımda büyük boşluktan sonra gelen,
        # gövdeden belirgin küçük puntolu blok
        for k in range(1, len(rows)):
            if rows[k]["top"] - rows[k - 1]["bot"] <= govde * 1.2:
                continue
            eski = k >= 3 and rows[k]["top"] > h * 0.45 and rows[k]["top"] - rows[k - 1]["bot"] > govde * 1.5 and \
                _kucuk_blok(rows[:k], rows[k:], govde)
            # 0.5.35: numaralı/yıldızlı not, numarası üstte atıf olarak geçiyor ve yazısı küçük ("5 Fatih…", "25. Cengiz…")
            o = lambda rs: sorted(r["h"] for r in rs)[len(rs) // 2]
            isaret = rows[k]["top"] > h * 0.45 and _isaretli_not(rows[k]["text"], " ".join(r["text"] for r in rows[:k])) \
                and o(rows[k:]) < o(rows[:k]) * 0.97
            dar = _dar_blok(rows, k, govde)
            if dar is None:  # satır aralığı ölçülemiyor: eski kural; ama tek satırlık ara başlık dipnot başı değil
                ilk_blok = _bitisik_blok(rows, k, None, govde)
                karar = (eski and (len(ilk_blok) >= 2 or k + len(ilk_blok) == len(rows))) or isaret
            elif dar:  # satır aralığı dar: dipnot; uzun dipnot devamı sayfanın üst yarısında da başlayabilir (s.69-70)
                ilk_blok = _bitisik_blok(rows, k, None, govde)
                gen = lambda rs: sorted(r["x1"] - r["x0"] for r in rs)[len(rs) // 2]
                ust_dolu = [r for r in rows[:k] if r["n"] >= 4]
                # tam genişlikte satırlar ya da numarayla başlayan not; başlık, imza, kapak yazısı, forma işareti değil
                bicim = ((ust_dolu and gen(ilk_blok) >= gen(ust_dolu) * 0.6) or
                         re.match(r"^\s*(?:\ue000\d|[(\[]?\d{1,3}(?:\s?[-–.)\]]|\s+(?=[A-ZÇĞİÖŞÜÂÎÛ]))|\*)", rows[k]["text"])) \
                    and not _buyuk_harfli(rows[k]["text"])
                karar = (bicim and (rows[k]["top"] > h * 0.45 or (rows[k]["top"] > h * 0.12 and len(rows) - k >= 6))) \
                    or eski or isaret  # biçim tutmazsa eski karar (yalnız ekleme kısıtlanır, eski dipnot kaybolmaz)
            else:  # satır aralığı gövdeninki gibi: ancak dipnot işaretiyle başlıyorsa
                karar = isaret
            if karar:
                return rows[:k], rows[k:]
        ana, dip = rows, []
    else:
        ana, dip = TS._dipnot_ayir(rows, h)
    if dip:
        return ana, dip
    for k in range(1, len(rows)):
        a, b = rows[k - 1], rows[k]
        if b["top"] > h * 0.45 and b["top"] - a["bot"] > govde * 2.5 and re.match(r"^\d{1,3}[\s.)]", b["text"]):
            return rows[:k], rows[k:]
    # "(2) İnsan Sûresi, Âyet: 22": parantezli numara, metinle aynı punto, boşluk küçük (ayırma çizgisi). Şart: aynı
    # numara sayfanın metninde atıf olarak geçmeli ("…bolmaz. (2)"); sayfa altındaki numaralı madde dipnot sanılmasın
    for k in range(1, len(rows)):
        a, b = rows[k - 1], rows[k]
        m = _NOT_BASI.match(b["text"])
        if m and b["top"] > h * 0.55 and b["top"] - a["bot"] > govde * 0.8 and \
                _atif_var(" ".join(r["text"] for r in rows[:k]), m.group(1)):
            return rows[:k], rows[k:]
    return rows, []


def _kucuk_blok(ust, alt, govde):
    """0.5.16: alt satırların ortanca yüksekliği hem üstteki gövde satırlarınınkinden (başlıklar sayılmaz) hem sayfanın
    ortanca satır yüksekliğinden belirgin küçük mü (dipnot puntosu)."""
    ust = [r for r in ust if r["h"] <= govde * 1.25]
    if not ust or not alt:
        return False
    o = lambda rs: sorted(r["h"] for r in rs)[len(rs) // 2]
    return o(alt) < o(ust) * 0.9 and o(alt) < govde * 0.95


def _bitisik_blok(rows, bas, son, govde):
    """0.5.35: rows[bas:son] içinde bas'tan ileri (son None) ya da son'dan geri (bas None) boşluksuz uzanan satırlar."""
    if son is None:
        j = bas + 1
        while j < len(rows) and rows[j]["top"] - rows[j - 1]["bot"] <= govde * 1.2:
            j += 1
        return rows[bas:j]
    j = son - 1
    while j > 0 and rows[j]["top"] - rows[j - 1]["bot"] <= govde * 1.2:
        j -= 1
    return rows[max(j, 0):son]


def _satir_araligi(rows, govde):
    """0.5.35: dolu satırların (en az 3 kelime, başlık boyunda değil) art arda üstleri arasındaki ortanca uzaklık; ölçülemezse
    None. Surya'da satır yüksekliği harflere göre çok oynar (Dinde Kırk Prensip: dipnot 14-21, gövde 17-26 pt), satır
    aralığı oynamaz (gövde 26-29, dipnot 21 pt)."""
    dolu = [r for r in rows if r["n"] >= 2 and r["h"] <= govde * 1.5 and not _arapca_satir(r["text"])
            and not _buyuk_harfli(r["text"])]
    farklar = sorted(b["top"] - a["top"] for a, b in zip(dolu, dolu[1:])
                     if 0 < b["top"] - a["top"] < 1.8 * max(a["h"], b["h"]))
    return farklar[len(farklar) // 2] if farklar else None


def _dar_blok(rows, k, govde):
    """0.5.35: rows[k]'den başlayan bitişik blok, hemen üstündeki bitişik bloktan belirgin dar satır aralıklı mı (dipnot).
    Yalnız ilk bitişik blok ölçülür (altındaki gerçek dipnotlar başlıktan sonraki gövdeyi dar göstermesin); üstte de yalnız
    son bitişik blok (başlıklar ölçüyü bozmasın). Ölçülemezse None."""
    alt = _bitisik_blok(rows, k, None, govde)
    pa, ust, pu, son = _satir_araligi(alt, govde), [], None, k
    for _ in range(4):  # üstte ölçülebilen ilk blok (başlık, âyet satırı, tek satır atlanır)
        if son <= 0:
            break
        ust = _bitisik_blok(rows, None, son, govde)
        pu = _satir_araligi(ust, govde)
        if pu is not None:
            break
        son -= len(ust)
    if pu is None or pa is None:
        return None
    o = lambda rs: sorted(r["h"] for r in rs)[len(rs) // 2]
    # dipnot sayfanın altındadır: dar blok sayfanın (ya da verilen satırların) sonuna kadar uzanmalı
    return pa < pu * 0.88 and o(alt) <= o(ust) and k + len(alt) == len(rows)


def _buyuk_harfli(t):
    """0.5.35: başlık satırı: harflerin çoğu büyük ("YOL GİDENLERİN", "ÖNSÖZ")."""
    harf = [c for c in t if c.isalpha()]
    return len(harf) >= 3 and sum(1 for c in harf if c.isupper()) > len(harf) * 0.7


def _arapca_satir(t):
    """0.5.35: satırın harflerinin çoğu Arap harfi mi (satır aralığı ölçüsüne katılmaz)."""
    harf = [c for c in t if c.isalpha()]
    return bool(harf) and sum(1 for c in harf if "\u0600" <= c <= "\u06FF") > len(harf) / 2


def _isaretli_not(ilk, ust_metin):
    """0.5.35: satır dipnot işaretiyle başlıyor ve işaret üstteki metinde atıf olarak geçiyor mu ("2 Habib…" / "olunur2",
    "* Cahiliye…" / "giymezse *")."""
    m = re.match(r"^\s*(?:\ue000(\d{1,3})\ue001|[(\[]?(\d{1,3})[)\]]?(?=[\s.\-–])|(\*{1,3}))", ilk)
    if not m:
        return False
    if m.group(3):
        return m.group(3) in ust_metin
    no = m.group(1) or m.group(2)
    return ("\ue000" + no + "\ue001") in ust_metin or bool(
        re.search(r"[^\W\d_][.,;!?\"”»’')]{0,3}\s?[(\[]?" + no + r"(?!\d)", ust_metin))  # ":" değil ("vardır: 1." listedir)


_NOT_BASI_TIRE = re.compile(r"^\s*(?:\ue000(\d{1,3})\ue001\s*[-–]?|(\d{1,3})\s?[-–])\s*[\"“«'‘]?[^\W\d]")  # 0.5.15/16
_NOT_BASI = re.compile(r"^\s*[(\[]\s?(\d{1,3}|\*{1,3})\s?[)\]]\s*\S")  # 0.5.14: "(*)" yıldızlı dipnot da


_BENZER_ATIF = re.compile(r"(?<=[^\s(\[])\s?[(\[]\s?([IİlıiL|!Oo]{1,2})\s?[)\]]")  # OCR: "(1)" -> "(İİ)"


def _atif_var(metin, no):
    """Metinde "(no)" atıf olarak (bir kelimenin ya da noktalamanın ardından) geçiyor mu. Rakam OCR'da harfe dönmüş
    olabilir ("(İİ)"): metinde tek bir rakama benzeyen parantezli işaret varsa o da sayılır."""
    if re.search(r"[^\s(\[]\s?[(\[]\s?" + re.escape(str(no)) + r"\s?[)\]]", metin):
        return True
    if "\ue000" + str(no) + "\ue001" in metin:  # Surya üst simgesi (0.5.11)
        return True
    return len(_BENZER_ATIF.findall(metin)) == 1


_SAHTE_UST = re.compile(r"(?<=[^\W\d_][.,;:])\s?[!|?'’”\"°](?=\s|$)")
_SON_ISARET = re.compile(r"(?<=[.!?…])\s+['’‘\"”|°]$")


# 0.5.52: tırnaktan sonra gelen (üst simgesi tırnağa karışmış) dipnot numarası: 'olmuştur. "214', 'nüsha). ''335', 'dedi."238'.
# Yalnız sayfada o numaralı not varsa bağlanır; tırnak bir açılmış tırnağın kapanışı değilse (artık) silinir.
TIRNAK_NO = re.compile(r"(?<=[^\W\d_]|[.,;:!?)…])(\s?)([\"”'’]{1,2})(\d{1,3})(?=[\s.,;:!?)]|$)")


def _tirnak_no_bagla(m, metin, sayfa_notu, baglanan, bagla):
    no = int(m.group(3))
    if no not in sayfa_notu or sayfa_notu[no] in baglanan:
        return m.group(0)
    ref = bagla(re.match(r"(\d+)", str(no)))
    once = metin[:m.start()]
    if _tirnak_esli(once, m.group(2)[-1]):
        return m.group(1) + m.group(2) + ref
    return ref


def _tirnak_esli(once, k):
    """Paragraf sonundaki işaret, önceden açılmış bir tırnağın kapanışı mı (gerçek tırnak)?"""
    if k == "”":
        return once.count("“") > once.count("”")
    if k == '"':
        return once.count('"') % 2 == 1
    if k in "’'":
        return once.count("‘") > once.count("’")
    return False


def _okunamayan_ust_simge(metin, sayfa_notu, baglanan):
    """OCR üst simge numarasını çoğu zaman !, ?, ’ ya da ” okur. Noktadan sonra gelen böyle bir işaret, sayfada
    bağlanmamış tek dipnot varsa ona bağlanır. Tırnak ancak eşi yoksa (paragrafta açılmış tırnak yoksa) işaret sayılır."""
    for m in _SAHTE_UST.finditer(metin):
        k = m.group(0)
        once = metin[:m.start()]
        if k in "”\"" and (once.count("“") > once.count("”") or once.count('"') % 2 == 1):
            continue  # açılmış bir tırnağın kapanışı: gerçek tırnak
        if k in "’'" and once.count("‘") > once.count("’"):
            continue
        gid = next(g for g in sayfa_notu.values() if g not in baglanan)
        baglanan.add(gid)
        return metin[:m.start()] + "{{" + gid + "}}" + metin[m.end():]
    return metin


def _liste_devami(parca, no, bag):
    """0.5.52: dipnotun içindeki numaralı liste ("7 … Bunlar: 1- Hz. Ebubekir … 12- …" ve sonraki sayfada "13- …"): satır
    "N-"/"N."/"N)" ile başlıyor ve notun (ya da önceki sayfadaki son notun) içinde bir önceki madde ("N-1-") varsa liste maddesidir,
    yeni dipnot değildir."""
    if no < 2 or not re.match(r"^\d{1,3}\s?[-–.)]", parca):
        return False
    return bool(re.search(r"(?:^|\s)" + str(no - 1) + r"\s?[-–.)]\s?[^\W\d]", bag or ""))


def _notlari_bol(dip_paras, onceki_metin=""):
    """Dipnot paragrafları -> [(numara ya da None (devam), metin)]. onceki_metin: önceki sayfanın son notu (0.5.52)."""
    out = []
    for p in dip_paras:
        p = UST.sub(r"\1 ", p)
        for parca in re.split(r"(?<![,;:])\s(?=\d{1,3}[\s.)]+[^\W\d])|\s(?=[(\[]\d{1,3}[)\]]\s*[^\W\d])"
                              r"|\s(?=[(\[]\*{1,3}[)\]])|(?<![,;:])\s(?=\d{1,3}\s?[-–]\s?[^\W\d])", p):
            # 0.5.15: "5-Eski", "4 -Allah"; virgülden sonraki sayı ("(Tahrim, 6) Allah") dipnot başı değildir
            parca = parca.strip()
            if not parca:
                continue
            yildiz = re.match(r"^[(\[](\*{1,3})[)\]]\s*(.*)$", parca, re.S)
            if yildiz:  # 0.5.14: "(*)" -> 901, "(**)" -> 902 (metindeki "(*)" atfı aynı numarayla bağlanır)
                out.append((900 + len(yildiz.group(1)), yildiz.group(2).strip()))
                continue
            m_par = re.match(r"^[(\[](\d{1,3})[)\]]\s*(.*)$", parca, re.S)
            m = m_par or re.match(r"^(\d{1,3})(?:\s?[-–]\s?|[\s.)]+)[-–]?\s?(.*)$", parca, re.S)
            onceki = out[-1][0] if out else None
            if m and not m_par and _liste_devami(parca, int(m.group(1)), out[-1][1] if out else onceki_metin):
                if out:
                    out[-1] = (out[-1][0], out[-1][1] + " " + parca)
                else:
                    out.append((None, parca))
                continue
            # 0.5.13: dipnot içindeki sayı ("zamanımızdan 850 sene evvel") yeni dipnot değildir: çıplak sayı ancak
            # sıradaki numaraysa, parantezli numara önceki numaradan biraz büyükse yeni dipnot sayılır
            if m and (onceki is None or (onceki >= 900 and m_par and int(m.group(1)) == 1) or
                      (onceki < 900 and (int(m.group(1)) == onceki + 1 or
                                         (m_par and onceki < int(m.group(1)) <= onceki + 3)))):
                out.append((int(m.group(1)), m.group(2).strip()))
            elif out:
                out[-1] = (out[-1][0], out[-1][1] + " " + parca)
            else:
                out.append((None, parca))
    return out


# ======================= PDF: basılı içindekilerden fihrist =======================
# (?>...) atomik: uzun nokta dizisinde üstel geri izleme olmasın (Kur'an Çevirilerinin Dünyası, iki sütunlu içindekiler)
_TOC_SATIR = re.compile(r"^(?P<t>.*?\S)\s*(?:(?>(?:…\s?|(?:[.·•_]\s?){2,})+)[^\d]{0,15}?|\s)\s*(?P<n>\d{1,4})[\s,;'’`]{0,4}$")
_TOC_NOKTALI = re.compile(r"^(?P<t>.*?[^\W\d_].*?)\s*(?:[.…·•_]\s?){3,}")
_TOC_ROMA = re.compile(r"^(?P<t>.*?\S)\s*(?>(?:…\s?|(?:[.·•_\-–]\s?){2,})+)\s*(?P<n>[ivxlcdmIVXLCDM]{1,7})\s*$")
_TOC_ATLA = re.compile(r"^(sayfa|sahife|s\.|page|pp?\.)$", re.I)


def _toc_temiz(t):
    """Başlık yazısı: sondaki nokta dizisi / OCR kırıntısı atılır."""
    t = re.sub(r"\s*(?:…|(?:[.·•_]\s?){2,}).*$", "", t)
    return t.strip(" .:-–—·•_…")


def _ayni_satir(rows):
    """Aynı satırdaki parçalar birleşir: OCR katmanı başlığı ve sayfa numarasını ayrı satır (çoğu zaman farklı boyda)
    yazmış olabilir. Ölçüt dikey örtüşme; sağda uzakta duran numaranın önüne '…' konur (nokta dizisi yerine)."""
    gruplar = []
    for r in sorted(rows, key=lambda r: (r["top"] + r["bot"]) / 2):
        g = gruplar[-1] if gruplar else None
        if g:
            ust, alt = max(g["top"], r["top"]), min(g["bot"], r["bot"])
            if alt - ust > 0.5 * min(g["bot"] - g["top"], r["bot"] - r["top"]):
                g["p"].append(r)
                g["top"], g["bot"] = min(g["top"], r["top"]), max(g["bot"], r["bot"])
                continue
        gruplar.append({"p": [r], "top": r["top"], "bot": r["bot"]})
    out = []
    for g in gruplar:
        ps = sorted(g["p"], key=lambda r: r["x0"])
        yazi = ps[0]["text"]
        for a, b in zip(ps, ps[1:]):
            uzak = b["x0"] - a["x1"] > 3 * max(a["h"], 5)
            yazi += (" … " if uzak and TS.PAGE_NUM.match(b["text"].strip()) else " ") + b["text"]
        harfli = [r for r in ps if _harf(r["text"]) >= 2]
        out.append(dict(ps[0], text=yazi, x1=ps[-1]["x1"], top=g["top"], bot=g["bot"],
                        h=harfli[0]["h"] if harfli else ps[0]["h"]))
    return out


_TOC_NO_KARAKTER = "0123456789ivxlcdmIVXLCDM"


def _ocr_icindekiler(yol, i, dil):
    """Taranmış içindekiler sayfası. Tesseract nokta dizili satırları olağan kipte atlar ya da birleştirir; seyrek metin
    kipi (--psm 11) kelimeleri tek tek bulur, nokta dizisi düşük güvenli çöp olarak kalır ve atılır. Okunamayan tek haneli
    sayfa numaraları, satırın sağ ucundan (nokta dizisinin bittiği yer) kesilen parçada yeniden okunur."""
    import fitz
    import pytesseract
    from PIL import Image, ImageOps
    page = fitz.open(yol)[i]
    olcek = 72 / OCR_DPI
    img = ImageOps.autocontrast(Image.open(io.BytesIO(page.get_pixmap(dpi=OCR_DPI).tobytes("png"))).convert("L"))
    try:
        d = _tess_data(img, lang=dil, config="--psm 11")
    except Exception:
        d = _tess_data(img, config="--psm 11")
    kel = []
    for k, t in enumerate(d["text"]):
        t, guven = (t or "").strip(), float(d["conf"][k])
        if not t or guven < 30 or re.fullmatch(r"[\W_]+", t):
            continue  # nokta dizisinden doğan çöp ("LELE", "LL") güveni 25'in altında kalır
        x, y, w, h = d["left"][k], d["top"][k], d["width"][k], d["height"][k]
        if guven < 92 and _harf(t) >= 2:  # şüpheli kelime (ör. "OÖONSOZ"): tek başına kesilip yeniden okunur
            try:
                e = _tess_data(img.crop((x - h // 2, y - h // 2, x + w + h // 2, y + h + h // 2)), lang=dil, config="--psm 7")
                yeni = [(e["text"][j].strip(), float(e["conf"][j])) for j in range(len(e["text"])) if e["text"][j].strip()]
                if len(yeni) == 1 and yeni[0][1] > guven:
                    t, guven = yeni[0]
            except Exception:
                pass
        if guven >= 50:
            kel.append({"t": t, "x0": x, "x1": x + w, "top": y, "h": h})
    satirlar = []
    for w in sorted(kel, key=lambda w: w["top"] + w["h"] / 2):
        orta = w["top"] + w["h"] / 2
        s = next((s for s in satirlar if abs(s["orta"] - orta) < 0.6 * max(s["hs"] + [w["h"]])), None)
        if s:
            s["k"].append(w); s["hs"].append(w["h"])
        else:
            satirlar.append({"orta": orta, "k": [w], "hs": [w["h"]]})
    no_mu = lambda t: re.fullmatch(r"\d{1,4}|[ivxlcdmIVXLCDM]{1,7}", t)
    for s in satirlar:
        s["k"].sort(key=lambda w: w["x0"])
    ters = ImageOps.invert(img).point(lambda v: 255 if v > 90 else 0)
    rows = []
    for s in satirlar:
        ws = s["k"]
        h = st.median(s["hs"])
        metin = " ".join(w["t"] for w in ws)
        kutu = ters.crop((0, int(s["orta"] - h * 0.7), img.size[0], int(s["orta"] + h * 0.7))).getbbox()
        sag = kutu[2] if kutu else 0  # satırdaki son mürekkep: nokta dizisinin sonundaki numara
        if not (len(ws) > 1 and no_mu(ws[-1]["t"])) and sag > ws[-1]["x1"] + h * 3:
            parca = img.crop((int(sag - h * 1.9), int(s["orta"] - h), int(sag + h * 0.4), int(s["orta"] + h)))
            no = ""
            for kip in ("7", "8", "10"):  # tek satır, tek kelime, tek karakter (Tesseract sürümüne göre biri okur)
                try:
                    no = _tess_string(parca, lang=dil, config="--psm " + kip +
                                                     " -c tessedit_char_whitelist=" + _TOC_NO_KARAKTER).strip()
                except Exception:
                    no = ""
                if re.fullmatch(r"\d{1,4}", no) and int(no) > 0:
                    break
            if re.fullmatch(r"\d{1,4}", no) and int(no) > 0:
                metin += " … " + str(int(no))  # "06": numaranın önündeki nokta sıfır okunmuş
        elif len(ws) > 1 and no_mu(ws[-1]["t"]):
            metin = " ".join(w["t"] for w in ws[:-1]) + " … " + ws[-1]["t"]
        metin = TS.norm(metin)
        top = min(w["top"] for w in ws)
        rows.append({"text": metin, "h": h * olcek, "top": top * olcek, "bot": max(w["top"] + w["h"] for w in ws) * olcek,
                     "x0": ws[0]["x0"] * olcek, "x1": max(w["x1"] for w in ws) * olcek, "n": len(metin.split()),
                     "kalin": False, "blok": 0, "ocr": True})
    rows.sort(key=lambda r: r["top"])
    return rows, page.rect.width, page.rect.height


# 0.5.37: taranmış içindekilerin Tesseract okumasında (--psm 11) nokta dizisi çöpe döner ("Kızmamaktır. e * w e 4 e m a",
# "Tevbe Etmektir. TA") ve son kelime kaybolabilir ("Namazla e â e e e", "Oruçla A"; "Şükretmektir" yerine "RİNE").
# Sayfanın asıl okuması (Surya) aynı satırı temiz verir ama sayfa numaralarının çoğunu okumaz. Tesseract satırı ve
# numarası esas kalır; aynı yükseklikteki eski satırla kelime kelime karşılaştırılır.
_TOC_NO_AYIR = re.compile(r"^(?P<t>.*?)(?P<n>\s*…\s*\S+\s*)?$")


def _toc_kelime_iyi(w):
    w = w.strip(".,:;!?'\"“”«»()")
    if len(w) < 2 or not re.search(r"[^\W\d_]", w) or re.search(r"\d", w):
        return False
    adaylar = {w, w.replace("I", "İ"), w[:1].replace("I", "İ") + w[1:]}
    return any(DZ.gecerli_mi(DZ._kucuk(a)) or (len(a) >= 3 and DZ._kelime_mi(a)) for a in adaylar)


def _toc_ayni(a, b):
    from .katalog import sade
    import difflib
    sa, sb = sade(a.strip(".,:;!?'\"“”«»()")).strip(), sade(b.strip(".,:;!?'\"“”«»()")).strip()
    if not sa or not sb:
        return False
    if min(len(a.strip(".,:;!?'\"“”«»()")), len(b.strip(".,:;!?'\"“”«»()"))) <= 2:   # 0.5.37d: 'we' != 've'
        return DZ._kucuk(a.strip(".,:;!?'\"“”«»()")) == DZ._kucuk(b.strip(".,:;!?'\"“”«»()"))
    return sa == sb or (min(len(sa), len(sb)) >= 4 and difflib.SequenceMatcher(None, sa, sb).ratio() >= 0.75)


def _toc_okumalari_birlestir(yeni, eski):
    """yeni: içindekiler sayfasının Tesseract satırları, eski: aynı sayfanın önceki okuması (Surya). Satır sonundaki,
    eskide olmayan ve geçerli kelime olmayan parçalar atılır; Tesseract'ın kaybettiği son kelimeler (başlık noktayla
    bitmemişse, en çok 3, hepsi geçerli) eskiden eklenir; bütünüyle çöp satır eski karşılığının yazısını alır (eski satır
    başka satıra gitmediyse) ya da atılır. Eski karşılığı olmayan satıra dokunulmaz."""
    if not eski:
        return yeni
    def ortusme(r, e):
        o = min(r["bot"], e["bot"]) - max(r["top"], e["top"])
        return o if o > 0.5 * min(r["bot"] - r["top"], e["bot"] - e["top"]) else 0
    sahip = {}  # eski satır -> en çok örtüşen yeni satır
    for n, r in enumerate(yeni):
        for k, e in enumerate(eski):
            o = ortusme(r, e)
            if o and o > sahip.get(k, (None, 0))[1]:
                sahip[k] = (n, o)
    kullanilan, out = set(), []
    for n, r in enumerate(yeni):
        m = _TOC_NO_AYIR.match(r["text"])
        bas, no = m.group("t").strip(), m.group("n") or ""
        adaylar = [(ortusme(r, e), k) for k, e in enumerate(eski)]
        o, en_iyi = max(adaylar, default=(0, None))
        if _harf(bas) >= 1 and not no.strip() and not re.search(r"\d", bas) and all(
                len(x.strip(".,:;!?'\"“”«»()")) <= 2 for x in bas.split()):
            continue    # yalnız 1-2 harfli parçalar: nokta dizisi kırıntısı ("e w e", "a", "w"; 0.5.37d)
        if o and _harf(bas) >= 2 and sahip.get(en_iyi, (None,))[0] != n and not no.strip() and not any(
                len(x.strip(".,:;!?'\"“”«»()")) >= 3 and _toc_kelime_iyi(x) for x in bas.split()):
            continue    # eski satır başka satırın, bu satırda kelime yok
        if not o or _harf(bas) < 2 or sahip.get(en_iyi, (None,))[0] != n:
            out.append(r)   # karşılığı yok, harfsiz satır (sayfa numarası) ya da eski satır başka satırın
            continue
        e_bas = _toc_temiz(re.sub(r"\s*\d{1,4}\s*$", "", eski[en_iyi]["text"]))
        ew = e_bas.split()
        tw = bas.split()
        j = len(tw)
        while j > 0 and not any(_toc_ayni(tw[j - 1], x) for x in ew) and (
                len(tw[j - 1].strip(".,:;!?'\"“”«»()")) <= 2 or not _toc_kelime_iyi(tw[j - 1])):
            j -= 1
        kalan = tw[:j]
        if not kalan:
            if en_iyi in kullanilan or not ew or not all(_toc_kelime_iyi(x) for x in ew if len(x) > 2):
                if not no.strip():
                    continue   # yalnız çöp: atılır
                out.append(r)
                continue
            yazi = e_bas
        else:
            yazi = " ".join(kalan)
            p = max((n for n, x in enumerate(ew) if _toc_ayni(kalan[-1], x)), default=None)
            ek = ew[p + 1:] if p is not None else []
            if ek and len(ek) <= 3 and not kalan[-1].endswith(".") and all(_toc_kelime_iyi(x) for x in ek):
                yazi += " " + " ".join(x.rstrip(".,:;") for x in ek)
        kullanilan.add(en_iyi)
        if yazi != bas:
            r = dict(r, text=yazi + no)
        out.append(r)
    return out


def _icindekiler_devami(yol, sayfalar, satirlar, toc_sayfalari, kaynak=None):
    """Taranmış içindekiler sayfası nokta dizilerine dayanıklı okumayla (_ocr_icindekiler) yeniden okunur (satirlar
    yerinde güncellenir). Hemen ardındaki başlıksız sayfa, satırlarının çoğu içindekiler
    girdisiyse (en az 3) içindekilerin devamıdır."""
    if not toc_sayfalari:
        return toc_sayfalari
    dil = os.environ.get("OCR_LANG", "tur")

    def oku(i):
        asil, yari = kaynak[i] if kaynak else (i, None)
        if sayfalar[i][3] and yari is None:  # çift sayfanın yarısı PDF'te tek başına yok: mevcut okuma
            rows, w, h = _ocr_icindekiler(yol, asil, dil)
            return _toc_okumalari_birlestir(_sayfa_no_ve_kenar(rows, h)[1], satirlar[i])  # 0.5.37
        return satirlar[i]
    out = []
    for i in toc_sayfalari:
        if i not in out:
            satirlar[i] = oku(i)
            out.append(i)
        j = i + 1
        while j < len(sayfalar) and j not in toc_sayfalari and j - 1 in out and j - out[0] < 8:
            kalan = oku(j)
            yazili = [r for r in kalan if _harf(r["text"]) >= 2]
            if not yazili or len(icindekiler_girdileri([kalan])) < max(3, 0.6 * len(yazili)):
                break
            satirlar[j] = kalan
            out.append(j)
            j += 1
    return sorted(set(out))


_TOC_ROMA_KESIN = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", re.I)


def _toc_no_mu(t):
    """0.5.37: tek başına satır sayfa numarası mı: rakam ya da kurala uygun Roma rakamı ("İLİM", "MİM", "CİLD" değil)."""
    t = re.sub(r"[\s\-–—\[\]()]", "", t)
    return bool(t) and (bool(re.fullmatch(r"\d{1,4}|[٠-٩]{1,4}", t)) or
                        (t.isascii() and bool(_TOC_ROMA_KESIN.fullmatch(t))))


def icindekiler_girdileri(sayfa_satirlari):
    """Basılı içindekiler sayfalarının satırları -> [{'baslik', 'no', 'x0', 'ara'?}].
    Ortadaki numarasız satırlar bölüm başlığıdır ('Birinci Bölüm' + 'Kavram ve Terim' -> 'Birinci Bölüm: Kavram ve
    Terim', seviye 1). Soldaki numarasız 'BİRİNCİ BÖLÜM' ardındaki girdiye önek olur; küçük harfle süren satır bölünmüş
    başlığın devamıdır; kalan numarasız satır kendi başına girdidir (yeri komşularından bulunur)."""
    satirlar = []
    for rows in sayfa_satirlari:
        for r in _ayni_satir(rows):
            t = UST.sub(r" \1", r["text"]).strip()  # küçük puntolu numara dipnot işareti sanılmış olabilir
            if not t or len(t) > 250 or _icindekiler_basligi(t) or _TOC_ATLA.match(t):   # gerçek içindekiler satırı bu kadar uzun olmaz
                continue
            if TS.PAGE_NUM.match(t) and _toc_no_mu(t):  # tek başına numara (aynı hizaya düşmemiş): hemen üstteki numarasız satırın
                son = satirlar[-1] if satirlar else None
                if son and son["no"] is None and not son.get("noktali") and r["top"] - son["bot"] < son["h"]:
                    son["no"] = re.sub(r"\D", "", t) or t.strip().lower()
                continue
            m = _TOC_SATIR.match(_rakam(t)) or _TOC_ROMA.match(t)
            if m and _harf(m.group("t")) >= 2:
                satirlar.append({"t": _toc_temiz(m.group("t")), "no": m.group("n").lower(), "x0": r["x0"],
                                 "x1": r["x1"], "h": r["h"], "bot": r["bot"]})
            elif _TOC_NOKTALI.match(t):  # nokta dizili ama numarası okunamamış: yeri komşularından bulunur
                satirlar.append({"t": _toc_temiz(_TOC_NOKTALI.match(t).group("t")), "no": None, "noktali": True,
                                 "x0": r["x0"], "x1": r["x1"], "h": r["h"], "bot": r["bot"]})
            elif _harf(t) >= 2:
                satirlar.append({"t": _toc_temiz(t), "no": None, "x0": r["x0"], "x1": r["x1"], "h": r["h"], "bot": r["bot"]})
    for s in satirlar:  # "Mantık nedir 9": sondaki sayı başlığın parçası değil
        m = re.match(r"^(.*[^\W\d_].*?)\s+(\d{1,4})$", s["t"])
        if m:
            s["t"] = m.group(1).strip(" .:,;")
            if s["no"] is None and not s.get("noktali"):
                s["no"] = m.group(2)
    numarali = [s for s in satirlar if s["no"]]
    sol = st.median(s["x0"] for s in numarali) if numarali else min((s["x0"] for s in satirlar), default=0)
    sag = st.median(s["x1"] for s in numarali) if numarali else max((s["x1"] for s in satirlar), default=0)
    for s in satirlar:  # ortalanmış numarasız satır: bölüm başlığı
        s["orta"] = s["no"] is None and not s.get("noktali") and s["x0"] > sol + 3 * max(s["h"], 8)
    girdiler, k = [], 0
    while k < len(satirlar):
        s = satirlar[k]
        if s["orta"]:
            parca = [s["t"]]
            while k + 1 < len(satirlar) and satirlar[k + 1]["orta"]:
                k += 1
                parca.append(satirlar[k]["t"])
            if len(parca) > 1 and (BOLUM_NO.match(parca[0]) or _kalip_bolum(parca[0])):
                baslik = parca[0].rstrip(" .:") + ": " + " ".join(parca[1:])
            else:
                baslik = " ".join(parca)
            girdiler.append({"baslik": baslik, "no": None, "x0": s["x0"], "ara": True})
        elif s["no"] is None and not s.get("noktali") and k + 1 < len(satirlar) and not satirlar[k + 1]["orta"]:
            sonraki = satirlar[k + 1]
            if BOLUM_NO.match(s["t"]) or _kalip_bolum(s["t"]):
                sonraki["t"] = s["t"].rstrip(" .:") + ": " + sonraki["t"]
            elif sonraki["t"][:1].islower() or s["x1"] > sol + 0.75 * (sag - sol):  # iki satıra bölünmüş başlık
                sonraki["t"] = s["t"] + " " + sonraki["t"]
                sonraki["x0"] = min(sonraki["x0"], s["x0"])
            elif _buyuk_harfli(s["t"]) and not _buyuk_harfli(sonraki["t"]):
                girdiler.append({"baslik": s["t"], "no": None, "x0": s["x0"], "ara": True})
            else:
                girdiler.append({"baslik": s["t"], "no": None, "x0": s["x0"]})
        else:
            girdiler.append({"baslik": s["t"], "no": s["no"], "x0": s["x0"]})
        k += 1
    girdiler = [g for g in girdiler if _harf(g["baslik"]) >= 2]
    # sıradan sapan numara (OCR hatası: "Mantık nedir 9" ardından "Tarihsel bilgi 5"): yok sayılır, yeri komşularından
    arap = [(k, int(g["no"])) for k, g in enumerate(girdiler) if g["no"] and g["no"].isdigit()]
    son = None   # atılmamış son numara
    for n, (k, no) in enumerate(arap):
        sonraki = arap[n + 1][1] if n + 1 < len(arap) else None
        onceki = arap[n - 1][1] if n > 0 else None
        if sonraki is not None and no > sonraki and (onceki is None or onceki <= sonraki):
            girdiler[k]["no"] = None
        elif son is not None and no < son and (sonraki is None or sonraki >= son):
            girdiler[k]["no"] = None   # 0.5.37: nokta dizisi rakam okunmuş ("Beşinci Fazilet … 5" 361 ile 372 arasında)
        else:
            son = no
    return girdiler


def _sikistir_bosluklu(t):
    from .katalog import sade
    return sade(SAYFA_ISARET.sub("", t))


_NUMARA_ONEKI = re.compile(r"^(?:[^\w\s]+|\d{1,3}[.)\-—–]*|[ivxlcı]{1,5}[.)\-—–]+|[a-zçğıöşü][.)\-—–]+|\S{1,3}<)\s*")


def _kelimeler(t):
    t = _aralik_topla(SAYFA_ISARET.sub("", t).strip()).replace("I", "ı").replace("İ", "i").lower()
    for _ in range(3):  # "il< I. Mantık Nedir?" -> "mantık nedir" (numaralar sadeleştirmeden önce: nokta gerekli)
        yeni = _NUMARA_ONEKI.sub("", t)
        if yeni == t or not yeni:
            break
        t = yeni
    return re.findall(r"\w+", _sikistir_bosluklu(t))


def _toc_govde_cumlesi(metin, a, b):
    """0.5.37: paragraf, girdiyle başlamayan, küçük harfli ve cümle sonu işaretiyle biten bir gövde cümlesi mi."""
    import difflib
    from .katalog import sade
    t = re.sub(r"\{\{n\d+\}\}|[\ue000-\ue003]\d*", "", SAYFA_ISARET.sub("", metin)).strip(" \"'”’»)]*")
    if not t.endswith((".", "!", "?", "…")) and not re.search(r"[^\W\d_]{2}[.!?…]\s+\S", t):
        return False   # 0.5.37d: satır içinde biten cümle de ("…ilgilidir. Sünnetten")
    harf = [c for c in t if c.isalpha()]
    if not harf or sum(c.islower() for c in harf) < 0.5 * len(harf):
        return False   # büyük harfli başlık satırı ("C BEŞİNCİ FAZİLET: ŞÜKRETMEKTİR.")
    ilk_a, ilk_b = sade(a[0]).strip(), sade(b[0]).strip()
    return difflib.SequenceMatcher(None, ilk_a, ilk_b).ratio() < 0.75


def _toc_puan(metin, baslik):
    """İçindekiler girdisi ile paragraf: 3 aynı, 2 kelime sınırında önek/içerme ("Kıyas" ≠ "Kıyasın tanımı"),
    1 OCR hatalarına dayanıklı benzerlik, 0 değil."""
    a, b = _kelimeler(metin), _kelimeler(baslik)
    if not a or not b:
        return 0
    sa, sb = "".join(a), "".join(b)
    if sa == sb:
        return 3
    if _toc_govde_cumlesi(metin, a, b):
        return 0   # 0.5.37: "Bu prensip namazla ilgilidir." gövde cümlesidir, "Namazla İlgilidir" başlığı değil
    if len(sa) <= len(sb) * 1.3 + 12 and (a[:len(b)] == b or b[:len(a)] == a or (len(sb) > 8 and sb in sa)):
        return 2
    return 1 if _bulanik_toc(metin, baslik) else 0


def _sirali_ata(paras, basliklar):
    """Bir sayfanın içindekiler girdileri -> {girdi sırası: paragraf nesnesi}. Girdiler paragraflarla sırayla eşleşir:
    bir girdi, kendisinden sonraki girdinin en iyi eşleştiği paragrafı ve ötesini alamaz ("Kıyas" girdisi, sonraki
    "Kıyasın tanımı"nın aşağısındaki "Kıyas çeşitleri:" satırına oturmasın)."""
    puan = [[_toc_puan(m, b) if t != "sil" else 0 for t, m, _ in paras] for b in basliklar]
    bagimsiz = [max(range(len(paras)), key=lambda k: (p[k], -k)) if paras and max(p) > 0 else None for p in puan]
    out, son = {}, -1
    for n, b in enumerate(basliklar):
        ust = min((bagimsiz[j] for j in range(n + 1, len(basliklar)) if bagimsiz[j] is not None and bagimsiz[j] > son),
                  default=len(paras))
        aday = [k for k in range(son + 1, len(paras)) if puan[n][k] > 0 and
                (k < ust or (k == ust and puan[n][k] > max(puan[j][k] for j in range(n + 1, len(basliklar)))))]
        if not aday and ":" in b:  # "Üçüncü Bölüm: Hüküm ve Önerme": metinde yalnız ikinci kısım
            ikinci = b.split(":", 1)[1]
            aday = [k for k in range(son + 1, min(ust, len(paras))) if _toc_puan(paras[k][1], ikinci) > 0]
        if aday:
            k = max(aday, key=lambda k: (puan[n][k], -k)) if puan[n] and any(puan[n][k] for k in aday) else aday[0]
            out[n], son = paras[k], k
    return out


def _en_iyi(paras, baslik, atla=()):
    """Paragraflar içinde girdiye en çok benzeyen (ilk en yüksek puanlı) sıra ve puanı."""
    en, puan = None, 0
    for k, (t, m, b) in enumerate(paras):
        if k in atla or t == "sil":
            continue
        p = _toc_puan(m, baslik)
        if p > puan:
            en, puan = k, p
            if p == 3:
                break
    return en, puan


def _benzer_toc(metin, baslik):
    """İçindekiler başlığı bu paragraf mı: _benzer_baslik ya da OCR hatalarına dayanıklı benzerlik."""
    return _benzer_baslik(metin, baslik) or _bulanik_toc(metin, baslik)


def _bulanik_toc(metin, baslik):
    """OCR hatalarına dayanıklı benzerlik (%82); sıra sayıları/rakamlar aynı olmalı."""
    import difflib
    a, b = _sikistir(SAYFA_ISARET.sub("", metin)), _sikistir(baslik)
    if len(b) < 8 or not a or len(a) > len(b) * 1.3 + 12:
        return False
    ka, kb = [w for w in _kelimeler(metin) if len(w) > 1], [w for w in _kelimeler(baslik) if len(w) > 1]
    if len(ka) != len(kb) and not (len(kb) >= 3 and abs(len(ka) - len(kb)) <= 1):
        return False  # OCR harf hatası kelime sayısını değiştirmez (bölünmüş kelime: uzun başlıkta bir fark)
    sira = lambda t: re.findall(r"birinci|ikinci|ucuncu|dorduncu|besinci|altinci|yedinci|sekizinci|dokuzuncu|onuncu|\d+|"
                                r"\b[ivxlc]{1,6}\b", _sikistir_bosluklu(t))
    if sira(metin) and sira(baslik) and sira(metin) != sira(baslik):
        return False  # "İKİNCİ BÖLÜM" ≠ "BİRİNCİ BÖLÜM" (yazıca %87 benzer)
    return difflib.SequenceMatcher(None, a[:len(b) + 4], b).ratio() >= 0.82 or \
        difflib.SequenceMatcher(None, a[-len(b) - 4:], b).ratio() >= 0.82


def _yazim_uygun(t):
    return bool(t) and not re.search(r"[^\w\s.,:;?!'’()\-–—]", t)


def _aralik_topla(t):
    """Harf aralıklı başlık ("G İ R İ Ş") -> "GİRİŞ"."""
    kel = t.split()
    if len(kel) >= 3 and all(len(w) <= 2 for w in kel):
        t = "".join(kel)
        if sum(c.isupper() for c in t) > len(t) / 2:
            t = _tr_buyuk(t)
    return t


def _gecersiz_kelime(t):
    try:
        return sum(1 for w in re.findall(r"[^\W\d_]{3,}|\w*\d\w*", t)
                   if re.search(r"\d", w) or not _gecerli(_tr_kucuk(w)))
    except Exception:
        return 0


def _yazim_sec(govde, toc, puan=3):
    """Başlık yazısı: kitabın gövdedeki yazımı (orijinale sadakat) ya da içindekilerdeki. Gövde büyük harfliyse ve
    içindekiler değilse içindekiler (küçük harf OCR'ı çok daha isabetli: "TUMEVAR1M" / "Tümevarım"). Gövdede
    içindekilerde olmayan rakam (OCR: "tanım 1:") ya da tuhaf işaret varsa içindekiler."""
    govde = _aralik_topla(govde)
    if not _yazim_uygun(govde) or set(re.findall(r"\d", " ".join(_kelimeler(govde)))) - set(re.findall(r"\d", toc)):
        return toc
    g, t = _gecersiz_kelime(govde), _gecersiz_kelime(toc)  # Zemberek: "Kıyasm" / "özelliğı" geçersiz
    if g < t and _buyuk_harfli(govde) and not _buyuk_harfli(toc):  # "KAVRAMIN ÖZELLİĞİ" + "Kavramın özelliğı"
        gk, tk = govde.split(), toc.split()
        if len(gk) == len(tk):
            duz = []
            for tw, gw in zip(tk, gk):
                if _gecersiz_kelime(tw) and not _gecersiz_kelime(gw):
                    gw = _tr_kucuk(gw)
                    tw = (_tr_buyuk(gw[0]) + gw[1:]) if tw[:1].isupper() else gw
                duz.append(tw)
            return " ".join(duz)
    if g != t:
        return govde if g < t else toc
    if puan <= 1 or (_buyuk_harfli(govde) and not _buyuk_harfli(toc)):
        return toc
    return govde


def _toc_basligi_yerlestir(paras, k, meta_b, bas):
    """İçindekiler girdisi paras[k]'da bulundu. Birleşmiş başlık satırlarından artan ayrı paragraf olur; 'Birinci Bölüm:
    Kavram ve Terim' girdisinin ikinci kısmı sonraki paragrafsa ona katılır. Döndürür: başlık yazısı; metindeki yazım
    temizse kitabın kendi yazımı (orijinale sadakat), değilse içindekilerdeki."""
    import difflib
    yazi = lambda kk: SAYFA_ISARET.sub("", paras[kk][1]).strip()
    benzer = lambda x, y: difflib.SequenceMatcher(None, _sikistir(x), _sikistir(y)).ratio()
    bas_kismi, artan = _basligi_ayir(paras[k][1], bas)
    if artan:  # "İKİNCİ BÖLÜM ÖNERMELER Önermenin Tanımı" -> başlık + ayrı paragraf
        paras[k:k + 1] = [("p", bas_kismi, paras[k][2]), ("p", artan, paras[k][2])]
        for kk in sorted([kk for kk in meta_b if kk > k], reverse=True):
            meta_b[kk + 1] = meta_b.pop(kk)
    govde = yazi(k)
    hedef, kk = _sikistir(bas), k + 1  # iki satıra bölünmüş başlık: devamı sonraki paragraf(lar)da
    while ":" not in bas and hedef.startswith(_sikistir(govde)) and len(_sikistir(govde)) < len(hedef) and kk < len(paras) \
            and kk not in meta_b and paras[kk][0] != "sil":
        parca = yazi(kk)
        if not parca or not hedef[len(_sikistir(govde)):].startswith(_sikistir(parca)):
            break
        paras[kk] = ("sil", "", 0)
        govde += " " + parca
        kk += 1
    if ":" in bas:
        on, arka = [x.strip() for x in bas.split(":", 1)]
        if benzer(govde, on) >= 0.85 and k + 1 < len(paras) and k + 1 not in meta_b and paras[k + 1][0] != "sil":
            ikinci = yazi(k + 1)
            if benzer(ikinci, arka) >= 0.75 and len(_sikistir(ikinci)) <= len(_sikistir(arka)) + 6:
                paras[k + 1] = ("sil", "", 0)
                govde, ikinci = _aralik_topla(govde), _aralik_topla(ikinci)
                if _yazim_uygun(govde) and _yazim_uygun(ikinci):
                    return govde.rstrip(" .:") + ": " + ikinci  # "BİRİNCİ BÖLÜM: KAVRAM VE TERİM" (büyük puntolu, isabetli)
        return bas
    puan = _toc_puan(govde, bas)
    if puan >= 1 and len("".join(_kelimeler(govde))) <= len("".join(_kelimeler(bas))) + 3:
        return _yazim_sec(govde, bas, puan)
    return bas


def _kisa_parcalari_birlestir(rows):
    """Aynı satırda yan yana duran kısa parça (büyük ilk harf "G" + "İ R İş") bir sonraki parçayla birleşir."""
    out = []
    for r in rows:
        p = out[-1] if out else None
        if p and len(p["text"].strip()) <= 3 and r["x0"] >= p["x1"] - 2 and r["x0"] - p["x1"] < 2 * max(p["h"], r["h"]) \
                and min(p["bot"], r["bot"]) - max(p["top"], r["top"]) > 0.4 * min(p["bot"] - p["top"], r["bot"] - r["top"]):
            out[-1] = dict(r, text=p["text"].strip() + " " + r["text"], x0=p["x0"], h=max(p["h"], r["h"]),
                           top=min(p["top"], r["top"]), bot=max(p["bot"], r["bot"]))
            continue
        out.append(r)
    return out


def _devam_satirlarini_birlestir(paras, meta_b, asil_b=()):
    """İçindekiler kipinde başlık blokları satır satır ayrılır; başlık olarak kullanılmayan devam satırları ("p+")
    önceki satırla yeniden tek paragraf olur."""
    out, yeni_meta = [], {}
    for k, (t, m, b) in enumerate(paras):
        if t == "p+" and k not in meta_b and out and out[-1][0] == "p" and (len(out) - 1) not in yeni_meta:
            out[-1] = ("p", TS.join_lines(out[-1][1] + "\n" + m), max(out[-1][2], b))
            continue
        # başlık sanılan (kalın) satırla başlayıp alt satırda küçük harfle süren cümle: tek paragraf
        if t == "p" and k not in meta_b and k - 1 in asil_b and k - 1 not in meta_b and out and out[-1][0] == "p" \
                and (len(out) - 1) not in yeni_meta and SAYFA_ISARET.sub("", m).lstrip()[:1].islower() \
                and not SAYFA_ISARET.sub("", out[-1][1]).rstrip().endswith(END_PUNCT):
            out[-1] = ("p", out[-1][1] + " " + m, max(out[-1][2], b))
            continue
        if k in meta_b:
            yeni_meta[len(out)] = meta_b[k]
        out.append(("p" if t == "p+" else t, m, b))
    return out, yeni_meta


def _basligi_ayir(metin, baslik):
    """Paragraf başlıkla başlıyor ve devam ediyorsa (birleşmiş başlık satırları): (başlık kısmı, artan) ; değilse (metin, "")."""
    hedef = _sikistir(baslik)
    kel = metin.split(" ")
    for n in range(1, len(kel)):
        on = _sikistir(SAYFA_ISARET.sub("", " ".join(kel[:n])))
        if on == hedef:
            artan = " ".join(kel[n:]).strip()
            return (" ".join(kel[:n]), artan) if _harf(artan) >= 2 else (metin, "")
        if len(on) > len(hedef) or not hedef.startswith(on):
            break
    return metin, ""


def _kalip_bolum(t):
    return bool(re.match(r"^(bölüm|kısım|fasıl|bab|kitap|makale)\s+([ivxlc]{1,6}|\d{1,3})[.:]?$", t, re.I))


def _toc_seviyeleri(girdiler):
    """Seviye (en çok 3). Ortadaki bölüm başlıkları ('ara') 1; öteki girdiler girinti kümelerine göre, bölüm başlığı
    varsa onun bir altı. Girinti yoksa: büyük harfli / 'Birinci Bölüm' kalıplı girdiler üst seviye.
    İlk bölüm başlığından önceki girdiler (Önsöz gibi) 1."""
    duz = [g for g in girdiler if not g.get("ara")]
    kumeler = []
    for x in sorted({round(g["x0"]) for g in duz}):
        if not kumeler or x - kumeler[-1][-1] > 8:
            kumeler.append([x])
        else:
            kumeler[-1].append(x)
    kume = lambda g: next(k for k, c in enumerate(kumeler) if round(g["x0"]) in c)
    say = collections.Counter(kume(g) for g in duz)
    girintili = len([k for k in say if say[k] >= 2]) >= 2
    ara_var = any(g.get("ara") for g in girdiler)
    ust = [g for g in duz if _buyuk_harfli(g["baslik"]) or BOLUM_NO.match(g["baslik"].split(":")[0])]
    ilk_ara = next((k for k, g in enumerate(girdiler) if g.get("ara")), len(girdiler))
    for k, g in enumerate(girdiler):
        if g.get("ara") or (ara_var and k < ilk_ara):
            g["seviye"] = 1
        elif girintili:
            g["seviye"] = kume(g) + 1 + ara_var
        elif ara_var:
            g["seviye"] = 2
        else:
            g["seviye"] = 1 if (g in ust or len(ust) == len(duz)) else 2
    kullanilan = sorted({g["seviye"] for g in girdiler})
    for g in girdiler:
        g["seviye"] = min(kullanilan.index(g["seviye"]) + 1, 3)


def icindekiler_fihristi(girdiler, nolar, kalan, paras_of):
    """Basılı içindekiler girdileri -> {pdf_sayfa_sırası: [(seviye, başlık)]} ya da None (güvenilir değil).
    Başlık, gösterdiği sayfada ve yakınında (-1..+2, sıra bozulmadan) metinde aranır; bulunamazsa gösterdiği sayfanın başına.
    paras_of(i): i. PDF sayfasının paragrafları [(tür, metin, boy)]."""
    if len(girdiler) < 3:
        return None
    sayfa_of, kalan_set = {}, set(kalan)
    for i, no in enumerate(nolar):  # yalnız metin sayfaları (içindekiler sayfasına yanlış okunmuş numara düşebilir)
        if no and no not in sayfa_of and i in kalan_set:
            sayfa_of[no] = i
    eslenen = [g for g in girdiler if g["no"] in sayfa_of]
    if len(eslenen) < max(3, 0.6 * sum(1 for g in girdiler if g["no"])):
        return None  # numaraların çoğu kitapta yok
    arap = [int(g["no"]) for g in eslenen if g["no"].isdigit()]
    eslenen = [g for g in girdiler if g["no"] in sayfa_of or g["no"] is None]
    if arap and sum(1 for a, b in zip(arap, arap[1:]) if b >= a) < 0.8 * (len(arap) - 1):
        return None  # numaralar artmıyor: içindekiler değil (ör. dizin, kronoloji)
    _toc_seviyeleri(girdiler)
    imler, bulunan, onceki, bekleyen = collections.defaultdict(list), 0, -1, []
    for k, g in enumerate(eslenen):
        if g["no"] is None:
            sonraki = next((sayfa_of[x["no"]] for x in eslenen[k + 1:] if x["no"]), max(kalan_set))
            adaylar = [i for i in sorted(kalan_set) if max(onceki, 0) <= i <= sonraki]
        else:
            hedef = sayfa_of[g["no"]]
            adaylar = sorted((i for i in range(hedef - 1, hedef + 3) if i in kalan_set and i >= onceki),
                             key=lambda i: (abs(i - hedef), i))
        puanlar = [(_en_iyi(paras_of(i), g["baslik"])[1], -n, i) for n, i in enumerate(adaylar)]
        en = max(puanlar, default=(0, 0, None))
        yer = en[2] if en[0] > 0 else None
        if yer is not None:
            bulunan += 1
            onceki = yer  # sıra yalnız metinde bulunan başlıklarla ilerler (yanlış numara zincirleme bozmasın)
            for yedek, gg in bekleyen:  # bulunamayanlar: kendi sayfaları bundan önceyse orada, değilse bunun önünde
                imler[yedek if yedek is not None and yedek < yer else yer].append((gg["seviye"], gg["baslik"]))
            bekleyen = []
        elif g["no"] is None:
            if g.get("ara") and adaylar:  # bulunamayan bölüm başlığı: sonraki bulunan girdinin önünde
                bekleyen.append((None, g))
            continue
        else:
            yedek = next((i for i in sorted(kalan_set) if i >= max(hedef, onceki)), None)
            if yedek is not None and yedek - hedef <= 2:
                bekleyen.append((yedek, g))
            continue
        imler[yer].append((g["seviye"], g["baslik"]))
    for yedek, gg in bekleyen:  # sonda kalanlar
        if yedek is not None:
            imler[yedek].append((gg["seviye"], gg["baslik"]))
    if bulunan < max(2, 0.4 * len(eslenen)):
        return None  # başlıkların çoğu metinde yok: sayfa numaraları başka baskıya ait olabilir
    return imler


def _govde_satir_boyu(sayfalar):
    """0.5.55: OCR'lı sayfalarda en az 6 kelimelik satırların boy ortancası (kitabın gövde yazısı)."""
    b = sorted(r["bot"] - r["top"] for rows, _, _, o in sayfalar if o for r in rows if r.get("n", 0) >= 6)
    return b[len(b) // 2] if len(b) >= 50 else None


def pdf_oku(yol, ilerleme=None):
    """PDF -> (öğeler, dipnotlar, bilgi). öğe: {'tur': 'baslik'|'p', 'metin', 'boy'} ; metinde sayfa/dipnot işaretleri."""
    _gerekli()
    sayfalar, bilgi = pdf_sayfalari(yol, ilerleme)
    duzen = _duzen_bolgeleri(yol, sayfalar, bilgi, ilerleme)   # 0.5.51: resim içindeki yazılar metne girmez
    if duzen:
        say = 0
        govde_boy = _govde_satir_boyu(sayfalar)   # 0.5.55: gazete kupürünün küçük yazısı için ölçü
        for i, bol in duzen.items():
            rows, w, h, o = sayfalar[i]
            sil = _resim_satirlari(rows, bol, w, govde_boy)
            if sil:
                say += len(sil)
                R.silindi("resim içi yazı", f"PDF s.{i + 1}: " + " / ".join(rows[k]["text"] for k in sorted(sil))[:300])
                sayfalar[i] = ([r for k, r in enumerate(rows) if k not in sil], w, h, o)
        if say:
            bilgi["resim_ici_satir"] = say
    if ilerleme:
        ilerleme("Sayfa yapısı çıkarılıyor")
    n = len(sayfalar)
    nolar, satirlar = [], []
    for rows, w, h, _ in sayfalar:
        no, kalan = _sayfa_no_ve_kenar(rows, h)
        nolar.append(no)
        satirlar.append(kalan)
    nolar = _eksik_numaralari_doldur(nolar)
    bilgi["ust_bilgi"] = _sayfa_ust_bilgileri(satirlar, sayfalar, nolar)   # 0.5.44
    bilgi["kenar_no"] = _kenar_numaralari_konumla(satirlar)   # 0.5.44
    satirlar = _kenar_numarasi_dizisi(satirlar)
    bilgi["kapak_baslik"] = _kapak_basligi(satirlar[:3])
    dolu = next((rows for rows in satirlar[:3] if any(_harf(r["text"]) >= 3 for r in rows)), [])
    bilgi["kapak_satirlari"] = [(r["text"], r["h"], r["top"]) for r in sorted(dolu, key=lambda r: r["top"])
                                if 2 <= len(r["text"]) <= 80 and _harf(r["text"]) >= 2]
    # ön ve son sayfalar (kapak, künye, içindekiler): Stüdyo'nun kuralı
    tut = TS.on_ve_son_sayfalari_at([[str(i)] + [r["text"] for r in satirlar[i]] for i in range(n)])
    kalan = [int(s[0]) for s in tut]
    # basılı içindekiler sayfaları (başta, sonda ya da önsözden sonra): metinden çıkar, kitabın sonuna eklenir
    toc_sayfalari = [i for i in range(n) if (i < max(20, n // 5) or i >= n - 15) and _icindekiler_sayfasi(satirlar[i])]
    toc_sayfalari = _icindekiler_devami(yol, sayfalar, satirlar, toc_sayfalari, bilgi.get("kaynak_sayfa"))
    if toc_sayfalari:  # içindekiler sayfalarının arasına/devamına düşen numaralı satır sayfaları da
        kalan = [i for i in kalan if i not in toc_sayfalari]
    for i in sorted(set(range(n)) - set(kalan)):
        ilk = " / ".join(r["text"] for r in satirlar[i][:3])
        if ilk.strip():
            R.silindi("içindekiler sayfası" if i in (toc_sayfalari or []) else "atılan ön/son sayfa", f"PDF s.{i + 1}: {ilk}")
    satirlar_k = _tekrar_edenleri_at([satirlar[i] for i in kalan])
    govde_k, govde_o = _govde_boyu(satirlar_k, False), _govde_boyu(satirlar_k, True)
    govde = govde_k or govde_o or 11
    tum = [r for rows in satirlar_k for r in rows]
    kalin_oran = sum(len(r["text"]) for r in tum if r["kalin"]) / max(1, sum(len(r["text"]) for r in tum))
    asili = _asili_girinti(satirlar_k, govde)   # 0.5.40: Bakara düzeni (asılı girintili numaralı ayetler)
    if asili:
        bilgi["asili_girinti"] = list(asili)
    ogeler, notlar, not_sayac = [], {}, [0]
    son_not = None
    # PDF'in kendi yer imleri varsa başlıklar oradan (bizim başlık tanımamız devre dışı)
    imler = collections.defaultdict(list)
    tum_imler = bilgi.get("yer_imleri") or []
    anlamli = [x for x in tum_imler if not re.fullmatch(r"(page|sayfa|pg|p|s)?\.?\s*\d{1,4}|[ivxlcdm]{1,6}", x[1].strip(), re.I)]
    if len(anlamli) < 0.5 * len(tum_imler):
        anlamli = []  # yer imlerinin çoğu "Page 1, Page 2…": tarama programının koyduğu, fihrist değil
    # 0.5.48: "Tahrif Hareketleri II_ Kadir Mısıroğlu0013": aynı ad + sıra numarası (tarama dosyalarının adı), fihrist değil
    kok = lambda t: re.sub(r"[\W_]*\d+\s*$", "", t).strip().lower()
    koklar = collections.Counter(kok(x[1]) for x in anlamli if re.search(r"\d\s*$", x[1]))
    if len(anlamli) >= 10 and koklar and koklar.most_common(1)[0][1] >= 0.5 * len(anlamli):
        ortak = koklar.most_common(1)[0][0]
        anlamli = [x for x in anlamli if not (re.search(r"\d\s*$", x[1]) and kok(x[1]) == ortak)]
    for sv, bas, sy in anlamli:
        if sy - 1 in set(kalan):
            imler[sy - 1].append((min(sv, 3), bas))
    yer_imi_modu = sum(len(v) for v in imler.values()) >= 3
    cizgi = _dipnot_cizgileri(yol, sayfalar, bilgi)   # 0.5.48: dipnot çizgisi olan sayfalar
    if cizgi:
        bilgi["dipnot_cizgisi"] = len(cizgi)
    parcalar = []  # her kalan sayfa: (gövde boyu, dipnot satırları, paragraflar)
    sira_durum = {"son": 0}
    for j, i in enumerate(kalan):
        g = (govde_o if sayfalar[i][3] else govde_k) or govde
        ana, dip = _cizgili_sayfa_ayir(satirlar_k[j], i, cizgi, sayfalar[i][2], g, sira_durum)
        parcalar.append((g, dip, _sayfa_paragraflari(ana, sayfalar[i][1], g, kalin_oran, asili=asili)))
    icindekiler_modu = False
    if not yer_imi_modu and toc_sayfalari:  # yer imi yoksa: basılı içindekiler sayfası fihrist kaynağı
        sira = {i: j for j, i in enumerate(kalan)}
        ayri = []  # başlık satırları ayrı paragraf ("GİRİŞ" + "I. Mantık Nedir?" tek blok olmasın)
        sira_durum2 = {"son": 0}
        for j, i in enumerate(kalan):
            g, dip, _ = parcalar[j]
            ana, _ = _cizgili_sayfa_ayir(satirlar_k[j], i, cizgi, sayfalar[i][2], g, sira_durum2)
            ana = _kisa_parcalari_birlestir(ana)
            ayri.append((g, dip, _sayfa_paragraflari(ana, sayfalar[i][1], g, kalin_oran, bas_ayri=True, asili=asili)))
        toc_imler = icindekiler_fihristi(icindekiler_girdileri([satirlar[i] for i in toc_sayfalari]), nolar, kalan,
                                         lambda i: ayri[sira[i]][2])
        if toc_imler:
            imler, yer_imi_modu, icindekiler_modu, parcalar = toc_imler, True, True, ayri
            toc_girdi = sum(len(v) for v in imler.values())
    if yer_imi_modu:
        bilgi["yapi"] = "fihrist"
        bilgi["fihrist_kaynagi"] = "icindekiler" if icindekiler_modu else "yer_imleri"
    son_seviye, toc_girdi = 1, locals().get("toc_girdi", 0)
    for j, i in enumerate(kalan):
        g, dip, paras = parcalar[j]
        # 0.5.29: dipnot bölgesindeki çıplak sayfa numarası ("17", çift sayfada "6 2") nota eklenmez
        dip_paras = [TS.join_lines(r["text"]) for r in dip if not re.fullmatch(r"[\d\s]{1,7}", r["text"].strip())]
        # sayfanın dipnotları: numaralı olanlar yeni, numarasız baştaki parça önceki sayfanın notunun devamı
        sayfa_notu = {}
        for no, metin in _notlari_bol(dip_paras, notlar.get(son_not, "") if son_not else ""):
            if no is None:
                if son_not:
                    notlar[son_not] += " " + metin
                continue
            not_sayac[0] += 1
            gid = "n%04d" % not_sayac[0]
            notlar[gid] = metin
            sayfa_notu.setdefault(no, gid)
            son_not = gid
        baglanan = set()

        def bagla(m, sayfa_notu=sayfa_notu, baglanan=baglanan):
            gid = sayfa_notu.get(int(m.group(1)))
            if gid and gid not in baglanan:
                baglanan.add(gid)
                return "{{" + gid + "}}"
            return ""
        yeni_paras = []
        for tur, metin, boy in paras:
            metin = UST.sub(bagla, metin)
            if tur == "p" and any(n > 900 for n in sayfa_notu):  # 0.5.14: "…yazılmamıştır.(*)"
                metin = re.sub(r"(?<=[^\s(\[])\s?[(\[]\s?(\*{1,3})\s?[)\]]",
                               lambda m: bagla(re.match(r"(\d+)", str(900 + len(m.group(1))))), metin)
            if tur == "p" and sayfa_notu:  # okunamamış üst simge: kelimeye yapışık rakam, noktadan sonra "!"
                metin = TIRNAK_NO.sub(lambda m: _tirnak_no_bagla(m, metin, sayfa_notu, baglanan, bagla), metin)   # 0.5.52
                metin = YAPISIK.sub(bagla, metin)
                # parantezli atıf "…bolmaz. (2)" (bir kelimenin/noktalamanın ardından; paragraf başındaki madde no değil)
                metin = re.sub(r"(?<=[^\s(\[])\s?[(\[]\s?(\d{1,3})\s?[)\]]",
                               lambda m: bagla(m) if int(m.group(1)) in sayfa_notu and
                               sayfa_notu[int(m.group(1))] not in baglanan else m.group(0), metin)
                # OCR katmanı üst simgeyi normal boyda yazmış: "edilmesine 74 niyet" (sayfada 74 numaralı dipnot varsa)
                metin = re.sub(r"(?:(?<=[^\W\d_])|(?<=[^\W\d_][,;:])) (\d{1,3})(?= [^\W\d_])",
                               lambda m: (" " + bagla(m)) if int(m.group(1)) in sayfa_notu and
                               sayfa_notu[int(m.group(1))] not in baglanan else m.group(0), metin)
                if sayfalar[i][3] and len(sayfa_notu) - len(baglanan) == 1:
                    metin = _okunamayan_ust_simge(metin, sayfa_notu, baglanan)
                bos = [n for n, g_ in sayfa_notu.items() if g_ not in baglanan]
                if len(bos) == 1 and len(_BENZER_ATIF.findall(metin)) == 1:  # OCR: "(1)" -> "(İİ)"; tek aday, tek not
                    metin = _BENZER_ATIF.sub(lambda m: bagla(re.match(r"(\d+)", str(bos[0]))), metin)
            elif tur == "p":
                metin = YAPISIK.sub("", metin)
            if tur == "p" and sayfalar[i][3]:  # bağlanamayan sahipsiz son işaret: sil
                son = _SON_ISARET.search(metin)
                if son and not _tirnak_esli(metin[:son.start()], son.group(0).strip()):
                    metin = metin[:son.start()]
            yeni_paras.append((tur, metin, boy))
        # metinde atfı bulunamayan notlar: sayfanın son paragrafının sonuna bağlanır (not kaybolmasın)
        bosta = [g for g in sayfa_notu.values() if g not in baglanan]
        if bosta:
            for k in range(len(yeni_paras) - 1, -1, -1):
                if yeni_paras[k][0] == "p":
                    tur, metin, boy = yeni_paras[k]
                    yeni_paras[k] = (tur, metin + "".join("{{" + g + "}}" for g in bosta), boy)
                    break
            else:
                yeni_paras.append(("p", "".join("{{" + g + "}}" for g in bosta), govde))
        meta_b = {}  # yeni_paras sırası -> (seviye, yer imi başlığı)
        if yer_imi_modu:
            asil_b = {k for k, (t, m, b) in enumerate(yeni_paras) if t in ("b", "b+")}
            # "b+": aynı başlık bloğunun devam satırı (içindekiler kipinde satırlar ayrı); eşleşmezse geri birleşir
            yeni_paras = [("p" if t == "b" else "p+" if t == "b+" else t, m, b) for t, m, b in yeni_paras]
            eklenen = 0
            sayfa_imleri = imler.get(i, [])
            atanan = _sirali_ata(yeni_paras, [b for _, b in sayfa_imleri]) if icindekiler_modu else {}
            for n_im, (sv, bas) in enumerate(sayfa_imleri):
                if icindekiler_modu:
                    hedef_p = atanan.get(n_im)
                    k = next((kk for kk, pp in enumerate(yeni_paras) if pp is hedef_p and kk not in meta_b), None) \
                        if hedef_p is not None else None
                else:
                    k = next((k for k, (t, m, b) in enumerate(yeni_paras) if k not in meta_b and _benzer_baslik(m, bas)), None)
                bulundu = k is not None
                if k is None:  # sayfada bulunamadı: yer imi kipinde sayfanın başına; içindekilerde son başlığın ardına
                    yer = (max(meta_b) + 1) if (icindekiler_modu and meta_b) else eklenen
                    if icindekiler_modu:  # 0.5.37: aynı sayfada bulunan sonraki girdinin önüne (paragraf bölünmesin)
                        sonraki_k = next((kk for j in range(n_im + 1, len(sayfa_imleri)) if atanan.get(j) is not None
                                          for kk, pp in enumerate(yeni_paras) if pp is atanan[j] and kk not in meta_b), None)
                        if sonraki_k is not None and sonraki_k >= yer:
                            yer = sonraki_k
                    yeni_paras.insert(yer, ("b", bas, 0))
                    meta_b = {(kk + 1 if kk >= yer else kk): v for kk, v in meta_b.items()}
                    asil_b = {(kk + 1 if kk >= yer else kk) for kk in asil_b}
                    k = yer
                    eklenen += 1
                if icindekiler_modu and bulundu:
                    once = len(yeni_paras)
                    bas = _toc_basligi_yerlestir(yeni_paras, k, meta_b, bas)
                    if len(yeni_paras) > once:  # paragraf bölündü: sonraki sıralar bir kaydı
                        asil_b = {(kk + 1 if kk > k else kk) for kk in asil_b}
                yeni_paras[k] = ("b", yeni_paras[k][1], yeni_paras[k][2])
                meta_b[k] = (sv, bas)
            if icindekiler_modu and toc_girdi < 15:  # kısa içindekiler (yalnız bölümler): gövdedeki belirgin büyük
                for k in sorted(asil_b):                    # başlık önceki girdinin altına eklenir
                    t, m, b = yeni_paras[k]
                    if k not in meta_b and t == "p" and b >= g * 1.12 and anlamli_baslik(SAYFA_ISARET.sub("", m)):
                        meta_b[k] = (None, None)
                        yeni_paras[k] = ("b", m, b)
        if icindekiler_modu:
            yeni_paras, meta_b = _devam_satirlarini_birlestir(yeni_paras, meta_b, asil_b)
        etiket = "\ue002" + nolar[i] + "\ue003" if nolar[i] else ""
        for k, (tur, metin, boy) in enumerate(yeni_paras):
            if tur == "sil":
                continue
            ilk = k == 0
            onceki = ogeler[-1] if ogeler else None
            # sayfa geçişinde bölünen paragraf: öncekiyle birleştir
            kuyruk_m = re.search(r"((?:\{\{n\d{4,}\}\})+)$", onceki["metin"]) if onceki else None
            if ilk and tur == "p" and onceki and onceki["tur"] == "p" and metin[:1].islower() and not onceki.get("koru") \
                    and not onceki["metin"][:kuyruk_m.start() if kuyruk_m else None].endswith(END_PUNCT):
                kuyruk = kuyruk_m.group(1) if kuyruk_m else ""
                sol = onceki["metin"][:kuyruk_m.start()] if kuyruk_m else onceki["metin"]
                if sol.endswith(("-", "‐")):
                    kel_sol = re.search(r"([^\W\d_]+)[-‐]$", sol)
                    kel_sag = re.match(r"([^\W\d_]+)", metin)
                    if kel_sol and kel_sag:
                        birlesik = DZ._birlesik(kel_sol.group(1), kel_sag.group(1)) or (kel_sol.group(1) + kel_sag.group(1))
                        onceki["metin"] = sol[:kel_sol.start()] + etiket + birlesik + kuyruk + metin[kel_sag.end():]
                    else:
                        onceki["metin"] = sol[:-1] + etiket + metin + kuyruk
                else:
                    onceki["metin"] = sol + kuyruk + " " + etiket + metin
                continue
            if k in meta_b:  # yer iminden başlık: metni yer imindeki yazı
                sv, bas = meta_b[k]
                if sv is None:  # içindekilerde olmayan başlık: kendi yazısı, bir alt seviye
                    ogeler.append({"tur": "baslik", "metin": (etiket if ilk else "") + metin, "boy": boy,
                                   "seviye": min(son_seviye + 1, 3), "fihrist": True, "onar": True})
                    continue
                son_seviye = sv
                ogeler.append({"tur": "baslik", "metin": (etiket if ilk else "") + bas, "boy": 0, "seviye": sv, "fihrist": True,
                               "onar": icindekiler_modu})
                continue
            ogeler.append({"tur": "baslik" if tur == "b" else "p", "metin": (etiket if ilk else "") + metin, "boy": boy,
                           "ocr": sayfalar[i][3]})
        if not yeni_paras and etiket and ogeler:
            pass  # boş sayfa: numarası atlanır
        if ilerleme and j % 20 == 0:
            ilerleme(f"Sayfa yapısı: {j + 1}/{len(kalan)}")
    # basılı içindekiler/fihrist sayfaları kitaptan silinir (0.5.8: EPUB'da liste ve içindekiler yok)
    if not yer_imi_modu:
        _sahte_basliklari_ayikla(ogeler)
    _kopuk_paragraflari_birlestir(ogeler)
    if not yer_imi_modu and _bolum_iskeleti(ogeler):  # içindekiler/yer imi yok, metinde "… Bölüm" başlıkları var
        bilgi["yapi"] = "fihrist"
        bilgi["fihrist_kaynagi"] = "bolum_basliklari"
    bilgi["govde_boyu"] = govde
    return ogeler, notlar, bilgi


def _sahte_basliklari_ayikla(ogeler):
    """Yazı boyu tahmininin başlık sandığı paragraf parçaları ve tarama lekeleri: küçük harfle başlayan ("rılmıştır.",
    "dür.»" — paragrafın son satırı), 3'ten az harfli ("HI", "BH") ya da "|" ile biten satır başlık değildir; paragraf
    olur (ardından kopuk paragraf birleştirme onu cümlesine geri ekler)."""
    for k, o in enumerate(ogeler):
        if o["tur"] != "baslik" or o.get("koru") or o.get("fihrist"):
            continue
        t = SAYFA_ISARET.sub("", o["metin"]).strip()
        if re.match(r"[a-zçğıöşüâîû]", t) or _harf(t) < 3 or t.endswith("|"):
            ogeler[k] = dict(o, tur="p")


def _kopuk_ekle(sol, sag):
    """Kopuk paragrafı öncekine ekler. Önceki satır sonu tiresiyle bitiyorsa (heceleme: "gay-" + "ya kuyusu") kelime
    birleşir, araya boşluk girmez (0.5.29; eskiden "gay- ya" kalıyordu). Sayfa geçişindeki birleştirmeyle aynı karar."""
    sol, sag = sol.rstrip(), sag.lstrip()
    # 0.5.30: tireden sonra sayfanın sahipsiz dipnotu eklenmiş olabilir ("tas-{{n0005}}" + "dik"): işaret kelimeden sonraya
    isaret = re.search(r"((?:\{\{n\d+\}\}|[\ue000-\ue003][^\ue000-\ue003]*[\ue000-\ue003])+)$", sol)
    kuyruk = isaret.group(1) if isaret else ""
    govde = sol[:isaret.start()] if isaret else sol
    kel_sol = re.search(r"([^\W\d_]+)[-‐]$", govde)
    kel_sag = re.match(r"([a-zçğıöşüâîû][^\W\d_]*)", sag)
    if kel_sol and kel_sag:
        birlesik = DZ._birlesik(kel_sol.group(1), kel_sag.group(1)) or (kel_sol.group(1) + kel_sag.group(1))
        return govde[:kel_sol.start()] + birlesik + kuyruk + sag[kel_sag.end():]
    if kel_sol and sag[:1] in "'’":  # "Allah-" + "'ın"
        ek = re.match(r"['’][^\W\d_]*", sag)
        return govde[:-1] + ek.group(0) + kuyruk + sag[ek.end():]
    return sol + " " + sag


def _kopuk_paragraflari_birlestir(ogeler):
    """Cümlesi yarıda kalan paragrafın devamı ayrı paragraf olmuş (kalın ayet meali satır satır, sayfa geçişi, araya
    giren dipnot): önceki paragraf cümle sonu işaretiyle bitmiyorsa ve sonraki küçük harfle başlıyorsa birleşir
    ("…bu ni'met-" + "leri, siz iyi…"). Satır içinde kalan tire ("kay- bolmaz") sonraki temizlikte birleşir.
    Liste maddeleri ("b) …", "0) …") ve korunan (sona taşınan içindekiler) satırlar birleşmez."""
    yeni = []
    for o in ogeler:
        p = yeni[-1] if yeni else None
        if p and o["tur"] == "p" and p["tur"] == "p" and not o.get("koru") and not p.get("koru"):
            once = re.sub(r"\{\{n\d+\}\}|[\ue000-\ue003]", "", SAYFA_ISARET.sub("", p["metin"])).rstrip()
            sonra = SAYFA_ISARET.sub("", o["metin"]).lstrip()
            if re.search(r"[^\W\d_][-‐]$", once) and re.match(r"\d{1,3}\s+[a-zçğıöşüâîû]", sonra):
                # 0.5.41: heceleme tiresinden sonra sayfa numarası araya girmiş ("gel-" + "47 miştir"): numara atılır
                o = dict(o, metin=re.sub(r"^((?:\s*\ue002[^\ue003]{1,20}\ue003)*)\s*\d{1,3}\s+", r"\1", o["metin"], count=1))
                sonra = SAYFA_ISARET.sub("", o["metin"]).lstrip()
            if once and _LATIN.search(once) and not re.match(r"[a-zçğıöşü\d][)\].]\s", sonra) and (
                    (not once.endswith(END_PUNCT) and _AR.search(once[-30:])) or
                    (once.endswith((")", "﴾")) and _AR.search(once[-80:]) and (sonra.startswith("«") or sonra[:1].islower()))):
                yeni[-1] = dict(p, metin=_kopuk_ekle(p["metin"], o["metin"]))
                continue
            if once and not once.endswith(END_PUNCT) and re.match(r"[a-zçğıöşüâîû]", sonra) and \
                    not re.match(r"[a-zçğıöşü][)\].]\s", sonra) and not re.match(r"^\(?[a-zçğıöşü\d][)\].]\s", once):
                yeni[-1] = dict(p, metin=_kopuk_ekle(p["metin"], o["metin"]))
                continue
        yeni.append(o)
    ogeler[:] = yeni


_BOLUM_ON = re.compile(r"^(birinci|ikinci|üçüncü|dördüncü|beşinci|altıncı|yedinci|sekizinci|dokuzuncu|onuncu|"
                       r"on\s?birinci|on\s?ikinci|\d{1,2}\.?|[ivxlc]{1,6}\.?)\s+(bölüm|kısım|fasıl|bab|kitap|makale)\b")
_ANA_BASLIK = re.compile(r"^(önsöz|ön söz|giriş|mukaddime|takdim|sunuş|başlarken|sonuç|son söz|hâtime|hatime|"
                         r"netice|bibliyografya|kaynakça|kaynaklar)\b[.:]?$")


def _bolum_iskeleti(ogeler):
    """Basılı içindekiler ve yer imi yoksa fihrist iskeleti metindeki bölüm başlıklarından: "Birinci Bölüm …"
    (ve Önsöz, Giriş, Mukaddime, Sonuç gibi) başlıklar seviye 1, öteki başlıklar seviye 2. İki nokta, ünlem ya da soru
    işaretiyle biten satır ("Hazret-i … buyurur:", "Tarsın!") başlık değildir. Bölüm satırının hemen ardından gelen başlık
    ("İKİNCİ BÖLÜM" + "TEVBE") onunla birleşir. En az iki bölüm başlığı yoksa hiçbir şey yapılmaz."""
    temiz = lambda o: SAYFA_ISARET.sub("", o["metin"]).strip()
    bas = [o for o in ogeler if o["tur"] == "baslik" and not o.get("koru")]
    if sum(1 for o in bas if _BOLUM_ON.match(_tr_kucuk(temiz(o)))) < 2:
        return False
    yeni, onceki_bolum = [], None
    for o in ogeler:
        if o["tur"] != "baslik" or o.get("koru"):
            yeni.append(o)
            onceki_bolum = None
            continue
        t = temiz(o)
        kucuk = _tr_kucuk(t)
        if t.endswith((":", "!", "?")) or len(t.split()) > 14 or not _harf(t):
            yeni.append(dict(o, tur="p"))  # konuşma/alıntı girişi, başlık değil
            onceki_bolum = None
            continue
        if _BOLUM_ON.match(kucuk) or _ANA_BASLIK.match(kucuk):
            o = dict(o, seviye=1, fihrist=True, onar=True)
            yeni.append(o)
            onceki_bolum = o if _BOLUM_ON.match(kucuk) and len(t.split()) <= 3 else None
            continue
        harfler = [c for c in t if c.isalpha()]
        if len(harfler) < 4 or sum(c.isupper() for c in harfler) < 0.8 * len(harfler):
            yeni.append(dict(o, tur="p"))  # alt başlık değil (karışık harfli cümle, tarama lekesi)
            onceki_bolum = None
            continue
        if onceki_bolum is not None:  # "İKİNCİ BÖLÜM" + "TEVBE" -> "İKİNCİ BÖLÜM: TEVBE"
            onceki_bolum["metin"] = onceki_bolum["metin"].rstrip(" .:") + ": " + t
            onceki_bolum = None
            continue
        yeni.append(dict(o, seviye=2, fihrist=True, onar=True))
    ogeler[:] = yeni
    _kopuk_paragraflari_birlestir(ogeler)  # paragrafa dönen parçalar cümlesine
    return True


# ======================= EPUB / DOCX / TXT =======================
_NOT_BASLIK = re.compile(r"^(notlar|dipnotlar|sonnotlar|açıklamalar|notes|endnotes|footnotes)[.:]?$", re.I)
_NOKTALI = re.compile(r"(\.{3,}|…{2,}|(\. ){3,})\s*\d{0,4}\s*$|\s\d{1,4}\s*$")


def _on_temizlik(ogeler):
    """İçindekiler bölümü (noktalı/numaralı satırlar), baştaki künye satırları ve içi boş Notlar başlıkları atılır."""
    yazi = lambda o: SAYFA_ISARET.sub("", o["metin"]).strip()
    out, i, n = [], 0, len(ogeler)
    while i < n:
        o = ogeler[i]
        if o["tur"] == "baslik" and TS.ICINDEKILER.search(yazi(o)) and len(yazi(o)) < 40 and i < max(10, n * 0.3):
            j = i + 1
            while j < n and ogeler[j]["tur"] == "p" and (_NOKTALI.search(yazi(ogeler[j])) or
                                                        TS.KUNYE.search(yazi(ogeler[j])) or len(yazi(ogeler[j])) < 60):
                j += 1
            i = j
            continue
        if o["tur"] == "p" and i < max(10, n * 0.05) and TS.KUNYE.search(yazi(o)) and len(yazi(o)) < 200:
            i += 1
            continue
        if o["tur"] == "baslik" and _NOT_BASLIK.match(yazi(o)) and (i + 1 == n or ogeler[i + 1]["tur"] == "baslik"):
            i += 1
            continue
        out.append(o)
        i += 1
    return out

_WORD_YORUM = re.compile(rb"<!--.*?-->", re.S)
_WORD_ALAN = re.compile(rb"<!\[if supportFields\]>.*?<!\[endif\]>", re.S)
_WORD_ISARET = re.compile(rb"<!\[(?:if[^\]]*|endif)\]>")


def _word_temizle(veri):
    """Word'den dönüştürülmüş EPUB'lardaki gizli kodlar (koşullu yorumlar, alan kodları) metne sızmasın."""
    if isinstance(veri, str):
        veri = veri.encode("utf-8")
    veri = _WORD_YORUM.sub(b"", veri)
    veri = _WORD_ALAN.sub(b"", veri)
    return _WORD_ISARET.sub(b"", veri)


_BLOK = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "dd", "dt", "pre"]


# 0.5.41: EPUB dipnot atfı olarak sayılan kısa bağlantı yazıları: 12, [12], (12), *, (*), (**), üst simge rakam
_EPUB_ATIF = r"[\[\(]?\d{1,3}[\]\)]?|\*{1,3}|\(\*{1,3}\)|[¹²³⁴-⁹⁰]+"
_NOT_ETIKETI = r"\(\s*(?:\*{1,3}|[Hh][âa]şiye(?:cik)?(?:\s*-\s*\d{1,2})?)\s*\)"


def _geri_baglanti(el, ad, atif_yeri):
    """0.5.41: dipnot hedefi kendisi de bağlantı (Calibre/Word: <a href="metin.html#ref" id="not">[10]</a>): yalnız metindeki
    atfa geri dönüyorsa dipnottur (Özün Özü, Âsâr-ı Bedîiyye); başka yere giden bağlantı eskisi gibi sayılmaz."""
    dosya, _, frag = el.get("href", "").partition("#")
    return bool(frag) and (os.path.basename(dosya) or ad, frag) in atif_yeri


def _epub_not_metni(metin):
    """Dipnot metninin başındaki numara/işaret ("[ 10 ]", "(*):", "(Haşiye-2):") ve sonundaki geri dönüş oku (↵) atılır."""
    metin = re.sub(r"^[\[\(]?\s*\d{1,3}\s*[\]\)]?[.\s]*", "", metin).strip()
    metin = re.sub(r"^(?:" + _NOT_ETIKETI + r"|\*{1,3}(?=\s))\s*[:.]?\s*", "", metin).strip()   # 0.5.41
    return re.sub(r"\s*[↵↩⤴]+\s*$", "", metin).strip()


def _cift_isaret_sil(metin):
    """0.5.41: bağlanmış atıftan hemen sonra kaynağın kendi işareti ("{{n0009}}(*)", "{{n0003}}(Haşiye)"): tek atıf kalır."""
    return re.sub(r"(\{\{n\d+\}\})\s*" + _NOT_ETIKETI, r"\1", metin)


def _baslik_cumlesi(metin):
    """0.5.41: başlık etiketi (h1-h6) taşıyan ama başlık olmayan satır (Âsâr-ı Bedîiyye: kaynağın kalın yazdığı soru-cevap ve
    cümleler): "S- …", "C- …", "Sual: …", "VEHİM: …", küçük harfle başlayan, ya da birden çok cümleli/uzun ve başlık
    biçiminde olmayan (kelimelerinin çoğu büyük harfle başlamıyor) satır. Arapça satır ve kısa başlıklar eskisi gibi."""
    t = re.sub(r"\{\{n\d+\}\}|" + _NOT_ETIKETI, "", SAYFA_ISARET.sub("", metin)).strip()
    harf = re.findall(r"[^\W\d_]", t)
    if not harf or len(_AR.findall(t)) * 2 > len(harf):
        return False
    if re.match(r"(?:[SC]\s*[-–:]|S-\(|(?:Sual|SUAL|Elcevab|ELCEVAB|Cevab|CEVAB|VEHİM)\s*:)", t):
        return True
    if re.match(r"[a-zçğıöşüâîû]", t):
        return True
    kel = re.findall(r"[^\W\d_][^\s]*", t)
    buyuk = sum(1 for k in kel if k[0].isupper()) / max(1, len(kel))
    if buyuk >= 0.7 or t.isupper():
        return False
    return (len(kel) >= 8 and bool(re.search(r"[.!?;:]\s+\S", t))) or len(kel) > 14


def _buyuk_harf_onar(t):
    """0.5.41: "GiRiŞ" -> "GİRİŞ" (büyük harfli kelimede küçük kalmış i)."""
    return re.sub(r"[^\W\d_]{3,}", lambda m: m.group().replace("i", "İ")
                  if sum(c.isupper() for c in m.group()) >= 2 and set(c for c in m.group() if c.islower()) == {"i"} else m.group(), t)


_KUCUK_BAG = {"ve", "ile", "ki", "mi", "mı", "mu", "mü", "de", "da", "ya", "veya", "yahut", "ile", "bir", "için", "gibi", "ne"}


def _etiketsiz_baslik_mi(once, t, sonra):
    t = SAYFA_ISARET.sub("", t).strip()
    kel = t.split()
    if not 1 <= len(kel) <= 8 or len(t) > 70 or not t[:1].isupper() or K.NOT_ISARETI.search(t):
        return False
    if re.search(r"[.,;:…»\"'”’\-–!]$", t) or _AR.search(t):
        return False
    tum_buyuk = t.upper() == t and len(_harf_dizi(t)) >= 3
    if tum_buyuk:
        return not re.search(r"\d", t)
    if "," in t:
        return False
    say = [k for k in kel if len(_harf_dizi(k)) >= 3 and DZ._kucuk(_harf_dizi(k)) not in _KUCUK_BAG]
    if not say or sum(1 for k in say if k[:1].isupper()) / len(say) < 0.6:
        return False
    once = SAYFA_ISARET.sub("", once or "").strip()
    return len((sonra or "").split()) >= 12 and (not once or once.endswith(END_PUNCT) or once.upper() == once)


def _harf_dizi(t):
    return re.sub(r"[\W\d_]", "", t)


def _etiketsiz_basliklar(ogeler):
    """0.5.41: başlık etiketi hiç olmayan EPUB'da (her şey <p>) kısa, başlık biçiminde (tamamı büyük harf ya da kelimelerin
    çoğu büyük harfle başlıyor), noktalamayla bitmeyen, önceki paragraf cümle sonuyla biten ve arkasından uzun paragraf
    gelen satır başlıktır. En az 3 başlık bulunmazsa hiçbir şey değişmez (düz metin kitabı)."""
    adaylar = []
    for k, o in enumerate(ogeler):
        if o["tur"] != "p" or o.get("koru"):
            continue
        once = ogeler[k - 1]["metin"] if k else ""
        sonra = ogeler[k + 1]["metin"] if k + 1 < len(ogeler) else ""
        if _etiketsiz_baslik_mi(once, o["metin"], sonra):
            adaylar.append(k)
    if len(adaylar) < 3:
        return
    for k in adaylar:
        t = _buyuk_harf_onar(ogeler[k]["metin"])
        yalin = DZ._kucuk(SAYFA_ISARET.sub("", t)).strip()
        ana = t.upper() == t and (_BOLUM_ON.match(yalin) or _ANA_BASLIK.match(yalin))
        ogeler[k] = dict(ogeler[k], tur="baslik", metin=t, boy=6 if ana else 5)


def epub_oku(yol, ilerleme=None):
    """EPUB -> (öğeler, dipnotlar, bilgi). h1-h6 başlık; noteref bağlantıları dipnot; pagebreak işaretleri sayfa."""
    _gerekli()
    from bs4 import BeautifulSoup, NavigableString
    from ebooklib import ITEM_DOCUMENT, epub
    book = epub.read_epub(yol, options={"ignore_ncx": False})  # EPUB2 (Calibre) fihristi NCX'te
    belgeler = []
    for idref, _ in book.spine:
        item = book.get_item_with_id(idref)
        # bazı EPUB'lar .html sayfalarının türünü yanlış işaretler: uzantıya da bakılır
        if item and (item.get_type() == ITEM_DOCUMENT or item.get_name().lower().endswith((".html", ".htm", ".xhtml"))):
            belgeler.append((os.path.basename(item.get_name()), BeautifulSoup(_word_temizle(item.get_content()), "html.parser")))
    # 0.5.25: dipnottan metne geri dönüş bağlantısını ayırmak için her öğenin okuma sırasındaki yeri
    _sira = {}
    for _i, (_ad, _soup) in enumerate(belgeler):
        for _k, _el in enumerate(_soup.find_all(True)):
            _sira[id(_el)] = (_i, _k)
            if _el.get("id"):
                _sira.setdefault((_ad, _el["id"]), (_i, _k))
    # 1) dipnot hedefleri: kısa (rakam, [1], *) bağlantıların gösterdiği öğeler
    hedef, atif_yeri = {}, set()
    for ad, soup in belgeler:
        for a in soup.find_all("a", href=True):
            yazi = re.sub(r"\s+", "", a.get_text(strip=True))  # "( 2 )" -> "(2)"
            tip = (a.get("epub:type") or "") + " " + (a.get("role") or "")
            if "#" in a["href"] and ("noteref" in tip or re.fullmatch(_EPUB_ATIF, yazi)):
                dosya, frag = a["href"].split("#", 1)
                _hk = _sira.get((os.path.basename(dosya) or ad, frag))
                if _hk is not None and _hk < _sira.get(id(a), (0, 0)):
                    continue  # 0.5.25: geri dönüş bağlantısı (dipnottan metne): hedefi dipnot değil
                hedef[(os.path.basename(dosya) or ad, frag)] = None
                # 0.5.41: atfın yeri (bağlantının ve üst öğelerinin kimliği): dipnottaki geri bağlantı buraya döner
                for _u in [a] + list(a.parents)[:2]:
                    if getattr(_u, "get", None) and _u.get("id"):
                        atif_yeri.add((ad, _u["id"]))
    notlar, not_elemanlari, gid_of = {}, set(), {}
    for ad, soup in belgeler:
        for el in soup.find_all(id=True):
            if (ad, el["id"]) in hedef and not (el.name == "a" and el.has_attr("href") and not _geri_baglanti(el, ad, atif_yeri)):
                kap = el
                if el.name in ("a", "span", "sup"):  # hedef bağlantının kendisi: notun paragrafını al
                    kap = el.find_parent(["p", "li", "aside", "div", "dd"]) or el
                    # 0.5.41: Word'ün dipnot kutusu (<div id="ftn2"> içinde birkaç paragraf): kutuda başka not yoksa hepsi
                    kutu = kap.find_parent("div") if kap.name == "p" else None
                    if kutu is not None and len(kutu.get_text(" ", strip=True)) < 6000 and \
                            sum(1 for _a in kutu.find_all(id=True) if (ad, _a["id"]) in hedef) == 1:
                        kap = kutu
                if kap.name == "div":   # kutudaki paragraflar boşlukla, paragraf içi Word parçaları boşluksuz birleşir
                    parca = [b for b in kap.find_all(_BLOK) if not b.find(_BLOK)] or [kap]
                    metin = _epub_not_metni(" ".join(TS.norm(b.get_text("")) for b in parca if b.get_text(strip=True)))
                else:
                    metin = _epub_not_metni(kap.get_text(" ", strip=True))
                gid = "n%04d" % (len(notlar) + 1)
                notlar[gid] = metin
                gid_of[(ad, el["id"])] = gid
                not_elemanlari.add(id(kap))
        for el in soup.find_all(["aside", "section", "div", "ol"]):
            tip = (el.get("epub:type") or "") + " " + (el.get("role") or "")
            if re.search(r"footnote|endnote|rearnote", tip):
                not_elemanlari.add(id(el))

    ogeler = []
    fihrist = _epub_fihristi(book, belgeler)  # kitabın kendi fihristi: id(blok) -> (seviye, başlık, önüne_ekle)

    def metin_cikar(el, ad):
        out = []
        for c in el.descendants:
            if isinstance(c, NavigableString):
                if c.parent and c.parent.name in ("script", "style"):
                    continue
                if any(p.name == "a" and p.get("href", "").count("#") and
                       (os.path.basename(p["href"].split("#")[0]) or ad, p["href"].split("#", 1)[1]) in gid_of
                       for p in c.parents if p is not el and p.name == "a"):
                    continue
                if any(p.name == "span" and (p.get("data-ses") == "yok" or "okunmaz" in (p.get("class") or []))
                       for p in c.parents if p is not el) or \
                        (el.get("data-ses") == "yok" or "okunmaz" in (el.get("class") or [])):
                    out.append(K.SES_AC + str(c) + K.SES_KAPA)   # 0.5.52: Hazırlık'ın okunmaz işareti (seslendirmede atlanır)
                    continue
                out.append(str(c))
            elif c.name == "a" and "#" in c.get("href", ""):
                dosya, frag = c["href"].split("#", 1)
                g = gid_of.get((os.path.basename(dosya) or ad, frag))
                if g:
                    out.append("{{" + g + "}}")
            elif c.name in ("span", "a", "div") and re.search(r"pagebreak", (c.get("epub:type") or "") + (c.get("role") or "")):
                et = c.get("aria-label") or c.get("title") or c.get_text(strip=True) or re.sub(r"\D", "", c.get("id", ""))
                if et:
                    out.append("\ue002" + _rakam(et.strip()) + "\ue003")
            elif c.name == "br":
                out.append(" ")
        return TS.norm("".join(out))

    ilk_belge = fihrist["ilk_belge"] if fihrist else 0
    toc_satirlari = []  # baştaki basılı içindekiler sayfası: kitabın sonuna
    for ad, soup in belgeler[:ilk_belge]:
        govde = soup.body or soup
        bl = [b for b in govde.find_all(_BLOK) if not b.find(_BLOK) and b.get_text(strip=True)]
        if bl and (any(TS.ICINDEKILER.search(b.get_text(" ", strip=True)) for b in bl[:3]) or
                   sum(1 for b in bl if b.find("a", href=True)) >= 0.5 * len(bl)):
            toc_satirlari += [TS.norm(b.get_text(" ", strip=True)) for b in bl
                              if not _icindekiler_basligi(b.get_text(" ", strip=True))]
    son_seviye = 1  # fihristteki son başlığın seviyesi (fihristte olmayan gerçek başlık etiketi bunun altına)
    for sira, (ad, soup) in enumerate(belgeler):
        if sira < ilk_belge:
            # 0.5.25: kapak sayfasındaki eserin kendi tanıtım paragrafı (uzun; künye, fihrist değil) metnin başına
            for el in (soup.body or soup).find_all(_BLOK):
                if el.find(_BLOK) or el.find("a", href=True) or any(id(q) in not_elemanlari for q in [el] + list(el.parents)):
                    continue
                t = metin_cikar(el, ad)
                if len(t.split()) >= 15 and not TS.KUNYE.search(t) and not TS.ICINDEKILER.search(t):
                    ogeler.append({"tur": "p", "metin": t, "boy": 0, "koru": True})
            continue  # fihristin gösterdiği ilk yerden önceki kapak, künye, içindekiler sayfası
        govde = soup.body or soup
        for el in govde.find_all(_BLOK):
            if el.find(_BLOK) or any(id(p) in not_elemanlari for p in [el] + list(el.parents)):
                continue
            metin = _cift_isaret_sil(metin_cikar(el, ad))
            hedef_f = fihrist["bloklar"].get(id(el)) if fihrist else None
            if hedef_f:
                seviye, baslik, onune = hedef_f
                son_seviye = seviye
                if onune:  # gösterilen yer sıradan paragraf: başlık önüne eklenir, paragraf kaybolmaz
                    ogeler.append({"tur": "baslik", "metin": baslik, "boy": 0, "seviye": seviye, "fihrist": True})
                else:     # başlığın kendisi: metni fihristteki temiz yazı (sayfa işaretleri korunur)
                    isaret = "".join("\ue002" + e + "\ue003" for e in SAYFA_ISARET.findall(metin))
                    notlar_b = "".join(re.findall(r"\{\{n\d+\}\}", metin))
                    if notlar_b:  # 0.5.41: başlıktaki dipnot ("Âlem-i Ceberût [15]"): fihristteki "[15]" yerine bağlı atıf
                        baslik = re.sub(r"\s*(?:[\[\(]\s*\d{1,3}\s*[\]\)]|\(\*{1,3}\))\s*$", "", baslik) + notlar_b
                    ogeler.append({"tur": "baslik", "metin": isaret + baslik, "boy": 0, "seviye": seviye, "fihrist": True})
                    continue
            if not metin or (TS.PAGE_NUM.match(metin) and "\ue002" not in metin):
                continue
            if el.name[0] == "h" and el.name[1:].isdigit() and _baslik_cumlesi(metin):
                ogeler.append({"tur": "p", "metin": metin, "boy": 0})   # 0.5.41: başlık etiketli soru/cümle satırı
            elif el.name[0] == "h" and el.name[1:].isdigit() and not fihrist:
                ogeler.append({"tur": "baslik", "metin": metin, "boy": 7 - int(el.name[1])})
            elif el.name[0] == "h" and el.name[1:].isdigit() and not _NOT_BASLIK.match(metin):
                # fihristte olmayan gerçek başlık etiketi (h1-h6): fihristteki son başlığın bir alt seviyesi
                ogeler.append({"tur": "baslik", "metin": metin, "boy": 0, "seviye": min(son_seviye + 1, 3), "fihrist": True})
            else:
                ogeler.append({"tur": "p", "metin": metin, "boy": 0})
    if not fihrist and not any(o["tur"] == "baslik" for o in ogeler):
        _etiketsiz_basliklar(ogeler)   # 0.5.41: hiç başlık etiketi olmayan EPUB (Makâlât: "GiRiŞ", "Şems'in Ailesi")
    if not fihrist:  # kitabın fihristi yoksa: Stüdyo'nun kuralı (ilk içerik başlığından başlat) ve ön temizlik
        yazilar = [SAYFA_ISARET.sub("", o["metin"]) for o in ogeler]
        temiz = TS.paragraflari_bastan_temizle(yazilar)
        ogeler = _on_temizlik(ogeler[len(yazilar) - len(temiz):])
    else:
        ogeler = [o for i, o in enumerate(ogeler) if not (o["tur"] == "baslik" and not o.get("fihrist") and
                                                         _NOT_BASLIK.match(o["metin"]))]
    # EPUB'ın içindeki basılı içindekiler/fihrist bölümü kitaptan silinir (0.5.8)
    bilgi = {"baslik": (book.get_metadata("DC", "title") or [[""]])[0][0],
             "yazar": (book.get_metadata("DC", "creator") or [[""]])[0][0], "ocr": 0, "bozuk_katman": False,
             "yapi": "fihrist" if fihrist else None, "kapak_resmi": _epub_kapak(book)}
    return ogeler, notlar, bilgi


def _epub_kapak(book):
    """EPUB'un kendi kapak resmi: (bayt, tür) ya da None."""
    from ebooklib import ITEM_COVER, ITEM_IMAGE
    kapak_id = None
    for _, ozellik in book.get_metadata("OPF", "cover") or []:
        kapak_id = (ozellik or {}).get("content") or kapak_id
    adaylar = []
    for it in book.get_items():
        tur = getattr(it, "media_type", "") or ""
        if not tur.startswith("image/"):
            continue
        ad = (it.get_id() or "") + " " + (it.get_name() or "")
        if it.get_type() == ITEM_COVER or it.get_id() == kapak_id:
            return (it.get_content(), tur)
        if "cover" in ad.lower() or "kapak" in ad.lower():
            adaylar.append(it)
    return (adaylar[0].get_content(), adaylar[0].media_type) if adaylar else None


def _sikistir(t):
    """Karşılaştırma için: şapkasız, boşluksuz, küçük harf ('İ SLÂMIN ... R İ' = 'İSLÂMIN ... Rİ')."""
    from .katalog import sade
    return sade(t).replace(" ", "")


def _benzer_baslik(metin, baslik):
    """Gösterilen blok başlığın kendisi mi? Aynı kelimelerle başlasa bile başlıktan çok uzun paragraf başlık değildir."""
    a, b = _sikistir(SAYFA_ISARET.sub("", metin)), _sikistir(baslik)
    if not (a and b) or len(a) > len(b) * 1.3 + 12:
        return False
    return a == b or a.startswith(b) or b.startswith(a) or (len(b) > 8 and b in a)


def _epub_fihristi(book, belgeler):
    """EPUB'un kendi fihristi (nav ya da NCX): her satırın gösterdiği blok başlık olur, girintisi seviyesi.
    Döndürür {'bloklar': {id(blok): (seviye, başlık, önüne_ekle)}, 'ilk_belge': sıra} ya da None (fihrist yok/yetersiz)."""
    duz = []

    def gez(x, derinlik):
        # 0.5.77: ebooklib fihristi her zaman (başlık, [alt liste]) vermiyor; alt kısım tek bir Link de olabiliyor
        # (13 Kasım: Alemlerin Kapısı, Fusûsu'l-Hikem Anahtarları -> "TypeError: 'Link' object is not iterable"). Her biçim kabul edilir.
        if isinstance(x, list):
            for o in x:
                gez(o, derinlik)
        elif isinstance(x, tuple):
            if x:
                gez(x[0], derinlik)
                for alt in x[1:]:
                    gez(alt, derinlik + 1)
        elif getattr(x, "href", None):
            duz.append((derinlik, getattr(x, "title", "") or "", x.href))
    try:
        gez(book.toc or [], 0)
    except Exception:       # noqa: BLE001  fihrist okunamazsa kitap durmaz: fihristsiz yol kullanılır
        return None
    duz = [(d, TS.norm(t or ""), h) for d, t, h in duz if (t or "").strip()]
    if len(duz) < 2:
        return None
    sira_of = {ad: i for i, (ad, _) in enumerate(belgeler)}
    bloklar, ilk = {}, None
    for derinlik, baslik, href in duz:
        dosya, _, frag = href.partition("#")
        dosya = os.path.basename(dosya)
        if dosya not in sira_of:
            continue
        soup = belgeler[sira_of[dosya]][1]
        govde = soup.body or soup
        if frag:
            el = govde.find(id=frag)
            if el is None:
                continue
            blok = el if el.name in _BLOK else (el.find_parent(_BLOK) or el.find_next(_BLOK))
        else:  # dosyanın başı: ilk dolu blok
            blok = next((b for b in govde.find_all(_BLOK) if not b.find(_BLOK) and b.get_text(strip=True)), None)
        if blok is None or id(blok) in bloklar:
            continue
        onune = not _benzer_baslik(blok.get_text(" ", strip=True), baslik)
        bloklar[id(blok)] = (min(derinlik + 1, 3), baslik, onune)
        ilk = sira_of[dosya] if ilk is None else min(ilk, sira_of[dosya])
    if len(bloklar) < 2:
        return None
    return {"bloklar": bloklar, "ilk_belge": ilk or 0}


def docx_oku(yol, ilerleme=None):
    _gerekli()
    import docx
    d = docx.Document(yol)
    ogeler, stil_baslik = [], ""
    for p in d.paragraphs:
        t = TS.norm(p.text)
        if not t or TS.PAGE_NUM.match(t):
            continue
        stil = (p.style.name or "").lower() if p.style is not None else ""
        m = re.search(r"(heading|başlık|baslik)\s*(\d)", stil)
        if stil in ("title", "konu başlığı", "kitap adı"):
            stil_baslik = stil_baslik or t  # kitabın adı künyeye gider, metne değil
        elif m:
            ogeler.append({"tur": "baslik", "metin": t, "boy": 7 - int(m.group(2))})
        else:
            ogeler.append({"tur": "p", "metin": t, "boy": 0})
    yazilar = [o["metin"] for o in ogeler]
    temiz = TS.paragraflari_bastan_temizle(yazilar)
    cp = d.core_properties
    return _on_temizlik(ogeler[len(yazilar) - len(temiz):]), {}, {"baslik": cp.title or stil_baslik, "yazar": cp.author or "",
                                                                  "ocr": 0, "bozuk_katman": False}


def txt_oku(yol, ilerleme=None):
    _gerekli()
    paras = TS.from_txt_bytes(open(yol, "rb").read())
    ogeler = []
    for t in TS.paragraflari_bastan_temizle(paras):  # noqa: B007
        harf = [c for c in t if c.isalpha()]
        b = len(t) <= 60 and (TS.ICERIK_BASLIK.match(t) or BOLUM_NO.match(t) or (harf and all(c.isupper() for c in harf)))
        ogeler.append({"tur": "baslik" if b else "p", "metin": t, "boy": 0})
    return _on_temizlik(ogeler), {}, {"baslik": "", "yazar": "", "ocr": 0, "bozuk_katman": False}


# ======================= ortak: düzeltme ve kitap.json =======================
def _buyuk_harfli(t):
    h = [c for c in SAYFA_ISARET.sub("", t) if c.isalpha()]
    return bool(h) and all(c.isupper() for c in h)


_COP_ISARET = re.compile(r"[#»«|<>@^~_=\\{}\[\]]")


def anlamli_baslik(t):
    """Başlık gerçekten başlık mı? OCR çöpü (Arapça satırın Türkçe OCR'ı) ve tek kalmış cümle sonları elenir."""
    t = SAYFA_ISARET.sub("", t).strip()
    isaretli = bool(re.search(r"(?:\ue000\d{1,3}\ue001|\{\{n\d+\}\})\s*$", t))
    t = re.sub(r"(?:\ue000\d{1,3}\ue001|\{\{n\d+\}\})\s*$", "", t).strip()  # 0.5.15: "İLİM²"
    if not t or len(t) > 90 or _COP_ISARET.search(t) or t[0] in "“\"'‘«(":
        return False  # tırnakla başlayan satır cümle parçasıdır
    if TS.ICERIK_BASLIK.match(t) or BOLUM_NO.match(t) or _harfli_madde_basligi(t) or re.fullmatch(
            r"(bölüm|kısım|fasıl|bab|kitap|makale)\s+([ivxlc]{1,6}|\d{1,3})[.:]?", t, re.I):
        return True
    if not t[0].isalnum():
        return False  # ? ile başlayan vb.
    if len(t.split()) == 1 and len(re.sub(r"[^\w]", "", t)) < 5 and not (
            isaretli and t.isupper() and len(re.sub(r"[^\w]", "", t)) >= 3 and _gecerli_kelime(t)):
        # (dipnot işaretli kısa büyük harfli kelime başlıktır: "İLİM²"; işaretsiz "TİRE" gibi kırıntı değil)
        return False  # tek kelimelik kısa satır (TİRE): bilinen başlıklar yukarıda kabul edildi
    if t[0].islower() or (t.endswith((".", ",", ";")) and not re.search(r"\b(vs|bkz|s|c)\.$", t, re.I)):
        return False
    kelimeler = re.findall(r"[^\W\d_]{2,}", t)
    if not kelimeler or max(len(k) for k in kelimeler) < 3:
        return False
    harf = sum(len(k) for k in kelimeler)
    if harf / max(1, len(re.sub(r"\s", "", t))) < 0.7:
        return False
    baglac = ("ve", "ile", "ki", "da", "de", "ya", "veya", "ya da")
    asil_kel = [k for k in kelimeler if k.lower() not in baglac] or kelimeler
    if sum(len(k) for k in asil_kel) / len(asil_kel) < 3.5:
        return False  # OCR çöpü: 2-3 harflik parçalar
    for parca in t.split():  # tek başına duran harf (EĞEN ğ): çöp; noktalı kısaltmalar (S.A.V.) muaf
        oz = parca.strip("()[]:;,!?\"“”'’‘")
        if len(oz) == 1 and oz.isalpha() and oz.lower() != "o" and not re.fullmatch(r"[IVXLC]", oz):
            return False
    # büyük/küçük harf düzeni: TAMAMI BÜYÜK ya da Düzgün Yazım; karışık (PAS TAİ Kan yay) başlık değildir
    buyuk = [k for k in kelimeler if len(k) >= 2 and k.isupper()]
    kucuk = [k for k in kelimeler if not k.isupper() and k.lower() not in ("ve", "ile", "ki", "da", "de", "ya", "veya")]
    if buyuk and kucuk and not all(re.search(re.escape(k) + r"\.", t) for k in buyuk):
        return False
    iyi = sum(1 for k in kelimeler if DZ.gecerli_mi(k) or DZ._kelime_mi(k) or
              (k.isupper() and _turkce_kelime_onar(k) != k))  # 0.5.15: "BESINCI" (BEŞİNCİ)
    if len(kelimeler) >= 2 and buyuk and not kucuk:  # TAMAMI BÜYÜK: dini terimler sözlükte yok (RUBÛBİYYETİ BİLMEK)
        return iyi / len(kelimeler) >= 0.5
    return iyi / len(kelimeler) >= 0.75


def _basliklari_denetle(ogeler):
    """Anlamsız başlıklar paragraf olur; küçük harfle başlayan cümle sonu önceki paragrafa eklenir."""
    out = []
    for k, o in enumerate(ogeler):
        sonraki = ogeler[k + 1] if k + 1 < len(ogeler) else None
        if o.get("fihrist") or o.get("koru"):  # kitabın kendi fihristinden / basılı içindekiler: olduğu gibi
            out.append(o)
            continue
        if o["tur"] == "baslik" and sonraki and sonraki["tur"] == "p" and \
                SAYFA_ISARET.sub("", sonraki["metin"]).lstrip()[:1].islower():
            # arkasından küçük harfle devam eden paragraf: bu satır cümlenin başıdır, başlık değil
            sonraki["metin"] = o["metin"] + " " + sonraki["metin"]
            continue
        if o["tur"] == "baslik" and not anlamli_baslik(o["metin"]):
            o = dict(o, tur="p")
            yazi = SAYFA_ISARET.sub("", o["metin"]).strip()
            onceki = out[-1] if out else None
            if onceki and onceki["tur"] == "p" and yazi[:1].islower() and not onceki["metin"].endswith(END_PUNCT):
                onceki["metin"] += " " + o["metin"]
                continue
        out.append(o)
    return out


_EK_BASLIK = re.compile(r"^(sonuç|hâtime|hatime|netice|takdim|dîbâce|dibace|kaynakça|bibliyografya|sözlük|lügatçe|"
                        r"dizin|indeks|ekler?|mukaddime|önsöz|giriş|başlangıç)[.:]?$", re.I)


def _kalip_baslik(t):
    t = SAYFA_ISARET.sub("", t).strip()
    return bool(TS.ICERIK_BASLIK.match(t) or BOLUM_NO.match(t) or _EK_BASLIK.match(t) or re.match(
        r"(bölüm|kısım|fasıl|bab|kitap|makale)\s+([ivxlc]{1,6}|\d{1,3})\b", t, re.I))


def _seviyeler(ogeler):
    _seviyeler_ic(ogeler)
    for o in ogeler:
        if o.get("koru") and o["tur"] == "baslik":
            o["seviye"] = 1


def _seviyeler_ic(ogeler):
    if any(o.get("fihrist") for o in ogeler):
        for o in ogeler:  # kitabın kendi fihristi: seviyeler oradan; fihristte olmayan başlık paragraf olur
            if o["tur"] == "baslik" and not o.get("fihrist") and not o.get("koru"):
                o["tur"] = "p"
        return
    _seviyeler_boy(ogeler)
    basliklar = [o for o in ogeler if o["tur"] == "baslik"]
    kalip = [o for o in basliklar if _kalip_baslik(o["metin"])]
    if len(kalip) >= 2:  # "Birinci Bölüm", "Önsöz"... her zaman en üstte; öteki başlıklar altında (en az 2. seviye)
        for o in basliklar:
            o["seviye"] = 1 if o in kalip else max(2, o["seviye"])


def _seviyeler_boy(ogeler):
    """Başlık seviyesi (en çok 3). Metin katmanında punto güvenilir: boylardan. OCR'da satır yüksekliği harflere göre
    oynar: önce yazım biçimi (TAMAMI BÜYÜK HARF üst seviye), aynı biçim içinde %20'den büyük punto farkı."""
    basliklar = [o for o in ogeler if o["tur"] == "baslik"]
    if basliklar and sum(1 for o in basliklar if o.get("ocr")) > len(basliklar) / 2:
        gruplar = []  # (büyük_harf_mı, boy eşiği)
        for buyuk in (True, False):
            boylar = sorted({o["boy"] for o in basliklar if _buyuk_harfli(o["metin"]) == buyuk and o["boy"]}, reverse=True)
            esik = []
            for b in boylar:
                if not esik or b < esik[-1] * 0.8:
                    esik.append(b)
            gruplar += [(buyuk, e) for e in esik]
        for o in basliklar:
            buyuk = _buyuk_harfli(o["metin"])
            aday = [k for k, (g, e) in enumerate(gruplar) if g == buyuk and o["boy"] >= e * 0.8]
            o["seviye"] = min((aday[0] if aday else len(gruplar) - 1) + 1, 3)
        # boşluk kalmasın: kullanılan seviyeler 1, 2, 3 diye sıkıştırılır
        kullanilan = sorted({o["seviye"] for o in basliklar})
        for o in basliklar:
            o["seviye"] = kullanilan.index(o["seviye"]) + 1
        return
    """Başlık boylarından fihrist seviyesi (en büyük = 1, en çok 3). Boy bilgisi yoksa 1."""
    boylar = sorted({o["boy"] for o in ogeler if o["tur"] == "baslik" and o["boy"]}, reverse=True)
    esikler = []  # her seviyenin en büyük boyu; %12'den fazla küçülünce yeni seviye
    for b in boylar:
        if not esikler or b < esikler[-1] * 0.88:
            esikler.append(b)
    for o in ogeler:
        if o["tur"] == "baslik":
            if o["boy"] and esikler:
                o["seviye"] = min(next((k for k, e in enumerate(esikler) if o["boy"] >= e * 0.88), len(esikler) - 1) + 1, 3)
            else:
                o["seviye"] = 1


def _basliklari_birlestir(ogeler):
    """'BİRİNCİ BÖLÜM' + hemen ardındaki aynı seviyeli başlık -> 'BİRİNCİ BÖLÜM: Başlık'."""
    out = []
    for o in ogeler:
        p = out[-1] if out else None
        if p and p["tur"] == o["tur"] == "baslik" and p["seviye"] == o["seviye"] and not p.get("fihrist") and \
                BOLUM_NO.match(SAYFA_ISARET.sub("", p["metin"]).strip()) and not BOLUM_NO.match(o["metin"]):
            p["metin"] = p["metin"].rstrip(" .:") + ": " + SAYFA_ISARET.sub("", o["metin"]).strip()
            p["metin"] += "".join("\ue002" + e + "\ue003" for e in SAYFA_ISARET.findall(o["metin"]))
            continue
        out.append(o)
    return out


TUM_ONARIMLAR = {"tire": True, "bolunmus": True, "harf": True}


def onarim_gereksinimi(metinler):
    """Metni zaten olan kaynak (EPUB/DOCX/TXT/yapıştırılan metin) için hangi OCR onarımlarına gerçekten ihtiyaç var?
    Hatasız bir kitap bozulmasın (Zahir'in kuralı: orijinale sadakat): onarım yalnız metinde o bozukluğun izi varsa yapılır.
    - tire: satır sonu hecelemesi (kelime- devam) 10 bin kelimede 50'den fazlaysa (Risale'deki "gider- fiilinde" gibi
      tire-boşluk kullanımı ve Vâcib-ül, mana-yı gibi tireli yazımlar korunur)
    - bolunmus: ğ ile başlayan kelime parçası ("oldu ğundan") 10 bin kelimede 3'ten fazlaysa ("bir şey" ayrı kalır)
    - harf: Zemberek'e göre geçersiz kelime oranı %30'dan fazlaysa (bürhan, nümune, mu'cize gibi eski imlâ korunur)"""
    t = SAYFA_ISARET.sub(" ", " ".join(metinler))
    kel = re.findall(r"[^\W\d_]{2,}", t)
    n = max(1, len(kel))
    tire = len(re.findall(r"[^\W\d_]-\s+[a-zçğıöşüâîû]", t)) * 1e4 / n
    bolunmus = len(re.findall(r"(?<![^\W\d_])[ğĞ][^\W\d_]", t)) * 1e4 / n
    orn = kel[:: max(1, len(kel) // 3000)][:3000]
    gecersiz = (sum(1 for k in orn if not (DZ.gecerli_mi(k.lower()) or DZ._kelime_mi(k.lower()))) / len(orn)) if orn else 0
    return {"tire": tire >= 50, "bolunmus": bolunmus >= 3, "harf": gecersiz > 0.30}


# 0.5.18 ("Âlemlerin Sırrı"): OCR silik/italik baskıda Türkçe harfin noktasını ve çengelini düşürür: "Isa", "Allahin",
# "sey", "Nasil", "AHIRET". Yalnız OCR'ın hata yaptığı yönde (i->ı, s->ş, c->ç, g->ğ, o->ö, u->ü; kelime başında I->İ)
# ve yalnız geçersiz kelimede; şapka silinmez, eski imlâ (cevab, nakl, zikr) ve baskı hatası ("dıye") korunur.
_KAYIP = {"i": "ı", "s": "ş", "c": "ç", "g": "ğ", "o": "ö", "u": "ü"}


def _kayip_yonu(a, b):
    return len(a) == len(b) and a != b and all(x == y or _KAYIP.get(x) == y for x, y in zip(a, b))


_ROMA_GECERLI = re.compile(r"M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")


def _harf_kaybi_kelime(w):
    if len(w) < 2 or _AR.search(w) or _ROMA_GECERLI.fullmatch(w):  # 0.5.25: Roma rakamı (III, XXI); 0.5.38: ILIM, MILLI değil
        return w
    if w.isupper():
        return _turkce_kelime_onar(w) if len(w) >= 3 else w
    kk = DZ._kucuk(w)
    kelimeler, iskelet = DZ._sozluk()

    def gec(k):
        return k in kelimeler or DZ.gecerli_mi(k)
    if w[0] == "I" and w[1:].islower() and not gec(kk) and gec("i" + kk[1:]):  # Isa, Imam (Irak, Islandı kalır)
        return "İ" + w[1:]
    d = iskelet.get(kk.translate(DZ._TR_ISKELET))
    if not d or not _kayip_yonu(kk, d):
        return w
    if gec(kk):
        # kelime listesi altyazılardan derlenmiş, Türkçe harfsiz yazımlar da içinde ("sey", "icin", "nasil"): doğru
        # yazım çok daha sıksa ve Zemberek harfsiz yazımı tanımıyorsa düzelt
        if not (kk in kelimeler and d in kelimeler and kelimeler[d] * 5 < kelimeler[kk] and not DZ.gecerli_mi(kk)):
            return w
    if w[:1].isupper():
        return {"i": "İ", "ı": "I"}.get(d[0], d[0].upper()) + d[1:]
    return d


# 0.5.32: kitabın kendi yazımı esas. Harf onarımı kitabın içinde en az 2 kez aynı geçen yazımı, kitapta hiç geçmeyen bir
# yazıma çevirmez ("ucüb/ucüp" -> "uçup", "sedden" -> "şedden", "kisimdir" -> "kişimdir" yapılmaz). Kitap o harfi baştan
# sona kaybetmişse (Âlemlerin Sırrı: ş, ı yok) koruma o harf için kalkar ("sey" -> "şey" sürer). Kelime başındaki I -> İ
# değişimi korumadan muaftır (Surya İ'yi I okur: "Isa" -> "İsa").
import threading
_kitap_yerel = threading.local()
_KAYIP_CIFT = {"ş": "s", "ç": "c", "ğ": "g", "ö": "o", "ü": "u", "ı": "i", "i": "ı", "s": "ş", "c": "ç", "g": "ğ", "o": "ö", "u": "ü"}
_OZEL_HARF = {"s": "ş", "c": "ç", "g": "ğ", "o": "ö", "u": "ü", "i": "ı"}


def _kitap_baglami_kur(metinler):
    kel = re.compile(r"[^\W\d_]+")
    say = collections.Counter(DZ._kucuk(m.group()) for t in metinler for m in kel.finditer(t or ""))
    harf = collections.Counter()
    for w, n in say.items():
        for ch in w:
            harf[ch] += n
    kayip = set()
    for duz, ozel in _OZEL_HARF.items():  # özel harfin oranı normalin çok altındaysa kitap o harfi kaybetmiştir
        top = harf[duz] + harf[ozel]
        if top >= 200 and harf[ozel] / top < 0.05:
            kayip.add(duz)
    _kitap_yerel.say, _kitap_yerel.kayip = say, kayip


def _kitap_baglami_sil():
    _kitap_yerel.say, _kitap_yerel.kayip = None, set()


def _aile(say, onek):
    """Kitapta bu önekle başlayan kelimelerin toplam sayısı (kelime ailesi)."""
    return sum(n for w, n in say.items() if w.startswith(onek))


def _kitap_sayisi():
    return getattr(_kitap_yerel, "say", None)


def _kitap_yazimi_korunsun(eski, yeni):
    """eski -> yeni harf onarımı geri alınsın mı (kitapta >= 2 kez geçen yazım, kitapta hiç geçmeyen yazıma dönüyorsa)."""
    say = _kitap_sayisi()
    if not say or len(eski) != len(yeni):
        return False
    a, b = DZ._kucuk(eski), DZ._kucuk(yeni)
    if eski[1:] == yeni[1:] and eski[:1] == "I" and yeni[:1] == "İ":
        return False
    if say.get(a, 0) < 2 or say.get(b, 0) > 0:
        return False
    kayip = getattr(_kitap_yerel, "kayip", set())
    farklar = [(x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y and not (i == 0 and eski[0] == "I")]
    if not farklar:
        return False
    # kitabın kaybettiği harfe yapılan düzeltme korunmaz
    return not any(x in kayip or y in kayip or _KAYIP_CIFT.get(y) in kayip for x, y in farklar)


def _bas_I_kelime(w):
    """0.5.32: büyük I ile başlayan küçük harfli kelime ("Iste"): i'li ve ı'lı bütün geçerli hâller denenir; kitapta en çok
    geçen, sonra en sık kelime seçilir ("İşte"; eskiden DZ "Işte" yapıyordu)."""
    kk = DZ._kucuk(w)
    kelimeler, _ = DZ._sozluk()
    if kk in kelimeler or DZ.gecerli_mi(kk):
        return w
    adaylar = set()
    for bas in ("i" + kk[1:], kk):
        if bas in kelimeler or DZ.gecerli_mi(bas):
            adaylar.add(bas)
        a = DZ._aday(bas)
        if a:
            adaylar.add(a)
    if not adaylar:
        return w
    say = _kitap_sayisi() or {}
    en = min(adaylar, key=lambda a: (-say.get(a, 0), kelimeler.get(a, 10 ** 9)))
    if en not in kelimeler and len(adaylar) > 1 and not say.get(en):
        return w
    return ("İ" if en[0] == "i" else "I" if en[0] == "ı" else en[0].upper()) + en[1:]


_BAS_I = re.compile(r"(?<![^\W\d_])I[a-zçğıöşüâîû]+(?![^\W\d_])")
_HARF_KELIME = re.compile(r"[^\W\d_]+")


# 0.5.38 (13 Ekim, toplu rapor): harf onarımı Arapça/eski imlâ kelimeyi ve ünlüyle başlayan ekten önceki yumuşamayı bozuyordu:
# uruc -> uruç, Sebe' -> Şebe', harc-ı -> harç-ı, bahs -> bahş, korkuncudur -> korkunçudur, göğüse -> göğüşe, saatlık -> şaatlık.
# Geri alınır: 1) Osmanlıca sözlüğünde olan kelime, yeni yazım Türkçe kelime listesinde yoksa ve kitapta 2 kez geçmiyorsa;
# 2) izafet tiresinden önceki sözlük kelimesi (harc-ı); 3) ç'li kök (en az 5 harf: korkunç) + ünlüyle başlayan ek; 4) bilinen Türkçe
# kök (en az 4 harf) + kısa ek, değişen harf kökün içindeyse. Kitabın baştan sona kaybettiği harfte (Âlemlerin Sırrı: ş) geri alma yok.
_TUR_E_EKLER = ("a", "e", "ı", "i", "u", "ü", "ya", "ye", "da", "de", "ta", "te", "dan", "den", "tan", "ten", "lık", "lik", "luk",
                "lük", "lı", "li", "lu", "lü", "la", "le", "dır", "dir", "dur", "dür", "tır", "tir", "tur", "tür")
_TUR_E_UNLU = "aeıioöuüâîû"


def _tur_e_korunsun(eski, yeni, sonrasi=""):
    a, b = DZ._kucuk(eski), DZ._kucuk(yeni)
    if len(a) != len(b) or a == b:
        return False
    farklar = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if all(eski[i] == "I" and yeni[i] == "İ" and (i == 0 or eski.isupper()) for i in farklar):
        return False                                   # baştaki I -> İ (Isa -> İsa), büyük harfli kelimede I -> İ (TEVHID) her zaman
    kayip = getattr(_kitap_yerel, "kayip", None) or set()
    if any(a[i] in kayip for i in farklar):
        return False
    kelimeler = DZ._sozluk()[0]
    say = _kitap_sayisi() or {}
    korunan = _korunan_kelimeler()
    if a in korunan:
        if re.match(r"-[ıiuü](?![^\W\d_])", sonrasi or ""):
            return True                                # harc-ı, ferc-i: izafetli Arapça kelime
        if b not in kelimeler and say.get(b, 0) < 2:
            return True                                # uruc, Sebe', bahs
    for i in farklar:
        if a[i] == "c" and b[i] == "ç" and i + 1 < len(b) and b[i + 1] in _TUR_E_UNLU and i + 1 >= 5 \
                and (b[:i + 1] in kelimeler or DZ.gecerli_mi(b[:i + 1])):
            return True                                # korkunç + udur: yumuşama doğru (korkuncudur)
    for ek in _TUR_E_EKLER:
        kok = a[:-len(ek)]
        if a.endswith(ek) and len(kok) >= 4 and kok in kelimeler and kelimeler[kok] < 30000 and DZ.gecerli_mi(kok) \
                and all(i < len(kok) for i in farklar):
            return True                                # göğüs+e, saat+lık: bilinen kök + ek
    return False


def _harf_onar_korumali(p):
    p0 = _izafet_1(p)
    q = _harf_kaybi_onar(DZ.harfleri_onar(_BAS_I.sub(lambda m: _bas_I_kelime(m.group()), p0)))
    e, y = list(_HARF_KELIME.finditer(p0)), list(_HARF_KELIME.finditer(q))
    if len(e) != len(y) or any(a.span() != b.span() for a, b in zip(e, y)):
        return q
    kitapli = bool(_kitap_sayisi())
    out, son = [], 0
    for a, b in zip(e, y):
        if a.group() != b.group() and ((kitapli and _kitap_yazimi_korunsun(a.group(), b.group()))
                                       or _tur_e_korunsun(a.group(), b.group(), p0[a.end():a.end() + 3])):
            out.append(q[son:b.start()])
            out.append(a.group())
            son = b.end()
    out.append(q[son:])
    return "".join(out)


def _izafet_1(p):
    """OCR'ın 1 okuduğu izafet harfi: "Cenab-1 Hak" -> "Cenab-ı Hak", "Levh-1 Mahfuz" -> "Levh-i Mahfuz"."""
    def f(m):
        unlu = re.findall(r"[aıoueiöüâîû]", DZ._kucuk(m.group(1)))
        return m.group(1) + "-" + ("ı" if (unlu[-1] if unlu else "a") in "aıouâû" else "i")
    return re.sub(r"([^\W\d_]{2,})-1(?=[\s.,;:!?]|$)", f, p)


_BOLUK_KELIME = re.compile(r"[^\W\d_]+")
_parca_onbellek = {}


def _parca_gecerli(k):
    if k not in _parca_onbellek:
        kelimeler, _ = DZ._sozluk()
        _parca_onbellek[k] = k in kelimeler or bool(DZ.gecerli_mi(k))
    return _parca_onbellek[k]


def _kelimelere_ayir(blob):
    """0.5.26: birleştirilmiş harf zincirini sözlüğe göre en az kelimeye ayırır ("ONÜÇÜNCÜCÜMLE" -> "ON ÜÇÜNCÜ CÜMLE")."""
    n = len(blob)
    en = [None] * (n + 1)
    en[0] = []
    for i in range(2, n + 1):
        for j in range(max(0, i - 20), i - 1):
            if en[j] is not None and _parca_gecerli(DZ._kucuk(blob[j:i])):
                aday = en[j] + [blob[j:i]]
                if en[i] is None or len(aday) < len(en[i]):
                    en[i] = aday
    return " ".join(en[n]) if en[n] else blob


def _bolunmus_birlestir(p):
    """0.5.25: PDF metin katmanında boşlukla bölünmüş kelime: 'tartışıl ması' -> 'tartışılması', 'A n cak' -> 'Ancak'.
    Yalnız parçalardan biri tek başına geçersizse ve birleşik hali geçerli bir kelimeyse (iki ya da üç parça);
    'bir şey' gibi iki geçerli kelime ayrı kalır."""
    if not p:
        return p
    tok = [(m.start(), m.end()) for m in _BOLUK_KELIME.finditer(p)]
    out, son, i = [], 0, 0
    while i < len(tok):
        # 0.5.26: harfleri aralıklı yazılmış kelime ("D E L İ L"): üç ve daha çok tek harflik zincir
        j = i
        while (j + 1 < len(tok) and tok[j][1] - tok[j][0] == 1 and tok[j + 1][1] - tok[j + 1][0] == 1
               and p[tok[j][1]:tok[j + 1][0]] == " "):
            j += 1
        if j - i >= 2:
            out.append(p[son:tok[i][0]])
            out.append(_kelimelere_ayir("".join(p[s:e] for s, e in tok[i:j + 1])))
            son = tok[j][1]
            i = j + 1
            continue
        birles = None
        for n in (3, 2):
            if i + n > len(tok):
                continue
            parca = tok[i:i + n]
            if any(p[parca[j][1]:parca[j + 1][0]] != " " for j in range(n - 1)):
                continue
            kel = [p[s:e] for s, e in parca]
            if any(_AR.search(k) for k in kel) or (kel[0].isupper() and len(kel[0]) > 1):
                continue
            if all(_parca_gecerli(DZ._kucuk(k)) for k in kel):
                continue
            if _parca_gecerli(DZ._kucuk("".join(kel))):
                birles = (parca[0][0], parca[-1][1], "".join(kel), n)
                break
        if birles:
            out.append(p[son:birles[0]])
            out.append(birles[2])
            son = birles[1]
            i += birles[3]
        else:
            i += 1
    out.append(p[son:])
    return "".join(out)


def _harf_kaybi_onar(p):
    return re.sub(r"[^\W\d_]+", lambda m: _harf_kaybi_kelime(m.group()), _izafet_1(p))


_HARF_SINIFI = ["aâAÂ", "ıiIİîÎ", "sşSŞ", "cçCÇ", "gğGĞ", "oöOÖ", "uüûUÜÛ", "eE"]


def _forma_deseni(baslik):
    """Basılı kitabın forma işareti (16 sayfada bir, sayfa altında "Kitap Adı — 14"): kitap adı + çizgi + 1-2 basamak,
    paragrafın sonunda ya da tek başına. Kitap adı en az iki kelime olmalı."""
    kel = re.findall(r"[^\W\d_]+", baslik or "")
    if len(kel) < 2:
        return None
    def sinif(c):
        for s in _HARF_SINIFI:
            if c in s:
                return "[" + s + "]"
        return re.escape(c)
    ad = r"[\s'’-]+".join("".join(sinif(c) for c in k) for k in kel)
    return re.compile(r"(?:(?<=\s)|^)" + ad + r"\s*[—–-]\s*\d{1,2}\s*(?=(?:\ue002[^\ue003]{1,20}\ue003\s*)*$)", re.I)


_KONUSMA_KISA = re.compile(r"^((?:\ue002[^\ue003]{1,20}\ue003\s*)*«?\s*)-(?=\s)")
_KONUSMA_UZUN = re.compile(r"^(?:\ue002[^\ue003]{1,20}\ue003\s*)*«?\s*—")


def _konusma_cizgileri(metinler):
    """Kitap konuşmalarda uzun çizgi (—) kullanıyorsa OCR'ın kısa okuduğu satır başı çizgisi (- ) uzun yapılır."""
    uzun = sum(1 for t in metinler if _KONUSMA_UZUN.match(t))
    kisa = sum(1 for t in metinler if _KONUSMA_KISA.match(t))
    if uzun < 10 or uzun < kisa:
        return metinler
    return [_KONUSMA_KISA.sub(r"\1—", t) for t in metinler]


_I_KELIME = re.compile(r"(?<![^\W\d_])(?<!['’])[^\W\d_]*I[^\W\d_]*(?![^\W\d_])")
_ROMA = re.compile(r"[IVXLCDM]+")


def _noktasiz_I_kelime(w):
    """0.5.41: büyük harfli (ILGILI) ya da büyük I ile başlayan (Ikincisi, Imparator) kelime Türkçe kelime listesinde yoksa:
    listede I'ları i olan hâli varsa (yalnız I'lar değişerek) o yazılır (İLGİLİ, İkincisi); listede de yoksa baştaki I, ı ile
    başlayan Türkçe kök değilse İ olur (İmparatorluğundan). Listedeki kelimeye (IŞIK, AYNI, ILIK), Roma rakamına (II, XXI) ve
    karışık yazılı kelimeye (ÂISha) dokunulmaz. (Zemberek ı/i ayırmadığı için ölçü kelime listesi.)"""
    if len(w) < 3 or _ROMA.fullmatch(w) or not (w.isupper() or (w[0] == "I" and w[1:].islower())):
        return w
    kelimeler, iskelet = DZ._sozluk()
    k = DZ._kucuk(w)
    if k in kelimeler or k.translate(DZ._SAPKA) in kelimeler:
        return w
    aday = iskelet.get(k.translate(DZ._TR_ISKELET))
    if aday and len(aday) == len(k) and aday != k and all(a == b or (b == "ı" and a == "i" and w[i] == "I")
                                                           for i, (a, b) in enumerate(zip(aday, k))):
        return "".join("İ" if (c == "I" and aday[i] == "i") else c for i, c in enumerate(w))
    if w[0] == "I" and not k.startswith(_I_TURKCE_BAS) and \
            (("i" + k[1:]) in kelimeler or (DZ.gecerli_mi("i" + k[1:]) and len(w) >= 4)):
        return "İ" + w[1:]
    return w


def _noktasiz_I_onar(p):
    if "I" not in p or metin_dili([p]) != "tr":   # yabancı dildeki paragraf (kaynakça: India, International, l'Islam)
        return p
    yabanci = _DIL_KELIME["en"] | _DIL_KELIME["fr"] | {"of", "l", "d", "al", "studies", "journal", "law", "islamic", "muslim"}

    def degis(m):
        komsu = re.findall(r"[^\W\d_]+", p[max(0, m.start() - 40):m.end() + 40].lower())
        if any(k in yabanci for k in komsu):
            return m.group()   # yabancı ad/başlık içinde (Studies in Islamic Law, l Islam)
        return _noktasiz_I_kelime(m.group())
    return _I_KELIME.sub(degis, p)


_NOKTALAMA_BITISIK = re.compile(r"(?<![^\s(“\"«‘'])([^\W\d_]{2,})([.:;,])([a-zçğıöşüâîû][^\W\d_]+)(?![^\W\d_]|[.:][^\W\d_])")
_KISALTMA = {"vb", "vs", "bkz", "bk", "age", "agm", "yay", "çev", "haz", "nşr", "thk", "ed", "krş", "md", "no", "vd", "dr", "prof",
             "doç", "hz", "sav", "ra", "as", "www", "http", "https"}


_AYRI_SOZ = {"de", "da", "ki", "mi", "mı", "mu", "mü", "ne", "ya", "ve", "o", "bu", "şu", "ben", "sen", "biz", "siz", "bir", "ile",
             "hem", "ama", "çok", "en", "ise", "her"}


def _noktalama_boslugu(p):
    """0.5.41: iki kelime arasında boşluksuz noktalama (OCR ve dönüştürme artığı): virgül, noktalı virgül ve iki noktadan
    sonra boşluk girer (cemiyet:içinde, ki,sen); iki küçük harfli kelime arasındaki nokta cümle sonu olamaz: noktasız hâli
    tek kelimeyse silinir (uyma.yı, burha.na), değilse boşluk olur (da.onun, ve.konuşmaktan). Kısaltma (vb., bkz.), adres
    (www.), sayı ve "s.a.v." gibi harf dizileri dokunulmaz."""
    if not re.search(r"[^\W\d_][.:;,][a-zçğıöşüâîû]", p):
        return p

    def degis(m):
        a, n, b = m.groups()
        if not re.fullmatch(r"[^\W\d_][a-zçğıöşüâîûêô]+", a) or not b.islower():
            return m.group(0)   # içinde büyük harf olan OCR parçası (sO.ret, MO.siki)
        if DZ._kucuk(a) in _KISALTMA or DZ._kucuk(b) in _KISALTMA or re.search(r"(com|org|net|tr)$", b):
            return m.group(0)
        if n in ".:":
            if DZ._kucuk(b) not in _AYRI_SOZ and _gecerli_kelime(a + b) and \
                    (len(b) <= 3 or not (_gecerli_kelime(a) and _gecerli_kelime(b))):
                return a + b
            if not (_gecerli_kelime(a) and _gecerli_kelime(b)):
                return m.group(0)
            return a + " " + b if n == "." else a + ": " + b
        return a + n + " " + b if _gecerli_kelime(a) and _gecerli_kelime(b) else m.group(0)
    return _NOKTALAMA_BITISIK.sub(degis, p)


def _duzelt(metinler, onar=None, yer="metin"):
    """Stüdyo düzeltmeleri (sayfa atıfları KORUNUR: kitabın basılı sayfa numaraları EPUB'da var).
    onar: hangi kelime onarımları yapılsın (PDF'te hepsi; metin kaynağında onarim_gereksinimi'ne göre)."""
    onar = onar or TUM_ONARIMLAR
    basliklar = DZ.satir_ici_ust_bilgileri_bul([SAYFA_ISARET.sub(" ", t) for t in metinler])
    out = []
    for p in metinler:
        p0 = p
        p = DZ.satir_ici_ust_bilgileri_sil(p, basliklar)
        p = DZ.cop_isaretleri_sil(p)
        turkce = onar.get("turkce", True)
        if onar["tire"]:
            p = re.sub(r"(?<=[^\W\d_])-\s*(\ue002[^\ue003]{1,20}\ue003)\s*(?=[a-zçğıöşüâîû])", r"\1", p)  # 0.5.13
            p = DZ.satir_ici_tireleri_birlestir(p)
        elif turkce:   # 0.5.41: onarım kapalıyken de (metin kaynağı, PDF metin katmanı) yalnız geçerli birleşim
            p = DZ.satir_ici_tireleri_birlestir(p, yalniz_bosluklu=True, kati=True)
            p = DZ.ic_tireleri_birlestir(p)
        if onar["bolunmus"] and hasattr(DZ, "bolunmus_kelimeleri_birlestir"):  # "oldu ğundan" -> "olduğundan"
            p = DZ.bolunmus_kelimeleri_birlestir(p)
        p = re.sub(r"(?<=[^\W\d_])\s+([’'])(\s+(?=[^\W\d_])|(?=[a-zçğıöşüâîû]{1,6}(?![^\W\d_])))", r"\1", p)
        p = re.sub(r"(?<=[A-ZÇĞİÖŞÜÂÎÛ])\s+([’'])(?=[A-ZÇĞİÖŞÜÂÎÛ]{1,6}(?![^\W\d_]))", r"\1", p)   # 0.5.40b: büyük harfli ek (Û ’İN)
        # Nasır ’ ın -> Nasır’ın; 0.5.40: açılış tırnağı ayrı kalır (Size 'Göklerin, ve 'Hıtta')
        p = re.sub(r"\(\s*(\{\{n\d{4,}\}\})\s*\)", r"\1", p)         # ( {{n0002}} ) -> {{n0002}}
        p = re.sub(r"\s*\(\s*\)", "", p)                                  # silinen numaradan kalan "()"
        if onar["harf"]:
            p = _harf_onar_korumali(p)  # 0.5.32 (DZ.harfleri_onar + 0.5.18 _harf_kaybi_onar, kitabın yazımı korunur)
        if turkce:
            p = _noktasiz_I_onar(p)        # 0.5.41: Ikincisi, ILGILI, Imparator (onarım kapalı kitapta da)
            p = _noktalama_boslugu(p)      # 0.5.41: cemiyet:içinde, da.onun, uyma.yı
        p = re.sub(r"[ \t]{2,}", " ", p).replace(" ,", ",").replace(" .", ".").strip()
        p = re.sub(r"^(\d{1,3}[.)])(?=[^\s\d.)\ue002])", r"\1 ", p)
        R.fark(p0, p, yer)
        out.append(p)
    return out


def _konumlar(metin):
    """Sayfa işaretlerini metinden çıkarır: (temiz metin, [(etiket, konum)])."""
    sayfalar, parcalar, uz = [], [], 0
    for i, parca in enumerate(SAYFA_ISARET.split(metin)):
        if i % 2:
            sayfalar.append((parca, uz))
        else:
            parcalar.append(parca)
            uz += len(parca)
    duz = "".join(parcalar)
    # baştaki/sondaki boşluk kırpılınca konumlar kayar: düzelt
    sol = len(duz) - len(duz.lstrip())
    duz = duz.strip()
    return duz, [(e, max(0, min(len(duz), k - sol))) for e, k in sayfalar]


_ARAP_HARF = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_DIL_KELIME = {
    "tr": {"ve", "bir", "bu", "ile", "için", "olan", "olarak", "da", "de", "ki", "gibi", "daha", "çok", "ise", "değil", "kadar",
           "sonra", "onun", "bütün", "her"},
    "en": {"the", "and", "of", "to", "in", "is", "that", "it", "was", "for", "with", "as", "his", "which", "by"},
    "fr": {"le", "la", "les", "et", "des", "du", "un", "une", "est", "que", "dans", "pour", "qui", "pas", "au"},
}


def metin_dili(metinler):
    """Kitabın dili (tur 2/B): 'tr', 'ar', 'en', 'fr'. Arap harfleri harflerin yarısından çoksa 'ar' (Arapça, Farsça ya da
    Arap harfli Osmanlıca kaynak: hepsi yalnız kendi dilinde EPUB olur). Türkçe kitaptaki âyet ve Arapça ibareler kitabı
    Arapça yapmaz. Karar verilemezse (çok kısa metin) 'tr'."""
    t = SAYFA_ISARET.sub(" ", " ".join(metinler))[:200000]
    harfler = re.findall(r"[^\W\d_]", t)
    if len(harfler) < 40:
        return "tr"
    if len(_ARAP_HARF.findall(t)) / len(harfler) > 0.5:
        return "ar"
    kel = re.findall(r"[^\W\d_]+", t.lower())
    if not kel:
        return "tr"
    puan = {d: sum(1 for w in kel if w in v) / len(kel) for d, v in _DIL_KELIME.items()}
    puan["tr"] += len(re.findall(r"[çğışöü]", t.lower())) / len(kel) * 0.5
    en_iyi = max(puan, key=puan.get)
    return en_iyi if puan[en_iyi] > 0.02 else "tr"


def _dile_tasi(kit, dil):
    """Türkçe sanılarak kurulan kitabın metinlerini asıl diline taşır (bloklar, dipnotlar, künye)."""
    for b in kit["bloklar"]:
        if "tr" in b["metin"]:
            b["metin"][dil] = b["metin"].pop("tr")
        for s in b.get("sayfalar", []):
            if "tr" in s.get("konum", {}):
                s["konum"][dil] = s["konum"].pop("tr")
    for n in kit.get("dipnotlar", {}).values():
        if "tr" in n["metin"]:
            n["metin"][dil] = n["metin"].pop("tr")
    for alan in ("baslik", "yazar"):
        a = kit["kunye"].get(alan, {})
        if "tr" in a:
            a[dil] = a.pop("tr")
    kit["kunye"]["asil_dil"] = dil
    return kit


# 0.5.31: kitap içi OCR onarımı. Eski ABBYY katmanı ve Surya belli harfleri karıştırır (rı→nn, ın→m, lı→h, b→h, l→h, e→c,
# m→rn, ü→ii; ı/i, ş/s, ç/c, ğ/g, ü/u, ö/o kaybı). Geçersiz bir kelime tek bir karışmayı geri alınca geçerli bir kelimeye
# dönüyorsa ve o kelime KİTABIN KENDİSİNDE en az 2 kez geçiyorsa düzeltilir (varhk → varlık, vc → ve, giybet → gıybet,
# vucut → vücut). Aday tek olmalı. Osmanlıca sözlüğündeki kelimelere (adl, ahd, akl, mizac: Arapça terim, eski imlâ),
# Roma rakamlarına ve büyük harfli kelimelere dokunulmaz. Yalnız PDF (katman ya da OCR), Türkçe kitap.
_KARISMA = [("nn", "rı"), ("nn", "rın"), ("nn", "ın"), ("m", "ın"), ("rn", "m"), ("ii", "ü"), ("vc", "ve"), ("hir", "bir"),
            ("hi", "bi"), ("ih", "ib"), ("h", "lı"), ("h", "li"), ("h", "l"), ("h", "b"), ("c", "e"), ("i", "ı"), ("ı", "i"), ("s", "ş"), ("c", "ç"),
            ("g", "ğ"), ("u", "ü"), ("o", "ö"), ("l", "ı"), ("t", "i"), ("ü", "u"), ("ö", "o")]  # 0.5.32: ü->u, ö->o (südur -> sudur adayı)
_UNLU_CIFT = {("i", "ı"), ("ı", "i"), ("u", "ü"), ("ü", "u"), ("o", "ö"), ("ö", "o")}
_IKI_HARFLI = {"vc", "cn", "kı"}
_korunan = None


def _korunan_kelimeler():
    global _korunan
    if _korunan is None:
        try:
            yol = os.path.join(os.path.dirname(os.path.abspath(__file__)), "korunan_kelimeler.txt")
            _korunan = {s.strip() for s in open(yol, encoding="utf-8") if s.strip() and not s.startswith("#")}
        except OSError:
            _korunan = set()
    return _korunan


def _kucuk_tr_kelime(w):
    return w.replace("I", "ı").replace("İ", "i").lower()


def _kitap_ici_onar(metinler):
    kel_re = re.compile(r"(?<![\w'’])[^\W\d_]+")
    sayi = collections.Counter(_kucuk_tr_kelime(m.group()) for t in metinler for m in kel_re.finditer(t or ""))
    sozluk = DZ._sozluk()[0]
    korunan = _korunan_kelimeler()
    gecerli = lambda w: w in sozluk or DZ.gecerli_mi(w)
    esle = {}
    for w, n in sayi.items():
        if (len(w) < 3 and w not in _IKI_HARFLI) or w in korunan or w in sozluk or \
                (w not in _IKI_HARFLI and re.fullmatch(r"[ivxlcdmı]+", w)) or gecerli(w):
            continue
        adaylar = set()
        for a, b in _KARISMA:
            i = w.find(a)
            while i >= 0:
                c = w[:i] + b + w[i + len(a):]
                if c != w and sayi.get(c, 0) >= 2 and gecerli(c):
                    # 0.5.32: şapkalı (Arapça kökenli) kelimede ünlü değişimi ancak aday kitapta asıl yazımdan sık, bilinen
                    # Türkçe kelime ya da kelime ailesi büyükse (meâdin -> meâdın yapılmaz; âhıretini -> âhiretini yapılır)
                    if (a, b) in _UNLU_CIFT and re.search("[âîû]", w) and sayi.get(c, 0) < n and c not in sozluk \
                            and _aile(sayi, c[:i + 1]) < _aile(sayi, w[:i + 1]):
                        pass  # kelime ailesi de asıl yazımdan yana (meâdi/meâdin > meâdı/meâdın)
                    else:
                        adaylar.add(c)
                i = w.find(a, i + 1)
        if len(adaylar) == 1:
            esle[w] = adaylar.pop()
        elif adaylar:  # 0.5.32: kitapta açık ara (en az 3 kat) en sık aday ("hir": bir, hır, lir -> bir)
            sirali = sorted(adaylar, key=lambda c: -sayi.get(c, 0))
            if sayi.get(sirali[0], 0) >= 3 * sayi.get(sirali[1], 0):
                esle[w] = sirali[0]
    if not esle:
        return metinler

    def degis(m):
        k = m.group()
        if k.isupper() and len(k) > 1:
            return k  # büyük harfli başlık: _turkce_kelime_onar'ın işi
        y = esle.get(_kucuk_tr_kelime(k))
        if not y:
            return k
        if k[0].isupper() or (k[0] == "t" and y[0] == "i"):  # 0.5.32: baştaki t, OCR'ın okuyamadığı büyük İ (tkinci -> İkinci)
            y = ("İ" if y[0] == "i" else "I" if y[0] == "ı" else y[0].upper()) + y[1:]
        return y
    yeni = [kel_re.sub(degis, t) if t else t for t in metinler]
    for e, y in zip(metinler, yeni):
        if e != y:
            try:
                R.fark(e, y, "kitap içi onarım")
            except Exception:
                pass
    return yeni


# 0.5.33: Arapça yazının (ve vefk tablolarının) Türkçe OCR'ından kalan Latin harfli çöp
# ("jj Ji. ^'}i\\ ^ 'j, lij", "YE1 10Y 10E1Y 10 E YY", "222 ccc cccc dd bb"). Arap harfi içeren satıra dokunulmaz (sürüm 2).
_OC_HAREKE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_OC_AR_HARF = re.compile(r"[\u0621-\u064A\u0671-\u06D3\u06FA-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_OC_TUHAF = re.compile(r"[\^\\{}<>£¥`|~•¬§+]")
_OC_UNLU = "aeıioöuüâîûêôAEIİOÖUÜÂÎÛÊÔ"
_OC_SAPKA = "âîûêôÂÎÛÊÔ"
_OC_BOL = re.compile(r"[\s\-/.,;:()\"'’‘“”«»!?\[\]*=]+")
_OC_ATIF = re.compile(r"s[ûu]re|âyet|ayet|\b(?:c|s|h|b|bk|bkz|vr|no|ay)\.\s*[IVX\d]", re.I)
_OC_ROMA = re.compile(r"[IVXLC]+|[ivxlc]+")


def _oc_iyi(x):
    k = DZ._kucuk(x)
    return DZ.gecerli_mi(k) or (len(x) >= 3 and DZ._kelime_mi(k))


def _oc_belirti(t):
    """Kelime parçasında kesin çöp belirtisi var mı."""
    if _OC_TUHAF.search(t):
        return True
    harf = re.sub(r"[\W_]", "", t)
    if not harf:
        return False
    roma = _OC_ROMA.fullmatch(harf)
    if re.search(r"[^\W\d_]", harf) and re.search(r"\d", harf) and not re.fullmatch(r"\d+[^\W\d_]{0,4}", harf):
        m = re.fullmatch(r"([^\W\d_]{3,})\d{1,3}", harf)
        if not (m and _oc_iyi(m.group(1))):
            return True   # harf ve rakam karışık: 10E1Y, MYJ9, i4ij (23a, 3üncü, dipnot numaralı ETMEKTİR1 değil)
    if re.search(r"([^\W\d_])\1\1", harf, re.I) and not roma:
        return True   # aynı harf üç kez: YYY, ccc (Roma rakamı III, xxx değil)
    if re.search(r"(\d)\1\1\1", harf):
        return True   # aynı rakam dört kez: 1111
    if len(harf) >= 2 and len(set(harf.lower())) == 1 and not roma:
        return True   # EE, YY, dd, bb (Roma rakamı II, xx değil)
    harfler = [c for c in harf if c.isalpha()]
    cogu_buyuk = sum(c.isupper() for c in harfler) >= 0.7 * len(harfler)   # BIRLEŞIK KıYASLAR, elVAHHÂB
    onekli = re.fullmatch(r"[a-zçş]{1,2}[A-ZÇĞİŞÖÜÂÎÛ][a-zçğışöüâîû]+", harf)   # 'lKadîr (Arapça harf-i tarif)
    if not cogu_buyuk and not onekli and re.search(r"[a-zçğışöüâîû][A-GJ-TV-ZÇĞİŞÖÜÂÎÛ]", harf):
        return True   # içeride küçükten büyüğe: iT, vL, qV (OCR'ın l/li -> H, I, U karışması değil: KaHığa, BâtmIyye)
    if any(sum(c in _OC_SAPKA for c in x) >= 2 for x in re.findall(r"[%s]{3,}" % _OC_UNLU, harf)):
        return True   # iîû
    return False


def _ocr_copu(p):
    """Arapçanın Türkçe OCR'ından kalan Latin harfli çöp mü (kısa yazı; gerçek Türkçe/transkripsiyon/kaynakça kalır)."""
    if not p or len(p) > 200 or DZ._an() is None:
        return False
    if _OC_AR_HARF.search(_OC_HAREKE.sub("", p)) or _OC_ATIF.search(p) or re.search(r"\\[a-zA-Z]{3,}", p):
        return False  # Arap harfi, âyet/sayfa atfı, LaTeX (Surya uydurması: _surya_uydurma temizler)
    parcalar = [x for x in _OC_BOL.split(p) if x and not x.isdigit()]
    if not parcalar:
        return False
    kotu, guclu, iyi, iyi3, tek = 0.0, 0, 0, 0, 0
    for x in parcalar:
        if _oc_belirti(x):
            kotu += 2 if len(x) >= 8 else 1
            guclu += 1
        elif len(x) == 1:
            if x not in "oaeOAE":
                kotu += 0.5
                tek += x.islower()
        elif _oc_iyi(x):
            iyi += 1
            iyi3 += len(x) >= 3
        elif x.isalpha() and not (set(x) & set(_OC_UNLU)):
            kotu += 1   # ünlüsüz harf dizisi: jj, Jp
            guclu += 1
    n = len(parcalar)
    if tek >= 4:
        guclu += 1    # küçük tek harf yığını: î 11 1 ı S u 1 i
    if guclu == 0 or kotu < 1.5 or (iyi3 >= 2 and iyi3 >= 0.25 * n):
        return False
    return (kotu >= 0.4 * n and iyi < 0.5 * n) or (iyi <= 1 and n >= 4 and kotu >= 2) or (iyi == 0 and n >= 4)


def kitaba_cevir(ogeler, notlar, kunye, metin_kaynagi=False, dil="tr"):
    """0.5.32: kitabın ham kelime sayıları (harf onarımı ve büyük harfli kelime için) iş parçacığına özel tutulur."""
    _kitap_baglami_kur([o.get("metin", "") for o in ogeler] + list((notlar or {}).values()))
    try:
        return _kitaba_cevir(ogeler, notlar, kunye, metin_kaynagi, dil)
    finally:
        _kitap_baglami_sil()


_ISBN = re.compile(r"\bISBN(?:-1[03])?\s*:?\s*[\dXx][\d\s\-–Xx]{8,}")


def _yazi(o):
    return K.NOT_ISARETI.sub("", SAYFA_ISARET.sub("", o["metin"])).strip()


def _kitap_sonu_temizle(ogeler, metin_kaynagi):
    """0.5.41: kitabın sonundaki artıklar silinir (Dinde Kırk: "ISBN 975-290-632-X", tek başına "579"; Kudsî Hadisler: arka kapak
    OCR çöpü; Kitâbü'l-Burhân: önsözün tekrarı olan arka kapak yazısı, İngilizce çöp). Her yerde: kısa ISBN satırı. Sonda
    (son 8 öğe, sondan başa, iyi bir paragrafa gelince durulur): tek başına sayı; harfi 3'ten az satır; taranmış kitapta
    ayrıca kelimelerinin yarıdan çoğu geçersiz kısa satır (başlık da), İngilizce paragraf ve kitabın başka yerindeki
    paragrafın tekrarı."""
    out = []
    for o in ogeler:
        t = _yazi(o)
        if _ISBN.search(t) and len(t.split()) <= 25 and not o.get("koru"):
            R.silindi("ISBN satırı", t)
            continue
        out.append(o)
    ogeler = out
    govdeler = None
    sil = 0
    for o in reversed(ogeler[-8:]):
        if o.get("koru") or K.NOT_ISARETI.search(o["metin"]):
            break
        t = _yazi(o)
        kel = re.findall(r"[^\W\d_]+", t)
        cop = (re.fullmatch(r"[\d\s.\-–/]*", t) is not None) or len(_harf_dizi(t)) < 3
        if not cop and not metin_kaynagi:
            if len(kel) <= 8:
                uc = [k for k in kel if len(k) >= 3]
                iyi = sum(1 for k in uc if DZ._kelime_mi(k) or (len(k) >= 6 and DZ.gecerli_mi(k)))   # Zemberek kısa kelimede gevşek
                belirti = any(_oc_belirti(k) or not set(DZ._kucuk(k)) & set(_OC_UNLU) for k in kel)   # agggle, Rdst
                cop = bool(uc) and not re.search(r"\d", t) and not _AR.search(t) and iyi / len(uc) < 0.6 and belirti
            elif o["tur"] == "p" and len(kel) >= 6 and metin_dili([t]) == "en":
                cop = True
            elif o["tur"] == "p" and len(kel) >= 30:
                if govdeler is None:
                    govdeler = [_yazi(x) for x in ogeler[:-8] if x["tur"] == "p" and len(x["metin"]) > 150]
                bas = " ".join(kel[:12])
                cop = any(bas in " ".join(re.findall(r"[^\W\d_]+", g)) for g in govdeler)
        if not cop:
            break
        sil += 1
    if sil:
        for o in ogeler[-sil:]:
            R.silindi("kitap sonu artığı", _yazi(o))
        ogeler = ogeler[:-sil]
    return ogeler


def _kitaba_cevir(ogeler, notlar, kunye, metin_kaynagi=False, dil="tr"):
    ogeler = _basliklari_denetle(ogeler)
    _seviyeler(ogeler)
    # 0.5.14: "A — ZAMAN", "B — İRTİKÂ", "C - RIZIK": harfle numaralı ara başlıklar aynı seviyede (yazı boyu tahmini
    # birini bir alt seviyeye düşürebiliyor); en sık seviye, eşitlikte üstteki
    harfli = [o for o in ogeler if o["tur"] == "baslik" and not o.get("fihrist") and _harfli_madde_basligi(o["metin"])]
    if len(harfli) >= 2:
        sayim = collections.Counter(o.get("seviye", 1) for o in harfli).most_common()
        ortak = min(sv for sv, c in sayim if c == sayim[0][1])
        for o in harfli:
            o["seviye"] = ortak
    ogeler = _basliklari_birlestir(ogeler)
    ogeler = [o for o in ogeler if SAYFA_ISARET.sub("", o["metin"]).strip() or SAYFA_ISARET.search(o["metin"])]
    if dil == "tr":
        ogeler = _kitap_sonu_temizle(ogeler, metin_kaynagi)   # 0.5.41
    # tek başına kalmış ayet/madde numarası: sonraki paragrafa (Stüdyo kuralı)
    birlesik, bekleyen = [], None
    for o in ogeler:
        yazi = SAYFA_ISARET.sub("", o["metin"]).strip()
        if o["tur"] == "p" and re.fullmatch(r"\d{1,3}\s*[.)]", yazi):
            bekleyen = o["metin"]
            continue
        if bekleyen:
            o = dict(o, metin=bekleyen.strip() + " " + o["metin"])
            bekleyen = None
        birlesik.append(o)
    ogeler = birlesik
    # metni zaten olan kaynakta (EPUB/DOCX/TXT) yalnız gereken onarım yapılır; hatasız kitap bozulmaz
    # 0.5.25: PDF'in metin katmanı da yayıncının metnidir: kitabın çoğu taranmamışsa onarım ölçülerek açılır
    cik = kunye.get("cikarma") or {}
    tarama = cik.get("bozuk_katman") or (cik.get("ocr") or 0) >= 0.5 * max(1, cik.get("sayfa") or 1)
    onar = onarim_gereksinimi([o["metin"] for o in ogeler]) if (metin_kaynagi or not tarama) else TUM_ONARIMLAR
    if dil != "tr":   # Türkçe kelime onarımları (Zemberek) yabancı dilde metni bozar
        onar = {"tire": False, "bolunmus": False, "harf": False, "turkce": False}
    kunye.setdefault("cikarma", {})["onarim"] = onar
    if not metin_kaynagi and dil == "tr":  # 0.5.25: PDF metin katmanında boşlukla bölünmüş kelimeler
        for o in ogeler:
            if o["tur"] in ("p", "baslik"):  # 0.5.26: başlıklarda da (aralıklı harfli başlık)
                yeni = _bolunmus_birlestir(o["metin"])
                if yeni != o["metin"]:
                    try:
                        R.fark(o["metin"], yeni, "birleştirme")
                    except Exception:
                        pass
                    o["metin"] = yeni
    if onar["harf"]:  # 0.5.18: forma işareti ve konuşma çizgisi (OCR'lı kitap)
        forma = _forma_deseni((kunye.get("baslik") or {}).get("tr", ""))
        if forma:
            yeni = []
            for o in ogeler:
                m = forma.sub("", o["metin"])
                R.fark(o["metin"], m, "forma işareti")
                if m != o["metin"]:
                    o = dict(o, metin=m, tur=o["tur"] if SAYFA_ISARET.sub("", m).strip() else "p")
                yeni.append(o)
            ogeler = yeni
            if notlar:
                notlar = {g: forma.sub("", t).rstrip() for g, t in notlar.items()}
        paragraflar = [i for i, o in enumerate(ogeler) if o["tur"] == "p"]
        cizgili = _konusma_cizgileri([ogeler[i]["metin"] for i in paragraflar])
        for i, m in zip(paragraflar, cizgili):
            if m != ogeler[i]["metin"]:
                ogeler[i] = dict(ogeler[i], metin=m)
    duz = _duzelt([o["metin"] for o in ogeler], onar)
    notlar = dict(zip(notlar, _duzelt(list(notlar.values()), onar, "dipnot"))) if notlar else {}
    if not metin_kaynagi and dil == "tr":  # 0.5.31: OCR'ın harf karışmaları, kitabın kendi kelimeleriyle
        hepsi = _kitap_ici_onar(duz + list(notlar.values()))
        duz, notlar = hepsi[:len(duz)], dict(zip(notlar, hepsi[len(duz):]))
    cop_not = set()
    if not metin_kaynagi and dil == "tr" and notlar:  # 0.5.33: OCR çöpü dipnot ve atfı silinir
        for g, t in list(notlar.items()):
            if _ocr_copu(K.NOT_ISARETI.sub("", t).strip()):
                cop_not.add(g)
                R.silindi("çöp dipnot", t)
                del notlar[g]
    kit = K.yeni(kunye)
    tasinan = []  # atılan paragraftaki sayfa işaretleri sonrakine geçer
    for o, metin in zip(ogeler, duz):
        if cop_not:
            metin = K.NOT_ISARETI.sub(lambda m: "" if m.group(1) in cop_not else m.group(0), metin)
        metin, ses_yok = K.ses_yok_ayir(metin)   # 0.5.52: okunmaz parçalar metinde kalır, blokta ayrıca saklanır
        temiz, sayfalar = _konumlar(metin)
        yazi = K.NOT_ISARETI.sub("", temiz).strip()
        ocr_cop = (not metin_kaynagi and dil == "tr" and o["tur"] in ("p", "baslik") and not o.get("koru")
                   and not o.get("fihrist") and not K.NOT_ISARETI.search(temiz) and _ocr_copu(yazi))  # 0.5.33
        if (o["tur"] == "p" and not o.get("koru") and not K.NOT_ISARETI.search(temiz) and (not yazi or (DZ.cop_paragraf_mi(yazi) and not _AR.search(yazi)))) or ocr_cop:
            tasinan += [e for e, _ in sayfalar]
            R.silindi("çöp başlık" if o["tur"] == "baslik" else "çöp paragraf", yazi or temiz)
            continue
        sayfa = [{"no": e, "konum": {"tr": 0}} for e in tasinan] + [{"no": e, "konum": {"tr": k}} for e, k in sayfalar]
        tasinan = []
        if o["tur"] == "baslik":
            temiz2 = temiz if (o.get("fihrist") and not o.get("onar")) or not onar["harf"] \
                else turkce_onar(_buyuk_baslik_onar(temiz))  # kitabın kendi fihristindeki / temiz kaynaktaki yazı zaten doğru
            if len(temiz2) == len(temiz):  # uzunluk aynı kalır (harf değişimi): sayfa konumları geçerli
                R.fark(temiz, temiz2, "başlık")
                temiz = temiz2
            K.blok_ekle(kit, "baslik", {"tr": temiz}, seviye=o.get("seviye", 1), sayfalar=sayfa,
                        ses_yok={"tr": ses_yok} if ses_yok else None)
        else:
            K.blok_ekle(kit, "p", {"tr": temiz}, sayfalar=sayfa, ses_yok={"tr": ses_yok} if ses_yok else None)
    kullanilan = set()
    for b in kit["bloklar"]:
        kullanilan |= set(K.NOT_ISARETI.findall(b["metin"]["tr"]))
    kit["dipnotlar"] = {g: {"metin": {"tr": t}} for g, t in notlar.items() if g in kullanilan}
    for g, t in notlar.items():
        if g not in kullanilan:
            R.silindi("bağlanamayan dipnot", t)
    # aynı etiketin tekrarı (ör. boş sayfa) ve sıra bozukluğu: ilk görüleni tut
    gorulen = set()
    for b in kit["bloklar"]:
        if "sayfalar" in b:
            b["sayfalar"] = [s for s in b["sayfalar"] if not (s["no"] in gorulen or gorulen.add(s["no"]))]
            if not b["sayfalar"]:
                del b["sayfalar"]
    _sirayi_duzelt(kit)
    return kit


def _sirayi_duzelt(kit):
    """Sayfa numaraları geriye gidiyorsa (yanlış okunmuş numara) o işaretler atılır."""
    onceki = None
    for b in kit["bloklar"]:
        if "sayfalar" not in b:
            continue
        tut = []
        for s in b["sayfalar"]:
            if s["no"].isdigit():
                if onceki is not None and int(s["no"]) <= onceki:
                    continue
                onceki = int(s["no"])
            tut.append(s)
        b["sayfalar"] = tut
        if not tut:
            del b["sayfalar"]


def _kapak_basligi(ilk_sayfalar):
    """İlk sayfalardaki en büyük puntolu yazı (kapak başlığı)."""
    dolu = next((rows for rows in ilk_sayfalar if any(_harf(r["text"]) >= 3 for r in rows)), [])
    aday = [r for r in dolu if 3 <= len(r["text"]) <= 80 and _harf(r["text"]) >= 3]
    if not aday:
        return ""
    en = max(r["h"] for r in aday)
    return " ".join(r["text"] for r in aday if r["h"] >= en * 0.95)[:120]


_KUCUK_KAL = {"ve", "ile", "ki", "veya", "ya", "da", "de", "fi", "min", "an", "ala", "li"}


def _kunye_bicimi(t):
    """0.5.41: eser adının yazımı: "Kitabu'l -Burhan" -> "Kitabu'l-Burhan"; tamamı büyük harf ("SİKKE-İ TASDÎK-İ GAYBÎ") ya da
    tamamı küçük harf ("iman ve küfür muvazeneleri") ad, kelime başları büyük yazılır (bağlaçlar küçük kalır)."""
    t = re.sub(r"(['’][^\W\d_]{1,2})\s+-\s*(?=[^\W\d_])", r"\1-", (t or "").strip())
    harf = [c for c in t if c.isalpha()]
    if len(harf) < 4:
        return t
    if all(c.isupper() for c in harf):
        return turkce_baslik(t)
    if all(c.islower() for c in harf):
        return turkce_baslik(_tr_buyuk(t))
    return t


def turkce_baslik(s):
    """'İTİKADDA ORTA YOL' -> 'İtikadda Orta Yol' (Türkçe büyük/küçük harf kurallarıyla)."""
    harf = [c for c in s if c.isalpha()]
    if not harf or not all(c.isupper() for c in harf):
        return s
    kucuk = s.replace("I", "ı").replace("İ", "i").lower()
    out = []
    for i, w in enumerate(kucuk.split()):
        if i and w in _KUCUK_KAL:
            out.append(w)
        else:
            out.append({"i": "İ", "ı": "I"}.get(w[0], w[0].upper()) + w[1:])
    return " ".join(out)


def _benzer(a, b):
    from .katalog import sade
    ka, kb = set(sade(a).split()), set(sade(b).split())
    return bool(ka and kb) and len(ka & kb) / min(len(ka), len(kb)) >= 0.5


_PROGRAM_ADI = re.compile(
    r"design|adobe|acrobat|microsoft|office|word|writer|windows|abbyy|finereader|scan|tarayıcı|epson|canon|\bhp\b|"
    r"printer|bullzip|pdf|corel|quark|indesign|calibre|\buser\b|admin|owner|kullanıcı|bilgisayar|\bpc\b|www|\.com|"
    r"unknown|bilinmiyor|anonymous|construction|default|untitled|"
    r"neşriyat|nesriyat|yayın|yayin|kitabevi|matbaa|basımevi|publish|press\b|kitaplığı", re.I)


def _kisi_adi_mi(t):
    """PDF/EPUB bilgi alanındaki yazar bir insan adına benziyor mu ("Construction.design", "Microsoft Word - …",
    "Administrator" gibi program/bilgisayar adları değil)."""
    t = (t or "").strip()
    return bool(t) and not re.search(r"[.@/\\\d_]|https?:", t.replace(". ", " ").rstrip(".")) and \
        len(t.split()) <= 6 and not _PROGRAM_ADI.search(t)


_KOPUK_EK = re.compile(r"(?<=[^\W\d_]{2}) (ler|lar|leri|ları|lerin|ların|lerinin|larının|nin|nın|nun|nün)\b", re.I)


_KURAN = re.compile(r"\bKur'?an(ı|a|da|dan|ın|la|ında)?\b")


def _kucuk_tr(w):
    return w.replace("I", "ı").replace("İ", "i").lower()


def _ek_birlestir(t):
    """Kopmuş çoğul/ilgi eki birleştirilir: 'Ahlak Görüş Leri' -> 'Ahlak Görüşleri'."""
    if not t:
        return t
    t = _KOPUK_EK.sub(lambda m: _kucuk_tr(m.group(1)), t)
    return _KURAN.sub(lambda m: "Kur'an" + ("'" + m.group(1) if m.group(1) else ""), t)


_ARSIV_ORTAK = None


def _arsiv_ortaklari():
    """0.5.26: arşivdeki "A - B" dosya adlarında her tarafın birlikte geçtiği farklı ortaklar. Yazar birden çok eserle
    geçer (Bediuzzaman Said Nursi: Tilsimlar, Zulfikar…), eser tek yazarla; aynı kitabın PDF/EPUB kopyası tek sayılır."""
    global _ARSIV_ORTAK
    if _ARSIV_ORTAK is None:
        from .katalog import sade
        ortak = collections.defaultdict(set)
        for kok, _, adlar in os.walk(os.environ.get("KAYNAK_DIR", "/kaynak")):
            for ad in adlar:
                if not ad.lower().endswith((".pdf", ".epub", ".docx", ".txt")):
                    continue
                govde = os.path.splitext(ad)[0].replace("_", " ").strip()
                parca = govde.split(" - ", 1) if " - " in govde else re.split(r"\s{2,}", govde, 1)
                if len(parca) == 2:
                    a, b = sade(parca[0]), sade(parca[1])
                    if a and b:
                        ortak[a].add(b)
                        ortak[b].add(a)
        _ARSIV_ORTAK = ortak
    return _ARSIV_ORTAK


def _sira_duzelt(bilgi, ad_baslik, ad_yazar):
    """Dosya adı 'Eser - Yazar' sırasıyla yazılmışsa (beklenen 'Yazar - Eser') iki taraf yer değiştirir."""
    if not ad_yazar:
        return ad_baslik, ad_yazar
    # 0.5.25: künyeye bakılmaz (künyesi ters yazılmış EPUB var: Nuhun Gemisi); yalnız dosya adındaki açık işaret
    if "&" in ad_baslik and "&" not in ad_yazar:
        return ad_yazar, ad_baslik
    if re.search(r"[(:]", ad_yazar) and not re.search(r"[(:]", ad_baslik):
        return ad_yazar, ad_baslik
    # 0.5.26: arşivde birden çok farklı eserle geçen taraf yazardır (Tilsimlar - Bediuzzaman Said Nursi)
    from .katalog import sade
    ortak = _arsiv_ortaklari()
    if len(ortak.get(sade(ad_baslik), ())) >= 2 and len(ortak.get(sade(ad_yazar), ())) < 2:
        return ad_yazar, ad_baslik
    return ad_baslik, ad_yazar


def _ada_gore_birlestir(ad_baslik, kapak):
    """ASCII dosya adı + kapak: kelime sırası ve büyük harf dosya adından, Türkçe harfler kapaktan.
    'Dinler Tarihine Giris' + 'Dinler. tarihine giriş' -> 'Dinler Tarihine Giriş'."""
    from .katalog import sade
    anahtar = lambda w: sade(w).replace(" ", "")
    kapakta = {}
    for w in kapak.split():
        w = w.strip(".,;:!?()[]\"“”")
        if w:
            kapakta.setdefault(anahtar(w), w)
    out = []
    for i, w in enumerate(ad_baslik.split()):
        k = kapakta.get(anahtar(w))
        if not k:
            out.append(turkcelestir(w))
            continue
        k = _kucuk_tr(k)
        if w[:1].isupper() and not (i and k in _KUCUK_KAL):
            k = {"i": "İ", "ı": "I"}.get(k[0], k[0].upper()) + k[1:]
        out.append(k)
    return " ".join(out)


def _kunye_sec(bilgi, ad_baslik, ad_yazar, dosya_koku):
    """Eser adı: kapaktaki başlık (Türkçe harfleriyle; dosya adıyla uyuşuyorsa) > PDF/EPUB bilgi alanı (dosya adının
    kopyası değilse) > dosya adı. Yazar: bilgi alanı (eser adıyla aynı değilse) > dosya adındaki 'Yazar - Eser'."""
    from .katalog import sade
    ad_baslik, ad_yazar = _sira_duzelt(bilgi, ad_baslik, ad_yazar)
    # bilgi alanı ancak dosya adındaki "Yazar - Eser"in birleşik kopyasıysa atılır; sadece eser adıysa (çoğu zaman
    # Türkçe harfleriyle daha doğru yazılmıştır) tercih edilir
    kopya = lambda s: bool(ad_yazar) and sade(s) == sade(ad_yazar + " " + ad_baslik)
    meta_b = bilgi.get("baslik") if _anlamli(bilgi.get("baslik")) else ""
    # 0.5.15: bilgi alanındaki ad dosya adındaki eser adıyla hiç kelime paylaşmıyorsa çöp ya da başka bir eserdir
    ad_kel = {k for k in sade(ad_baslik or "").split() if len(k) >= 3}
    if meta_b and len(ad_kel) >= 2 and not ad_kel & {k for k in sade(meta_b).split() if len(k) >= 3}:
        meta_b = ""
    meta_y = bilgi.get("yazar") if _anlamli(bilgi.get("yazar")) and _kisi_adi_mi(bilgi.get("yazar")) else ""
    # 0.5.29: dosya adında yazar varsa, onunla hiç kelime paylaşmayan bilgi alanı yazarı kullanılmaz: çoğu zaman
    # kitabı tarayan/yükleyenin adıdır ("Imam_Gazali_-_Felsefenin_Temel_İlkeleri.pdf" + Author "KUTLUG", "Emin")
    if meta_y and ad_yazar and not set(sade(meta_y).split()) & set(sade(ad_yazar).split()):
        meta_y = ""
    satirlar = bilgi.get("kapak_satirlari") or ([(bilgi["kapak_baslik"], 1, 0)] if bilgi.get("kapak_baslik") else [])
    if not ad_baslik.isascii():  # dosya adında Türkçe harfler var: kullanıcının verdiği düzgün ad, en güvenilir kaynak
        ek = r"(nin|nın|nun|nün|in|ın|un|ün|a|e|ya|ye|da|de|ta|te|dan|den|tan|ten|la|le|yla|yle|ı|i|u|ü|yı|yi|yu|yü)"
        duzgun = lambda t: re.sub(r"(?<=[^\W\d_])-(?=" + ek + r"\b)", "’", re.sub(r"\s+([)\]])", r"\1", t)).strip()
        if ad_yazar and (not meta_y or set(sade(meta_y).split()) <= set(sade(ad_yazar).split())):
            yazar = turkcelestir(ad_yazar)  # dosya adındaki yazar daha eksiksiz (ör. iki yazarlı kitap)
        else:
            yazar = meta_y if meta_y and not kopya(meta_y) else turkcelestir(ad_yazar)
        yazar = duzgun(yazar)
        if yazar[:1].islower():  # 0.5.29: "imam_Gazali_-_…" -> "İmam Gazali"
            yazar = ("İ" if yazar[0] == "i" else "I" if yazar[0] == "ı" else yazar[0].upper()) + yazar[1:]
        return _ek_birlestir(duzgun(ad_baslik)), yazar
    kapak = _kapak_sec(satirlar, ad_baslik if ad_yazar else "")  # dosya adı "Yazar - Eser" değilse karşılaştırılamaz
    if kapak and ad_yazar:
        baslik = _ada_gore_birlestir(ad_baslik, kapak)  # sıra dosya adından, Türkçe harfler kapaktan
    elif kapak:
        baslik = turkce_baslik(kapak)
    elif meta_b and not kopya(meta_b):
        baslik = meta_b
    else:
        baslik = turkcelestir(ad_baslik)
    if meta_y and not kopya(meta_y) and sade(meta_y) != sade(baslik) and sade(baslik) not in sade(meta_y):
        yazar = meta_y
    else:
        yazar = turkcelestir(ad_yazar)
    return _ek_birlestir(turkce_onar(baslik)), turkce_onar(yazar)


def _kapak_sec(satirlar, ad_baslik):
    """Kapaktaki başlık satırları: en büyük satırdan başlayıp alttaki (ya da üstteki) büyük satırlar eklenir; dosya
    adındaki kelimelerin en az %80'ini içeren en kısa birleşim seçilir. Dosya adı yoksa en büyük satır(lar)."""
    from .katalog import sade
    if not satirlar:
        return ""
    en = max(h for _, h, _ in satirlar)
    buyuk = [(t.strip(" ,;:"), h) for t, h, _ in satirlar if h >= en * 0.5]
    hedef = set(sade(ad_baslik).split())
    if not hedef:
        return " ".join(t for t, h in buyuk if h >= en * 0.95)
    iyi, iyi_puan = "", 0
    for bas in range(len(buyuk)):
        for son in range(bas + 1, min(len(buyuk), bas + 4) + 1):
            metin = " ".join(t for t, _ in buyuk[bas:son])
            kel = set(sade(metin).split())
            kapsama = len(kel & hedef) / len(hedef)
            puan = kapsama - 0.05 * len(kel - hedef)
            if kapsama >= 0.8 and puan > iyi_puan:
                iyi, iyi_puan = metin, puan
    return iyi


_ESLER = {"o": "ö", "ö": "o", "u": "ü", "ü": "u", "s": "ş", "ş": "s", "c": "ç", "ç": "c", "g": "ğ", "ğ": "g", "i": "ı", "ı": "i"}


def _tr_kucuk(w):
    return w.replace("I", "ı").replace("İ", "i").lower()


def _tr_buyuk(w):
    return w.replace("i", "İ").replace("ı", "I").upper()


def _gecerli(w):
    kelimeler, _ = DZ._sozluk()
    return w in kelimeler or DZ.gecerli_mi(w)


def _kelime_onar(kucuk):
    """Geçersiz kelimenin noktası/şapkası kaybolmuş doğru hâli: önce kelime listesindeki iskelet eşi, yoksa Zemberek'e
    sorarak (en az değişiklikle). Bulunamazsa None."""
    if len(kucuk) < 2 or _gecerli(kucuk):
        return None
    _, iskelet = DZ._sozluk()
    aday = iskelet.get(kucuk.translate(DZ._TR_ISKELET))
    if aday and aday != kucuk:
        return aday
    yerler = [i for i, c in enumerate(kucuk) if c in _ESLER][:6]
    import itertools
    for adet in range(1, len(yerler) + 1):
        for secim in itertools.combinations(yerler, adet):
            k = list(kucuk)
            for i in secim:
                k[i] = _ESLER[k[i]]
            k = "".join(k)
            if DZ.gecerli_mi(k):
                return k
    return None


def turkce_onar(metin):
    """Başlık, kitap adı ve yazar için harf onarımı (OCR'ın kaybettiği nokta/şapka: 'SÖZÜN OZÜ' -> 'SÖZÜN ÖZÜ').
    Büyük/küçük harf düzeni korunur; karşılığı bulunamayan kelimeye (özel ad) dokunulmaz."""
    if not metin or DZ is None:
        return metin

    def onar(m):
        w = m.group(0)
        if _ROMA_GECERLI.fullmatch(w):  # Roma rakamı (II, IV) kelime değildir (0.5.38: ILIM, DIL değil)
            return w
        dogru = _kelime_onar(_tr_kucuk(w))
        if not dogru:
            return _buyuk_I_tercih(w) if w.isupper() and len(w) >= 3 else w   # 0.5.38: ILIM -> İLİM
        if w.isupper():
            return _tr_buyuk(dogru)
        if w[:1].isupper():
            return _tr_buyuk(dogru[0]) + dogru[1:]
        return dogru
    return re.sub(r"[^\W\d_]+", onar, metin)


def turkcelestir(s):
    """Şapkasız/Türkçe harfsiz yazımı (dosya adı) kelime listesiyle düzeltir: 'Itikatta Sozun Ozu' -> 'İtikatta Sözün Özü'."""
    if not s or DZ is None:
        return s
    kelimeler, iskelet = DZ._sozluk()
    out = []
    for w in s.split():
        kk = DZ._kucuk(w)
        if not w.isascii() or not kk.isalpha():
            out.append(w)
            continue
        if w[:1] == "I" and (("i" + kk[1:]) in kelimeler or DZ.gecerli_mi("i" + kk[1:])):  # 'Imam' = İmam
            out.append("İ" + w[1:])
            continue
        if kk in kelimeler:
            out.append(w)
            continue
        dogru = iskelet.get(kk.translate(DZ._TR_ISKELET))
        if not dogru:
            out.append(w)
            continue
        if w[:1].isupper():
            dogru = {"i": "İ", "ı": "I"}.get(dogru[0], dogru[0].upper()) + dogru[1:]
        out.append(dogru)
    return " ".join(out)


def _dosya_adindan(yol):
    ad = os.path.splitext(os.path.basename(yol))[0]
    ad = re.sub(r"[_]+", " ", ad).strip()
    if " - " in ad:
        yazar, baslik = ad.split(" - ", 1)
        return baslik.strip(), yazar.strip()
    m = re.match(r"^(\S.*?\S)\s{2,}(\S.*)$", ad)  # "Yazar  Eser" (çift boşlukla ayrılmış)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    return ad, ""


def _anlamli(s):
    s = (s or "").strip()
    # 0.5.115: paylaşım sitesinin damgası eser adı sayılmaz: "Tasavvuf Kütüphanesi (100+ kitap pdf)" iki kitabın adı olmuştu
    return s and not re.search(r"microsoft|word|untitled|adsız|\.docx?|\.pdf|^[\d\W]+$|\(\s*\d+\s*\+?\s*kitap|kitap\s+pdf|"
                               r"e-?kitap|internet\s+archive|www\.|\.com\b|https?://", s, re.I) and len(s) < 150


_DUZ_NOT_BAS = re.compile(r"^\s*\[(\d{1,4})\]\s+(?=\S)")
_DUZ_NOT_ICI = re.compile(r"(?<=\S)\s?\[(\d{1,4})\]")


def _duz_notlari_bagla(ogeler, notlar):
    """0.5.46 (ana metin planı adım 5): bağlantısız düz dipnotlar. Bazı EPUB'larda (PDF'ten dönüştürülmüş: El-Muvâfakât, Füsus'un Sırları)
    metinde yalnız düz "[18]" işareti var, notlar da bölüm/kitap sonunda "[18] Sâtibi, el-Muvâfakât, İz Yayıncılık: 3/118" diye sıradan
    paragraf: dipnot sayılmıyor, seslendiriliyordu. "[n] …" paragrafı, metinde daha önce aynı numaralı ve henüz bağlanmamış "[n]"
    işareti varsa (en yakını; numaralar bölüm bölüm baştan başlayabilir) dipnot olur: işaret {{nXXXX}} olur, paragraf dipnota taşınır.
    "[80]âyetindeki …" gibi numaradan sonra boşluk olmayan paragraf (ana metin) aday değildir. İşareti bulunamayan aday, bağlanan bir
    notla aynı dizideyse (ardışık not paragrafları) yine nottur; dizinin önündeki son metin paragrafının sonuna bağlanır.
    Güvenlik: en az 10 aday ve adayların en az %80'i işaretle eşleşmeli; yoksa hiçbir şey değişmez. Bağlanan not sayısı döner."""
    aday = [i for i, o in enumerate(ogeler) if o.get("tur") == "p" and _DUZ_NOT_BAS.match(o["metin"])]
    if len(aday) < 10:
        return 0
    acik = collections.defaultdict(list)   # numara -> [(öğe, başlangıç, bitiş)] bağlanmamış işaretler
    esles = {}
    for i, o in enumerate(ogeler):
        m = _DUZ_NOT_BAS.match(o["metin"]) if o.get("tur") == "p" else None
        if m and acik[m.group(1)]:
            esles[i] = acik[m.group(1)].pop()
        if m:
            continue   # not paragrafının içindeki "[n]" işaret sayılmaz: not dipnota taşınınca işaret de kaybolurdu (El-Muvâfakât 5 not)
        for x in _DUZ_NOT_ICI.finditer(o["metin"]):
            acik[x.group(1)].append((i, x.start(), x.end()))
    if len(esles) < 0.8 * len(aday):
        return 0
    # dizi: art arda gelen aday paragraflar
    adaylar, diziler = set(aday), []
    for i in aday:
        if diziler and diziler[-1][-1] == i - 1:
            diziler[-1].append(i)
        else:
            diziler.append([i])
    notlu = {}
    for d in diziler:
        if not any(i in esles for i in d) and len(d) < 3:
            continue
        on = next((k for k in range(d[0] - 1, -1, -1) if ogeler[k].get("tur") == "p" and k not in adaylar), None)
        for i in d:
            if i in esles:
                notlu[i] = esles[i]
            elif on is not None:
                notlu[i] = (on, len(ogeler[on]["metin"]), len(ogeler[on]["metin"]))   # paragraf sonu
    if not notlu:
        return 0
    sayac = max([int(g[1:]) for g in notlar if re.fullmatch(r"n\d+", g)] or [0])
    yerler = collections.defaultdict(list)   # öğe -> [(başlangıç, bitiş, gid)]
    for i in sorted(notlu, key=lambda i: (notlu[i][0], notlu[i][1], i)):
        sayac += 1
        gid = "n%04d" % sayac
        o, b, e = notlu[i]
        yerler[o].append((b, e, gid))
        notlar[gid] = re.sub(r"^[\s.,;:]+", "", _DUZ_NOT_BAS.sub("", ogeler[i]["metin"], count=1)).strip()   # "[47] . Hûd" -> "Hûd"
        R.silindi("düz dipnot (bağlandı)", ogeler[i]["metin"][:120])
    for o, ls in yerler.items():
        t = ogeler[o]["metin"]
        for b, e, gid in sorted(ls, reverse=True):
            t = t[:b] + "{{" + gid + "}}" + t[e:]
        ogeler[o] = dict(ogeler[o], metin=t)
    ogeler[:] = [o for i, o in enumerate(ogeler) if i not in notlu]
    return len(notlu)


def cevir(yol, ilerleme=None, kaynak_bilgi=None, kapak_yolu=None):
    """Dosya -> kitap.json sözlüğü (Türkçe). kapak_yolu verilirse kitabın kendi kapak görseli oraya (uzantısıyla) yazılır."""
    uzanti = os.path.splitext(yol)[1].lower()
    okuyucu = {".pdf": pdf_oku, ".epub": epub_oku, ".docx": docx_oku, ".txt": txt_oku}.get(uzanti)
    if not okuyucu:
        raise ValueError("Desteklenmeyen dosya türü: " + uzanti)
    R.basla()
    ogeler, notlar, bilgi = okuyucu(yol, ilerleme)
    if uzanti in (".epub", ".docx", ".txt"):
        bilgi["duz_not"] = _duz_notlari_bagla(ogeler, notlar)   # 0.5.46
    if ilerleme:
        ilerleme("Metin düzeltiliyor")
    ad_baslik, ad_yazar = _dosya_adindan(yol)
    baslik, yazar = _kunye_sec(bilgi, ad_baslik, ad_yazar, os.path.splitext(os.path.basename(yol))[0])
    baslik = _kunye_bicimi(baslik)   # 0.5.41
    kunye = {
        "baslik": {"tr": baslik},
        "yazar": {"tr": yazar},
        "asil_dil": "tr",
        "kaynak": {"tur": "dosya", "ad": os.path.basename(yol), **(kaynak_bilgi or {})},
        "sayfa_kaynagi": "basılı baskı" if uzanti == ".pdf" else "",
        "cikarma": {k: bilgi.get(k) for k in ("sayfa", "ocr", "bozuk_katman", "dipnot_cizgisi", "resim_ici_satir")
                    if k in ("sayfa", "ocr", "bozuk_katman") or bilgi.get(k)},
        "yapi": bilgi.get("yapi"),  # "fihrist": başlıklar kitabın kendi fihristinden (EPUB) ya da yer imlerinden (PDF)
    }
    dil = metin_dili([o["metin"] for o in ogeler])   # tur 2/B: Türkçe olmayan kitap yalnız kendi dilinde EPUB olur
    kit = kitaba_cevir(ogeler, notlar, kunye, metin_kaynagi=uzanti in (".epub", ".docx", ".txt"), dil=dil)
    if dil != "tr":
        _dile_tasi(kit, dil)
    if kapak_yolu and bilgi.get("kapak_resmi"):
        veri, tur = bilgi["kapak_resmi"]
        uz = ".png" if "png" in tur else ".jpg"
        with open(kapak_yolu + uz, "wb") as f:
            f.write(veri)
        kit["kunye"]["kapak"] = os.path.basename(kapak_yolu + uz)
    if not any(b["tur"] == "p" for b in kit["bloklar"]):
        raise ValueError("Dosyadan metin çıkarılamadı (boş ya da okunamayan dosya)")
    R.bitir(kit, bilgi, uzanti)
    return kit


def kimlik_uret(yol):
    ad = os.path.splitext(os.path.basename(yol))[0]
    ad = ad.translate(str.maketrans("İıŞşĞğÇçÖöÜü", "IiSsGgCcOoUu"))
    ad = "".join(c for c in unicodedata.normalize("NFKD", ad) if not unicodedata.combining(c))
    ad = re.sub(r"[^A-Za-z0-9]+", "-", ad).strip("-")[:60] or "kitap"
    return f"{ad}-{hashlib.sha1(yol.encode('utf-8')).hexdigest()[:6]}"
