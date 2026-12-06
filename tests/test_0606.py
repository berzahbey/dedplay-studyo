"""0.5.106: kapak resmi — başlık eşleştirme, internet araması (taklit), üretilen kapak, M4B/MP3'e gömme, eski kitaplar.
Hiçbir servis ya da internet çağrılmaz.
  docker run --rm -v "$PWD":/k -w /k -e PYTHONPATH=/app:/k berzahbey/dedplay-studyo:latest python tests/test_0606.py"""
import base64, io, os, random, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
kok = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.environ["STUDYO_DATA_DIR"] = os.path.join(kok, "studyo")
os.makedirs(os.environ["STUDYO_DATA_DIR"])
from PIL import Image
from app import db, kapak
db.init()
kapak.time.sleep = lambda *_: None   # testte bekleme yok

M4B = base64.b64decode('AAAAHGZ0eXBNNEEgAAACAE00QSBpc29taXNvMgAAAwdtb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAAyAABAAABAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAACMXRyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAEAAAAAAAAAyAAAAAAAAAAAAAAAAQEAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAAMgAAAQAAAEAAAAAAaltZGlhAAAAIG1kaGQAAAAAAAAAAAAAAAAAAB9AAAAKQFXEAAAAAAAtaGRscgAAAAAAAAAAc291bgAAAAAAAAAAAAAAAFNvdW5kSGFuZGxlcgAAAAFUbWluZgAAABBzbWhkAAAAAAAAAAAAAAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAAEYc3RibAAAAGpzdHNkAAAAAAAAAAEAAABabXA0YQAAAAAAAAABAAAAAAAAAAAAAQAQAAAAAB9AAAAAAAA2ZXNkcwAAAAADgICAJQABAASAgIAXQBUAAAAAAB9AAAACwwWAgIAFFYhW5QAGgICAAQIAAAAgc3R0cwAAAAAAAAACAAAAAgAABAAAAAABAAACQAAAABxzdHNjAAAAAAAAAAEAAAABAAAAAwAAAAEAAAAgc3RzegAAAAAAAAAAAAAAAwAAABUAAAAEAAAABAAAABRzdGNvAAAAAAAAAAEAAAMzAAAAGnNncGQBAAAAcm9sbAAAAAIAAAAB//8AAAAcc2JncAAAAAByb2xsAAAAAQAAAAMAAAABAAAAYnVkdGEAAABabWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAtaWxzdAAAACWpdG9vAAAAHWRhdGEAAAABAAAAAExhdmY2MC4xNi4xMDAAAAAIZnJlZQAAACVtZGF03gIATGF2YzYwLjMxLjEwMgACMEAOARggBwEYIAc=')
MP3 = base64.b64decode('SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjYwLjE2LjEwMAAAAAAAAAAAAAAA/+M4wAAAAAAAAAAAAEluZm8AAAAPAAAABQAAAkAAgICAgICAgICAgICAgICAgICAgKCgoKCgoKCgoKCgoKCgoKCgoKCgwMDAwMDAwMDAwMDAwMDAwMDAwMDg4ODg4ODg4ODg4ODg4ODg4ODg4P//////////////////////////AAAAAExhdmM2MC4zMQAAAAAAAAAAAAAAACQCwAAAAAAAAAJAvfdF8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/+MYxAAAAANIAAAAAExBTUUzLjEwMFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVMQU1FMy4xMDBVVVVVVVVVVVVV/+MYxDsAAANIAAAAAFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MYxHYAAANIAAAAAFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MYxLEAAANIAAAAAFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MYxMQAAANIAAAAAFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV')


def resim(w=400, h=600, gurultu=True):
    img = Image.new("RGB", (w, h), (30, 60, 90))
    if gurultu:
        r = random.Random(1)
        for _ in range(w * h // 40):
            img.putpixel((r.randrange(w), r.randrange(h)), (r.randrange(256),) * 3)
    b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()


# 1) başlık eşleştirme
assert kapak.baslik_tutar("Sözler", "SÖZLER")
assert kapak.baslik_tutar("Lem'alar", "Lemalar")
assert kapak.baslik_tutar("Mesnevi-i Nuriye", "Mesnevî-i Nûriye: Risale-i Nur Külliyatı")
assert kapak.baslik_tutar("Ilm-i Hal_(OCR)", "İlm-i Hal")
assert not kapak.baslik_tutar("Sözler", "Sözler Kitabı")
assert not kapak.baslik_tutar("İslam Tarihi", "Osmanlı Tarihi")
assert not kapak.baslik_tutar("Tefsir Usulü", "Hadis Usulü")

# 1b) 0.5.107: "Kitap - Yazar" adları
assert kapak.parcala("100 Soruda Tasavvuf - Abdulbaki Gölpınarlı") == ["100 Soruda Tasavvuf", "Abdulbaki Gölpınarlı"]
assert kapak.parcala("Arabi-tevilat") == ["Arabi-tevilat"]
assert kapak.parcala("A.E. Affifi -Muhyiddini İbnu’l-Arabi'nin Tasavvuf Felsefesi")[1].startswith("Muhyiddini")
assert kapak.parcala("Arzuların Tercümanı - Muhyiddin İbn Arabî (2017)") == ["Arzuların Tercümanı", "Muhyiddin İbn Arabî"]
assert kapak.sonuc_tutar("100 Soruda Tasavvuf - Abdulbaki Gölpınarlı", "100 Soruda Tasavvuf")
assert kapak.sonuc_tutar("A.E. Affifi -Muhyiddini İbnu’l-Arabi'nin Tasavvuf Felsefesi",
                         "Muhyiddini İbnu'l-Arabi'nin Tasavvuf Felsefesi", ["A. E. Affifi"])
assert kapak.sonuc_tutar("Ahlak - İbni Miskeveyh", "Ahlak", ["İbn Miskeveyh"])
assert not kapak.sonuc_tutar("Ahlak - İbni Miskeveyh", "Ahlak", ["Nurettin Topçu"])      # kısa başlık, başka yazar
assert not kapak.sonuc_tutar("100 Soruda Tasavvuf - Abdulbaki Gölpınarlı", "100 Soruda İslam")

# 1c) 0.5.108: istek başlıkları latin-1 dışı harf içermemeli (UnicodeEncodeError → hiç arama yapılamıyordu)
for k, v in kapak._UA.items():
    v.encode("latin-1")
import requests as _rq
_rq.Request("GET", "https://openlibrary.org/search.json", headers=kapak._UA,
            params={"q": kapak._sorgu("Bostan ve Gülistan'dan Seçme Öyküler - Şeyh Sad’i Şirazî")}).prepare()

# 1d) 0.5.111: seri kitabında ad alt başlıkta; yazar adı yazım hatası; tiresiz 'Yazar Kitap'
assert kapak.sonuc_tutar("Ahiret Aleminin Sırları - İmam Gazali", "İmam Gazali Külliyatı - 21", ["İmam-ı Gazali"], "Ahiret Aleminin Sırları")
assert kapak.sonuc_tutar("Ariflerin Yolu - İmam Gazali", "İmam Gazali Külliyatı - 20", ["İmam-ı Gazali"], "ARİFLERİN YOLU")
assert not kapak.sonuc_tutar("Ariflerin Yolu - İmam Gazali", "İmam Gazali Külliyatı - 15", ["İmam-ı Gazali"], "Hidayet Rehberi")
assert kapak.sonuc_tutar("Ahlak - İbni Miskevehyn", "Ahlak", ["İbn Miskeveyh"])
assert not kapak.sonuc_tutar("Ahlak - İbni Miskevehyn", "Mevlânâ Perspektifinde Ahlâk", ["Hacer Çetin"])
assert kapak.sonuc_tutar("Abdulkadir Geylani Futuhul Gayb", "Futuhul Gayb", ["Abdülkadir Geylani"])
assert not kapak.sonuc_tutar("Abdulkadir Geylani Futuhul Gayb", "Futuhul Gayb", ["Başka Yazar"])
assert not kapak.sonuc_tutar("Anadolu'nun Ruhu - Mahmud Erol Kılıç", "Keşkül Dergisi 27. Sayı", None, "Oruç ve Ramazan")

# 2) resim denetimi
assert kapak.resim_uygun(resim()) is not None
assert kapak.resim_uygun(resim(gurultu=False)) is None          # düz renk (yer tutucu)
assert kapak.resim_uygun(resim(120, 180)) is None               # çok küçük
assert kapak.resim_uygun(resim(800, 300)) is None               # yatık
assert kapak.resim_uygun(b"<html>yok</html>" * 400) is None

# 3) Google Books taklidi: başlığı tutmayan sonuç atlanır, tutan alınır
class Y:
    def __init__(s, kod=200, js=None, icerik=b""): s.status_code, s._js, s.content = kod, js, icerik
    def json(s): return s._js
istekler = []
def sahte_get(url, params=None, **kw):
    istekler.append(url)
    if "googleapis" in url:
        return Y(js={"items": [
            {"volumeInfo": {"title": "Sözler Üzerine Bir İnceleme", "imageLinks": {"thumbnail": "http://x/yanlis?zoom=1"}}},
            {"volumeInfo": {"title": "Sözler", "imageLinks": {"thumbnail": "http://x/dogru?id=1&zoom=1&edge=curl"}}}]})
    if "x/dogru" in url:
        return Y(icerik=resim())
    if "x/yanlis" in url:
        raise AssertionError("yanlış kitabın kapağı indirildi")
    return Y(404)
kapak.requests.get = sahte_get
veri, nereden = kapak.internetten("Sözler")
assert nereden.startswith("Google Books") and veri[:2] == b"\xff\xd8", nereden
assert any("zoom=0" in u and "https://" in u for u in istekler)

# 3b) "Kitap - Yazar" adıyla arama: sorguda tire yok, sonuç başlığı kitap kısmını tutuyor
sorgular = []
def sahte_get3(url, params=None, **kw):
    if "googleapis" in url:
        sorgular.append(params["q"])
        return Y(js={"items": [{"volumeInfo": {"title": "100 Soruda Tasavvuf", "authors": ["Abdülbâki Gölpınarlı"],
                                               "imageLinks": {"thumbnail": "http://x/dogru?zoom=1"}}}]})
    if "x/dogru" in url:
        return Y(icerik=resim())
    return Y(404)
kapak.requests.get = sahte_get3
assert kapak.internetten("100 Soruda Tasavvuf - Abdulbaki Gölpınarlı")[1].startswith("Google Books")
assert sorgular == ["100 Soruda Tasavvuf Abdulbaki Gölpınarlı"], sorgular

# 4) Open Library'ye düşme
def sahte_get2(url, params=None, **kw):
    if "googleapis" in url: return Y(js={})
    if "openlibrary.org/search" in url: return Y(js={"docs": [{"title": "Mesnevi", "cover_i": 42}]})
    if "covers.openlibrary.org/b/id/42-L.jpg" in url: return Y(icerik=resim())
    return Y(404)
kapak.requests.get = sahte_get2
assert kapak.internetten("Mesnevi")[1].startswith("Open Library")

# 5) hiçbir yerde yoksa üretilen kapak; önbelleğe yazılır
kapak.requests.get = lambda *a, **k: Y(404)
jid = db.create_job("Bulunmaz Kitap.pdf", "tr")
j = db.get(jid)
veri, nereden = kapak.bul(j, "Bulunmaz Kitap")
assert nereden == "üretilen kapak" and veri[:2] == b"\xff\xd8"
assert os.path.exists(os.path.join(kapak.KAPAK_DIR, f"{jid}.jpg"))
assert kapak.bul(j, "Bulunmaz Kitap")[1] == "önbellek"

# 6) M4B ve MP3'e gömme
d = os.path.join(kok, "dedplay"); os.makedirs(os.path.join(d, "M4B")); os.makedirs(os.path.join(d, "MP3", "Bulunmaz Kitap"))
m = os.path.join(d, "M4B", "Bulunmaz Kitap.m4b"); open(m, "wb").write(M4B)
p3 = os.path.join(d, "MP3", "Bulunmaz Kitap", "Bulunmaz Kitap - 001.mp3"); open(p3, "wb").write(MP3)
assert not kapak.m4b_kapagi_var(m)
kapak.ekle(j, "Bulunmaz Kitap", [m], [p3])
assert kapak.m4b_kapagi_var(m)
from mutagen.id3 import ID3
assert ID3(p3).getall("APIC")[0].data[:2] == b"\xff\xd8"

# 7) eski kitaplar: kapağı olan atlanır, olmayan (Stüdyo kaydı olmasa da, çok parçalı) eklenir
for i in (1, 2):
    open(os.path.join(d, "M4B", f"Eski Kitap - {i}.m4b"), "wb").write(M4B)
assert kapak.hepsi(dedplay=d) == 1
assert kapak.m4b_kapagi_var(os.path.join(d, "M4B", "Eski Kitap - 2.m4b"))
assert kapak.hepsi(dedplay=d) == 0                 # üretilen kapak: yeniden arandı, yine yok, dokunulmadı
assert kapak.hepsi(zorla=True, dedplay=d) == 2

# 8) önceden üretilen kapak sonradan internette bulunursa değiştirilir
def sahte_get4(url, params=None, **kw):
    if "googleapis" in url:
        return Y(js={"items": [{"volumeInfo": {"title": "Eski Kitap", "imageLinks": {"thumbnail": "http://x/eski?zoom=1"}}}]})
    if "x/eski" in url:
        return Y(icerik=resim(500, 700))
    return Y(404)
kapak.requests.get = sahte_get4
assert kapak.hepsi(dedplay=d) == 1
from mutagen.mp4 import MP4
gom = bytes(MP4(os.path.join(d, "M4B", "Eski Kitap - 1.m4b")).tags["covr"][0])
assert Image.open(io.BytesIO(gom)).size == (500, 700)
assert kapak.hepsi(dedplay=d) == 0                 # artık bulunmuş kapak: atlanır
# 9) 0.5.109: Google 429 → yeniden dener, olmazsa bu turda Google atlanır; anahtar dosyadan okunur
sayac = {"g": 0}
anahtarlar = []
def sahte_429(url, params=None, **kw):
    if "googleapis" in url:
        sayac["g"] += 1; anahtarlar.append((params or {}).get("key")); return Y(429)
    return Y(404)
kapak.requests.get = sahte_429
open(os.path.join(db.DATA_DIR, "google_books_anahtar.txt"), "w").write("ANAHTAR\n")
kapak._GOOGLE["kapali"] = False
assert kapak.internetten("Bir Kitap") is None and sayac["g"] == 3 and anahtarlar[0] == "ANAHTAR"
assert kapak.internetten("İki Kitap") is None and sayac["g"] == 3        # artık atlanıyor
assert "bu turda atlandı" in kapak.SON_DURUM[0]
# 10) 0.5.110: büyük boy yerine Google 1000×160 'resim yok' bandı verir → 128 px küçük kapak alınır
def bant():
    img = Image.new("RGB", (1000, 160), (200, 200, 200)); b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()
def sahte_kucuk(url, params=None, **kw):
    if "googleapis" in url:
        return Y(js={"items": [{"id": "ABC", "volumeInfo": {"title": "100 soruda tasavvuf", "authors": ["Abdülbâki Gölpınarlı"],
                     "imageLinks": {"thumbnail": "http://books.google.com/books/content?id=ABC&printsec=frontcover&img=1&zoom=1&edge=curl"}}}]})
    if "frontcover/ABC" in url or "fife=w1000" in url:
        return Y(icerik=bant())
    if "id=ABC" in url:
        return Y(icerik=resim(128, 198))
    return Y(404)
kapak.requests.get = sahte_kucuk
kapak._GOOGLE["kapali"] = False
veri, nereden = kapak.internetten("100 Soruda Tasavvuf - Abdulbaki Gölpınarlı")
assert nereden.startswith("Google Books (küçük)") and Image.open(io.BytesIO(veri)).size == (128, 198), nereden
assert kapak.resim_uygun(bant()) is None and kapak.resim_uygun(resim(128, 198)) is None   # varsayılan: 200 px
# 11) 0.5.113: Google'da resim yok → Kitapyurdu araması (ürün kutusu, büyük boy wi:800), yanlış kitap atlanır
KY_HTML = """<html><body><div id="product-table">
<div class="product-cr"><div class="image"><a href="https://www.kitapyurdu.com/kitap/bulanti/1.html">
<img src="https://img.kitapyurdu.com/v1/getImage/fn:1/wi:220/wh:true" alt="Bulantı"></a></div>
<div class="name"><a href="https://www.kitapyurdu.com/kitap/bulanti/1.html"><span>Bulantı</span></a></div>
<div class="author"><span>Jean Paul Sartre</span></div></div>
<div class="product-cr"><div class="image"><a href="https://www.kitapyurdu.com/kitap/varlik-ve-hiclik/2.html?path=1">
<img data-src="https://img.kitapyurdu.com/v1/getImage/fn:2/wi:220/wh:true" src="/img/bos.gif" alt="Varlık ve Hiçlik"></a></div>
<div class="name"><a href="https://www.kitapyurdu.com/kitap/varlik-ve-hiclik/2.html?path=1"><span>Varlık ve Hiçlik &amp; Fenomenolojik Ontoloji Denemesi</span></a></div>
<div class="author"><span>Jean Paul Sartre</span></div></div>
</div></body></html>"""
istek = []
def sahte_ky(url, params=None, headers=None, **kw):
    istek.append((url, params, headers))
    if "googleapis" in url:
        return Y(js={"items": [{"id": "Q", "volumeInfo": {"title": "Varlik ve Hiclik", "authors": ["Jean-Paul Sartre"]}}]})
    if "kitapyurdu.com/index.php" in url:
        y = Y(); y.text = KY_HTML; return y
    if "fn:2/wi:800" in url:
        return Y(icerik=resim(800, 1200))
    if "fn:1/" in url:
        raise AssertionError("yanlış kitap")
    return Y(404)
kapak.requests.get = sahte_ky
kapak._GOOGLE["kapali"] = False
adaylar = kapak.ky_adaylar(KY_HTML)
assert [x[0] for x in adaylar] == ["Bulantı", "Varlık ve Hiçlik & Fenomenolojik Ontoloji Denemesi"], adaylar
veri, nereden = kapak.internetten("Varlık ve Hiçlik - Jean-Paul Sartre")
assert nereden.startswith("Kitapyurdu: Varlık ve Hiçlik"), nereden
assert any("Mozilla" in (h or {}).get("User-Agent", "") for u, p, h in istek if "kitapyurdu" in u)
assert all("itunes" not in u for u, p, h in istek)

# 12) aramada resim yoksa kitabın sayfasındaki og:image; küçük Google kapağı Kitapyurdu'nunkiyle değiştirilir
SAYFA = '<html><head><meta property="og:image" content="https://img.kitapyurdu.com/v1/getImage/fn:9/wi:500/wh:true"></head></html>'
def sahte_ikisi(url, params=None, **kw):
    if "googleapis" in url:
        return Y(js={"items": [{"id": "K", "volumeInfo": {"title": "Eski Kitap",
                     "imageLinks": {"thumbnail": "http://books.google.com/books/content?id=K&zoom=1"}}}]})
    if "frontcover/K" in url or "fife=w1000" in url:
        return Y(icerik=bant())
    if "id=K" in url:
        return Y(icerik=resim(128, 190))
    if "kitapyurdu.com/index.php" in url:
        y = Y(); y.text = ('<div><a href="/kitap/eski-kitap/9.html"><span class="name">Eski Kitap</span></a></div>'
                           if ky_var["v"] else "<div></div>"); return y
    if "kitapyurdu.com/kitap/eski-kitap/9.html" in url:
        y = Y(); y.text = SAYFA; return y
    if "fn:9/wi:800" in url:
        return Y(icerik=resim(900, 1300))
    return Y(404)
ky_var = {"v": False}
kapak.requests.get = sahte_ikisi
assert kapak.internetten("Eski Kitap")[1].startswith("Google Books (küçük)")
kapak._kaydet({"id": "ad-Eski_Kitap"}, kapak.jpeg(resim(128, 190)), "Google Books (küçük): Eski Kitap")
assert kapak.hepsi(dedplay=d) == 0                 # daha iyisi yok: küçük kalır
ky_var["v"] = True
assert kapak.hepsi(dedplay=d) == 1
gom = bytes(MP4(os.path.join(d, "M4B", "Eski Kitap - 1.m4b")).tags["covr"][0])
assert Image.open(io.BytesIO(gom)).size == (900, 1300), Image.open(io.BytesIO(gom)).size
kapak.dene("Eski Kitap")
print("TAMAM test_0606")
