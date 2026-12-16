# AKRAD PTT Kontrol — Yapay zekâ ajanları ve geliştiriciler için çalışma kuralları

Bu dosya, projede çalışan **her ajan** (Claude Code, Antigravity/Gemini, diğerleri) ve
geliştirici için ortak kurallardır. Claude Code `CLAUDE.md` üzerinden, Antigravity bu dosyayı
doğrudan okur. Kurallar yalnızca bu dosyada güncellenir.

## 1. Proje nedir?

Seri port (RTS/DTR) ile telsiz PTT'sini kontrol eden, test tonu, mikrofon aktarımı, RX kaydı,
çağrı işareti tanıtımı, DTMF, ses dosyası ve SSTV gönderen Windows masaüstü uygulaması
(Python + tkinter). Ayrıntılar: `README.md`.

| Dosya | İçerik |
|---|---|
| `ptt_arayuz.py` | Arayüz (sekmeler), PTT, TOT, kısayollar, ayarlar, TX kayıt defteri |
| `ses_motoru.py` | Ses aygıtları, çalma, mikrofon aktarımı, kayıt; ton/DTMF/CW üreteçleri |
| `sstv.py` | SSTV kodlayıcı (Martin M1, Scottie S1, Robot 36) |
| `telsiz_tetikleme.py` | Komut satırından basit PTT denemesi |

## 2. Çalıştırma ve derleme

```powershell
pip install -r requirements.txt
python ptt_arayuz.py
python -m PyInstaller --noconfirm ptt_arayuz.spec   # dist/AKRAD_PTT_Kontrol.exe
```

Testlerde duyulabilir ses çalınmaz (çıkış seviyesi 0 veya sahte çalma) ve gerçek port yerine
sahte port nesnesi kullanılır.

## 3. Dosya başlık açıklaması (ZORUNLU)

**Her kod dosyasının en başında** modül docstring'i bulunur ve dosya anlamlı biçimde değiştiğinde
güncellenir:

Başlık kısa bir özettir (2–5 satır):

```python
"""dosya_adi.py — ne işe yaradığı (tek cümle).
Bağlantılar: kim kullanır / neyi kullanır.
Not: varsa önemli karar veya bilinen eksik.
"""
```

`.spec`, `.ps1` gibi diğer kod/betik dosyalarında aynı başlıklar `#` yorum bloğu olarak yazılır.

## 4. Kod kuralları

- Yorumlar, arayüz ve hata metinleri **Türkçe**; tanımlayıcılar mümkün olduğunca Türkçe.
- **PTT güvenliği:** her hata yolunda ve kapanışta PTT bırakılır; port RTS/DTR düşükken açılır.
- Uzun işler (SSTV kodlama gibi) arayüzü dondurmamak için iş parçacığında yapılır; arayüz
  güncellemeleri `root.after` ile ana iş parçacığına aktarılır.
- Ayar dosyası (`ayarlar.json`), TX kaydı ve kayıtlar depoya girmez.

## 5. Ortak çalışma

- `main` her zaman çalışır durumda olmalı. Her iş kendi dalında (`ozellik/<ad>`,
  `duzeltme/<ad>`) yapılır ve Pull Request ile birleştirilir.
- Commit mesajları Türkçe, ilk satır kısa ve emir kipinde (`DTMF gönderimine duraklama ekle`).
  Yapay zekâ ajanları kendi imza satırını ekler.
- İşler GitHub Issues'ta takip edilir; işe başlayan kaydı kendine atar.
- Sürümler `vX.Y` etiketiyle verilir; EXE, GitHub sürümüne (release) eklenir. Değişiklikler
  `README.md` özellik listesine ve sürüm notuna yazılır.
- PTT davranışını değiştiren her değişiklik gerçek telsizle (veya en az sahte portla) denenir ve
  nasıl denendiği PR açıklamasına yazılır.

## 6. Oturum sonu

Anlamlı bir değişiklikten sonra `README.md` özellik listesini ve değişen dosyaların başlık
açıklamalarını güncelle; yarım kalan iş varsa README'nin sonuna "Devam eden iş" notu düş.
