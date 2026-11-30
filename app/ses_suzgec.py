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


def suz(satirlar):
    """Seslendirme satırları: aralıklı başlık birleşir, okunmaz satırlar çıkar."""
    return [y for y in (harf_aralikli_birlestir(x) for x in satirlar) if not okunmaz_neden(y)]
