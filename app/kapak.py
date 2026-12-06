"""0.5.106: Seslendirilen kitaplara kapak resmi.

Sıra: 1) kitabın kendi EPUB kapağı (dosyada tanımlıysa, kesin o kitap),
      2) kitap adıyla internette arama (Google Books, sonra Open Library) — yalnız başlığı birebir tutan sonuç alınır,
      3) bulunamazsa Stüdyo'nun sade kapak görseli (kitap adı + Osmanlıca adı).
Kapak bir kez bulunur, /studyo-data/kapak/<iş no>.jpg'de saklanır; M4B'ye (covr) ve MP3 parçalarına (APIC) gömülür.

Eski kitaplar için:  docker exec dedplay-studyo python -m app.kapak            (kapağı olmayan M4B'ler)
                     docker exec dedplay-studyo python -m app.kapak --zorla    (hepsini yeniden)
KAPAK_ARA=0 ortam değişkeni internet aramasını kapatır.
"""
import difflib
import glob
import io
import os
import re
import sys
import time
import unicodedata

import requests

from . import db

KAPAK_DIR = os.path.join(db.DATA_DIR, "kapak")
ARA = os.environ.get("KAPAK_ARA", "1") != "0"
T = 12
_UA = {"User-Agent": "DedplayStudyo/1.0 (personal audiobook archive)"}  # başlıklar yalnız latin-1 olabilir
_TR = str.maketrans({"ı": "i", "İ": "i", "I": "i"})


# ---------------------------------------------------------------- başlık eşleştirme
def sade(t):
    """Karşılaştırma biçimi: küçük harf, şapkasız, noktalamasız, alt çizgi = boşluk."""
    t = re.sub(r"['’‘`ʼ]", "", (t or "").translate(_TR).lower().replace("_", " "))
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def ana_baslik(t):
    """'Sözler: Risale-i Nur Külliyatı' → 'Sözler'; dosya adındaki '(Cilt 1)', '[OCR]' gibi ekler atılır."""
    t = re.sub(r"[\[(][^\])]*[\])]", " ", t or "")
    return re.split(r"\s[:|–—&/]\s|:\s", t)[0].strip(" -")   # Kitapyurdu alt başlığı: 'Varlık ve Hiçlik & Fenomenolojik…'


def baslik_tutar(aranan, bulunan):
    """Bulunan sonuç aynı kitap mı? Ana başlıklar birebir ya da çok yakın (≥ %90) olmalı.
    Kısa başlıklarda (tek kelime) yalnız birebir eşitlik kabul edilir."""
    a, b = sade(ana_baslik(aranan)), sade(ana_baslik(bulunan))
    if not a or not b:
        return False
    if a == b or sade(aranan) == sade(bulunan):
        return True
    if len(a) < 8 or len(b) < 8:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.9


# ---------------------------------------------------------------- resim denetimi
def resim_uygun(veri, en_az=200):
    """Gerçek bir kapak mı: açılabilen, en az 200 px genişlikte, dik ya da kareye yakın, düz renk olmayan resim
    (Google'ın 'resim yok' yer tutucusu ve boş görseller elenir). Uygunsa JPEG baytları, değilse None."""
    if not veri or len(veri) < 1000:
        return None
    try:
        from PIL import Image, ImageStat
        img = Image.open(io.BytesIO(veri))
        img.load()
        img = img.convert("RGB")
    except Exception:
        return None
    w, h = img.size
    if w < en_az or h < en_az * 1.2 or h < w * 0.9:
        return None
    if max(ImageStat.Stat(img.convert("L")).stddev) < 12:
        return None
    return jpeg(img)


def jpeg(img_ya_da_bayt, azami=1600):
    from PIL import Image
    img = img_ya_da_bayt
    if isinstance(img, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img)).convert("RGB")
    if max(img.size) > azami:
        img.thumbnail((azami, azami))
    b = io.BytesIO()
    img.convert("RGB").save(b, "JPEG", quality=88, optimize=True)
    return b.getvalue()


def _indir(url):
    try:
        r = requests.get(url, headers=_UA, timeout=T)
        if r.status_code == 200:
            return r.content
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- internet araması
SON_DURUM = []   # son aramanın kısa dökümü (toplu eklemede neden bulunamadığını yazmak için)
_GOOGLE = {"kapali": False, "son": 0.0}   # 429 üst üste gelirse bu süreçte Google atlanır


def google_anahtari():
    """İsteğe bağlı Google Books API anahtarı: GOOGLE_BOOKS_KEY ya da /studyo-data/google_books_anahtar.txt.
    Anahtarsız kullanımda Google sunucu IP'lerine çok az istek hakkı tanır (429)."""
    k = os.environ.get("GOOGLE_BOOKS_KEY", "").strip()
    if not k:
        try:
            k = open(os.path.join(db.DATA_DIR, "google_books_anahtar.txt")).read().strip()
        except Exception:
            k = ""
    return k


def parcala(ad):
    """'100 Soruda Tasavvuf - Abdulbaki Gölpınarlı' → ['100 Soruda Tasavvuf', 'Abdulbaki Gölpınarlı'].
    Yalnız en az bir yanı boşluklu tire ayırır ('Mesnevi-i Nuriye', 'Arabi-tevilat' bölünmez); '(2017)' gibi ekler atılır."""
    ad = re.sub(r"[\[(][^\])]*[\])]", " ", (ad or "").replace("_", " "))
    return [p.strip(" -.,") for p in re.split(r"\s+[-–—]\s*|\s*[-–—]\s+", ad) if len(p.strip(" -.,")) >= 2]


def _soyadlar(t):
    return {w for w in sade(t).split() if len(w) >= 4}


def _yazar_tutar(metin, yazarlar):
    """Yazar adındaki kelimelerden biri (≥ 4 harf) bulunan yazarlardakiyle aynı ya da çok yakın ('Miskevehyn' ~ 'Miskeveyh')."""
    a, b = _soyadlar(metin), _soyadlar(" ".join(yazarlar or ()))
    return any(x == y or (min(len(x), len(y)) >= 6 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.8)
               for x in a for y in b)


def sonuc_tutar(ad, baslik, yazarlar=(), alt_baslik=""):
    """Bulunan kitap (başlık, yazarlar) aranan ad mı? Addaki parçalardan biri başlığı (ya da seri kitaplarında alt başlığı:
    'İmam Gazali Külliyatı - 21' / 'Ahiret Aleminin Sırları') tutmalı; geri kalan parçalar yazar adı sayılır. Kısa başlıkta
    (< 12 harf, ör. 'Ahlak', 'Aristoteles') yazar da tutmalı (adda yazar varsa). Tiresiz 'Yazar Kitap' adında, ad bulunan
    başlıkla bitip baştaki kısım yazarı tutuyorsa da kabul."""
    parcalar = parcala(ad) or [ad]
    for bas in [b for b in (baslik, alt_baslik) if b]:
        for i, p in enumerate(parcalar):
            if not baslik_tutar(p, bas):
                continue
            diger = " ".join(parcalar[:i] + parcalar[i + 1:])
            if len(sade(ana_baslik(p))) >= 12 or not diger:
                return True
            if yazarlar and _yazar_tutar(diger, yazarlar):
                return True
        if len(parcalar) == 1 and yazarlar:                 # 'Abdulkadir Geylani Futuhul Gayb'
            a, b = sade(ana_baslik(ad)), sade(ana_baslik(bas))
            if len(b) >= 6 and a.endswith(" " + b) and _yazar_tutar(a[:-len(b)], yazarlar):
                return True
    return False


def _sorgu(ad):
    return " ".join(parcala(ad)) or ad


def google_books(ad, bekle=time.sleep):
    if _GOOGLE["kapali"]:
        SON_DURUM.append("Google 429 (bu turda atlandı)")
        return None
    params = {"q": _sorgu(ad), "maxResults": 20, "printType": "books"}
    if google_anahtari():
        params["key"] = google_anahtari()
    try:
        for deneme in range(3):
            gecen = time.time() - _GOOGLE["son"]
            if gecen < 1.5:
                bekle(1.5 - gecen)          # art arda istek atmayalım
            _GOOGLE["son"] = time.time()
            r = requests.get("https://www.googleapis.com/books/v1/volumes", headers=_UA, timeout=T, params=params)
            if r.status_code != 429:
                break
            bekle(10 * (deneme + 1))
        if r.status_code == 429:
            _GOOGLE["kapali"] = True
        if r.status_code != 200:
            SON_DURUM.append(f"Google {r.status_code}" + ("" if params.get("key") else " (anahtarsız)"))
            return None
        items = r.json().get("items") or []
    except Exception as e:
        SON_DURUM.append(f"Google bağlantı yok ({type(e).__name__})")
        return None
    resimli, tutan, kucukler = 0, 0, []
    for it in items:
        v = it.get("volumeInfo") or {}
        tam = v.get("title", "") + (": " + v["subtitle"] if v.get("subtitle") else "")
        il = v.get("imageLinks") or {}
        url = il.get("extraLarge") or il.get("large") or il.get("medium") or il.get("thumbnail") or il.get("smallThumbnail")
        if not (sonuc_tutar(ad, v.get("title", ""), v.get("authors") or (), v.get("subtitle") or "")
                or sonuc_tutar(ad, tam, v.get("authors") or ())):
            continue
        tutan += 1
        if not url:
            continue
        resimli += 1
        url = url.replace("http://", "https://").replace("&edge=curl", "")
        # Büyük boy: yayıncı kapağı ya da zoom=0. Kapağı olmayan kitapta Google 1000×160 'resim yok' bandı verir (elenir).
        buyuk = [re.sub(r"zoom=\d", "zoom=0", url) + "&fife=w1000"]
        if it.get("id"):
            buyuk.insert(0, f"https://books.google.com/books/publisher/content/images/frontcover/{it['id']}?fife=w800-h1200")
        for u in buyuk:
            ok = resim_uygun(_indir(u))
            if ok:
                return ok, f"Google Books: {tam}"
        kucuk = _indir(url)            # çoğu Türkçe kitapta yalnız 128 px küçük kapak var
        if resim_uygun(kucuk, en_az=100):
            kucukler.append((len(kucuk), kucuk, tam))
    if kucukler:
        _, veri, tam = max(kucukler, key=lambda x: x[0])
        return jpeg(veri), f"Google Books (küçük): {tam}"
    SON_DURUM.append(f"Google {len(items)} sonuç/{tutan} tutan/{resimli} resimli, kapak yok")
    return None


def open_library(ad):
    pr = parcala(ad)
    try:
        r = requests.get("https://openlibrary.org/search.json", headers=_UA, timeout=T,
                         params={"q": _sorgu(ad), "fields": "title,subtitle,author_name,cover_i", "limit": 20})
        if r.status_code != 200:
            SON_DURUM.append(f"OpenLibrary {r.status_code}")
            return None
        docs = r.json().get("docs") or []
    except Exception as e:
        SON_DURUM.append(f"OpenLibrary bağlantı yok ({type(e).__name__})")
        return None
    for d in docs:
        if not d.get("cover_i") or not sonuc_tutar(ad, d.get("title", ""), d.get("author_name") or ()):
            continue
        ok = resim_uygun(_indir(f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg?default=false"))
        if ok:
            return ok, f"Open Library: {d.get('title')}"
    SON_DURUM.append(f"OpenLibrary {len(docs)} sonuç, tutan yok" if pr else "")
    return None


KY = "https://www.kitapyurdu.com"
_KY_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9"}
_KY = {"son": 0.0}


def _ky_get(url, **kw):
    gecen = time.time() - _KY["son"]
    if gecen < 1.2:
        time.sleep(1.2 - gecen)
    _KY["son"] = time.time()
    return requests.get(url, headers=_KY_UA, timeout=T, **kw)


def _ky_buyut(url):
    """img.kitapyurdu.com/v1/getImage/fn:…/wi:220/wh:true → wi:800 (büyük boy)."""
    url = ("https:" + url) if url.startswith("//") else url
    return re.sub(r"/wi:\d+", "/wi:800", url) if "/wi:" in url else url


def ky_adaylar(html):
    """Kitapyurdu arama sayfasındaki kitaplar: [(başlık, yazar, sayfa adresi, kapak adresi)]. Sınıf adlarına sıkı
    bağlanmaz: /kitap/…html bağlantısı olan her ürün kutusu, içindeki resim ve 'name'/'author' sınıflı yazılar."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    sonuc, goruldu = [], set()
    for a in soup.select('a[href*="/kitap/"]'):
        href = a.get("href", "").split("?")[0]
        if not href.endswith(".html") or href in goruldu:
            continue
        kutu = a
        for _ in range(6):                      # ürün kutusu: içinde resim ve yazı olan en yakın üst öğe
            if kutu.parent is None:
                break
            kutu = kutu.parent
            if kutu.find("img") and len(kutu.get_text(" ", strip=True)) > 3:
                break
        img = kutu.find("img")
        kapak = img and (img.get("data-src") or img.get("data-original") or img.get("src") or "")
        if kapak and "kitapyurdu" not in kapak and not kapak.startswith("/"):
            kapak = None
        ad_el = kutu.select_one('[class*="name"]') or a
        baslik = ad_el.get_text(" ", strip=True) or (img.get("alt") if img else "") or a.get("title") or ""
        yazar_el = kutu.select_one('[class*="author"]')
        yazar = yazar_el.get_text(" ", strip=True) if yazar_el else ""
        if baslik:
            goruldu.add(href)
            sonuc.append((baslik, yazar, href if href.startswith("http") else KY + href, kapak))
    return sonuc


def ky_sayfa_kapagi(adres):
    try:
        r = _ky_get(adres)
        m = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', r.text) or \
            re.search(r'content="([^"]+)"[^>]+property="og:image"', r.text)
        return _ky_buyut(m.group(1)) if m else None
    except Exception:
        return None


def kitapyurdu(ad, dokum=None):
    try:
        r = _ky_get(f"{KY}/index.php", params={"route": "product/search", "filter_name": _sorgu(ad)})
        if r.status_code != 200:
            SON_DURUM.append(f"Kitapyurdu {r.status_code}")
            return None
        adaylar = ky_adaylar(r.text)
    except Exception as e:
        SON_DURUM.append(f"Kitapyurdu bağlantı yok ({type(e).__name__})")
        return None
    if not adaylar:     # arama sorgusunda yazar adı fazla gelebilir: yalnız kitap adıyla bir kez daha
        parca = parcala(ad)
        if len(parca) > 1:
            try:
                r = _ky_get(f"{KY}/index.php", params={"route": "product/search", "filter_name": parca[0]})
                adaylar = ky_adaylar(r.text) if r.status_code == 200 else []
            except Exception:
                adaylar = []
    tutan = 0
    for baslik, yazar, adres, kapak in adaylar:
        tut = sonuc_tutar(ad, baslik, [yazar] if yazar else ())
        if dokum is not None:
            dokum.append(("Kitapyurdu", baslik, yazar, tut, kapak or adres))
        if not tut:
            continue
        tutan += 1
        if kapak:
            ok = resim_uygun(_indir(_ky_buyut(kapak)), en_az=150)
            if ok:
                return ok, f"Kitapyurdu: {baslik}"
        u = ky_sayfa_kapagi(adres)            # aramada resim yoksa kitabın kendi sayfasından
        ok = resim_uygun(_indir(u), en_az=150) if u else None
        if ok:
            return ok, f"Kitapyurdu: {baslik}"
    SON_DURUM.append(f"Kitapyurdu {len(adaylar)} sonuç/{tutan} tutan, kapak yok")
    return None


def kucuk_mu(nereden):
    return "(küçük)" in (nereden or "")


def internetten(baslik):
    """Sıra: Google büyük kapak → Kitapyurdu → Google küçük kapak (128 px) → Open Library.
    (Apple Books 0.5.113'te çıkarıldı: Türkiye mağazasında e-kitap yok, istek 403/429 döndürüyor.)"""
    del SON_DURUM[:]
    if not ARA or not baslik:
        SON_DURUM.append("arama kapalı")
        return None
    g = google_books(baslik)
    if g and not kucuk_mu(g[1]):
        return g
    k = kitapyurdu(baslik)
    if k:
        return k
    if g:
        return g
    return open_library(baslik)


# ---------------------------------------------------------------- kitabın kendi kapağı / üretilen kapak
def kendi_kapagi(kaynak):
    """EPUB'da tanımlı kapak resmi (yalnız açıkça kapak olarak işaretlenmiş ya da adı cover/kapak olan resim)."""
    if not kaynak or not kaynak.lower().endswith(".epub") or not os.path.exists(kaynak):
        return None
    try:
        import ebooklib
        from ebooklib import epub
        book = epub.read_epub(kaynak, {"ignore_ncx": True})
        kid = None
        for _, oz in book.get_metadata("OPF", "cover") or []:
            kid = (oz or {}).get("content") or kid
        aday = []
        for it in book.get_items():
            if not (getattr(it, "media_type", "") or "").startswith("image/"):
                continue
            if it.get_type() == ebooklib.ITEM_COVER or it.get_id() == kid:
                return resim_uygun(it.get_content())
            if re.search(r"cover|kapak", (it.get_id() or "") + " " + (it.get_name() or ""), re.I):
                aday.append(it)
        return resim_uygun(aday[0].get_content()) if aday else None
    except Exception:
        return None


def uretilen(baslik, osm_baslik=""):
    from kutuphane import kapak as K
    alt = osm_baslik if osm_baslik and sade(osm_baslik) != sade(baslik) else ""
    try:
        return jpeg(K.uret(baslik, "", alt=alt))
    except Exception:   # Arap harfli yazı basılamazsa (yazı tipi/raqm yok) yalnız Türkçe adla
        return jpeg(K.uret(baslik, ""))


def _kaydet(j, veri, nereden):
    yol = os.path.join(KAPAK_DIR, f"{j['id']}.jpg")
    os.makedirs(KAPAK_DIR, exist_ok=True)
    with open(yol + ".tmp", "wb") as f:
        f.write(veri)
    os.replace(yol + ".tmp", yol)
    with open(os.path.join(KAPAK_DIR, f"{j['id']}.txt"), "w") as f:
        f.write(nereden + "\n")


def onbellek_nereden(j):
    try:
        return open(os.path.join(KAPAK_DIR, f"{j['id']}.txt")).read().strip()
    except Exception:
        return ""


def bul(j, name, yeniden_ara=False):
    """Kapak (JPEG baytları, nereden). Önbellekte varsa o; yeniden_ara ile önbellekteki üretilen kapak yerine
    internette yeniden aranır (bulunamazsa üretilen kalır)."""
    j = dict(j) if j is not None else None
    yol = os.path.join(KAPAK_DIR, f"{j['id']}.jpg") if j else None
    if yol and os.path.exists(yol) and not (yeniden_ara and onbellek_nereden(j) == "üretilen kapak"):
        return open(yol, "rb").read(), "önbellek"
    kaynak = db.source_path(j["id"], j["filename"]) if j and j.get("filename") else None
    veri, nereden = kendi_kapagi(kaynak), "kitabın kendi kapağı"
    if not veri:
        aranan = [name] + ([j["title"]] if j and j.get("title") and sade(j["title"]) != sade(name) else [])
        for a in aranan:
            sonuc = internetten(a)
            if sonuc:
                veri, nereden = sonuc
                break
    if not veri:
        veri, nereden = uretilen(name, (j or {}).get("osm_title") or ""), "üretilen kapak"
    if yol:
        _kaydet(j, veri, nereden)
    return veri, nereden


# ---------------------------------------------------------------- gömme
def m4b_kapagi_var(yol):
    try:
        from mutagen.mp4 import MP4
        return bool((MP4(yol).tags or {}).get("covr"))
    except Exception:
        return False


def m4b_gom(yol, veri):
    from mutagen.mp4 import MP4, MP4Cover
    m = MP4(yol)
    if m.tags is None:
        m.add_tags()
    m.tags["covr"] = [MP4Cover(veri, imageformat=MP4Cover.FORMAT_JPEG)]
    m.save()


def mp3_gom(yol, veri):
    from mutagen.id3 import APIC, ID3, ID3NoHeaderError
    try:
        t = ID3(yol)
    except ID3NoHeaderError:
        t = ID3()
    t.delall("APIC")
    t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Kapak", data=veri))
    t.save(yol)


def ekle(j, name, m4bler, mp3ler=(), zorla=True, yeniden_ara=False):
    """Kapağı bulup verilen M4B ve MP3 dosyalarına gömer. Hata kitabın kaydını durdurmaz. Dönen: nereden ya da None."""
    j = dict(j) if j is not None else None
    m4bler = [p for p in m4bler if zorla or not m4b_kapagi_var(p)]
    if not m4bler and not mp3ler:
        return None
    veri, nereden = bul(j, name, yeniden_ara)
    for p in m4bler:
        try:
            m4b_gom(p, veri)
        except Exception as e:
            print(f"kapak: M4B'ye gömülemedi {p}: {e}", flush=True)
    for p in mp3ler:
        try:
            mp3_gom(p, veri)
        except Exception:
            pass
    return nereden


def _is_bul(ad):
    with db.conn() as c:
        r = c.execute("SELECT * FROM jobs WHERE replace(coalesce(book_name, title), '/', '-')=? ORDER BY id DESC LIMIT 1",
                      (ad,)).fetchone()
    return dict(r) if r else None


def hepsi(zorla=False, dedplay=None):
    """/dedplay/M4B'deki kitaplara kapak ekler (eski kitaplar için). Kapağı olan kitap atlanır; ama kapağı üretilen kapaksa
    internette yeniden aranır, bulunursa değiştirilir. zorla: hepsine baştan (önbellekteki bulunmuş kapaklar korunur)."""
    dedplay = dedplay or os.environ.get("DEDPLAY_DIR", "/dedplay")
    md = os.path.join(dedplay, "M4B")
    gruplar = {}
    for p in sorted(glob.glob(os.path.join(glob.escape(md), "*.m4b"))):
        ad = re.sub(r" - \d+$", "", os.path.splitext(os.path.basename(p))[0])
        gruplar.setdefault(ad, []).append(p)
    sayi, bulunan, bozuk = 0, 0, []
    for ad, yollar in gruplar.items():
        j = _is_bul(ad) or {"id": "ad-" + re.sub(r"[^\w-]", "_", ad)[:80], "filename": None, "title": ad, "osm_title": ""}
        mp3 = sorted(glob.glob(os.path.join(glob.escape(os.path.join(dedplay, "MP3", ad)), "*.mp3")))
        once = onbellek_nereden(j)
        hepsi_kapakli = all(m4b_kapagi_var(p) for p in yollar)
        if hepsi_kapakli and not zorla and once != "üretilen kapak" and not kucuk_mu(once):
            continue
        if once == "üretilen kapak" or kucuk_mu(once):   # bulunamamış ya da küçük: internette yeniden ara
            sonuc = internetten(ad) or (j.get("title") and sade(j["title"]) != sade(ad) and internetten(j["title"]))
            if sonuc and kucuk_mu(once) and kucuk_mu(sonuc[1]):
                sonuc = None                      # daha iyisi yok, olduğu gibi kalsın
            if sonuc:
                _kaydet(j, *sonuc)
            elif hepsi_kapakli and not zorla:
                print(f"{ad}: {once} kaldı ({'; '.join(x for x in SON_DURUM if x)})", flush=True)
                continue
        nereden = ekle(j, ad, yollar, mp3, zorla=True)
        if nereden == "önbellek":
            nereden = onbellek_nereden(j) or nereden
        for p in yollar:
            if not m4b_kapagi_var(p):
                bozuk.append(p)
        sayi += 1
        bulunan += nereden not in ("üretilen kapak",)
        ek = f" ({'; '.join(x for x in SON_DURUM if x)})" if nereden == "üretilen kapak" and SON_DURUM else ""
        print(f"{ad}: {nereden}{ek}", flush=True)
    for p in bozuk:
        print(f"BOZUK M4B (kapak gömülemedi, dosya okunamıyor): {p}", flush=True)
    print(f"KAPAK n={sayi} internetten/kendi={bulunan} bozuk={len(bozuk)}", flush=True)
    return sayi


def dene(ad):
    """Tek kitap için tüm kaynakların ne bulduğunu yazar (kaydetmez):  python -m app.kapak --dene "Kitap - Yazar" """
    dokum = []
    print("sorgu:", _sorgu(ad))
    for ara in (google_books, lambda a: kitapyurdu(a, dokum), open_library):
        del SON_DURUM[:]
        sonuc = ara(ad)
        print(" ", sonuc[1] if sonuc else "yok", "|", "; ".join(SON_DURUM))
    for kaynak, baslik, yazar, tut, yer in dokum[:10]:
        print(f"    {kaynak}: {'TUTAR ' if tut else 'tutmaz'} {baslik!r} / {yazar!r} {yer}")


if __name__ == "__main__":
    if "--dene" in sys.argv:
        dene(sys.argv[sys.argv.index("--dene") + 1])
    else:
        hepsi(zorla="--zorla" in sys.argv)
