# Turkish Home Cook

**[turkishhomecook.com](https://turkishhomecook.com)** — evde pişen geleneksel Türk yemeklerinin tarifleri, İngilizce ve Türkçe.
*Traditional Turkish home-cooking recipes in English and Turkish.*

Site sade bir statik sitedir: tarifler bu depodaki Markdown dosyalarıdır, `build.py` onları sayfalara çevirir, GitHub her değişiklikte siteyi kendiliğinden yeniden yayınlar. Veritabanı, sunucu ya da üyelik yoktur.

- İngilizce sayfalar sitenin kökünde (`/recipes/...`), Türkçe sayfalar `/tr/` altında (`/tr/tarifler/...`). Her sayfanın üstündeki **TR / EN** düğmesi aynı tarifin öbür diline götürür.
- Her kategori bir Anadolu kilim motifi taşır (aşağıda). Renkler kilimlerin kök boyalarından.

---

## Yeni tarif eklemek

Her tarif `recipes/` altında kendi klasöründedir:

```
recipes/
  karniyarik/
    tr.md        ← Türkçe tarif
    en.md        ← İngilizce tarif (yoksa tarif yalnız Türkçe sitede çıkar)
    kapak.jpg    ← fotoğraf (isteğe bağlı)
```

Klasör adı adresin sonu olur (`turkishhomecook.com/recipes/karniyarik/`): küçük harf, Türkçe karakter yok, boşluk yerine tire.

### Yol 1 — GitHub'ın sitesinden (bilgisayar ya da telefon)

1. Depoda `recipes` klasörünü açın → **Add file → Create new file**.
2. Ad kutusuna `karniyarik/tr.md` yazın (`/` yazınca klasör kendiliğinden açılır).
3. [`recipes/_sablon/tr.md`](recipes/_sablon/tr.md) içeriğini kopyalayıp doldurun → **Commit changes**.
4. Aynı klasöre `en.md` ekleyin ([şablon](recipes/_sablon/en.md)). Ortak bilgiler (kategori, süreler, porsiyon) `tr.md`'den alınır; `en.md`'ye yalnız başlık, İngilizce ad, açıklama ve metin yazılır.
5. Fotoğraf için klasörde **Add file → Upload files**; dosyanın adı `kapak.jpg` olsun.
6. Bir iki dakika sonra site güncellenir. İlerlemeyi depodaki **Actions** sekmesinden izleyebilirsiniz.

### Yol 2 — Bilgisayarda

```bash
python3 build.py yeni "Karnıyarık"     # recipes/karniyarik/ klasörünü şablondan açar
python3 build.py serve                 # http://localhost:8965 — kaydettikçe yenilenir
```

Gerekli paketler: `pip install -r requirements.txt` (Jinja2, Markdown, PyYAML, Pillow). Beğenince `git add`, `git commit`, `git push`.

---

## Tarif dosyasının biçimi

Dosya, `---` satırları arasında kısa bir bilgi bloğuyla başlar; altında tarifin kendisi gelir.

```markdown
---
title: Karnıyarık
description: Kızarmış patlıcanların içi kıymalı harçla doldurulup fırında pişirilir; pilavın en sevilen eşlikçisi.
category: ana-yemekler
prep: 20
cook: 50
rest: 20
serves: 4
difficulty: orta
tags: []
date: 2026-12-01
---

Yemeği tanıtan iki üç cümle.

## Malzemeler

- 6 adet kemer patlıcan
- 300 g dana kıyma

### Sosu için

- 1 yemek kaşığı domates salçası

## Hazırlanışı

1. Patlıcanları alacalı soyun ve tuzlu suda 20 dakika bekletin.
2. ...

## Püf Noktaları

- ...
```

| Alan | Ne yazılır |
|---|---|
| `title` | Yemeğin Türkçe adı (İngilizce sayfada da Türkçe ad başlık olur) |
| `subtitle` | Yalnız `en.md`: İngilizce adı, örn. *Stuffed Aubergines* |
| `pronunciation` | Yalnız `en.md`, isteğe bağlı: okunuşu, örn. *kar-nuh-yah-ruk* |
| `description` | En çok 155 karakterlik tanıtım; kartlarda ve Google'da görünür |
| `category` | `corbalar`, `ana-yemekler`, `zeytinyaglilar`, `pilavlar`, `hamur-isleri`, `mezeler`, `kahvaltiliklar`, `tatlilar` |
| `prep`, `cook`, `rest` | Hazırlık, pişirme ve bekleme (ıslatma, soğutma) süresi, dakika |
| `serves` | Kaç kişilik; adetle ölçülenler için ayrıca `yield: yaklaşık 24 adet` |
| `difficulty` | `kolay`, `orta`, `zor` |
| `tags` | `[vejetaryen]`, `[vegan]` ya da `[]` |
| `date` | Yayın tarihi (`YYYY-AA-GG`); sıralama buna göre, en yeni başta |
| `draft` | `true` yazarsanız tarif yayına çıkmaz (yerelde görünür) |

Bölüm başlıkları: `## Malzemeler`, `## Hazırlanışı`, `## Püf Noktaları` (İngilizcede `## Ingredients`, `## Method`, `## Tips`). Malzemeler `-` ile, adımlar `1.` ile yazılır; `###` ile alt grup açılabilir ("Sosu için"). Başka bir `##` başlığı ("Servis önerisi" gibi) adımların altında kendi bölümü olarak çıkar.

Sitede okur malzemelere dokunup işaretleyebilir, biten adımı soluklaştırabilir, tarifi yazdırabilir ve pişirirken ekranın kararmasını engelleyebilir. Her tarif Google'ın tarif biçiminde (schema.org/Recipe) işaretlenir.

### Fotoğraflar

- Klasöre `kapak.jpg` (ya da `.jpeg`, `.png`, `.webp`) koymanız yeterli. Site fotoğrafı üç boya küçültüp WebP'ye çevirir, paylaşım için 1200×630 bir kopya hazırlar.
- Telefon fotoğraflarının yönü düzeltilir; **konum (GPS) ve diğer EXIF bilgileri silinir**.
- iPhone'un HEIC biçimi okunamaz: fotoğrafı JPG olarak gönderin (Ayarlar → Kamera → Biçimler → En Uyumlu).
- Fotoğrafı olmayan tarifte, kategorinin kilim motifinden bir desen görünür.
- Metnin içine adım fotoğrafı: `![Hamuru ince açın](adim-1.jpg)` — dosya aynı klasörde olmalı.

---

## Kategoriler ve motifler

| `category` | Türkçe | English | Motif |
|---|---|---|---|
| `corbalar` | Çorbalar | Soups | Su Yolu — suyun yolu, hayat ve bolluk |
| `ana-yemekler` | Ana Yemekler | Mains | Koçboynuzu — güç, yiğitlik, bereket |
| `zeytinyaglilar` | Zeytinyağlılar | Olive Oil Dishes | Hayat Ağacı — hayat ve sonsuzluk |
| `pilavlar` | Pilavlar | Pilafs | Elibelinde — ev, annelik, bereket |
| `hamur-isleri` | Hamur İşleri | Breads & Pastries | Başak — buğday ve bolluk |
| `mezeler` | Mezeler ve Salatalar | Meze & Salads | Göz — nazardan korunma |
| `kahvaltiliklar` | Kahvaltılıklar | Breakfast | Kuş — sevinç ve güzel haber |
| `tatlilar` | Tatlılar | Desserts | Yıldız — mutluluk ve talih |

Kategori adları, motif açıklamaları ve sıralama [`site.yml`](site.yml)'de; arayüz metinleri [`strings.yml`](strings.yml)'de. Motif çizimleri [`templates/partials/sprite.html`](templates/partials/sprite.html) içinde.

---

## Yayın

- [`.github/workflows/yayinla.yml`](.github/workflows/yayinla.yml): `main` dalına her gönderimde `python build.py` çalışır, çıkan `_site/` klasörü GitHub Pages'e yüklenir.
- Bir tarif dosyasında hata varsa (tanınmayan kategori, bozuk bilgi bloğu) üretim durur, **yayındaki site olduğu gibi kalır** ve GitHub size e-posta gönderir. Hata mesajı Actions sekmesinde Türkçe yazar.
- Alan adı Porkbun'da: `ALIAS @ → bsgumus.github.io`, `CNAME www → bsgumus.github.io`. HTTPS sertifikasını GitHub kendisi alır ve yeniler.
- GitHub Pages sayfaları ~10 dakika önbellekte tutar; değişikliği hemen görmek için sert yenileme (Cmd+Shift+R).

## Dosyalar

| Dosya | Ne işe yarar |
|---|---|
| `recipes/` | Tarifler (her biri bir klasör); `_sablon/` yeni tarif şablonu |
| `pages/about/` | Hakkında sayfası (`tr.md`, `en.md`) |
| `site.yml` | Site adı, adres, diller, kategoriler |
| `strings.yml` | Arayüz metinleri (iki dil) |
| `templates/` | Sayfa şablonları (Jinja2), motifler, madalyon |
| `static/` | CSS, JavaScript, simgeler, paylaşım görselleri |
| `build.py` | Siteyi üreten betik (`build`, `serve`, `yeni`) |
| `tools/gorseller.py` | Paylaşım görsellerini ve simgeleri yeniden üretir (Chrome gerekir) |
