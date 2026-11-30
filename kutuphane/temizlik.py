"""0.5.102 (30 Kasım 2026 çıktı denetimi): 1. aşama — Osmanlıcadan önce kitabın Türkçe metninin son temizliği.

Kitap içe alınırken yapılan onarımlar (heceleme tiresi, aralıklı başlık, çöp satır) kitabın genel ölçüsüne bağlıydı:
satır sonu tiresi 10 bin kelimede 50'den azsa hiç birleştirilmiyordu ("ayır- mağa", "sevgi- lerde": 90 kitapta 141 paragraf),
OCR çöpü paragraflar ("***Xfr{fi \\sı* rtLflfl …", "Tel: 0232 …", "Fasıl: İstiazenin faydaları......288") yazılı çıktılarda da
kalıyordu. Bu adım her Osmanlıca çevirisinden önce çalışır (yeni kitap ve "Osmanlıcayı yenile"): değişiklik bloğun geçmişine
yazılır ("Geri al" ile döner), elle düzeltilmiş bloklara dokunulmaz, ana metin dışı bölümlere (kaynakça, dizin, sonnotlar)
ve dipnotlara dokunulmaz. Silinen çöp blok kitaptan kalkmaz, "silindi" işaretlenir (okuma ekranında geri getirilebilir)."""
import re
import time

from app import duzelt as DZ
from app.ses_suzgec import _gercek_mi, harf_aralikli_birlestir, okunmaz_neden

from . import kitap as K

SURUM = "0.5.103"
# Yazılı çıktıdan da çıkan türler (seslendirmede ayrıca: başlık no, dipnot satırı, kaynak no, Yunanca …; onlar yazılı metinde kalır)
YAZILI_COP = {"cop", "noktalama", "kunye", "icindekiler"}


def _metin_degistir(b, yeni):
    eski = b["metin"].get("tr", "")
    if yeni == eski or not yeni.strip():
        return False
    b.setdefault("gecmis", []).append({"dil": "tr", "eski": eski, "zaman": int(time.time()), "otomatik": SURUM})
    b["metin"]["tr"] = yeni
    b["oto_temizlik"] = SURUM
    return True


def _sil(b, neden):
    b.setdefault("gecmis", []).append({"silindi": False, "zaman": int(time.time()), "otomatik": SURUM, "neden": neden})
    b["silindi"] = True
    b["oto_temizlik"] = SURUM


def uygula(kit):
    """Kitabın Türkçe bloklarını temizler; {tür: sayı} döndürür. Aynı kitapta ikinci kez çalışınca değişiklik yapmaz."""
    say = {"tire": 0, "aralikli_baslik": 0, "silinen": 0, "harf": 0}
    if kit.get("kunye", {}).get("asil_dil") != "tr":
        return say
    from .cikti import ses_disi_bloklar
    try:
        disi = ses_disi_bloklar(K.gorunur(kit), "tr")
    except Exception:
        disi = {}
    try:   # 0.5.103: kitabın bütününde kayıp Türkçe harf, satır başı l/İ
        from .harf_onarim import Onarici
        onarici = Onarici(kit)
    except Exception as e:
        print(f"[temizlik] harf onarımı atlandı: {type(e).__name__}: {e}", flush=True)
        onarici = None
    for b in kit["bloklar"]:
        t = b["metin"].get("tr")
        if not t or b.get("silindi") or (b.get("elle") or {}).get("tr") or b["id"] in disi:
            continue
        if b.get("oto_temizlik") and not any(g.get("otomatik") for g in b.get("gecmis", [])):
            continue   # otomatik değişikliği kullanıcı "Geri al"la kaldırmış: bu bloğa bir daha dokunulmaz
        h = onarici.metin(t) if onarici else t
        if h != t:
            say["harf"] += 1
        y = harf_aralikli_birlestir(h)
        if y != h:
            say["aralikli_baslik"] += 1
        z = DZ.satir_ici_tireleri_birlestir(y, yalniz_bosluklu=True, kati=True)
        if z != y:
            say["tire"] += 1
        if z != t:
            _metin_degistir(b, z)
        duz = K.NOT_ISARETI.sub("", z)
        neden = okunmaz_neden(duz)
        if neden == "cop" and ("\ue020" in duz or any(_gercek_mi(w) and len(re.sub(r"\W", "", w)) >= 4 for w in duz.split())
                               or (re.search(r"\d", duz) and not re.search(r"[\^{}\\|~<>@#*&$%]", duz))):
            neden = None   # yazılı metinde yalnız saf çöp silinir; kelime, atıf ya da numara taşıyan satır ("XL 16 B. 48") kalır
        if neden in YAZILI_COP and b.get("tur") != "baslik":
            _sil(b, neden)
            say["silinen"] += 1
    return say
