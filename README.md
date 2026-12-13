# AKRAD PTT Kontrol

Seri port (USB-Seri dönüştürücü) üzerinden RTS pinini kullanarak telsizin PTT'sini
(mandal) kontrol eden basit bir Windows masaüstü uygulaması. Telsizle ses testi için
test tonu gönderme özelliği içerir.

## Özellikler

- Bağlı COM portlarını listeleme ve seçme
- Tek tuşla TX / RX geçişi (RTS pini üzerinden)
- **Test tonu gönderme**
  - Bas: 300, 400, 500 Hz
  - Orta: 800, 1000, 1500 Hz
  - Tiz: 2000, 2500, 3000 Hz
  - Süre: 3 / 5 / 10 / 30 sn veya sürekli
  - Seviye ayarı (%5 – %100)
  - Otomatik PTT: ton başlamadan PTT basılır (300 ms TX gecikmesi), ton bitince bırakılır
  - Tarama: tüm tonları sırayla 1,5 sn'lik adımlarla gönderir (frekans tepkisi testi)

Ton, Windows'un **varsayılan ses çıkış aygıtından** çalınır. Telsize bağlı ses kartını
(ör. USB ses kartı) Windows ses ayarlarından varsayılan çıkış yapın.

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
pyinstaller ptt_arayuz.spec
```

Çıktı `dist/ptt_arayuz.exe` olarak oluşur.

## Donanım

RTS pini bir BJT transistörü sürer; transistör iletime geçince telsizin PTT hattını
toprağa çeker. `telsiz_tetikleme.py` aynı mantığı komut satırından test etmek için
basit bir örnektir (COM3, 30 sn TX).
