# Montaj Testi (Rhino 8)

**Modeldeki parçalar birbirinin içine giriyor mu, hareket ederken çarpıyor mu? Ortak hacmi ölçen ve çakışmayı modelin üstünde gösteren Rhino 8 aracı.**

*Interference check for Rhino 8 (Python 3): measures the overlap volume of every pair of solids, also while parts rotate or slide, and marks the clashes in the model. English summary at the bottom.*

![Montaj Testi](gorseller/ana.png)

---

## Ne işe yarar?

Ekranda doğru duran bir montajda pim, deliğinden 0,2 mm kalın olabilir. Kol önde dururken sorun yoktur ama dönünce direğe çarpar. Bu hatalar gözle zor görülür ve çoğu zaman parça üretilince ortaya çıkar. Montaj Testi bütün parça çiftlerine bakar ve cevabı sayıyla verir:

1. **MontajTesti yazarsın.** Araç görünen bütün kapalı katıları alır. İstersen yalnız seçtiğin parçalara bakar.
2. **Hareketi tanımlarsın (isteğe bağlı).** Dönen ya da kayan parçaları ve ekseni modelde gösterirsin. Araç onları adım adım oynatır.
3. **“Testi çalıştır”a basarsın.** Her çiftin ortak hacmi mm³ olarak ölçülür. Uzun süren testi Esc tuşu durdurur.
4. **Çakışma modelin üstünde görünür.** Ortak hacim kırmızı, hareketli parçanın en kötü konumu turuncu çizilir. Tablodaki satıra tıklayınca görünüş oraya yaklaşır.

Parçalara dokunulmaz. İşaretler `Montaj Testi` katmanına eklenir ve tek bir **Ctrl+Z** hepsini geri alır.

| Ayar penceresi | Sonuç penceresi |
|---|---|
| ![Ayar penceresi](gorseller/ayar.png) | ![Sonuç penceresi](gorseller/sonuc.png) |

## Örnek: masa lambası

Örnek model kollu bir masa lambası. Araçlar için hazırlandı. İlk sürümdeki (`lamba_1`) hatalar, aracın ne bulduğu görülsün diye bilerek kondu. İkinci sürüm (`lamba_2`) düzeltilmiş hâli.

|  | `lamba_1` (ilk tasarım) | `lamba_2` (düzeltilmiş) |
|---|---|---|
| Duran hâlde çakışan çift | 1: Pim + Kol tutucu, 14,83 mm³ | **0** |
| Kol dönerken çarpan konum | 72 konumun 9'u (160–200°) | **0** |
| En büyük çarpma | Kol + Direk, 180°'de 697,43 mm³ | yok |

Tespit vidası bileziğe bilerek sıkı geçiyor. Bu çift sorun sayılmıyor, tabloda ayrı satırda yazıyor.

## Nasıl karar veriyor?

| Konu | Kural |
|---|---|
| Çakışma | Ortak hacim 0,02 mm³'ü geçerse yazılır. Sınır pencerede değiştirilebilir. Yüz yüze değme çakışma sayılmaz. |
| Tamamen içeride kalan parça | Rhino'nun hazır kesişim fonksiyonu (`CreateBooleanIntersection`) bu durumda boş liste verir. Araç, bir parçanın ötekinin içinde olup olmadığına ayrıca bakar. |
| Üst üste duran iki eş parça | Aynı fonksiyon bu durumda cevap vermez. Ortak hacim örnekleme noktalarıyla ölçülür ve “yaklaşık hacim” diye yazılır. |
| Dönme | Başlangıç ayarı 0–355° arasında 5 derecelik 72 konumdur. Aralık ve adım değiştirilebilir. |
| Kayma | Gösterilen yol 20 eşit adıma bölünür. |
| Bilerek sıkı geçen çift | Sonuç penceresinde “Bilerek sıkı say” ile işaretlenir. Sonraki testte sorun sayılmaz ama tabloda görünür. |

### Neye bakmıyor?

- Yalnız kapalı katıları ölçer. Açık yüzeyleri atlar ve sayısını rapora yazar.
- Hareketi adım adım dener. İki adım arasındaki çok kısa bir çarpma kaçabilir. Şüphede adımı küçült.
- Üretim hatasını hesaba katmaz. Onun için Tolerans Testi var.

> ⚠️ **Ön kontrol, mühendislik doğrulamasının yerine geçmez.** Araç, tasarımı mühendise göndermeden önce göze çarpmayan sorunları bulmak içindir.

## Kurulum ve kullanım

Gereken: **Rhino 8** (Windows). Rhino 8'in kendi Python 3'ü kullanılır, ayrıca bir şey kurmak gerekmez. Araç 8.38 sürümünde denendi, daha eski bir 8 sürümün varsa önce Rhino'yu güncelle.

1. Bu depoyu indir: **Code → Download ZIP**, sonra bir klasöre çıkar.
2. Rhino'nun komut satırına bir kez şunu yaz (yolu kendi klasörüne göre düzelt):
   ```
   _-RunPythonScript "C:\...\rhino-montaj-testi-main\kurulum.py"
   ```
   Bu komut Rhino'ya **`MontajTesti`** adında bir kısayol ekler.
3. Bundan sonra komut satırına **`MontajTesti`** yazman yeterli. Ayar penceresi açılır.

Denemek için `ornek` klasöründeki bir modeli aç. Örneklerin ayarları hazır, doğrudan çalıştırabilirsin.

- Rapor (`.txt` ve `.csv`) ve ayarlar (`.json`) modelin yanına yazılır. Model henüz kaydedilmemişse `Belgeler\RhinoTestleri` klasörü kullanılır. Aynı modelde araç yeniden açılınca son ayarlar gelir.
- Parça adı nesnenin adından, nesnenin adı yoksa katmanın adından alınır. Nesnelere ad vermek raporu okunur yapar.
- Klasörü taşırsan 2. adımı yinele. Kaldırmak için Rhino'da **Options → Aliases** listesinden `MontajTesti` satırını, sonra klasörü sil.

## Proje yapısı

```
montaj_testi.py     Araç: hesap + Eto penceresi
kurulum.py          'MontajTesti' kısayolunu ekler
testler/sinama.py   Cevabı bilinen örneklerle sınama (Rhino'da çalışır)
ornek/              Örnek masa lambası (iki sürüm) ve ayarları
gorseller/          Ekran görüntüleri
kilavuz.pdf         Resimli kullanım kılavuzu
```

## Nasıl test edildi?

- **30 karşılaştırma.** Ortak hacmi elle bulunan küpler, silindirler ve küreler. Değen yüzler, içeride kalan parça, üst üste iki eş parça, kayan küp, dönen mil, blok kopyaları ve inç birimli model de var. 30'u da doğru çıktı.
- **Gerçek kullanım.** ZIP dosyası, adında boşluk ve Türkçe harf olan bir klasöre çıkarıldı. Kurulum, kısayol, ayar penceresi ve sonuç penceresi Rhino 8.38'de sırayla denendi.
- **Geri alma.** Tek bir Undo, eklenen bütün işaretleri ve katmanı kaldırıyor.
- **Durdurma.** Esc ile yarıda kesilen test modeli değiştirmiyor.

Denemelerde bulunan ve düzeltilen hatalar:

- Sınamalar, Rhino'nun kesişim fonksiyonunun iki durumda hacim vermediğini gösterdi: içeride kalan parça ve üst üste duran iki eş parça. Araç ikisini de ayrıca ölçüyor.
- Araç kısayolla açılınca Esc tuşu testi durdurmuyordu, çünkü Rhino bu durumda Esc olayını iletmiyor. Araç artık tuşa doğrudan bakıyor.
- Hareketli parça modelde yoksa araç sessiz kalıyordu. Artık hangi parçanın eksik olduğunu yazıyor.

Sınamayı kendin çalıştırmak için Rhino'nun komut satırına `_-RunPythonScript "C:\...\rhino-montaj-testi-main\testler\sinama.py"` yaz. Açık modeline dokunmaz, geçici ve görünmeyen bir belge kullanır.

## Geliştirme notu

Bu testi kendi projelerimi kontrol etmek için **yapay zekâ destekli bir iş akışıyla (Claude Code)** Python'da yazdım. Bu depodaki sürüm, onun herkesin Rhino'da pencereden kullanabileceği hâli. Projelerime ait tasarım dosyası ya da veri içermiyor.

Yedi araçlık serinin öteki parçaları: [Dayanım Testi](https://github.com/AybarsYilmaz4/rhino-dayanim-testi), [Baskı Testi](https://github.com/AybarsYilmaz4/rhino-baski-testi), [Tolerans Testi](https://github.com/AybarsYilmaz4/rhino-tolerans-testi), [Devrilme Testi](https://github.com/AybarsYilmaz4/rhino-devrilme-testi), [Teslim Kontrolü](https://github.com/AybarsYilmaz4/rhino-teslim-kontrolu), [Model Dökümü](https://github.com/AybarsYilmaz4/rhino-model-dokumu). Hepsi bir arada: [rhino-tasarim-testleri](https://github.com/AybarsYilmaz4/rhino-tasarim-testleri).

**Aybars Yılmaz**, Endüstriyel Tasarım (İstanbul Beykent Üniversitesi)

Lisans: [MIT](LICENSE)

---

### English summary

A Rhino 8 (CPython 3) tool with a small Eto dialog. It measures the overlap volume of every pair of visible closed solids and marks each clash in the model. Parts can also be rotated or moved step by step to find clashes that only appear in motion. Fully contained and duplicated solids are measured separately, because `CreateBooleanIntersection` returns no volume for them. Verified with 30 cases that have known answers. This is a preliminary check and does not replace engineering validation. The interface and reports are in Turkish. Install by running `kurulum.py` once, then type `MontajTesti` in Rhino. MIT licensed.
