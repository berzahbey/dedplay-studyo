"""0.5.102 (30 Kasım 2026 çıktı denetimi): seslendirmeye giden satırın "okunabilir mi" ölçüsü.

Önceki sürümler tek tek kalıp yasaklıyordu (sayfa no, ayet no, kaynak satırı …); kalıba uymayan çöp okunmaya devam ediyordu
(90 kitapta ~3.100 satır: "***Xfr{fi \\sı* rtLflfl j* A 0*3", "— T — XXXVII", "111] Enbiyâ, 21/25.", "Tel: 0232 …", ".",
Yunanca satırlar). Bu süzgeç kalıp yerine satırın kendisine bakar: satırın çoğu gerçek kelime değilse satır okunmaz.
Yalnız seslendirmeyi değiştirir; kitabın yazılı çıktılarına dokunmaz. Arapça harfli satırlar (Arapça sesle okunan ibareler)
bu süzgecin dışındadır: onları ses.py'deki kurallar ayıklar."""
import re

_HARF = "A-Za-zÇĞİÖŞÜçğıöşüÂÎÛâîûÊêÔôÀ-ɏ"
_UNLU = re.compile(r"[aeıioöuüâîûêôAEIİOÖUÜÂÎÛÊÔà-æè-ïò-öù-üāēīōū]")
_ARAP = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_YUNAN_KIRIL = re.compile(r"[Ͱ-Ͽἀ-῿Ѐ-ӿ]")
_SEMBOL = re.compile(r"[\^{}\\|~<>@_#*■□●•►▪]")
# Gerçek kelime: harflerden oluşur (iç kesme/tire olabilir), ünlüsü var, büyük-küçük harf düzeni doğal (Kelime, KELİME, kelime)
_KELIME = re.compile(rf"[\"“‘'(«\[]*([{_HARF}]+(?:['’\-][{_HARF}]+)*)[\"”’'»)\].,;:!?…]*")
_DOGAL = re.compile(rf"[{_HARF}][a-zçğıöşüâîûêôß-ÿĀ-ɏ'’\-]*|[A-ZÇĞİÖŞÜÂÎÛ'’\-]+")
_SAYI_TOKEN = re.compile(r"[\[(]?[\d.,:;/\-–]*\d[\d.,:;/\-–]*[ab]?[\])]?[.,;:]?")

_GAZEL_BASLIGI = re.compile(rf"^[—–\-]*\s*[{_HARF}]{{1,2}}\s*[—–\-]+\s*[IVXLCDM]+\.?\s*$")
_ROMA_SATIR = re.compile(r"^[\s\"'“”.]*[IVXLCDM]{1,8}[\s\"'“”.]*(?:[IVXLCDM]{1,8}[\s\"'“”.]*)*$")
_DIPNOT_SATIRI = re.compile(r"^\s*\[?\d{1,4}\]\s*\S")                 # "111] Enbiyâ, 21/25."  "[12] Buhârî, …"
# 0.5.105: sonnot işaretinden kalan satırlar: "132]" (yalnız numara), "]Tâhâ, 20/132.", "]Etkin akıl." (Hay bin Yakzan sonnotları)
_DIPNOT_ARTIGI = re.compile(r"^\s*(?:\[?\d{1,4}\]\s*|\][^\W\d_\s].*)$")
_NOKTALAMA = re.compile(r"^[\W_]+$")
_ILETISIM = re.compile(r"\b(?:Tel|Tlf|Faks|Fax|GSM)\s*[.:]\s*[(+\d]|\b(?:ISBN|ISSN)\b|Sertifika\s+No|e-posta\s*:|E-?mail\s*:|www\.|https?://|"
                       r"\.com\b|\.com\.tr\b")
_NOKTA_DOLGU = re.compile(r"(?:\.{5,}|…{2,}|[.•■«»*\s]{8,})[^\w]{0,20}\S{0,4}\s*\d{1,4}\s*$")   # içindekiler: "Başlık......... 143"
_AY = re.compile(r"\b(?:Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|A[gğ]ustos|Eyl[üu]l|Ekim|Kasım|Aralık|Kânunusani|Kânunuevvel|Teşrinievvel|"
                 r"Teşrinisani|Muharrem|Safer|Rebiülevvel|Ramazan|Şevval|Zilhicce)\b", re.I)
_KISALTMA = re.compile(rf"[{_HARF}]{{1,4}}\.(?:[{_HARF}]{{1,3}}\.)*[,;:]?")   # "b." "Hz." "a.s." "s." "Dr."
_HARF_ARALIKLI = re.compile(rf"^(?:[{_HARF}]{{1,3}}\s+){{2,}}[{_HARF}]{{1,3}}[.:]?$")


# ölçmeden önce: dua kısaltması "(a.s.)", "Hz.Abbas" (noktadan sonra boşluksuz), kelime içi tırnak (Nesne-”Biz”)
_OLCU_ONCE = re.compile(r"\((?:a\.s|s\.a\.v|s\.a\.s|r\.a|k\.s|c\.c|a\.v)\.?\)|(?<=[^\W\d_]\.)(?=[^\W\d_]{2})|[\"“”‘«»]")


def _dogal(p):
    """Büyük-küçük harf düzeni doğal mı: kelime, Kelime, KELİME (OCR'ın küçük i'si: YiRMi); "rtLflfl" değil."""
    return p.islower() or p.isupper() or (p[0].isupper() and (len(p) == 1 or p[1:].islower())) or p.replace("i", "İ").isupper()


def _gercek_mi(tok):
    w = re.sub(r"^[\W\d_]+|[\W\d_]+$", "", tok)          # baş/son işaret ("F—", "TEORİSİ:*", "-dış", "varlık-;")
    if not w or re.search(r"[^\w'’\-]|\d|_", w):
        return False
    parcalar = [p for p in re.split(r"['’\-]", w) if p]
    harfler = "".join(parcalar)
    if len(harfler) < 2 or not _UNLU.search(harfler):
        return len(harfler) == 1 and harfler.lower() in "aeıioöuü"   # tek harfli Türkçe kelime (o, a, e)
    return all(_dogal(p) for p in parcalar)


def _notr_mi(tok):
    """Ne kelime ne çöp: kısaltma (b., Hz., a.s.), madde işareti (a), b-), tek büyük harf ve parantez ((A), F, —)."""
    return bool(_KISALTMA.fullmatch(tok) or re.fullmatch(r"[\(\[]?[A-Za-zÇĞİÖŞÜçğıöşü][\)\]\-.]?[,;:.]?|[()\[\]—–\-,;:.]+", tok))


def harf_aralikli_birlestir(t):
    """"Ö N SÖ Z" → "ÖNSÖZ", "P Sİ KOLO Jİ K" gibi aralıklı basılmış başlık (OCR) tek kelime okunur."""
    s = t.strip()
    if _HARF_ARALIKLI.match(s) and s.upper() == s and len(s.split()) >= 3 and len(re.sub(r"\s+", "", s)) <= 14:
        return re.sub(r"\s+", "", s)
    return t


def okunmaz_neden(t):
    """Satır sesle okunmamalıysa nedeni ("cop", "gazel_basligi", …), okunabilirse None."""
    s = (t or "").strip()
    if not s:
        return None
    s = harf_aralikli_birlestir(s)
    if _NOKTALAMA.match(s):
        return "noktalama"
    if _ARAP.search(s):
        return None                         # Arapça ibare: ses.py kuralları
    if _GAZEL_BASLIGI.match(s) or (_ROMA_SATIR.match(s) and len(s.replace(" ", "")) <= 12):
        return "baslik_no"
    if _DIPNOT_SATIRI.match(s) and len(s.split()) <= 25:
        return "dipnot"
    if _DIPNOT_ARTIGI.match(s):
        return "dipnot"
    k = _OLCU_ONCE.sub(" ", s).split()
    if _NOKTA_DOLGU.search(s) and len(k) <= 30:
        return "icindekiler"
    if _ILETISIM.search(s) and len(k) <= 20:
        return "kunye"
    yk = len(_YUNAN_KIRIL.findall(s))
    if yk >= 5 and yk >= 0.3 * len(re.findall(rf"[{_HARF}Ͱ-Ͽἀ-῿Ѐ-ӿ]", s)):
        return "yabanci_yazi"               # Yunanca/Kiril: Türkçe ses okuyamaz
    gercek = sum(1 for w in k if _gercek_mi(w))
    sayi = sum(1 for w in k if _SAYI_TOKEN.fullmatch(w))
    kisalt = sum(1 for w in k if not _gercek_mi(w) and not _SAYI_TOKEN.fullmatch(w) and _notr_mi(w))
    bozuk = len(k) - gercek - sayi - kisalt
    sembol = len(_SEMBOL.findall(s))
    uzun = sum(1 for w in k if _gercek_mi(w) and len(re.sub(r"\W", "", w)) >= 4)
    if uzun >= 8 and uzun >= 0.3 * len(k):
        return None                         # gerçek paragraf (sonuna atıf/çöp karışmış olsa da): içerik kaybolmasın
    if sembol == 0 and uzun >= 2 and re.search(r"[a-zçğıöşüâîû]{2,}[.!?…]+[\"”’»)]*$", s):
        return None                         # cümleyle biten satır (formül/kısaltma içerse de) okunur
    if sembol >= 2 and gercek < 0.6 * len(k):
        return "cop"
    if len(k) >= 3 and bozuk >= 2 and bozuk >= 0.5 * len(k):
        return "cop"
    if len(k) >= 3 and gercek == 0:
        return "cop"
    if len(k) >= 3 and sayi >= 0.5 * len(k) and gercek <= 3 and not _AY.search(s) and not re.search(r"[=+×]", s):
        return "kaynak_no"                  # "Topika, i, 2, 101a 30-4." "On An. i. 8, 12-14, 27."
    return None


# ---------------------------------------------------------------------------------------------------------------------------
# 0.5.105 (3 Aralık 2026 çıktı denetimi): satırın tamamı okunabilir olsa da içine karışmış çöp, künye blokları, sayfa üst bilgisi.
# 1 Aralık'tan sonra kalan seslendirme sorunlarının hepsi uzun, gerçek paragrafların İÇİNDEydi (Kurtubî "çe^ şitli", "^ankü";
# İbn Rüşd "veT~a^ »•"; Corbin'de ikili veri çöpü; Cemil Sena "c<necip"); okunmaz_neden satıra bütün olarak baktığı için
# bunları bırakıyordu. Türkçe ses bu işaretleri adıyla okuyor (diyez, küçüktür, alt çizgi …).

_ISARET = re.compile("[\\^{}\\\\|~<>_#\u25a0\u25a1\u25cf\u25ba\u25aa\u2022\u2217\ufffd\u00ae\u00a9\u00a5]")   # ^ { } \ | ~ < > _ # ■ □ ● ► ▪ • ∗ � ® © ¥
# ikili veri / OCR'ın uydurduğu başka yazı sistemleri (Devanagari, Etiyopya, Hangul, CJK, özel alan …); Arapça ve Yunanca hariç
_YABANCI_YAZI = re.compile("[\u0080-\u009f\u0590-\u05ff\u0700-\u08ff\u0900-\u1dff\u2c00-\u2dff\u2e80-\ud7ff"
                           "\ue000-\uf8ff\ufff0-\ufffc\ufffe\uffff]")
_YUNAN = re.compile("[\u0370-\u03ff\u1f00-\u1fff]")
_PARCA = re.compile(r"[,…—–/()\[\]\"“”‘’'«».;:!?*•°]+")
# satır içi dipnot dizisi: "214 İbn Rüşd, a.g.e, s. 215 Duhan, 44/3 216 Fatır, 35/10" (iki ve daha fazla "no + kaynak, yer")
_DIPNOT_DIZISI = re.compile(r"(?:(?<!\S)\d{1,3}\s+[A-ZÇĞİÖŞÜÂÎÛ][^\d]{2,40}?,\s*(?:a\.g\.[em]\.?,?\s*)?(?:[sc]\.\s*)?"
                            r"\d{1,4}(?:[/\-]\d{1,4})?\.?(?:\s+|$)){2,}")


def _kelime_mi(w):
    """Noktalama/tırnak/eğik çizgiyle bölünmüş parçalarının hepsi kelime, sayı ya da kısaltma mı ("sultanın/yetkilinin")."""
    ps = [p for p in _PARCA.split(_OLCU_ONCE.sub(" ", w)) if p]
    return all(_gercek_mi(p) or _SAYI_TOKEN.fullmatch(p) or _notr_mi(p) or re.fullmatch(r"\d+|[^\W\d_]{1,3}", p) for p in ps)


def _cop_mu(w):
    """Paragraf içindeki çöp parçası: başka yazı sistemi ağırlıklı, ya da OCR işareti taşıyan ve işareti silinince de kelime
    olmayan parça. Arapça harfli parçalar (Arapça sesle okunur) çöp sayılmaz."""
    if _ARAP.search(w):
        return False
    y = len(_YABANCI_YAZI.findall(w))
    if y and y * 2 >= len(re.findall(r"\w", w)):
        return True
    if _ISARET.search(w) or (re.search(rf"[{_HARF}]\d|\d[{_HARF}]{{2,}}", w) and not re.search(r"\d['’]|\d+x\d+", w)):
        return not _kelime_mi(_ISARET.sub("", w))
    return False


def isaret_sil(w):
    """Kelimeye yapışmış OCR işareti silinir ("değildir^^", "Mesn_evi", "olmad|klarını"); noktalamadan sonra gelen işaret
    ("dandır.|Çünkü") boşluk olur. Tek tük başka yazı karakteri ("haberden�", "eserimiᕾ") de silinir."""
    w = re.sub("(?<=[.,;:!?])" + _ISARET.pattern + "+(?=[^\\W\\d_])", " ", w)
    return _ISARET.sub("", _YABANCI_YAZI.sub("", w))


def satir_ici_temizle(s):
    """Okunabilir satırın içindeki çöp: art arda gelen çöp parçaları ve Yunanca kelime dizileri çıkar, kelimeye yapışmış
    işaretler silinir, satır içi dipnot dizisi ("214 İbn Rüşd, a.g.e, s. 215 Duhan, 44/3 …") okunmaz. Arapça ibareye dokunmaz."""
    if not s or not s.strip():
        return s
    s = _DIPNOT_DIZISI.sub(" ", s)
    k = s.split()
    cop = [_cop_mu(w) for w in k]
    yunan = [bool(_YUNAN.search(w)) and not re.search(r"[a-zçğıöşüâîû]{2}", w) for w in k]
    out = []
    i = 0
    while i < len(k):
        if cop[i] or yunan[i]:
            j = i
            while j < len(k) and (cop[j] or yunan[j] or (j + 1 < len(k) and (cop[j + 1] or yunan[j + 1]) and not _kelime_mi(k[j]))):
                j += 1
            if (any(cop[i:j]) and (j - i >= 2 or _YABANCI_YAZI.search(k[i]) or len(_ISARET.findall(k[i])) >= 2)) \
                    or sum(yunan[i:j]) >= 2:
                i = j
                continue
        w = k[i] if _ARAP.search(k[i]) else isaret_sil(k[i])
        if w and not (w != k[i] and _NOKTALAMA.match(w)):          # işareti silinince yalnız noktalama kalan parça ("»•") düşer
            out.append(w)
        i += 1
    return " ".join(out)


# künye blokları: "düzeltmen / ALİ ALKAN İNAL / grafik tasarım ve uygulama" (Dîvân'ın her cildinde), "KAPAK YILDIRAY YILMAZ"
_KUNYE_ROL = re.compile(r"(?:(?:\w+\s+aslından\s+)?çeviren|çeviri|türkçesi|danışman|görsel\s+yönetmen|düzeltmen|düzelti|editör|"
                        r"grafik\s+tasarım(?:\s+ve\s+uygulama)?|kapak(?:\s+tasarımı|\s+resmi)?|sayfa\s+(?:düzeni|tasarımı|uygulama)|"
                        r"yayına\s+hazırlayan|yayın\s+yönetmeni|genel\s+yayın\s+yönetmeni|dizgi|redaksiyon|baskı(?:\s+ve\s+cilt)?|"
                        r"genel\s+yayın)(?![\w'’])\s*:?\s*\d*", re.I)
_BUYUK_AD = re.compile(r"^[A-ZÇĞİÖŞÜÂÎÛ][A-ZÇĞİÖŞÜÂÎÛ.'’\- ]{2,60}$")


def kunye_sil(satirlar):
    """Künye rol satırı ("düzeltmen", "editör", "Genel Yayın: 1351") ve ardındaki büyük harfli ad satırları okunmaz;
    "KAPAK YILDIRAY YILMAZ" gibi rol + ad tek satırı da."""
    out = []
    ad_bekle = 0
    for x in satirlar:
        t = x.strip()
        if _KUNYE_ROL.fullmatch(t):
            ad_bekle = 3
            continue
        m = _KUNYE_ROL.match(t)
        if m and t.upper() == t and m.end() < len(t) and _BUYUK_AD.match(t[m.end():].strip()) and len(t.split()) <= 6:
            ad_bekle = 0
            continue
        if ad_bekle and _BUYUK_AD.match(t) and len(t.split()) <= 5:
            ad_bekle -= 1
            continue
        ad_bekle = 0
        out.append(x)
    return out


# sayfa üst bilgisi satır başında: "KUR'AN — VARLIK - 335 da esma-i hüsnadan…", "FUSUSUTL HİKEM ANAHTARLARI “Nasr” suresi…"
_B = "A-ZÇĞİÖŞÜÂÎÛ"
_ONEK = re.compile(rf"^\s*((?:[{_B}][{_B}'’]*[\s\-—–.,:]+){{1,6}}[{_B}][{_B}'’]+)(\s*[\-—–.]+\s*\d{{1,4}})?\s*[\-—–.:,]*(?:\s+|$)")
_ONEK_ANAHTAR = "\x00onekler"
ONEK_SAYFA_NO, ONEK_YALIN = 3, 20      # sayfa numaralı üst bilgi 3+ kez; numarasız olanı kitap adıysa 20+ kez


def _duz(t):
    return re.sub(r"[^a-z0-9]", "", t.translate(str.maketrans("ıİâîûÂÎÛçÇğĞöÖşŞüÜ", "iIaiuAIUcCgGoOsSuU")).lower())


def _onek(x):
    m = _ONEK.match(x)
    if not m:
        return None
    p = m.group(1)
    if len(re.sub(rf"[^{_B}]", "", p)) < 8 or len(p.split()) < 2:
        return None
    if not m.group(2) and x[m.start(1) + len(p):m.end()].strip().endswith(":"):
        return None                                   # "KUDSİ HADİS: …", "BİRİNCİ MESELE: …": etiket, üst bilgi değil
    return _duz(p), bool(m.group(2)), m.end()


def onek_say(satirlar):
    """Kitabın bütününde satır başı büyük harfli öbekler; OCR'ın bozduğu yazılışlar (FUSUSU'L / FUSUSUT / FUSUSUTL) birlikte
    sayılır. {anahtar: (toplam, sayfa_no_ile)}"""
    import difflib
    say, nolu = {}, {}
    for x in satirlar:
        o = _onek(x)
        if o:
            say[o[0]] = say.get(o[0], 0) + 1
            nolu[o[0]] = nolu.get(o[0], 0) + o[1]
    kume = {}
    for k in sorted(say, key=lambda k: -say[k]):
        for r in kume:
            if difflib.SequenceMatcher(None, k, r).ratio() >= 0.85:
                kume[r][0] += say[k]
                kume[r][1] += nolu[k]
                kume[r][2].append(k)
                break
        else:
            kume[k] = [say[k], nolu[k], [k]]
    return {u: (t, n) for t, n, uyeler in kume.values() for u in uyeler}


def _yakin(k, onekler):
    """OCR'ın başka türlü bozduğu yazılış (FUSUSUTL / FUSUSU'L)."""
    import difflib
    return next((u for u in onekler if abs(len(u) - len(k)) <= 3 and difflib.SequenceMatcher(None, k, u).ratio() >= 0.85), None)


def _kitap_adi_mi(k, baslik):
    import difflib
    return any(difflib.SequenceMatcher(None, k, p).ratio() >= 0.8 for p in (_duz(x) for x in re.split(r"\s+-\s+", baslik or ""))
               if len(p) >= 6)


def ust_bilgi_onek_sil(satirlar, tekrar, baslik=""):
    """Satır başındaki sayfa üst bilgisi satırdan çıkarılır (satır yalnız ondan ibaretse satır okunmaz): sayfa numaralı
    büyük harfli öbek ("KUR'AN — VARLIK - 335") kitapta 3+ kez geçiyorsa, numarasız olanı ancak kitabın adıysa ve 20+ kez
    geçiyorsa ("FUSUSUT HİKEM ANAHTARLARI"). Bölüm başlıkları (BİRİNCİ BÖLÜM …) kitap adı olmadığı için dokunulmaz."""
    return [x for x in onek_temizle(satirlar, tekrar, baslik) if x.strip()]


def onek_temizle(satirlar, tekrar, baslik=""):
    """ust_bilgi_onek_sil'in satır satır karşılığı (aynı uzunlukta liste; okunmayan satır "")."""
    onekler = (tekrar or {}).get(_ONEK_ANAHTAR) or {}
    if not onekler:
        return list(satirlar)
    out = []
    for n, x in enumerate(satirlar):
        for _ in range(3):
            o = _onek(x)
            if not o:
                break
            anahtar = o[0] if o[0] in onekler else _yakin(o[0], onekler)
            if not anahtar:
                break
            top, nolu = onekler[anahtar]
            if not ((nolu >= ONEK_SAYFA_NO and o[1]) or (top >= ONEK_YALIN and _kitap_adi_mi(o[0], baslik))):
                break
            if not o[1] and not x[o[2]:].strip():
                # yalnız başına numarasız satır: cümleyi bölüyorsa üst bilgidir ("bilhassa ‖ ÎBNİ HALDUN ‖ hukukî …");
                # cümle bitmişken gelen aynı satır başlıktır ("KUDSİ HADİS"), okunur
                once = next((y.rstrip() for y in reversed(out) if y.strip()), "")
                sonra = satirlar[n + 1].lstrip() if n + 1 < len(satirlar) else ""
                if not (once and not re.search(r"[.!?:…\"”»)]$", once)) and not sonra[:1].islower():
                    break
            x = x[o[2]:]
        out.append(x if x.strip() else "")
    return out


def suz(satirlar):
    """Seslendirme satırları: aralıklı başlık birleşir, künye blokları ve okunmaz satırlar çıkar, satır içi çöp temizlenir."""
    satirlar = kunye_sil([harf_aralikli_birlestir(x) for x in satirlar])
    return [z for z in (satir_ici_temizle(y) for y in satirlar if not okunmaz_neden(y)) if z.strip() and not okunmaz_neden(z)]

# ---------------------------------------------------------------------------------------------------------------------------
# 0.5.115 (6 Aralık 2026 çıktı denetimi, 291 kitap): paylaşım sitelerinin damgası ve e-kitap uyarıları, uzun satırdaki künye ve
# iletişim bilgisi okunuyordu: "Tasavvuf Kütüphanesi (100+ kitap pdf)" 39 kitapta; "görme özürlüler için … 24 saat içinde silin"
# 10 kitapta (Necip Fazıl kitaplarında 12 kez); web adresi 22, telefon/e-posta 20, ISBN 10 kitapta. okunmaz_neden yalnız kısa
# (≤20 kelime) künye satırını tanıyordu; uzun künye bloğu ve paragrafın içindeki adres/telefon okunuyordu.
_PAYLASIM_DAMGASI = re.compile(r"\(\s*\d+\s*\+?\s*kitap(?:\s*(?:pdf|epub|arşivi))?\s*\)|^\s*Notice\s*$|hocr-to-epub", re.I)
_EKITAP_UYARI = [re.compile(p, re.I) for p in (
    r"g[öo]rme\s+(?:[öo]z[üu]rl|engell)", r"braille", r"ekran\s+okuyucu", r"\be-?kitap", r"telif\s+hak",
    r"24\s+saat(?:\s+i[çc]inde|\s+s[üu]reli|liğine)?\s+(?:sil|kullan)", r"yay[ıi]n\s*ev(?:ler)?ine\s+zarar",
    r"ticari\s+(?:ama[çc]|[çc][ıi]kar)", r"5846\s+say[ıi]l[ıi]", r"maddi\s+[çc][ıi]kar", r"kitap[çc][ıi]lardan\s+(?:al|temin)")]
_EKITAP_GUCLU = 3   # ilk üç (görme özürlü/engelli, Braille, ekran okuyucu) kısa satırda tek başına yeter
_KUNYE_ISARET = [re.compile(p, re.I) for p in (
    r"\b(?:Tel|Tlf|Telefon|Faks|Fax|GSM|Tel-Fax)\s*[.:]{0,2}\s*[(+]?\d", r"\bISBN\b|\bISSN\b", r"Sertifika\s+No", r"www\.|https?://|\.com\b",
    r"\be-?posta\s*:|\bE-?mail\s*:", r"Bask[ıi]\s+(?:y[ıi]l[ıi]|adedi|tarihi)|\b\d{1,2}\.\s*Bask[ıi]\b", r"\bDa[gğ][ıi]t[ıi]m\b",
    r"\bDizgi\b", r"\bMatbaa", r"San\.?\s+ve\s+Tic\.", r"\bAdres\s*:", r"\b(?:Cad|Sok)\.|\bSokak\s+No\b", r"\bYay[ıi]n\s+(?:Kodu|No)\b")]
_ILETISIM_PARCA = re.compile(
    r"(?:https?://|www\.)\S+(?:\s+[\w-]+@\S+)?|\b[\w.&-]+@[\w-]+\.[\w.]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org)(?:\.tr)?\b\S*"
    r"|\b(?:Tel|Tlf|Telefon|Faks|Fax|GSM|Tel-Fax)\s*[.:]{0,2}\s*[(+]?\d[\d\s().\-/+]{4,}\d(?:\s*(?:pbx|-\d+))*"
    r"|\b(?:ISBN|ISSN)\s*:?\s*[\dX][\dX.\- ]{6,}[\dX]|\be-?posta\s*:\s*\S+", re.I)


def paylasim_notu_mu(s):
    """Satır paylaşım sitesinin damgası, e-kitap uyarısı ya da künye bloğu mu (seslendirmede okunmaz)."""
    t = (s or "").strip()
    if not t:
        return False
    n = len(t.split())
    if _PAYLASIM_DAMGASI.search(t) and n <= 10:
        return True
    uy = [bool(r.search(t)) for r in _EKITAP_UYARI]
    if (sum(uy) >= 2 and n <= 200) or (any(uy[:_EKITAP_GUCLU]) and n <= 15):
        return True
    return sum(1 for r in _KUNYE_ISARET if r.search(t)) >= 3 and n <= 150


def iletisim_sil(s):
    """Paragrafın içindeki web adresi, e-posta, telefon/faks ve ISBN okunmaz ("… adresinden indirebilirsiniz" kalır)."""
    if not s or not _ILETISIM_PARCA.search(s):
        return s
    return re.sub(r"\s{2,}", " ", _ILETISIM_PARCA.sub(" ", s)).strip()
