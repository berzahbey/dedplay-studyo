"""0.5.102 (30 Kasım çıktı denetimi, 90 kitap): (1) seslendirmede okunabilirlik süzgeci — satırın çoğu gerçek kelime değilse
okunmaz (OCR çöpü, Dîvân gazel başlığı "— T — XXXVII", "111] Enbiyâ, 21/25." dipnotu, dizin/kaynak numaraları, "Tel: …",
tek nokta, Yunanca); aralıklı başlık "Ö N SÖ Z" birleşir. (2) 1. aşama temizliği Osmanlıcadan önce: heceleme tiresi
("kitap- ların"), aralıklı başlık, yazılı çıktıdan da çöp paragraf (geri alınabilir; elle düzeltilen, ana metin dışı bölüme dokunulmaz).
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/k:/app -e TR_KELIME=/app/app/data/tr_kelime.txt berzahbey/dedplay-studyo:latest python tests/test_0602.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app.ses_suzgec import okunmaz_neden as N, harf_aralikli_birlestir as H  # noqa: E402
from app.worker import ses_satirlari  # noqa: E402
from kutuphane import kitap as K  # noqa: E402
from kutuphane import temizlik  # noqa: E402

B = []


def ok(k, ad):
    B.append(bool(k))
    print(("GECTI " if k else "KALDI ") + ad)


# --- okunmaz satırlar
for s, n in [("***Xfr{fi \\sı* rtLflfl j* A 0*3", "cop"), ("gJUoJt Jijtflj LJaJl J&1 Jü£flj", "cop"),
             ("— T — XXXVII", "baslik_no"), ("CCXLVIII", "baslik_no"), ("111] Enbiyâ, 21/25.", "dipnot"),
             ("Topika, i, 2, 101a 30-4.", "kaynak_no"), ("Cebrâil: 3745, 4258", "kaynak_no"), ("Tel: 0232 445 44 01", "kunye"),
             ("www.iskultur.com.tr", "kunye"), (".", "noktalama"),
             ("Hoşa giden kadın görmek...............143", "icindekiler"),
             ("έπει δε το κινούμενον κινείται έκ τι- 10 νος είς τι και παν μέγεθος", "yabanci_yazi")]:
    ok(N(s) == n, f"{s[:40]!r} -> {n} (çıkan {N(s)})")
# --- okunan satırlar (yanlışlıkla silinmesin)
for s in ["Kemal Paşa bunu söyledi.", "Hz. Osman b. Affan,", "Cebrail (a.s.), Peygamberimiz (a.s.)a:", "( C ), (D) nin nedeni iken",
          "YiRMi ALTINCI F ASIL", "ÚÇÛNCŮ BÒLŮM, Madde B", "b) Afak -dış varlık-;", "25 Agustos 1932:", "15 Nisan :",
          "– Sûre sırasıyla –", "Bana el atmışsın, benim kucağımdaki çengsin; mızrap vurulan tel gevşer, gevşe bâri sen de.",
          "Hepsi ile vedalaşarak ayrıldım.... civarında oturduğum evin sakin odasına gelmiştim.",
          "\"Aman, ne yapıyorum ben böyle.... Sizi lafa tutuyorum!\" dedi kadın neşeyle.",
          "Buna göre, n = 6 için 4,9 m ve n = 7 için 5,19 bulunur.", "A) Nesne-”Biz” [“Nous”-objet];", "Ah!", "o",
          "28. Önce Olanaklı ve Olanaksızdan söz edelim. Şunlar tartışılabilir örneğin: Bir karşıtlar çiftinden birisi için olması "
          "mümkün olan şey (b) i, b. 8. (6) i, b. 3. ' { } i, bb. 4-8."]:
    ok(N(s) is None, f"okunur: {s[:50]!r} (çıkan {N(s)})")
ok(H("Ö N SÖ Z") == "ÖNSÖZ" and H("VE NEF İSL E R İN SIN IFL AND IR IL M A SI").startswith("VE NEF"), "aralıklı başlık (kısa olan) birleşir")
ok(ses_satirlari("Giriş metni burada.\n— T — XXXVII\n***Xfr{fi \\sı* rtLflfl j* A 0*3\nSonra metin.")
   == ["Giriş metni burada.", "Sonra metin."], "ses_satirlari süzgeci uygular")

# --- 1. aşama temizliği
kit = K.yeni({"baslik": {"tr": "Deneme"}, "yazar": {"tr": "Yazar"}, "asil_dil": "tr", "kaynak": {"tur": "dosya"}})
K.blok_ekle(kit, "baslik", {"tr": "Ö N SÖ Z"}, seviye=1)
for i in range(6):
    K.blok_ekle(kit, "p", {"tr": f"Bu, kitabın {i}. paragrafıdır ve ana konuyu anlatır; kitap- ların dinleyicisi bunu dinlemelidir."})
K.blok_ekle(kit, "p", {"tr": "***Xfr{fi \\sı* rtLflfl j* A 0*3"})
K.blok_ekle(kit, "p", {"tr": "Elle düzeltilmiş sevgi- lerde kalır."})
K.duzelt(kit, kit["bloklar"][-1]["id"], "tr", "Elle düzeltilmiş sevgi- lerde kalır!")
say = temizlik.uygula(kit)
b = kit["bloklar"]
ok(b[0]["metin"]["tr"] == "ÖNSÖZ", "başlık birleşti")
ok("kitapların" in b[1]["metin"]["tr"] and b[1]["gecmis"][-1]["otomatik"] == temizlik.SURUM, "heceleme tiresi birleşti, geçmişe yazıldı")
ok(b[7].get("silindi") is True, "çöp paragraf silindi işaretlendi")
ok("sevgi- lerde" in b[8]["metin"]["tr"], "elle düzeltilmiş bloğa dokunulmadı")
ok(say == {"tire": 6, "aralikli_baslik": 1, "silinen": 1, "harf": 0}, f"sayılar {say}")
K.geri_al(kit, b[7]["id"])
ok(not b[7].get("silindi") and temizlik.uygula(kit) == {"tire": 0, "aralikli_baslik": 0, "silinen": 0, "harf": 0},
   "geri alınan silme bir daha yapılmaz; ikinci çalıştırma değişiklik yapmaz")
K.geri_al(kit, b[1]["id"])
ok("kitap- ların" in b[1]["metin"]["tr"], "Geri al metni eski hâline döndürür")
print(f"{sum(B)}/{len(B)}")
sys.exit(0 if all(B) else 1)
