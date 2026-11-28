"""0.5.99 (çıktı denetimi, 28 Kasım 2026): seslendirmeye giden satırlarda sıra sayıları yazıyla.

Kitap Okuma (cleaner.convert_numbers) boşluktan sonra gelen her "N." kalıbını madde numarası sayıp siliyor ve Roma rakamını
harf harf okuyor. Bu yüzden "19. yüzyılda" -> "yüzyılda", "1. Dünya Savaşı" -> "Dünya Savaşı", "III. Selim" -> "ı ı ı Selim"
okunuyordu (90 kitapta ~5.600 Roma rakamı). Stüdyo bağlamı bildiği için sıra sayısını burada yazıya çevirir: "on dokuzuncu
yüzyılda", "birinci Dünya Savaşı", "Üçüncü Selim". Ayrıca "h. 300" / "m. 900" -> "hicrî 300" / "milâdî 900", "yy." -> "yüzyıl".
Yalnız seslendirme metnini değiştirir; kitabın yazılı çıktılarına dokunmaz.
"""
import re

_BIR = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_ON = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_SBIR = ["", "birinci", "ikinci", "üçüncü", "dördüncü", "beşinci", "altıncı", "yedinci", "sekizinci", "dokuzuncu"]
_SON = ["", "onuncu", "yirminci", "otuzuncu", "kırkıncı", "ellinci", "altmışıncı", "yetmişinci", "sekseninci", "doksanıncı"]


def sayi(n):
    if n == 0:
        return "sıfır"
    p = []
    if n >= 1000:
        b = n // 1000
        p.append("bin" if b == 1 else f"{sayi(b)} bin")
        n %= 1000
    if n >= 100:
        y = n // 100
        p.append("yüz" if y == 1 else f"{_BIR[y]} yüz")
        n %= 100
    if n >= 10:
        p.append(_ON[n // 10])
        n %= 10
    if n:
        p.append(_BIR[n])
    return " ".join(p)


def sira(n):
    """19 -> 'on dokuzuncu', 200 -> 'iki yüzüncü', 1000 -> 'bininci'."""
    if n <= 0:
        return sayi(n)
    if n < 10:
        return _SBIR[n]
    if n < 100:
        o, b = divmod(n, 10)
        return _SON[o] if b == 0 else f"{_ON[o]} {_SBIR[b]}"
    kalan = n % 100 if n < 1000 else n % 1000
    if kalan:
        return f"{sayi(n - kalan)} {sira(kalan)}"
    s = sayi(n)
    son = s.split()[-1]
    ek = {"yüz": "üncü", "bin": "inci"}.get(son, "")
    return s + ek


_ROMA = re.compile(r"^(?=[MDCLXVI])M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_RD = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roma(s):
    if not s or not _ROMA.match(s):
        return None
    t = 0
    for i, c in enumerate(s):
        v = _RD[c]
        t += -v if i + 1 < len(s) and _RD[s[i + 1]] > v else v
    return t


# sıra sayısı alan kelimeler (tek harfli Roma rakamı ve büyük harfle başlayan sonraki kelime için)
_SIRA_ADI = (r"yüzyıl|yuzyil|yy\b|asr|asır|yıl|bin\s*yıl|Dünya|sınıf|kat\b|derece|cilt|baskı|bölüm|kısım|fasıl|fas\b|bab\b|kitap|makale|mesele|"
             r"madde|delil|mukaddime|risale|söz\b|mektup|lem'a|şua|dönem|devre|ordu|kolordu|tümen|alay|meclis|kongre|kurultay|haçlı|"
             r"murad|murat|selim|mahmud|mahmut|abdülhamid|abdülhamit|mehmed|mehmet|ahmed|ahmet|mustafa|osman|bayezid|bayezit|beyazıt|"
             r"süleyman|abdülaziz|abdülmecid|abdülmecit|ibrahim|orhan|alâeddîn|alaeddin|keykubad|keyhüsrev|kılıçarslan|mesud|"
             r"napolyon|louis|lui|kral|papa|leo|frederik|friedrich|henri|henry|charles|şarl|filip|philip|innocent|gregorius|pius|"
             r"jean|john|ivan|petro|katerina|wilhelm|george|edward|elizabeth|nikola|konstantin|justinianus|basileios|mikhail")
_SIRA_ADI_RX = re.compile(rf"(?:{_SIRA_ADI})", re.I)
_BUYUK_KELIME = re.compile(r"[A-ZÇĞİÖŞÜÂÎÛ]{2,}")

# "XIX. yüzyıl", "III. Selim", "IV./X. asır", "II- SPİNOZA" (satır başı)
_ROMA_RX = re.compile(r"(?<![\w.'’])([IVXLCDM]{1,7})\.(?:\s*/\s*([IVXLCDM]{1,7})\.)?(?=\s*(\S*))")
_ROMA_TIRE = re.compile(r"^(\s*)([IVXLCDM]{1,7})\s?[-–—]\s*(?=\S)")
_BOLUM_ROMA = re.compile(r"\b(BÖLÜM|KISIM|CİLT|FASIL|KİTAP|BAB|MAKALE|Bölüm|Kısım|Cilt|Fasıl|Kitap|Bab|Makale)\s+([IVXLC]{1,6})\b(?!\.)")
_RAKAM_RX = re.compile(r"(?<![\w.,/:\-–])(\d{1,4})\.(?=\s+(\S+))")
_HM = re.compile(r"(?<![\w.])([hHmM])\.\s?(?=(\d{2,4})(?![\d.,]))")
_YY = re.compile(r"(?<=[a-zçğıöşü] )yy\.?(?=\s|$|[,;:)])")


def _sonraki_uygun(kelime, tek_harf):
    k = kelime.strip("\"'“”‘’«»([")
    if not k:
        return not tek_harf
    if _SIRA_ADI_RX.match(k):
        return True
    if tek_harf:
        return False
    return k[:1].islower() or k[:1] == "/" or bool(_BUYUK_KELIME.match(k))


def _bas_harf(s, buyuk):
    if not buyuk or not s:
        return s
    return {"i": "İ", "ı": "I"}.get(s[0], s[0].upper()) + s[1:]   # Türkçe büyük harf: ikinci -> İkinci


def _roma_degis(m, satir):
    r1, r2, sonraki = m.group(1), m.group(2), m.group(3) or ""
    v1 = roma(r1)
    if v1 is None or v1 > 3999:
        return m.group(0)
    satir_basi = not satir[:m.start()].strip()
    tek = len(r1) == 1
    if satir[m.end():m.end() + 1].isdigit():   # "IV.3.2 Varlık" bölüm numarası: dokunulmaz
        return m.group(0)
    if tek and r1 not in "IVX":          # tek başına M, D, C, L çoğunlukla ad baş harfidir ("M. ESED", "C. Snouck")
        return m.group(0)
    if not satir_basi and not _sonraki_uygun(sonraki, tek):
        return m.group(0)
    if satir_basi and tek and not _sonraki_uygun(sonraki, False) and sonraki:
        return m.group(0)
    s = sira(v1)
    if r2:
        v2 = roma(r2)
        if v2 is None:
            return m.group(0)
        s = f"{s} / {sira(v2)}"
    bitisik = satir[m.end():m.end() + 1].isalpha()   # "IV.CİLD" -> "Dördüncü CİLD"
    return _bas_harf(s, satir_basi) + (" " if bitisik else "")


_KISALTMA_ONCE = re.compile(r"(?:(?<![\w])[BbSsCcHhMmVv]|No|no|Nr|nr|vr|bk|bkz|Bkz|sh|ss)\.\s*[-–]?\s*$")


def _rakam_degis(m, satir):
    if int(m.group(1)) == 0 or re.search(r"\d\s$", satir[:m.start()]):   # "1 0. BÖLÜM" (OCR'ın böldüğü 10.)
        return m.group(0)
    if _KISALTMA_ONCE.search(satir[:m.start()]):      # "B. 3961. Abbas" beyit no, "s. 45." sayfa: sıra sayısı değil
        return m.group(0)
    sonraki = m.group(2)
    kucuk = sonraki.strip("\"'“”‘’«»([")[:1].islower()
    # büyük harfle devam: yalnız 1-3 haneli sayı ve listedeki ad ("1. Dünya", "2. Abdülhamid"); "İstanbul 1975. HENRY" yıl + yeni cümle
    if not kucuk and (len(m.group(1)) > 3 or not _sonraki_uygun(sonraki, True)):
        return m.group(0)
    satir_basi = not satir[:m.start()].strip()
    return _bas_harf(sira(int(m.group(1))), satir_basi)


# Kaynak satırı: "Suyûtî, ed-Dürru'l-Mensur, III, 60." / "Darakutnî, IV, 227-228." (gövdeye karışmış dipnot; seslendirilmez)
_KAYNAK_SATIRI = re.compile(r"(?<![\w])[IVXLC]{1,6}\s*[,.]\s*\d{1,4}")
_KAYNAK_SONU = re.compile(r"\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:\s*v\.?\s?d\.?)?\s*[.;,)]*\s*$")


def kaynak_satiri_mi(satir):
    k = satir.split()
    return 2 <= len(k) <= 16 and bool(_KAYNAK_SATIRI.search(satir)) and bool(_KAYNAK_SONU.search(satir))


def _hm_degis(m, s):
    """h. 505 -> hicrî 505, m. 1058 -> milâdî 1058. İki haneli "h. 10" çoğunlukla hadis numarasıdır ("Lukata h. 10"): yalnız
    parantez içinde ("(h.76)") ya da ardından yıl/sene gelirse hicrî sayılır."""
    hane = len(m.group(2))
    if m.group(1) in "mM":
        return "milâdî " if hane >= 3 else m.group(0)
    if hane >= 3:
        return "hicrî "
    once, sonra = s[:m.start()].rstrip(), s[m.end():m.end() + 25]
    if once.endswith("(") or re.match(r"\d{2}\s*(?:\)|yıl|sene|tarih|\(m\.|/)", sonra):
        return "hicrî "
    return m.group(0)


# "VIII ila IX. yüzyıl", "VI-VII. yüzyıllar": aralığın noktasız ilk Roma rakamı da sıra sayısı
_ROMA_ARALIK = re.compile(r"(?<![\w.'’])([IVXLC]{1,7})(\s*(?:ila|ile|ve|veya|yahut|-|–)\s*)(?=[IVXLC]{1,7}\.)")


def sesli_sayilar(satir):
    """Seslendirme satırında sıra sayılarını, h./m. yıl kısaltmalarını ve 'yy.' kısaltmasını yazıya çevirir."""
    if not satir or not re.search(r"[IVXLCDM\d]", satir):
        return satir
    satir = _ROMA_ARALIK.sub(lambda m: (sira(roma(m.group(1))) + m.group(2)) if roma(m.group(1)) and len(m.group(1)) > 1 or m.group(1) in ("V", "X") and roma(m.group(1)) else m.group(0), satir)
    m = _ROMA_TIRE.match(satir)
    if m and roma(m.group(2)) and len(m.group(2)) >= 2:          # satır başı "III- SPİNOZA'DA …"
        satir = m.group(1) + _bas_harf(sira(roma(m.group(2))), True) + " " + satir[m.end():]
    satir = _BOLUM_ROMA.sub(lambda m: f"{m.group(1)} {sayi(roma(m.group(2)))}" if roma(m.group(2)) else m.group(0), satir)
    s = _ROMA_RX.sub(lambda m: _roma_degis(m, satir), satir)
    s = _RAKAM_RX.sub(lambda m: _rakam_degis(m, s), s)
    s = _HM.sub(lambda m: _hm_degis(m, s), s)
    s = _YY.sub("yüzyıl", s)
    return re.sub(r"[ \t]{2,}", " ", s)
