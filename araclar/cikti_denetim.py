"""Çıktı denetimi (28 Kasım 2026, kod incelemesi). Kütüphane'deki bütün Türkçe kitapların üç aşamasını tarar ve rapor çıkarır.
Kitaplara ve Stüdyo'ya DOKUNMAZ (salt okur). Ölçülen metin, o anki kodla kitap.json'dan üretilir (Stüdyo'ya giden parçalar
ve seslendirmeye giden satırlar: kutuphane.cikti.studyo_parcalari + app.worker.ses_satirlari, yani "ses yenile" ile aynı).

  1. aşama (metin temizliği): kitabın rapor.json'undaki şüpheli kelimeler, yapı sorunları (numaralı başlık, dipnot), cümle içine
     karışmış sayfa üst bilgisi, kitap adı, atıf, OCR çöpü (araclar/karisma_olcu.py ölçüleri, yazılı Türkçe metinde).
  2. aşama (Osmanlıca): Osmanlıcası boş kalan satır, Osmanlıcada kalan Latin harfli kelime, Türkçe/Osmanlıca satır sayısı
     kayması, aynı Türkçe kelimenin farklı Osmanlıca yazılışları (tutarsızlık).
  3. aşama (seslendirme metni): seslendirmeye giden satırlarda kalan atıf, dipnot işareti, rakam, parantez, kısaltma, Arap harfli
     satır, büyük harfli/noktasız kısa satır (başlık-üst bilgi artığı), ana metin dışı bölüm.

Çıktı (<çıktı klasörü>): ozet.txt, ornekler.txt, denetim.json, metinler/<kitap>.{ses,tr,osm}.txt ve hepsini içeren denetim.tar.gz.

Sunucuda (kod klasöründe, root):
  docker run --rm -v "$PWD":/k:ro -v /DATA/AppData/dedplay-studyo/kutuphane:/data:ro \
    -v /DATA/AppData/dedplay-studyo/studyo:/studyo-data:ro -v /tmp/denetim:/rapor -e PYTHONPATH=/k \
    berzahbey/dedplay-studyo:latest python /k/araclar/cikti_denetim.py /rapor
"""
import collections, glob, json, os, re, sqlite3, sys, tarfile, time, traceback

KOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, KOK)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arapca_kalip_olcu as AK  # noqa: E402
from app import ses_suzgec as SZ  # noqa: E402

ARAP = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
LATIN = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşüÂÎÛâîû]{2,}")
OZEL = re.compile(r"[-]")
NOKTALAMA = ".,;:!?\"'“”‘’«»()[]{}…-–—/*"

# 3. aşama: seslendirmede kalmaması gerekenler (bulunan her eşleşme sayılır, örnekler saklanır)
SES = [
    ("rakam_parantez", re.compile(r"\(\s*\d[\d\s/.,:\-–]*\)"), "parantez içinde yalnız rakam: (3), (2/255)"),
    ("koseli", re.compile(r"\[[^\]]{0,40}\]"), "köşeli parantez: [1], [Bakara 5]"),
    ("ust_simge", re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]|<sup>"), "üst simge dipnot işareti"),
    ("yapisik_no", re.compile(r"(?<=[a-zçğıöşüâîû][.,;:!?\"”])\d{1,3}(?=\s|$)"), "noktalamaya yapışık not numarası: dedi.12"),
    ("kisaltma", re.compile(r"(?<!\w)(?:bk\.|bkz\.|bak\.|a\.g\.e\.?|a\.g\.m\.?|age\.|vd\.|vs\.|krş\.|s\.\s?\d|ss\.\s?\d|c\.\s?\d|h\.\s?\d{3,4}|m\.\s?\d{3,4}|nr\.|no\.\s?\d)", re.I),
     "kaynak kısaltması: bk., a.g.e., s. 45, c. 2"),
    ("roma", re.compile(r"(?<![\w.])(?:[IVXLC]{2,6})(?=[\s,.;:)]|$)"), "Roma rakamı (II, XIV)"),
    ("sayi", re.compile(r"(?<![\w.,/])\d{1,3}(?![\d\w.,/])"), "tek başına 1-3 haneli sayı (bağlam incelenmeli)"),
    ("ozel_isaret", OZEL, "iç işaret kalıntısı (\\ue0xx)"),
    ("arap_harfi", ARAP, "Arap harfli metin (Türkçe ses okuyamaz)"),
    ("url", re.compile(r"https?://|www\.|@\w+\.\w+"), "adres/e-posta"),
]


def _kucuk(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


def _kelimeler(satir):
    return [w.strip(NOKTALAMA) for w in satir.split() if w.strip(NOKTALAMA)]


def _guvenli(ad):
    return re.sub(r"[^\w.\-]+", "_", ad)[:80]


class Ornek:
    def __init__(self, sinir=10):
        self.say, self.ornek, self.sinir = collections.Counter(), collections.defaultdict(list), sinir

    def ekle(self, tur, metin, bas=0, son=None, n=1):
        self.say[tur] += n
        if len(self.ornek[tur]) < self.sinir:
            son = len(metin) if son is None else son
            self.ornek[tur].append(metin[max(0, bas - 60):son + 60].replace("\n", " / "))


def asama1(kid, kit_klasoru, parcalar, ad):
    """Yazılı Türkçe metin (seslendirmeden önceki hali)."""
    o = Ornek()
    r = {}
    yol = os.path.join(kit_klasoru, "rapor.json")
    if os.path.exists(yol):
        try:
            rp = json.load(open(yol, encoding="utf-8"))
            r["supheli_kelime"] = rp.get("supheli_kelime_toplam")
            r["supheli_ilk"] = [(x["kelime"], x["adet"], (x.get("baglam") or "")[:120]) for x in (rp.get("supheli_kelime") or [])[:40]]
            y = rp.get("yapi") or {}
            r["numarali_baslik_sorunu"] = len(y.get("numarali_baslik_sorunlari") or [])
            r["numarali_baslik_ornek"] = (y.get("numarali_baslik_sorunlari") or [])[:5]
            r["dipnot"] = y.get("dipnot")
            r["dipnota_benzeyen_paragraf"] = (y.get("dipnota_benzeyen_paragraf") or [])[:10]
            r["supheli_paragraf"] = [p.get("metin") for p in (rp.get("supheli_paragraf") or [])[:10]]
            r["rapor_tarihi"] = rp.get("tarih")
        except Exception as e:
            r["rapor_hatasi"] = f"{type(e).__name__}: {e}"
    else:
        r["rapor_yok"] = True
    try:
        import karisma_olcu as KO
        _, say, ornek = KO.olc(ad, [p["tr"] for p in parcalar if p["name"].startswith("Parca_")])
        r["karisma"] = {k: v for k, v in say.items() if v}
        r["karisma_ornek"] = {k: v[:6] for k, v in ornek.items()}
    except Exception as e:
        r["karisma_hatasi"] = f"{type(e).__name__}: {e}"
    # yarım kalmış tireli kelime ("keli- me"), satır içi sayfa numarası ("kelime 123 kelime" küçük harfle devam)
    for p in parcalar:
        for s in p["tr"].split("\n"):
            for m in re.finditer(r"[a-zçğıöşü]{2,}- [a-zçğıöşü]{2,}", s):
                o.ekle("tire_kalintisi", s, m.start(), m.end())
            for m in re.finditer(r"(?<=[a-zçğıöşüâîû,]) \d{1,3} (?=[a-zçğıöşüâîû])", s):
                if not re.search(r"\d\s*(?:yıl|yaş|gün|ay|kişi|kez|defa|bin|milyon|sene|adet|saat|dakika|kilo|metre|tane|kat|sayfa|cilt|asır)", s[m.start():m.end() + 12]):
                    o.ekle("cumle_ici_sayi", s, m.start(), m.end())
            if OZEL.search(s.replace("", "").replace("", "")):
                o.ekle("ozel_isaret", s)
    r["ek"] = dict(o.say)
    r["ek_ornek"] = dict(o.ornek)
    return r


def asama2(parcalar, tutarlilik):
    """Osmanlıca: satır satır Türkçe ile karşılaştırma."""
    o = Ornek()
    satir = bos = 0
    for p in parcalar:
        tr, osm = p["tr"].split("\n"), (p.get("osm") or "").split("\n")
        if len(tr) != len(osm):
            o.ekle("satir_sayisi_kaymasi", f"{p['name']}: Türkçe {len(tr)} satır, Osmanlıca {len(osm)} satır")
            continue
        for t, s in zip(tr, osm):
            t2 = t.replace("", "").replace("", "").strip()
            if not t2:
                continue
            satir += 1
            if not s.strip():
                if LATIN.search(t2):
                    bos += 1
                    o.ekle("osmanlicasi_bos", t2[:200])
                continue
            for m in LATIN.finditer(s):
                o.ekle("latin_kalan", s, m.start(), m.end())
            for kalip, n in AK.yanlis(t2, s):   # 0.5.102: Arapça kalıp (lâ ilâhe illallah لا اله الّا اللّه …)
                o.ekle("arapca_kalip_" + kalip, t2 + "  ⇒  " + s, n=n)
            tk, sk = _kelimeler(t2), _kelimeler(s)
            if len(tk) == len(sk) and len(tk) >= 3:
                for a, b in zip(tk, sk):
                    if ARAP.search(b) and not ARAP.search(a) and not re.search(r"\d", a):
                        tutarlilik[_kucuk(a)][b] += 1
    return {"satir": satir, "osmanlicasi_bos": bos, "say": dict(o.say), "ornek": dict(o.ornek)}


def asama3(parcalar, ad):
    """Seslendirmeye giden satırlar (Kitap Okuma'nın okuyacağı metin)."""
    from app import worker as W
    ana = [p for p in parcalar if p["name"].startswith("Parca_")]
    tekrar = W.kisa_satir_sayilari(ana)
    o = Ornek()
    satirlar_hepsi = []
    for p in ana:
        satirlar = W.ses_satirlari(p["tr"], ad, tekrar)
        satirlar_hepsi.append((p["name"], satirlar))
        for i, s in enumerate(satirlar):
            for tur, rx, _ in SES:
                for m in rx.finditer(s):
                    if tur == "sayi" and re.search(r"\d+\s*(?:yıl|yaş|gün|ay\b|kişi|kez|defa|bin|milyon|sene|adet|saat|dakika|asır|yüzyıl|tane|kat|rekat|rek'at)", s[m.start():m.end() + 12], re.I):
                        continue
                    o.ekle(tur, s, m.start(), m.end())
                    if tur in ("arap_harfi", "ozel_isaret"):
                        break
            neden = SZ.okunmaz_neden(s)          # 0.5.102: okunabilirlik süzgecinin yakalayacağı satır sesde kalmış
            if neden:
                o.ekle("okunmaz_" + neden, s)
            k = s.split()
            if i > 0 and 1 <= len(k) <= 8 and not re.search(r"[.!?:;…\"”»’)]$", s.strip()):
                o.ekle("kisa_noktasiz_satir", s)
            if i > 0 and len(k) >= 2 and s.upper() == s and re.search(r"[A-ZÇĞİÖŞÜ]{3}", s):
                o.ekle("buyuk_harf_satir", s)
    kelime = sum(len(s.split()) for _, ss in satirlar_hepsi for s in ss)
    r = {"kelime": kelime, "say": dict(o.say), "ornek": dict(o.ornek)}
    try:
        import karisma_olcu as KO
        _, say, ornek = KO.olc(ad, ["\n".join(ss) for _, ss in satirlar_hepsi])
        r["karisma"] = {k: v for k, v in say.items() if v}
        r["karisma_ornek"] = {k: v[:6] for k, v in ornek.items()}
    except Exception as e:
        r["karisma_hatasi"] = f"{type(e).__name__}: {e}"
    return r, satirlar_hepsi


def studyo_isleri():
    yol = os.path.join(os.environ.get("STUDYO_DATA_DIR", "/studyo-data"), "studyo.db")
    if not os.path.exists(yol):
        return {}
    # 0.5.100: Stüdyo çalışırken veritabanı WAL kipinde; salt okunur bağlı klasörde -shm açılamıyordu ("unable to open database
    # file"). Önce olağan salt okunur açılır, olmazsa değişmez (immutable) kipte okunur (dosyaya hiçbir şey yazılmaz).
    try:
        c = sqlite3.connect(f"file:{yol}?mode=ro", uri=True)
        c.execute("SELECT 1 FROM jobs LIMIT 1")
    except sqlite3.OperationalError:
        c = sqlite3.connect(f"file:{yol}?mode=ro&immutable=1", uri=True)
    c.row_factory = sqlite3.Row
    out = {}
    for j in c.execute("SELECT id,title,book_name,status,stage,error,note,ok_state,ok_done,ok_total,osm_state,saved FROM jobs"):
        out[j["id"]] = dict(j)
    return out


def ana():
    cikti = sys.argv[1] if len(sys.argv) > 1 else "/rapor"
    kitaplar = os.path.join(os.environ.get("DATA_DIR", "/data"), "kitaplar")
    os.makedirs(os.path.join(cikti, "metinler"), exist_ok=True)
    from kutuphane import kitap as K
    from kutuphane import cikti as C
    isler = studyo_isleri()
    sonuc, tutarlilik = {}, collections.defaultdict(collections.Counter)
    yollar = sorted(glob.glob(os.path.join(kitaplar, "*", "kitap.json")))
    print(f"{len(yollar)} kitap taranıyor…", flush=True)
    for n, yol in enumerate(yollar, 1):
        kid = os.path.basename(os.path.dirname(yol))
        try:
            kit = K.yukle(yol)
            if "tr" not in K.diller(K.gorunur(kit)):
                continue
            durum = {}
            try:
                durum = json.load(open(os.path.join(os.path.dirname(yol), "durum.json"), encoding="utf-8"))
            except Exception:
                pass
            ad = C.dosya_adi(kit)
            parcalar = C.studyo_parcalari(kit)
            k = {"ad": ad, "asama_durum": durum.get("asama"), "hata": durum.get("hata")}
            is_no = (durum.get("studyo") or {}).get("is")
            if is_no and int(is_no) in isler:
                j = isler[int(is_no)]
                k["studyo"] = {x: j[x] for x in ("status", "ok_state", "osm_state", "error", "ok_done", "ok_total")}
            k["asama1"] = asama1(kid, os.path.dirname(yol), parcalar, ad)
            k["asama2"] = asama2(parcalar, tutarlilik)
            k["asama3"], ses = asama3(parcalar, ad)
            dosya = os.path.join(cikti, "metinler", _guvenli(kid))
            with open(dosya + ".ses.txt", "w", encoding="utf-8") as f:
                for ad_p, ss in ses:
                    f.write(f"### {ad_p}\n" + "\n".join(ss) + "\n\n")
            with open(dosya + ".tr.txt", "w", encoding="utf-8") as f, open(dosya + ".osm.txt", "w", encoding="utf-8") as g:
                for p in parcalar:
                    f.write(f"### {p['name']}\n{p['tr']}\n\n")
                    g.write(f"### {p['name']}\n{p.get('osm') or ''}\n\n")
            sonuc[kid] = k
            a3 = k["asama3"]["say"]
            print(f"[{n}/{len(yollar)}] {ad[:60]}: ses {k['asama3']['kelime']} kelime, "
                  f"osm boş {k['asama2']['osmanlicasi_bos']}, ses sorun {sum(a3.values())}", flush=True)
        except Exception as e:
            traceback.print_exc()
            sonuc[kid] = {"okunamadi": f"{type(e).__name__}: {e}"}
    # tutarsız Osmanlıca yazılışlar: aynı Türkçe kelime, birden çok yazılış (en az 2 kez geçen azınlık)
    tutarsiz = []
    for w, c in tutarlilik.items():
        if len(c) >= 2:
            cok = c.most_common()
            azinlik = sum(v for _, v in cok[1:])
            if azinlik >= 2:
                tutarsiz.append((azinlik, w, cok[:5]))
    tutarsiz.sort(reverse=True)
    json.dump({"tarih": int(time.time()), "kitap": sonuc, "osm_tutarsiz": tutarsiz[:2000], "studyo_isleri": isler},
              open(os.path.join(cikti, "denetim.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    yaz_ozet(cikti, sonuc, tutarsiz, isler)
    with tarfile.open(os.path.join(cikti, "denetim.tar.gz"), "w:gz") as t:
        for ad in ("ozet.txt", "ornekler.txt", "denetim.json", "metinler"):
            t.add(os.path.join(cikti, ad), arcname=ad)
    print(f"Bitti: {os.path.join(cikti, 'denetim.tar.gz')}", flush=True)


def yaz_ozet(cikti, sonuc, tutarsiz, isler):
    s, o = [f"DEDPLAY ÇIKTI DENETİMİ — {time.strftime('%Y-%m-%d %H:%M')} — {len(sonuc)} Türkçe kitap", ""], []
    top = collections.Counter()
    for kid, k in sonuc.items():
        if "okunamadi" in k:
            s.append(f"!! {kid}: OKUNAMADI {k['okunamadi']}")
            continue
        a1, a2, a3 = k["asama1"], k["asama2"], k["asama3"]
        sk = (a1.get("supheli_kelime") or {}).get("gecis", "?")
        k1 = sum((a1.get("karisma") or {}).get(x, 0) for x in a1.get("karisma") or {} if not x.endswith("_kelime"))
        e1 = sum(a1.get("ek", {}).values())
        o2 = a2["osmanlicasi_bos"] + sum(v for x, v in a2["say"].items() if x != "osmanlicasi_bos")
        o3 = sum(a3["say"].values())
        top.update({"1_supheli_kelime": sk if isinstance(sk, int) else 0, "1_karisma": k1, "1_ek": e1, "2_osm": o2, "3_ses": o3})
        st = k.get("studyo") or {}
        s.append(f"■ {k['ad']}  [{kid}]")
        s.append(f"   durum: {k.get('asama_durum')}{' HATA: ' + str(k['hata']) if k.get('hata') else ''} | Stüdyo: "
                 f"{st.get('status', '-')} ses={st.get('ok_state', '-')} {st.get('ok_done') or 0}/{st.get('ok_total') or 0}"
                 f"{' HATA: ' + str(st['error']) if st.get('error') else ''}")
        s.append(f"   1) temizlik: şüpheli kelime {sk}, karışma {k1} {a1.get('karisma') or ''}, ek {a1.get('ek') or ''}"
                 f"{', numaralı başlık sorunu ' + str(a1['numarali_baslik_sorunu']) if a1.get('numarali_baslik_sorunu') else ''}"
                 f"{', rapor yok' if a1.get('rapor_yok') else ''}")
        s.append(f"   2) Osmanlıca: {a2['satir']} satır, boş {a2['osmanlicasi_bos']}, {a2['say'] or 'sorun yok'}")
        s.append(f"   3) seslendirme: {a3['kelime']} kelime, {a3['say'] or 'sorun yok'}; karışma {a3.get('karisma') or 'yok'}")
        o.append(f"\n######## {k['ad']}  [{kid}]")
        for baslik, d in (("1-ek", a1.get("ek_ornek") or {}), ("1-karisma", a1.get("karisma_ornek") or {}),
                          ("2", a2["ornek"]), ("3", a3["ornek"]), ("3-karisma", a3.get("karisma_ornek") or {})):
            for tur, ls in d.items():
                for x in ls:
                    o.append(f"  [{baslik}:{tur}] …{x}…")
        for w, c, b in (a1.get("supheli_ilk") or [])[:25]:
            o.append(f"  [1:supheli_kelime] {w} ×{c}: …{b}…")
        for p in a1.get("dipnota_benzeyen_paragraf") or []:
            o.append(f"  [1:dipnota_benzeyen] {p}")
    s.insert(1, "TOPLAM: " + ", ".join(f"{k}={v}" for k, v in sorted(top.items())))
    hatali = [j for j in isler.values() if j.get("status") == "error" or j.get("ok_state") == "hata"]
    s.insert(2, f"Stüdyo işleri: {len(isler)}, hatalı {len(hatali)}: " + "; ".join(f"{j['id']} {j.get('title')}: {(j.get('error') or '')[:80]}" for j in hatali[:20]))
    s.append("\n== Osmanlıcada aynı Türkçe kelimenin farklı yazılışları (azınlık geçişi, kelime, en sık yazılışlar)")
    for az, w, cok in tutarsiz[:300]:
        s.append(f"  {az:5}  {w}: " + "  ".join(f"{b}×{v}" for b, v in cok))
    open(os.path.join(cikti, "ozet.txt"), "w", encoding="utf-8").write("\n".join(s) + "\n")
    open(os.path.join(cikti, "ornekler.txt"), "w", encoding="utf-8").write("\n".join(o) + "\n")


if __name__ == "__main__":
    ana()
