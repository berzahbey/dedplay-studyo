"""0.5.105 (3 Aralık çıktı denetimi): seslendirmede satır İÇİNDEKİ çöp, künye blokları, satır başı sayfa üst bilgisi, sonnot artıkları.
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/k:/app berzahbey/dedplay-studyo:latest python tests/test_0605.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import ses_suzgec as S  # noqa: E402
from app.worker import ses_satirlari, kisa_satir_sayilari  # noqa: E402

B = []


def ok(k, ad):
    B.append(bool(k))
    print(("GECTI " if k else "KALDI ") + ad)


T = S.satir_ici_temizle
# --- paragraf içindeki çöp (satır bütün olarak okunabilir)
ok(T("tüm Itavrâmları girmiş veT~a^ »• ve Râzî ile birlikte kelâma geçmiştir.") ==
   "tüm Itavrâmları girmiş ve Râzî ile birlikte kelâma geçmiştir.", "art arda çöp parçası çıkar")
ok(T("Kur'ân'ın anlaşılması ve çe^ şitli hükümlere delil olması") == "Kur'ân'ın anlaşılması ve çe şitli hükümlere delil olması",
   "kelimeye yapışmış işaret silinir, kelime kalır")
ok(T("Bu değildir^^ dedi.") == "Bu değildir dedi.", "kelime sonundaki işaret")
ok(T("Mesn_evi'nin şerhi") == "Mesnevi'nin şerhi", "alt çizgi kelime içinde birleşir")
ok(T("teâlâ'dandır.|Çünkü gelir.") == "teâlâ'dandır. Çünkü gelir.", "noktalamadan sonraki işaret boşluk olur")
ok(T("bir şey au-i\u9003\u4003\ud003\ufb02\u9002 dünyevi şey") == "bir şey dünyevi şey", "ikili veri çöpü çıkar")
ok(T("haberden\ufffd, dedi") == "haberden, dedi", "tek bozuk karakter silinir, kelime kalır")
ok(T("Aristoteles'in ἄρα κίνησιε ό χρόνος sözü") == "Aristoteles'in sözü", "Yunanca kelime dizisi okunmaz")
ok(T("ortadan kaldırır. 216 Fatır, 35/10 217 Mearic, 70/4 218 Fecr, 89/22 Sonra söz devam eder.") ==
   "ortadan kaldırır. Sonra söz devam eder.",
   "satır içi dipnot dizisi okunmaz")
for s in ["قُلْ اِنْ كُنْتُمْ تُحِبُّونَ اللَّهَ fâttebiûnî buyurdu.", "el-CâmiǾu’ś-śaĥîĥ’inde “Kitâbü’l-Ǿİlm” bâbı",
          "İbn Ḥazm ve Ṣadruddîn", "Peygamber'in (s.a.v.) sözü", "sultanın/yetkilinin hazinesinden alır.",
          "Petrarca (1304-1374) ile Boccaccio", "(100x100) ve (360x360) sayıları", "II. Silvester papa oldu.",
          "“Besmele”nin “ba”sının “elif”ine", "— Evet, dedi; — hayır."]:
    ok(T(s) == " ".join(s.split()), "dokunulmaz: " + s[:40])

# --- satırlar
for s in ["132]", "]Tâhâ, 20/132.", "]Etkin akla yukarıdan gelen tecelli."]:
    ok(S.okunmaz_neden(s) == "dipnot", "sonnot artığı: " + s)
ok(S.okunmaz_neden("Ve ] işareti metnin içinde kalır.") is None, "satır içi ] dokunulmaz")
ok(S.kunye_sil(["Giriş.", "düzeltmen", "ALİ ALKAN İNAL", "grafik tasarım ve uygulama", "İlk cümle."]) == ["Giriş.", "İlk cümle."],
   "künye rolü ve ardındaki ad okunmaz")
ok(S.kunye_sil(["KAPAK YILDIRAY YILMAZ", "Metin."]) == ["Metin."], "rol + ad tek satır")
ok(S.kunye_sil(["ÇEVİRENİN ÖNSÖZÜ", "Bu kitap …"]) == ["ÇEVİRENİN ÖNSÖZÜ", "Bu kitap …"], "Çevirenin Önsözü başlığı okunur")

# --- satır başı sayfa üst bilgisi (kitap bütününde sayılır)
fusus = (["KUR'AN — VARLIK - %d metin devam ediyor burada." % n for n in range(1, 5)] +
         ["FUSUSU'L HİKEM ANAHTARLARI “Nasr” suresi müjdedir."] * 12 + ["FUSUSUT HİKEM ANAHTARLARI ve bu da böyledir."] * 10)
tek = kisa_satir_sayilari([{"tr": "\n".join(fusus)}])
r = ses_satirlari("KUR'AN — VARLIK - 335 da esma-i hüsnadan kaynaklandıklarını görürüz.\n"
                  "FUSUSUTL HİKEM ANAHTARLARI “Nasr” suresi bir müjdedir.", "Fususul Hikem Anahtarları - Abdulbaki-Miftah", tek)
ok(not any("VARLIK" in x or "ANAHTAR" in x for x in r) and any("esma-i" in x for x in r) and any("Nasr" in x for x in r),
   "sayfa numaralı ve kitap adlı üst bilgi satır başından çıkar, metin kalır: %r" % r)
bolum = ["BİRİNCİ BÖLÜM Varlık üzerine."] * 25
tek = kisa_satir_sayilari([{"tr": "\n".join(bolum)}])
ok(ses_satirlari("BİRİNCİ BÖLÜM Varlık üzerine.", "Varlık ve Hiçlik - Jean-Paul Sartre", tek)[0].startswith("BİRİNCİ BÖLÜM"),
   "bölüm başlığı (kitap adı değil) okunur")
kudsi = ["Önceki hadis bitti.", "KUDSİ HADİS", "Allah buyurdu ki: …"] * 25
tek = kisa_satir_sayilari([{"tr": "\n".join(kudsi)}])
ok(S.ust_bilgi_onek_sil(kudsi[:3], tek, "Kudsi Hadisler - İmam Gazali") == kudsi[:3], "cümle bitince gelen başlık okunur")
ulken = ["Müverrih bilhassa", "ÎBNİ HALDUN", "hukukî tedrisatta bulunmuştur."] * 25
tek = kisa_satir_sayilari([{"tr": "\n".join(ulken)}])
ok(S.ust_bilgi_onek_sil(ulken[:3], tek, "Hilmi Ziya Ülken - İbn Haldun") == ["Müverrih bilhassa", "hukukî tedrisatta bulunmuştur."],
   "cümleyi bölen kitap adı üst bilgisi okunmaz")

print(f"{sum(B)}/{len(B)}")
sys.exit(0 if all(B) else 1)
