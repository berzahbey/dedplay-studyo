"""Dedplay Kütüphane: kitap arama, ekleme, EPUB üretme (ve ileride okuma/düzeltme)."""
import os
import re
from urllib.parse import quote

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel

from fastapi import File, UploadFile

from . import arsiv, cikti, raf, depo, epub, epubcheck, katalog, kaynak, osmanlica, yz
from . import kitap as K

KAYNAK = os.environ.get("KAYNAK_DIR", "/kaynak")
UZANTILAR = (".pdf", ".epub", ".docx", ".txt")

SURUM = "0.5.110"
STATIK = os.path.join(os.path.dirname(__file__), "static")
HOST = "http://host.docker.internal"
SERVISLER = {
    "Seslendirme (Kitap Okuma)": os.environ.get("OKUMA_URL", f"{HOST}:8020") + "/status",
    "Osmanlıca": os.environ.get("OSMANLICA_URL", f"{HOST}:8089") + "/",
}

app = FastAPI(title="Dedplay Stüdyo", version=SURUM)


@app.on_event("startup")
def _basla():
    os.makedirs(depo.KITAPLAR, exist_ok=True)
    depo.baslat()


@app.get("/", response_class=HTMLResponse)
def ana():
    return open(os.path.join(STATIK, "index.html"), encoding="utf-8").read()


@app.get("/api/durum")
def durum():
    s = {}
    for ad, url in SERVISLER.items():
        try:
            s[ad] = requests.get(url, timeout=3).status_code < 500
        except Exception:
            s[ad] = False
    kat = os.path.join(depo.VERI, "openiti", "katalog.csv")
    return {"surum": SURUM, "epubcheck": epubcheck.var_mi(), "servisler": s, "cikti": os.path.isdir(cikti.CIKTI),
            "katalog": os.path.exists(kat), "katalog_tarih": int(os.path.getmtime(kat)) if os.path.exists(kat) else None}


# ---------------- OpenITI katalogu ----------------
@app.get("/api/katalog/ara")
def katalog_ara(q: str, azami: int = 50):
    try:
        sonuc = katalog.ara(depo.VERI, q, min(max(azami, 1), 200))
    except Exception as e:
        raise HTTPException(503, f"Katalog yüklenemedi: {e}")
    ekli = {k["kimlik"] for k in depo.liste()}
    for s in sonuc:
        s["ekli"] = s["versionUri"] in ekli
    return sonuc


@app.post("/api/katalog/yenile")
def katalog_yenile():
    try:
        katalog.indir(depo.VERI)
        return {"ok": True, "eser": len(katalog.yukle(depo.VERI, indirmeye_izin=False))}
    except Exception as e:
        raise HTTPException(503, f"Katalog indirilemedi: {e}")


class OpenitiEkle(BaseModel):
    version_uri: str


@app.post("/api/kitaplar/openiti")
def openiti_ekle(g: OpenitiEkle):
    satir = katalog.bul(depo.VERI, g.version_uri)
    if not satir:
        raise HTTPException(404, "Katalogda böyle bir eser yok")
    kid = g.version_uri
    depo.klasor(kid)  # kimlik denetimi
    import time
    ilk = depo.durum_oku(kid)
    depo.is_ekle("openiti", kid, g.version_uri, tur="openiti", kaynak_kimlik=g.version_uri,
                 baslik=ilk.get("baslik") or satir["title_ar"].split("::")[0].strip(),
                 baslik_asil=satir["title_ar"].split("::")[0].strip(),
                 yazar=ilk.get("yazar") or satir["author_ar"].split("::")[0].strip(),
                 eklendi=ilk.get("eklendi") or int(time.time()), kutuphanede=None)   # 0.5.67: yeniden verilen kitap listeye döner
    return {"ok": True, "kimlik": kid}


# ---------------- Elindeki kitaplar: sunucu arşivi ve yükleme ----------------
def _guvenli(yol):
    tam = os.path.realpath(os.path.join(KAYNAK, (yol or "").lstrip("/")))
    if tam != os.path.realpath(KAYNAK) and not tam.startswith(os.path.realpath(KAYNAK) + os.sep):
        raise HTTPException(400, "Geçersiz yol")
    return tam


@app.get("/api/kaynak")
def kaynak_gez(yol: str = ""):
    tam = _guvenli(yol)
    if not os.path.isdir(tam):
        raise HTTPException(404, "Klasör bulunamadı (arşiv bağlı mı?)")
    klasor, dosya = [], []
    for ad in sorted(os.listdir(tam), key=lambda x: x.lower()):
        if ad.startswith("."):
            continue
        p = os.path.join(tam, ad)
        if os.path.isdir(p):
            klasor.append(ad)
        elif ad.lower().endswith(UZANTILAR):
            dosya.append({"ad": ad, "boyut": os.path.getsize(p)})
    ekli = {k["kimlik"]: bool(k.get("kutuphanede")) for k in depo.liste()}
    dizin = arsiv.cikti_dizini() if dosya else []
    for f in dosya:
        kid = kaynak.kimlik_uret(os.path.join(tam, f["ad"]))
        f["ekli"] = kid in ekli
        f["kutuphanede"] = ekli.get(kid, False)   # 0.5.67
        f["arsivde"] = not f["ekli"] and arsiv.bul(f["ad"], dizin) is not None   # 0.5.66: daha önce işlenmiş
    return {"yol": os.path.relpath(tam, KAYNAK) if tam != os.path.realpath(KAYNAK) else "", "klasor": klasor, "dosya": dosya}


def _ayni_adli_kitap(gorunen_ad):
    """0.5.26: dosya adı (uzantısız) listedeki bir kitabın kaynak dosyasının adıyla birebir aynıysa o kitabın kimliği:
    kitap nereden verilirse verilsin aynı kayıt, aynı Stüdyo işi, biçimler üzerine yazılır."""
    try:
        from .katalog import sade
    except ImportError:
        from kutuphane.katalog import sade
    hedef = sade(os.path.splitext(os.path.basename(gorunen_ad))[0])
    for k in depo.liste():
        yol = depo.durum_oku(k["kimlik"]).get("kaynak_kimlik") or ""
        if os.path.isabs(yol) and sade(os.path.splitext(os.path.basename(yol))[0]) == hedef:
            return k["kimlik"]
    return None


def _dosya_isi(yol, gorunen_ad):
    import time
    kid = kaynak.kimlik_uret(yol)
    if not depo.durum_oku(kid):  # 0.5.26: aynı adlı kitap başka yerden verildiyse o kitap güncellenir
        kid = _ayni_adli_kitap(gorunen_ad) or kid
    ilk = depo.durum_oku(kid)
    baslik, yazar = kaynak._dosya_adindan(gorunen_ad)
    depo.is_ekle("dosya", kid, yol, tur="dosya", kaynak_kimlik=yol, baslik=ilk.get("baslik") or baslik,
                 baslik_asil=ilk.get("baslik_asil") or baslik, yazar=ilk.get("yazar") or yazar,
                 eklendi=ilk.get("eklendi") or int(time.time()), kutuphanede=None)   # 0.5.67: yeniden verilen kitap listeye döner
    return {"ok": True, "kimlik": kid}


@app.get("/api/arsiv-kontrol")
def arsiv_kontrol(ad: str, yol: str = ""):
    """0.5.66: kitap verilmeden önce sorulur: kitap Stüdyo'da var mı, ya da daha önce işlenip kaldırıldı mı?
    yol: arşivde (/kaynak) göreli yol; boşsa yüklenen dosya ya da yapıştırılan metin."""
    ad = os.path.basename(ad or "")
    if not ad:
        raise HTTPException(400, "Dosya adı gerekli")
    tam = _guvenli(yol) if yol else os.path.join(depo.VERI, "yuklenen", ad)
    kid = kaynak.kimlik_uret(tam)
    if not depo.durum_oku(kid):
        kid = _ayni_adli_kitap(ad)
    if kid:
        d = depo.durum_oku(kid)
        b = d.get("baslik") or os.path.splitext(ad)[0]
        yer = "Kütüphane'de zaten var" if d.get("kutuphanede") else f"Stüdyo'da zaten var (aşama: {d.get('asama') or '?'})"
        return {"var": True, "nerede": "kutuphane" if d.get("kutuphanede") else "studyo", "kimlik": kid,
                "mesaj": f"“{b}” {yer}.\n"
                         "Yeniden verilirse aynı kitap baştan işlenir. Yeniden işlensin mi?"}
    iz = arsiv.bul(ad)
    if iz:
        return {"var": True, "nerede": "arsiv", **iz, "mesaj": arsiv.mesaj(ad, iz)}
    return {"var": False}


class SunucuDosyasi(BaseModel):
    yol: str


@app.post("/api/kitaplar/sunucudan")
def sunucudan_ekle(g: SunucuDosyasi):
    tam = _guvenli(g.yol)
    if not os.path.isfile(tam) or not tam.lower().endswith(UZANTILAR):
        raise HTTPException(400, "Sadece PDF, EPUB, DOCX ve TXT dosyaları eklenebilir")
    return _dosya_isi(tam, os.path.basename(tam))


class MetinIstegi(BaseModel):
    baslik: str
    metin: str


@app.post("/api/kitaplar/metin")
def metin_ekle(g: MetinIstegi):
    """Yapıştırılan metin: TXT dosyası olarak kaydedilir, yüklenen kitap gibi işlenir (temizlik, okuma ekranı)."""
    baslik = re.sub(r"[\\/:*?\"<>|]+", " ", (g.baslik or "").strip())[:120].strip() or "Metin"
    if len(g.metin.strip()) < 20:
        raise HTTPException(400, "Metin çok kısa")
    klasor = os.path.join(depo.VERI, "yuklenen")
    os.makedirs(klasor, exist_ok=True)
    hedef = os.path.join(klasor, baslik + ".txt")
    with open(hedef, "w", encoding="utf-8") as f:
        f.write(g.metin)
    return _dosya_isi(hedef, baslik + ".txt")


@app.post("/api/kitaplar/yukle")
def yukle(dosya: UploadFile = File(...)):
    ad = os.path.basename(dosya.filename or "kitap")
    if not ad.lower().endswith(UZANTILAR):
        raise HTTPException(400, "Sadece PDF, EPUB, DOCX ve TXT dosyaları yüklenebilir")
    klasor = os.path.join(depo.VERI, "yuklenen")
    os.makedirs(klasor, exist_ok=True)
    hedef = os.path.join(klasor, ad)
    with open(hedef + ".tmp", "wb") as f:
        while True:
            parca = dosya.file.read(1024 * 1024)
            if not parca:
                break
            f.write(parca)
    os.replace(hedef + ".tmp", hedef)
    return _dosya_isi(hedef, ad)


@app.post("/api/kitaplar/{kid}/osmanlica")
def osmanlicayi_yenile(kid: str):
    kit = _kitap(kid)
    if not any(b["metin"].get("tr") for b in kit["bloklar"]):
        raise HTTPException(400, "Bu kitapta henüz Türkçe metin yok")
    depo.is_ekle("osmanlica", kid, tur="epub")
    return {"ok": True}


# ---------------- Kitaplar ----------------
@app.get("/api/rapor")
def toplu_rapor(uzun: int = 0):
    """0.5.23: bütün kitapların raporlarının özeti (düz metin; tarayıcıda açılıp kaydedilebilir)."""
    from . import rapor
    return Response(rapor.toplu(kisa=not uzun), media_type="text/plain; charset=utf-8")


@app.get("/api/kitaplar/{kid}/rapor")
def kitap_raporu(kid: str):
    yol = os.path.join(depo.klasor(kid), "rapor.txt")
    if not os.path.exists(yol):
        raise HTTPException(404, "Bu kitabın raporu yok (0.5.23'ten önce işlenmiş; yeniden yüklenince oluşur)")
    return Response(open(yol, encoding="utf-8").read(), media_type="text/plain; charset=utf-8")


@app.get("/api/kitaplar")
def kitaplar():
    return depo.liste()


def _kitap(kid):
    try:
        yol = depo.kitap_yolu(kid)
    except ValueError:
        raise HTTPException(400, "Geçersiz kitap kimliği")
    if not os.path.exists(yol):
        raise HTTPException(404, "Kitap henüz hazır değil")
    return K.yukle(yol)


@app.get("/api/kitaplar/{kid}")
def kitap_ayrinti(kid: str):
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else None
    if not d:
        raise HTTPException(404, "Böyle bir kitap yok")
    out = {"kimlik": kid, "durum": d}
    if os.path.exists(depo.kitap_yolu(kid)):
        kit = K.yukle(depo.kitap_yolu(kid))
        bl = kit["bloklar"]
        out["kunye"] = kit["kunye"]
        out["diller"] = K.diller(kit)
        out["fihrist"] = [{"id": b["id"], "seviye": b.get("seviye", 1), "metin": b["metin"]}
                          for b in bl if b["tur"] == "baslik"]
        out["istatistik"] = {"blok": len(bl), "baslik": len(out["fihrist"]),
                             "sayfa": sum(len(b.get("sayfalar", [])) for b in bl),
                             "kelime": sum(len((b["metin"].get(kit["kunye"].get("asil_dil", "ar")) or "").split())
                                           for b in bl)}
    return out


class Kunye(BaseModel):
    baslik_tr: str | None = None
    yazar_tr: str | None = None


@app.patch("/api/kitaplar/{kid}/kunye")
def kunye_duzelt(kid: str, k: Kunye):
    kit = _kitap(kid)
    degisti = False
    for alan, deger in (("baslik", k.baslik_tr), ("yazar", k.yazar_tr)):
        if deger is not None and deger.strip() != kit["kunye"].get(alan, {}).get("tr", ""):
            kit["kunye"].setdefault(alan, {})["tr"] = deger.strip()
            kit["kunye"][alan]["elle"] = True
            kit["kunye"][alan].pop("osm", None)  # Osmanlıcası yeniden çevrilecek
            degisti = True
    K.kaydet(kit, depo.kitap_yolu(kid))
    tr_asilli = kit["kunye"].get("asil_dil") == "tr"
    depo.is_ekle("kunye" if (degisti and tr_asilli) else "epub", kid, tur="epub")
    return {"ok": True}


@app.post("/api/kitaplar/{kid}/yeniden")
def yeniden(kid: str):
    _kitap(kid)
    depo.is_ekle("epub", kid, tur="epub")
    return {"ok": True}


@app.post("/api/kitaplar/{kid}/kaynaktan")
def kaynaktan_yeniden(kid: str):
    """0.5.26: kitabı kaynağından baştan işler (temizlik, Osmanlıca, EPUB'lar; Stüdyo işi yenilenir).
    Okuma ekranındaki metin düzeltmeleri korunmaz (önceki kitap.json yedeklenir); elle düzeltilen ad/yazar korunur.
    0.5.81: ilk işlemesi hata veren kitapta kitap.json yoktur; kitap kaydı (durum.json) yeterli."""
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else None
    if not d:
        raise HTTPException(404, "Böyle bir kitap yok")
    yol = d.get("kaynak_kimlik")
    if not yol:
        raise HTTPException(400, "Kitabın kaynağı kayıtlı değil")
    if os.path.isabs(yol):
        if not os.path.isfile(yol):
            raise HTTPException(404, "Kaynak dosya bulunamadı: " + yol)
        depo.is_ekle("dosya", kid, yol, tur="dosya")
    else:  # OpenITI: indirilmiş metinden yeniden
        depo.is_ekle("openiti", kid, yol, tur="openiti")
    return {"ok": True}


@app.get("/api/kitaplar/{kid}/epub/{dosya}")
def epub_indir(kid: str, dosya: str):
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else {}
    if dosya not in {e["dosya"] for e in d.get("epublar") or []}:
        raise HTTPException(404, "Böyle bir EPUB yok")
    yol = os.path.join(depo.klasor(kid), "epub", dosya)
    if not os.path.exists(yol):
        raise HTTPException(404, "Dosya bulunamadı (yeniden üretiliyor olabilir)")
    return FileResponse(yol, media_type="application/epub+zip",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(dosya)}"})


@app.get("/api/kitaplar/{kid}/paket")
def paket(kid: str):
    """0.5.50: Mac'teki Dedplay Hazırlık için kitap paketi (zip). Kitaba ve dosyalara dokunmaz (salt okur).
    İçinde: paket.json, kaynak/<asıl dosya>, ocr_onbellek/<klasör>/s0001.json… (Surya'nın ham satırları: Mac OCR yapmadan
    kitabı aynı kodla yeniden kurar), kitap.json ve rapor.json (karşılaştırma için)."""
    import json
    import tempfile
    import zipfile
    from starlette.background import BackgroundTask
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else None
    if not d:
        raise HTTPException(404, "Böyle bir kitap yok")
    yol = d.get("kaynak_kimlik") or ""
    if not os.path.isabs(yol) or not os.path.isfile(yol):
        raise HTTPException(404, "Kitabın kaynak dosyası yok (OpenITI ya da silinmiş): " + (yol or "-"))
    onb = kaynak._ocr_onbellek_klasoru(yol)
    ocr = sorted(os.listdir(onb)) if onb and os.path.isdir(onb) else []
    bilgi = {"paket": 1, "studyo": SURUM, "kimlik": kid, "baslik": d.get("baslik"), "yazar": d.get("yazar"),
             "kaynak_ad": os.path.basename(yol), "ocr_klasoru": os.path.basename(onb) if onb else None,
             "ocr_dosya": len(ocr), "surya_anahtari": kaynak._surya_anahtari()}
    fd, gecici = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("paket.json", json.dumps(bilgi, ensure_ascii=False, indent=1))
            z.write(yol, "kaynak/" + os.path.basename(yol), compress_type=zipfile.ZIP_STORED)
            for ad in ocr:
                z.write(os.path.join(onb, ad), f"ocr_onbellek/{os.path.basename(onb)}/{ad}")
            for ad in ("kitap.json", "rapor.json"):
                if os.path.isfile(os.path.join(depo.klasor(kid), ad)):
                    z.write(os.path.join(depo.klasor(kid), ad), ad)
    except Exception:
        os.remove(gecici)
        raise
    return FileResponse(gecici, media_type="application/zip", background=BackgroundTask(os.remove, gecici),
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(kid)}.zip"})


@app.delete("/api/kitaplar/{kid}")
def kitap_sil(kid: str, dosyalar: bool = False):
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else None
    if not d:
        raise HTTPException(404, "Böyle bir kitap yok")
    silinen = 0
    try:   # 0.5.66: işlenmiş kitabın izi kalır (yeniden verilirse uyarı)
        arsiv.kaydet(kid, d, dosyalar_silindi=dosyalar)
    except Exception as e:
        print(f"Arşiv kaydı yazılamadı ({kid}): {type(e).__name__}: {e}", flush=True)
    if dosyalar:  # 0.5.39: "dosyalarını da sil": EPUB'lar burada, öteki biçimler ve sesler Stüdyo işiyle aşağıda
        kit = None
        try:
            yol = depo.kitap_yolu(kid)
            kit = K.yukle(yol) if os.path.exists(yol) else None
        except Exception:
            pass
        try:
            silinen += len(cikti.epublari_sil(kit, d.get("cikti")))
        except Exception as e:
            print(f"EPUB'lar silinemedi ({kid}): {type(e).__name__}: {e}", flush=True)
    is_no = (d.get("studyo") or {}).get("is")
    if is_no:  # 0.5.21: kitabın Stüdyo işi (seslendirme sırası) de silinir; dosyalar yalnız istenirse (0.5.39)
        try:
            from app.main import delete_job
            silinen += (delete_job(int(is_no), dosyalar=dosyalar) or {}).get("silinen", 0)
        except Exception as e:
            print(f"Stüdyo işi {is_no} silinemedi: {type(e).__name__}: {e}", flush=True)
    # 0.5.19: sırada bekleyen kitap hemen silinir; işi çalışan kitabın işi durdurulup kitap ardından silinir
    return {"ok": True, "durum": depo.sil_iste(kid), "silinen": silinen}


# ---------------- 0.5.68: Kütüphane rafı (dedplay klasörü) ----------------
@app.get("/api/raf")
def raf_liste():
    return {"bagli": os.path.isdir(raf.KOK), "kitaplar": raf.tara()}


def _raf_yol(yol, uzanti=None):
    tam = raf.guvenli(yol)
    if not tam or not os.path.isfile(tam) or (uzanti and not tam.lower().endswith(uzanti)):
        raise HTTPException(404, "Dosya bulunamadı")
    return tam


@app.get("/api/raf/dosya")
def raf_dosya(yol: str, request: Request, indir: bool = False):
    """Dosyayı verir; ses için parça parça (Range) ki ileri/geri sarılabilsin."""
    tam = _raf_yol(yol)
    boyut = os.path.getsize(tam)
    tur = {".m4b": "audio/mp4", ".mp3": "audio/mpeg", ".epub": "application/epub+zip", ".pdf": "application/pdf",
           ".txt": "text/plain; charset=utf-8", ".html": "text/html; charset=utf-8",
           ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}.get(
        os.path.splitext(tam)[1].lower(), "application/octet-stream")
    bas, son, kod = 0, boyut - 1, 200
    m = re.match(r"bytes=(\d*)-(\d*)", request.headers.get("range", ""))
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            bas = int(m.group(1))
            son = int(m.group(2)) if m.group(2) else boyut - 1
        else:
            bas = max(0, boyut - int(m.group(2)))
        son = min(son, boyut - 1)
        if bas > son:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{boyut}"})
        kod = 206

    def akis():
        with open(tam, "rb") as f:
            f.seek(bas)
            kalan = son - bas + 1
            while kalan > 0:
                parca = f.read(min(1 << 16, kalan))
                if not parca:
                    break
                kalan -= len(parca)
                yield parca
    ad = quote(os.path.basename(tam))
    bas_ = {"Accept-Ranges": "bytes", "Content-Length": str(son - bas + 1),
            "Content-Disposition": f"{'attachment' if indir else 'inline'}; filename*=UTF-8''{ad}"}
    if kod == 206:
        bas_["Content-Range"] = f"bytes {bas}-{son}/{boyut}"
    return StreamingResponse(akis(), status_code=kod, media_type=tur, headers=bas_)


@app.get("/api/raf/epub")
def raf_epub(yol: str):
    try:
        y = raf.epub_yapi(_raf_yol(yol, ".epub"))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, f"EPUB okunamadı: {type(e).__name__}")
    return {"baslik": y["baslik"], "bolumler": [{"no": b["no"], "baslik": b["baslik"]} for b in y["bolumler"]]}


@app.get("/api/raf/epub/bolum")
def raf_epub_bolum(yol: str, no: int = 0):
    try:
        return raf.epub_bolum(_raf_yol(yol, ".epub"), no)
    except HTTPException:
        raise
    except IndexError:
        raise HTTPException(404, "Böyle bir bölüm yok")
    except Exception as e:
        raise HTTPException(422, f"Bölüm okunamadı: {type(e).__name__}")


@app.get("/raf/oku", response_class=HTMLResponse)
def raf_oku_sayfasi():
    return open(os.path.join(STATIK, "raf.html"), encoding="utf-8").read()


class KutuphaneIstegi(BaseModel):
    kutuphanede: bool = True


@app.post("/api/kitaplar/{kid}/kutuphane")
def kutuphaneye(kid: str, g: KutuphaneIstegi):
    """0.5.67: işlenmiş kitap "Kitaplarım" listesinden Kütüphane'ye kaldırılır (ya da geri alınır). Kitap silinmez:
    okuma, düzeltme, dinleme ve seslendirme güncellemeleri aynen sürer; yalnız liste kısalır."""
    import time
    d = depo.durum_oku(kid) if depo.KIMLIK.match(kid) else None
    if not d:
        raise HTTPException(404, "Böyle bir kitap yok")
    if g.kutuphanede and not d.get("epublar"):
        raise HTTPException(409, "Kitap henüz işlenmedi: yalnız işlenmiş kitaplar gizlenebilir")
    depo.durum_yaz(kid, kutuphanede=int(time.time()) if g.kutuphanede else None)
    return {"ok": True, "kutuphanede": g.kutuphanede}


@app.post("/api/kitaplar/{kid}/studyo")
def studyoya_gonder(kid: str):
    kit = _kitap(kid)
    d = depo.durum_oku(kid)
    if d.get("asama") not in ("hazır", "hata") or not d.get("epublar"):
        raise HTTPException(409, "Kitap henüz hazır değil")
    if "tr" not in K.diller(kit):
        raise HTTPException(409, "Kitabın Türkçesi yok: önce Türkçeye çevrilmeli ('Türkçeye çevir ve Stüdyo'ya gönder')")
    try:   # tur 2/D: kitabın işi varsa o yenilenir (eskiden her seferinde yeni iş açılıyordu)
        eski = (d.get("studyo") or {}).get("is")
        sonuc = cikti.studyoyu_guncelle(kit, eski) if eski and cikti.studyo_isi_var(eski) else cikti.studyoya_gonder(kit)
    except requests.RequestException as e:
        raise HTTPException(503, f"Stüdyo'ya ulaşılamadı: {type(e).__name__}")
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    depo.durum_yaz(kid, studyo=sonuc, studyo_uyari=None)
    return sonuc


# ---------------- 0.5.53: yapay zekâ denetimi ----------------
class YzAyar(BaseModel):
    anahtar: str = ""          # boş: değişmez
    acik: bool | None = None
    seslendirme_otomatik: bool | None = None
    sil: bool = False          # anahtarı sil


@app.get("/api/yz")
def yz_durum():
    return yz.ozet()


@app.post("/api/yz")
def yz_ayar(a: YzAyar):
    kw = {}
    anahtar = re.sub(r"\s+", "", a.anahtar or "")   # kopyalarken araya giren boşluk/satır sonu
    if anahtar:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{20,200}", anahtar):
            raise HTTPException(400, f"Bu bir Google API anahtarına benzemiyor ({len(anahtar)} karakter)")
        kw["anahtar"] = anahtar
    if a.sil:
        kw["anahtar"] = ""
    if a.acik is not None:
        kw["acik"] = a.acik
    if a.seslendirme_otomatik is not None:
        kw["seslendirme_otomatik"] = a.seslendirme_otomatik
    yz.ayar_yaz(**kw)
    return yz.ozet()


@app.post("/api/yz/dene")
def yz_dene():
    if not yz.ayarlar().get("anahtar"):
        raise HTTPException(400, "Anahtar kayıtlı değil")
    return yz.dene()


@app.post("/api/kitaplar/{kid}/denetim")
def denetim_baslat(kid: str):
    """Kitabı (yeniden) yapay zekâyla denetler; bitince Osmanlıca ve çıktılar yenilenir. Saklı cevaplar yeniden sorulmaz."""
    kit = _kitap(kid)
    if kit["kunye"].get("asil_dil") != "tr":
        raise HTTPException(409, "Denetim yalnız Türkçe kitaplarda")
    if not yz.ayarlar().get("anahtar") and not os.environ.get("STUDYO_YZ_SAHTE"):
        raise HTTPException(400, "Önce Gemini anahtarını kaydet (Yapay zekâ ayarı)")
    d = depo.durum_oku(kid)
    if d.get("asama") not in ("hazır", "hata"):
        raise HTTPException(409, "Kitabın işi sürüyor; bitince dene")
    depo.is_ekle("denetim", kid, "elle")
    return {"ok": True}


@app.get("/api/kitaplar/{kid}/denetim_rapor")
def denetim_raporu(kid: str):
    yol = os.path.join(depo.klasor(kid), "denetim.txt")
    if not os.path.exists(yol):
        raise HTTPException(404, "Denetim raporu yok")
    return Response(open(yol, encoding="utf-8").read(), media_type="text/plain; charset=utf-8")


# ---------------- Okuma ve düzeltme ----------------
@app.get("/oku/{kid}", response_class=HTMLResponse)
def oku_sayfasi(kid: str):
    return open(os.path.join(STATIK, "oku.html"), encoding="utf-8").read()


def _okuma_dili(kit):
    d = K.diller(kit)
    return "tr" if "tr" in d else (d[0] if d else kit["kunye"].get("asil_dil", "tr"))


@app.get("/api/kitaplar/{kid}/oku")
def oku_bilgi(kid: str):
    kit = _kitap(kid)
    yapi = epub.bolum_yapisi(kit, _okuma_dili(kit))
    d = depo.durum_oku(kid)
    return {"kimlik": kid, "kunye": kit["kunye"], "diller": K.diller(kit),
            "bolumler": [{"no": i, "etiket": b["etiket"], "alt": b["alt"], "blok": len(b["bloklar"])} for i, b in enumerate(yapi)],
            "konum": d.get("konum") or {"bolum": 0, "blok": None}, "asama": d.get("asama")}


def _blok_ozeti(b):
    sayfa = next((s["no"] for s in b.get("sayfalar", [])), None)
    return {"id": b["id"], "tur": b["tur"], "seviye": b.get("seviye"), "metin": b["metin"], "silindi": bool(b.get("silindi")),
            "elle": b.get("elle") or {}, "gecmis": len(b.get("gecmis", [])), "sayfa": sayfa}


@app.get("/api/kitaplar/{kid}/bolum/{no}")
def oku_bolum(kid: str, no: int):
    kit = _kitap(kid)
    yapi = epub.bolum_yapisi(kit, _okuma_dili(kit))
    if not 0 <= no < len(yapi):
        raise HTTPException(404, "Böyle bir bölüm yok")
    ids = set(yapi[no]["bloklar"])
    bloklar = [_blok_ozeti(b) for b in kit["bloklar"] if b["id"] in ids]
    atif = set()
    for b in bloklar:
        for t in b["metin"].values():
            atif |= set(K.NOT_ISARETI.findall(t or ""))
    notlar = {g: n["metin"] for g, n in kit.get("dipnotlar", {}).items() if g in atif}
    sira = {g: i + 1 for i, g in enumerate(kit.get("dipnotlar", {}))}
    return {"no": no, "etiket": yapi[no]["etiket"], "bloklar": bloklar, "dipnotlar": notlar,
            "not_no": {g: sira[g] for g in notlar}, "toplam": len(yapi)}


class BlokDegisiklik(BaseModel):
    dil: str | None = None
    metin: str | None = None
    tur: str | None = None
    seviye: int | None = None
    silindi: bool | None = None


def _duzenle(kid, islem):
    """kitap.json'u kilit altında yükle-değiştir-kaydet; sonra EPUB'ları yeniden üretmeyi kuyruğa koy."""
    kilit = depo.kitap_kilidi(kid)
    if not kilit.acquire(timeout=3):
        raise HTTPException(409, "Kitap şu an arka planda işleniyor; biraz sonra tekrar dene")
    try:
        kit = _kitap(kid)
        sonuc = islem(kit)
        K.kaydet(kit, depo.kitap_yolu(kid))
    finally:
        kilit.release()
    depo.is_ekle("epub", kid, tur="epub")
    return sonuc


@app.patch("/api/kitaplar/{kid}/blok/{bid}")
def blok_duzelt(kid: str, bid: str, g: BlokDegisiklik):
    uyari = []

    def islem(kit):
        try:
            b = K.blok_bul(kit, bid)
        except KeyError:
            raise HTTPException(404, "Böyle bir paragraf yok")
        if g.metin is not None:
            dil = g.dil or "tr"
            yeni = " ".join(g.metin.split())
            if not yeni:
                raise HTTPException(400, "Metin boş olamaz; satırı kaldırmak için 'Sil'i kullan")
            eski = b["metin"].get(dil, "")
            if sorted(K.NOT_ISARETI.findall(eski)) != sorted(K.NOT_ISARETI.findall(yeni)):
                raise HTTPException(400, "Dipnot işaretleri ({{n…}}) değiştirilmemeli; metni işaretlere dokunmadan düzelt")
            if K.duzelt(kit, bid, dil, yeni) and dil == "tr" and b["metin"].get("osm") is not None \
                    and not b.get("elle", {}).get("osm"):
                try:  # Türkçe düzeldi: Osmanlıcası da yenilenir (elle düzeltilmiş Osmanlıca korunur)
                    osm_eski = b["metin"]["osm"]
                    b["metin"]["osm"] = osmanlica.blok_cevir(yeni)
                    b["gecmis"][-1]["osm_eski"] = osm_eski  # "Geri al" Osmanlıcayı da eski hâline döndürsün
                except Exception as e:
                    uyari.append(f"Osmanlıcası yenilenemedi ({type(e).__name__}); Türkçe kaydedildi")
        if g.tur is not None:
            try:
                K.tur_degistir(kit, bid, g.tur, g.seviye)
            except ValueError as e:
                raise HTTPException(400, str(e))
        if g.silindi is not None:
            K.sil(kit, bid, g.silindi)
        return _blok_ozeti(K.blok_bul(kit, bid))
    blok = _duzenle(kid, islem)
    return {"blok": blok, "uyari": uyari}


@app.post("/api/kitaplar/{kid}/blok/{bid}/geri")
def blok_geri_al(kid: str, bid: str):
    def islem(kit):
        try:
            if not K.geri_al(kit, bid):
                raise HTTPException(400, "Geri alınacak bir değişiklik yok")
        except KeyError:
            raise HTTPException(404, "Böyle bir paragraf yok")
        return _blok_ozeti(K.blok_bul(kit, bid))
    return {"blok": _duzenle(kid, islem)}


class Konum(BaseModel):
    bolum: int
    blok: str | None = None


@app.put("/api/kitaplar/{kid}/konum")
def konum_kaydet(kid: str, k: Konum):
    if not depo.durum_oku(kid):
        raise HTTPException(404, "Böyle bir kitap yok")
    depo.durum_yaz(kid, konum={"bolum": k.bolum, "blok": k.blok})
    return {"ok": True}


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)
