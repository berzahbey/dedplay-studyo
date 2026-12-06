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
import unicodedata

import requests

from . import db

KAPAK_DIR = os.path.join(db.DATA_DIR, "kapak")
ARA = os.environ.get("KAPAK_ARA", "1") != "0"
T = 12
_UA = {"User-Agent": "DedplayStudyo/1.0 (kişisel sesli kitap arşivi)"}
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
    return re.split(r"\s[:|–—]\s|:\s", t)[0].strip(" -")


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
def resim_uygun(veri):
    """Gerçek bir kapak mı: açılabilen, en az 200 px genişlikte, dik ya da kareye yakın, düz renk olmayan resim
    (Google'ın 'resim yok' yer tutucusu ve boş görseller elenir). Uygunsa JPEG baytları, değilse None."""
    if not veri or len(veri) < 3000:
        return None
    try:
        from PIL import Image, ImageStat
        img = Image.open(io.BytesIO(veri))
        img.load()
        img = img.convert("RGB")
    except Exception:
        return None
    w, h = img.size
    if w < 200 or h < 250 or h < w * 0.9:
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
def google_books(baslik):
    q = f'intitle:"{ana_baslik(baslik)}"'
    try:
        r = requests.get("https://www.googleapis.com/books/v1/volumes", headers=_UA, timeout=T,
                         params={"q": q, "maxResults": 10, "printType": "books"})
        items = r.json().get("items") or [] if r.status_code == 200 else []
    except Exception:
        return None
    for it in items:
        v = it.get("volumeInfo") or {}
        tam = v.get("title", "") + (": " + v["subtitle"] if v.get("subtitle") else "")
        il = v.get("imageLinks") or {}
        url = il.get("extraLarge") or il.get("large") or il.get("medium") or il.get("thumbnail") or il.get("smallThumbnail")
        if not url or not (baslik_tutar(baslik, v.get("title", "")) or baslik_tutar(baslik, tam)):
            continue
        url = url.replace("http://", "https://").replace("&edge=curl", "")
        for u in (re.sub(r"zoom=\d", "zoom=0", url) + "&fife=w1000", url):   # önce büyük boy
            ok = resim_uygun(_indir(u))
            if ok:
                return ok, f"Google Books: {tam}"
    return None


def open_library(baslik):
    try:
        r = requests.get("https://openlibrary.org/search.json", headers=_UA, timeout=T,
                         params={"title": ana_baslik(baslik), "fields": "title,subtitle,cover_i", "limit": 10})
        docs = r.json().get("docs") or [] if r.status_code == 200 else []
    except Exception:
        return None
    for d in docs:
        if not d.get("cover_i") or not baslik_tutar(baslik, d.get("title", "")):
            continue
        ok = resim_uygun(_indir(f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg?default=false"))
        if ok:
            return ok, f"Open Library: {d.get('title')}"
    return None


def internetten(baslik):
    if not ARA or not baslik:
        return None
    for ara in (google_books, open_library):
        sonuc = ara(baslik)
        if sonuc:
            return sonuc
    return None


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


def bul(j, name):
    """Kapak (JPEG baytları, nereden). Önbellekte varsa o."""
    j = dict(j) if j is not None else None
    yol = os.path.join(KAPAK_DIR, f"{j['id']}.jpg") if j else None
    if yol and os.path.exists(yol):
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
        os.makedirs(KAPAK_DIR, exist_ok=True)
        with open(yol + ".tmp", "wb") as f:
            f.write(veri)
        os.replace(yol + ".tmp", yol)
        with open(os.path.join(KAPAK_DIR, f"{j['id']}.txt"), "w") as f:
            f.write(nereden + "\n")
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


def ekle(j, name, m4bler, mp3ler=(), zorla=True):
    """Kapağı bulup verilen M4B ve MP3 dosyalarına gömer. Hata kitabın kaydını durdurmaz. Dönen: nereden ya da None."""
    j = dict(j) if j is not None else None
    m4bler = [p for p in m4bler if zorla or not m4b_kapagi_var(p)]
    if not m4bler and not mp3ler:
        return None
    veri, nereden = bul(j, name)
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
    """/dedplay/M4B'deki kitaplara kapak ekler (eski kitaplar için)."""
    dedplay = dedplay or os.environ.get("DEDPLAY_DIR", "/dedplay")
    md = os.path.join(dedplay, "M4B")
    gruplar = {}
    for p in sorted(glob.glob(os.path.join(glob.escape(md), "*.m4b"))):
        ad = re.sub(r" - \d+$", "", os.path.splitext(os.path.basename(p))[0])
        gruplar.setdefault(ad, []).append(p)
    sayi = 0
    for ad, yollar in gruplar.items():
        j = _is_bul(ad)
        mp3 = sorted(glob.glob(os.path.join(glob.escape(os.path.join(dedplay, "MP3", ad)), "*.mp3")))
        if not zorla and all(m4b_kapagi_var(p) for p in yollar):
            continue
        if j is None:   # Stüdyo'da kaydı olmayan kitap: yalnız adla aranır
            j = {"id": "ad-" + re.sub(r"[^\w-]", "_", ad)[:80], "filename": None, "title": ad, "osm_title": ""}
        nereden = ekle(j, ad, yollar, mp3, zorla=True)
        sayi += 1
        print(f"{ad}: {nereden}", flush=True)
    print(f"KAPAK n={sayi}", flush=True)
    return sayi


if __name__ == "__main__":
    hepsi(zorla="--zorla" in sys.argv)
