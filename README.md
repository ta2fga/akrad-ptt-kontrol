# AKRAD PTT Kontrol

Seri port (USB-Seri dönüştürücü) üzerinden RTS/DTR hattıyla telsizin PTT'sini (mandal)
kontrol eden, telsiz ses testleri ve gönderimleri için Windows masaüstü uygulaması.

## Özellikler

| Sekme | Özellikler |
|---|---|
| Üst kısım | Port seçimi, büyük PTT düğmesi, TX süre sayacı ve TOT geri sayımı, giriş seviye göstergesi |
| Test Tonu | Bas 300/400/500, Orta 800/1000/1500, Tiz 2000/2500/3000 Hz; süre ve seviye; tüm tonları tarama; iki ton (700+1900 Hz) doğrusallık testi |
| Mikrofon / Kayıt | Bilgisayar mikrofonundan telsize konuşma (kazanç ayarlı); telsizden gelen sesi WAV olarak kaydetme |
| Tanıtım / Gönder | Çağrı işareti tanıtımı (Mors/CW veya kayıtlı ses dosyası), gönderimlerin sonuna otomatik tanıtım; DTMF; WAV ses dosyası gönderme; SSTV resim gönderme (Martin M1, Scottie S1, Robot 36, resme çağrı işareti yazma) |
| TX Kaydı | Her yayının başlangıç zamanı, süresi ve türü; günlük toplam; `tx_kayit.csv` dosyasına kayıt |
| Ayarlar | Ses çıkış ve giriş aygıtı seçimi, PTT hattı RTS / DTR / RTS+DTR, ters mantık, açılışta otomatik bağlanma, zaman aşımı (TOT), PTT gecikmeleri |

**Kısayollar:** Boşluk tuşu basılı tutulduğu sürece TX (bas-konuş; istenirse mikrofon da aktarılır),
Esc ile her şey durur ve PTT hemen bırakılır.

**Güvenlik:** Zaman aşımı (varsayılan 180 sn) dolunca PTT kendiliğinden bırakılır. Port, telsizin
açılışta kısa süre TX'e geçmemesi için RTS/DTR düşükken açılır.

Ayarlar (`ayarlar.json`), TX kaydı (`tx_kayit.csv`) ve RX kayıtları (`kayitlar/`) uygulamanın
yanında tutulur.

> Bas tonlar 300 Hz'den başlar: telsizlerin ses bandı ~300–3000 Hz'dir, daha alçak
> frekanslar CTCSS (subton) filtresine takılır ve test için anlamlı olmaz.

## Çalıştırma

```powershell
pip install -r requirements.txt
python ptt_arayuz.py
```

## EXE oluşturma

```powershell
pip install pyinstaller
python -m PyInstaller ptt_arayuz.spec
```

Çıktı `dist/AKRAD_PTT_Kontrol.exe` olarak oluşur.

## Dosyalar

- `ptt_arayuz.py` – arayüz, PTT, TOT, kayıt defteri, ayarlar
- `ses_motoru.py` – ses aygıtları, çalma, mikrofon aktarımı, kayıt; ton, iki ton, DTMF, CW üreteçleri
- `sstv.py` – SSTV kodlayıcı (Martin M1, Scottie S1, Robot 36)
- `telsiz_tetikleme.py` – komut satırından basit PTT testi (COM3, 30 sn TX)

## Donanım

RTS (veya DTR) pini bir BJT transistörü sürer; transistör iletime geçince telsizin PTT hattını
toprağa çeker. Telsizin ses girişine bilgisayarın (veya USB ses kartının) çıkışı, ses çıkışına
ise bilgisayarın girişi bağlanır.
