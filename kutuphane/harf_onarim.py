"""0.5.103 (30 Kasım 2026, yapay zekâ denetimi incelemesi): kitabın bütününde kaybolmuş Türkçe harfler ve satır başı I/l karışması.

1) Harf kaybı: bazı kitaplar baştan sona Türkçe harfsiz gelmiş (Şâtibî, el-Muvâfakât: hiç "ı" yok, "ş"nin yarısı yok — "olmaktadir",
   "Dolayisiyla", "onlarin"; 61 bin geçiş). Yapay zekâ kelime denetimi bunları sormuyordu (kitapta 3'ten çok geçen kelime sorulmaz),
   içe almadaki harf onarımı da kitap ölçüsü eşiğin altında kaldığı için çalışmamıştı. Burada kayıp harf kitabın harf oranından
   bulunur (ı/(ı+i) gibi oran, 90 kitabın ortancasının %60'ının altındaysa o harf kayıp) ve her kelime öteki Türkçe kitaplarda
   aynı iskeletle (yalnız kayıp harfler katlanmış) en çok geçen yazımına çevrilir: o yazım en az 3 kez ve iskeletin geçişlerinin en
   az %80'i olmalı. Doğrulama: normal bir kitabın ı ş ç ğ harfleri silinip geri getirildi: değişenlerin %99'u doğru, %87'si geri geldi.
2) Satır başı l: OCR'ın büyük I/İ'yi küçük l okuduğu kelime ("lbni" 1.065, "lmam" 141, "lsmaili" 116 kez): Türkçede l + ünsüzle
   başlayan kelime yok; "i" ile başlayan hâli öteki kitaplarda en az 3 kez geçiyorsa "İ" yazılır.
Öteki kitapların kelime sayımı bir kez çıkarılıp bellekte tutulur (6 saatte bir yenilenir)."""
import collections
import os
import re
import time

from . import kitap as K

KELIME = re.compile(r"(?<![{\w'’])[^\W\d_]+(?:['’][^\W\d_]+)?")   # dipnot işareti {{n0005}} içi değil
CIFT = {"ı": "i", "ş": "s", "ç": "c", "ğ": "g", "ö": "o", "ü": "u"}
# 90 Türkçe kitabın harf oranı ortancası (harf / (harf + işaretsiz eşi)); %60'ının altı "kayıp"
ORTANCA = {"ı": 0.299, "ş": 0.332, "ç": 0.457, "ğ": 0.478, "ö": 0.26, "ü": 0.347}
KAYIP_ORAN = 0.6
EN_AZ, PAY = 3, 0.8
L_BAS = re.compile(r"(?<![^\W\d_'’])l([bcçdfgğhjkmnprsştvyz][a-zçğıöşüâîû]+)")

_genel = {"zaman": 0, "say": None}


def _kucuk(w):
    return w.replace("I", "ı").replace("İ", "i").lower()


def _katla(w, kayip):
    return "".join(CIFT[c] if c in kayip else c for c in _kucuk(w))


def _metinler(kit):
    for b in kit["bloklar"]:
        if not b.get("silindi") and b["metin"].get("tr"):
            yield b["metin"]["tr"]


def kitap_sayimi(kit):
    """Küçük harfli kelime sayımı; büyük harfle başlayan geçişler ayrıca "^" önekiyle sayılır (özel ad mı, cümle içinde küçük mü)."""
    say = collections.Counter()
    for t in _metinler(kit):
        for w in KELIME.findall(t):
            k = _kucuk(w)
            say[k] += 1
            if w[0].isupper():
                say["^" + k] += 1
    return say


def genel_sayim(yenile=False):
    """Kütüphanedeki bütün Türkçe kitapların kelime sayımı (küçük harf)."""
    if _genel["say"] is not None and not yenile and time.time() - _genel["zaman"] < 6 * 3600:
        return _genel["say"]
    from . import depo
    say = collections.Counter()
    for kid in sorted(os.listdir(depo.KITAPLAR)) if os.path.isdir(depo.KITAPLAR) else []:
        try:
            kit = K.yukle(depo.kitap_yolu(kid))
        except Exception:
            continue
        if kit.get("kunye", {}).get("asil_dil") == "tr":
            say.update(kitap_sayimi(kit))
    _genel.update(zaman=time.time(), say=say)
    return say


def kayip_harfler(metin):
    t = metin.lower()
    kayip = set()
    for h, es in CIFT.items():
        a, b = t.count(h), t.count(es)
        if a + b >= 2000 and a / (a + b) < KAYIP_ORAN * ORTANCA[h]:
            kayip.add(h)
    return kayip


class Onarici:
    def __init__(self, kit, genel=None):
        genel = genel_sayim() if genel is None else genel
        kendi = kitap_sayimi(kit)
        self.oteki = genel.copy()
        self.oteki.subtract(kendi)              # kitabın kendi (bozuk) yazımı oylamaya girmez
        self.kayip = kayip_harfler(" ".join(_metinler(kit)))
        self.iskelet = collections.defaultdict(collections.Counter)
        if self.kayip:
            for w, n in self.oteki.items():
                if n > 0 and not w.startswith("^"):
                    self.iskelet[_katla(w, self.kayip)][w] += n

    def _kelime(self, w):
        if not self.kayip or len(w) < 3:     # iki harfli kelimede belirsizlik çok (su/şu, adi/adı)
            return w
        c = self.iskelet.get(_katla(w, self.kayip))
        if not c:
            return w
        en, n = c.most_common(1)[0]
        if n < EN_AZ or n < PAY * sum(c.values()) or en == _kucuk(w):
            return w
        if w.isupper() and len(w) > 1:
            return en.replace("i", "İ").upper()
        if w[0].isupper():
            return ("İ" if en[0] == "i" else en[0].upper()) + en[1:]
        return en

    def _l_bas(self, m):
        k = "i" + m.group(1)
        n = self.oteki.get(k, 0)
        if n < EN_AZ:
            return m.group(0)
        once = m.string[max(0, m.start() - 3):m.start()]
        cumle_basi = m.start() == 0 or bool(re.search(r"[.!?:;\"“«(]\s*$", once))
        # cümle başı ya da öteki kitaplarda çoğunlukla büyük harfle yazılan (İbni, İmam, İsmaili): İ; cümle içi (idim): i
        return ("İ" if cumle_basi or self.oteki.get("^" + k, 0) >= 0.5 * n else "i") + m.group(1)

    def metin(self, t):
        y = L_BAS.sub(self._l_bas, t)
        if self.kayip:
            y = KELIME.sub(lambda m: self._kelime(m.group(0)), y)
        return y
