"""ses_motoru.py — ses aygıtları, çalma/aktarma/kayıt ve ton/DTMF/CW üreteçleri.

Bağlantılar: ptt_arayuz.py kullanır; sounddevice + numpy üzerine kuruludur. Otomatik test yok.

Ses motoru: telsize ses gönderme (TX) ve telsizden ses alma (RX) işlemleri.

Bu modül iki bölümden oluşur:

1. Üreteçler (saf fonksiyonlar, ses G/Ç yapmaz): ``sinus``, ``iki_ton``,
   ``dtmf``, ``cw``, ``wav_yukle``, ``wav_kaydet``. Hepsi ``sr`` örnekleme
   hızında, [-1, 1] aralığında float32 mono numpy dizisi döndürür.
2. ``SesMotoru`` sınıfı: seçilen çıkış aygıtına engellemeyen çalma,
   mikrofondan çıkışa aktarma (passthrough), giriş aygıtından WAV dosyasına
   kayıt ve VU göstergesi için tepe seviyesi.

İş parçacığı notu: ``SesMotoru`` metotları ana (tkinter) iş parçacığından
çağrılmak üzere tasarlanmıştır. ``bitince`` geri çağrısı ses iş parçacığına
bağlı kısa ömürlü ayrı bir iş parçacığından çağrılır; tkinter bileşenlerine
dokunacaksa ``root.after(0, ...)`` ile ana iş parçacığına aktarılmalıdır.
"""

from __future__ import annotations

import queue
import threading
import wave

import numpy as np
import sounddevice as sd

ORNEKLEME_HIZI = 48000

# Yumuşatma (fade) süreleri
_FADE_MS = 10.0
_CW_RAMPA_MS = 5.0

__all__ = [
    "ORNEKLEME_HIZI",
    "cikis_aygitlari",
    "giris_aygitlari",
    "aygitlari_yenile",
    "sinus",
    "iki_ton",
    "dtmf",
    "cw",
    "wav_yukle",
    "wav_kaydet",
    "SesMotoru",
]


# ---------------------------------------------------------------------------
# Aygıt listeleme
# ---------------------------------------------------------------------------

# MME'nin "ses eşleştiricisi" (varsayılan aygıta yönlendiren sanal aygıt)
# girdileri "Windows varsayılanı" ile aynı işi yaptığından listelenmez.
_ESLESTIRICI_ADLARI = ("sound mapper", "ses eşleştiricisi", "eşleştirici")


def _aygit_listesi(yon: str) -> list[tuple[int | None, str]]:
    """``yon`` 'cikis' veya 'giris' olabilir. Önce MME aygıtlarını listeler."""
    anahtar = "max_output_channels" if yon == "cikis" else "max_input_channels"
    sonuc: list[tuple[int | None, str]] = [(None, "Windows varsayılanı")]
    try:
        hostapiler = sd.query_hostapis()
        aygitlar = sd.query_devices()
    except Exception:
        return sonuc

    mme = None
    for i, h in enumerate(hostapiler):
        if h.get("name") == "MME":
            mme = i
            break

    for i, a in enumerate(aygitlar):
        if a.get(anahtar, 0) <= 0:
            continue
        if mme is not None and a.get("hostapi") != mme:
            continue
        ad = str(a.get("name", f"Aygıt {i}"))
        if mme is not None and any(e in ad.lower() for e in _ESLESTIRICI_ADLARI):
            continue
        try:
            api_adi = hostapiler[a["hostapi"]]["name"]
        except Exception:
            api_adi = "?"
        sonuc.append((i, f"{ad} ({api_adi})"))
    return sonuc


def cikis_aygitlari() -> list[tuple[int | None, str]]:
    """Çıkış yapabilen aygıtlar: [(indeks, "ad (hostapi)"), ...].

    İlk eleman her zaman ``(None, "Windows varsayılanı")`` olur. Windows'ta
    tekrarları önlemek için yalnızca MME aygıtları listelenir.
    """
    return _aygit_listesi("cikis")


def giris_aygitlari() -> list[tuple[int | None, str]]:
    """Giriş yapabilen aygıtlar: [(indeks, "ad (hostapi)"), ...].

    İlk eleman her zaman ``(None, "Windows varsayılanı")`` olur.
    """
    return _aygit_listesi("giris")


def aygitlari_yenile() -> None:
    """PortAudio'yu yeniden başlatarak aygıt listesini tazeler.

    Sonradan takılan USB ses kartlarını görmek için kullanılır. DİKKAT:
    yalnızca hiçbir akış açık değilken çağrılmalıdır (önce
    ``SesMotoru.kapat()``). Yenilemeden sonra aygıt indeksleri değişebilir.
    """
    sd._terminate()
    sd._initialize()


# ---------------------------------------------------------------------------
# Üreteçler (saf fonksiyonlar)
# ---------------------------------------------------------------------------

def _yumusat(x: np.ndarray, ms: float, sr: int) -> np.ndarray:
    """Dizinin başına ve sonuna yükselen kosinüs (raised-cosine) rampası uygular.

    Yerinde değiştirir ve aynı diziyi döndürür.
    """
    n = len(x)
    r = min(int(round(sr * ms / 1000.0)), n // 2)
    if r > 0:
        rampa = (0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)).astype(np.float32)
        x[:r] *= rampa
        x[n - r:] *= rampa[::-1]
    return x


def _ornek_sayisi(sure: float, sr: int) -> int:
    return max(0, int(round(float(sure) * sr)))


def _ton(frekanslar, genlikler, n: int, sr: int) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / sr
    x = np.zeros(n, dtype=np.float64)
    for f, g in zip(frekanslar, genlikler):
        x += g * np.sin(2.0 * np.pi * float(f) * t)
    return x.astype(np.float32)


def sinus(frekans, sure, seviye=0.5, sr=ORNEKLEME_HIZI) -> np.ndarray:
    """``frekans`` Hz, ``sure`` saniyelik sinüs; 10 ms yumuşak giriş/çıkışlı."""
    n = _ornek_sayisi(sure, sr)
    x = _ton([frekans], [float(seviye)], n, sr)
    return np.clip(_yumusat(x, _FADE_MS, sr), -1.0, 1.0)


def iki_ton(f1=700, f2=1900, sure=5.0, seviye=0.5, sr=ORNEKLEME_HIZI) -> np.ndarray:
    """İki ton testi: her biri ``seviye/2`` genlikli iki sinüsün toplamı.

    Tepe değeri ``seviye`` değerini aşmaz. 10 ms yumuşak giriş/çıkışlı.
    """
    n = _ornek_sayisi(sure, sr)
    g = float(seviye) / 2.0
    x = _ton([f1, f2], [g, g], n, sr)
    return np.clip(_yumusat(x, _FADE_MS, sr), -1.0, 1.0)


# DTMF: karakter -> (alçak grup Hz, yüksek grup Hz)
DTMF_FREKANSLARI = {
    "1": (697, 1209), "2": (697, 1336), "3": (697, 1477), "A": (697, 1633),
    "4": (770, 1209), "5": (770, 1336), "6": (770, 1477), "B": (770, 1633),
    "7": (852, 1209), "8": (852, 1336), "9": (852, 1477), "C": (852, 1633),
    "*": (941, 1209), "0": (941, 1336), "#": (941, 1477), "D": (941, 1633),
}


def dtmf(dizi: str, ton_ms=100, bosluk_ms=80, seviye=0.5, sr=ORNEKLEME_HIZI) -> np.ndarray:
    """DTMF dizisi üretir.

    Geçerli karakterler: 0-9, *, #, A-D (büyük/küçük harf fark etmez).
    Boşluk karakteri 300 ms sessizlik ekler. Ardışık tonlar arasına
    ``bosluk_ms`` sessizlik konur (en sona konmaz). Her ton 10 ms yumuşak
    giriş/çıkışlıdır ve iki bileşenin her biri ``seviye/2`` genliğindedir.
    Geçersiz karakterde ``ValueError`` yükseltir.
    """
    dizi = str(dizi).upper()
    for ch in dizi:
        if ch != " " and ch not in DTMF_FREKANSLARI:
            raise ValueError(f"Geçersiz DTMF karakteri: {ch!r}")

    n_ton = _ornek_sayisi(ton_ms / 1000.0, sr)
    bosluk = np.zeros(_ornek_sayisi(bosluk_ms / 1000.0, sr), dtype=np.float32)
    duraklama = np.zeros(_ornek_sayisi(0.3, sr), dtype=np.float32)
    g = float(seviye) / 2.0

    parcalar: list[np.ndarray] = []
    onceki_ton = False
    for ch in dizi:
        if ch == " ":
            parcalar.append(duraklama)
            onceki_ton = False
            continue
        if onceki_ton:
            parcalar.append(bosluk)
        f_alt, f_ust = DTMF_FREKANSLARI[ch]
        parcalar.append(_yumusat(_ton([f_alt, f_ust], [g, g], n_ton, sr), _FADE_MS, sr))
        onceki_ton = True

    if not parcalar:
        return np.zeros(0, dtype=np.float32)
    return np.clip(np.concatenate(parcalar), -1.0, 1.0).astype(np.float32)


# Mors alfabesi
MORS = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.",
    "G": "--.", "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..",
    "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    "/": "-..-.", "?": "..--..", ".": ".-.-.-", ",": "--..--", "=": "-...-",
    "-": "-....-", "+": ".-.-.", "@": ".--.-.",
}

_TURKCE_ASCII = str.maketrans({
    "Ç": "C", "ç": "C", "Ğ": "G", "ğ": "G", "İ": "I", "ı": "I", "i": "I",
    "Ö": "O", "ö": "O", "Ş": "S", "ş": "S", "Ü": "U", "ü": "U",
})


def cw(metin: str, wpm=18, frekans=700, seviye=0.5, sr=ORNEKLEME_HIZI) -> np.ndarray:
    """Metni Mors (CW) tonuna çevirir.

    Zamanlama standart PARIS'tir: nokta = 1.2/wpm s, çizgi = 3 nokta,
    işaret arası 1, harf arası 3, kelime arası 7 nokta. Her işaret, tuş
    tıklamasını önlemek için 5 ms yükselen kosinüs rampalıdır.

    Kural: çıktı, son karakterden sonra her zaman bir kelime arası (7 nokta)
    sessizlikle biter; böylece "PARIS" tam 50 nokta sürer (20 wpm'de 3.0 s).
    Ardışık boşluklar tek kelime arası sayılır; baştaki boşluklar yok sayılır.
    Türkçe harfler ASCII karşılığına çevrilir; bilinmeyen karakterler atlanır.
    """
    nokta = _ornek_sayisi(1.2 / float(wpm), sr)
    metin = str(metin).translate(_TURKCE_ASCII).upper()

    # Nokta birimi cinsinden (açık mı, uzunluk) listesi
    olaylar: list[tuple[bool, int]] = []
    kelime_bekliyor = False
    for ch in metin:
        if ch.isspace():
            if olaylar:
                kelime_bekliyor = True
            continue
        kod = MORS.get(ch)
        if kod is None:
            continue
        if olaylar:
            # Önceki harften sonra zaten 3 birim harf arası var; kelime için +4
            if kelime_bekliyor:
                olaylar.append((False, 4))
        kelime_bekliyor = False
        for j, isaret in enumerate(kod):
            if j > 0:
                olaylar.append((False, 1))
            olaylar.append((True, 1 if isaret == "." else 3))
        olaylar.append((False, 3))  # harf arası
    if not olaylar:
        return np.zeros(0, dtype=np.float32)
    olaylar.append((False, 4))  # son kelime arası (3 + 4 = 7)

    toplam = sum(u for _, u in olaylar) * nokta
    x = np.zeros(toplam, dtype=np.float32)
    nokta_ton = _yumusat(_ton([frekans], [float(seviye)], nokta, sr), _CW_RAMPA_MS, sr)
    cizgi_ton = _yumusat(_ton([frekans], [float(seviye)], 3 * nokta, sr), _CW_RAMPA_MS, sr)
    konum = 0
    for acik, u in olaylar:
        n = u * nokta
        if acik:
            x[konum:konum + n] = nokta_ton if u == 1 else cizgi_ton
        konum += n
    return np.clip(x, -1.0, 1.0)


def wav_yukle(yol: str, sr=ORNEKLEME_HIZI) -> np.ndarray:
    """WAV dosyasını okur, mono float32 [-1, 1] dizisine çevirir.

    Desteklenen biçimler: 8/16/24/32 bit tamsayı PCM, mono veya çok kanallı
    (kanalların ortalaması alınır). Örnekleme hızı farklıysa ``np.interp``
    ile doğrusal olarak ``sr`` hızına dönüştürülür. Genlik yalnızca tamsayı
    aralığından [-1, 1] aralığına ölçeklenir (tepe normalizasyonu yapılmaz).
    """
    try:
        with wave.open(str(yol), "rb") as w:
            kanal = w.getnchannels()
            genislik = w.getsampwidth()
            kaynak_sr = w.getframerate()
            ham = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as e:
        raise ValueError(f"WAV dosyası okunamadı (yalnızca tamsayı PCM desteklenir): {e}") from e

    if genislik == 1:
        x = (np.frombuffer(ham, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif genislik == 2:
        x = np.frombuffer(ham, dtype="<i2").astype(np.float32) / 32768.0
    elif genislik == 3:
        b = np.frombuffer(ham, dtype=np.uint8)
        b = b[: len(b) - len(b) % 3].reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / float(1 << 23)
    elif genislik == 4:
        x = (np.frombuffer(ham, dtype="<i4").astype(np.float64) / float(1 << 31)).astype(np.float32)
    else:
        raise ValueError(f"Desteklenmeyen örnek genişliği: {genislik * 8} bit")

    if kanal > 1:
        x = x[: len(x) - len(x) % kanal].reshape(-1, kanal).mean(axis=1)

    if kaynak_sr != sr and len(x) > 0:
        yeni_n = int(round(len(x) * sr / kaynak_sr))
        t_yeni = np.arange(yeni_n, dtype=np.float64) * (kaynak_sr / sr)
        x = np.interp(t_yeni, np.arange(len(x), dtype=np.float64), x)

    return np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)


def wav_kaydet(yol: str, veri: np.ndarray, sr=ORNEKLEME_HIZI) -> None:
    """Veriyi 16 bit mono PCM WAV olarak kaydeder (çok kanallıysa ortalama alınır)."""
    x = np.asarray(veri, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    with wave.open(str(yol), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(_int16_bayt(x))


def _int16_bayt(x: np.ndarray) -> bytes:
    return (np.clip(x, -1.0, 1.0) * 32767.0).round().astype("<i2").tobytes()


# ---------------------------------------------------------------------------
# Akış yardımcıları
# ---------------------------------------------------------------------------

def _aygit_bilgisi(aygit: int | None, tur: str) -> dict:
    try:
        return dict(sd.query_devices(aygit, kind=tur) if aygit is None else sd.query_devices(aygit))
    except Exception as e:
        raise RuntimeError(f"Ses aygıtı bulunamadı ({aygit}): {e}") from e


def _cikis_akimi_ac(aygit: int | None, callback, finished_callback=None, latency="high"):
    """Çıkış akışını açıp başlatır. Mono veri tüm kanallara kopyalanır."""
    bilgi = _aygit_bilgisi(aygit, "output")
    en_cok = int(bilgi.get("max_output_channels", 0))
    if en_cok <= 0:
        raise RuntimeError(f"Seçilen aygıt çıkış desteklemiyor: {bilgi.get('name', aygit)}")
    son_hata = None
    for kanal in dict.fromkeys((min(2, en_cok), 1, en_cok)):
        akim = None
        try:
            akim = sd.OutputStream(
                samplerate=ORNEKLEME_HIZI, device=aygit, channels=kanal,
                dtype="float32", callback=callback,
                finished_callback=finished_callback, latency=latency,
            )
            akim.start()
            return akim
        except Exception as e:
            son_hata = e
            if akim is not None:
                try:
                    akim.close()
                except Exception:
                    pass
    raise RuntimeError(f"Çıkış aygıtı açılamadı ({bilgi.get('name', aygit)}): {son_hata}")


def _giris_akimi_ac(aygit: int | None, callback):
    """Giriş akışını açıp başlatır (önce 1 kanal denenir)."""
    bilgi = _aygit_bilgisi(aygit, "input")
    en_cok = int(bilgi.get("max_input_channels", 0))
    if en_cok <= 0:
        raise RuntimeError(f"Seçilen aygıt giriş desteklemiyor: {bilgi.get('name', aygit)}")
    son_hata = None
    for kanal in dict.fromkeys((1, min(2, en_cok), en_cok)):
        akim = None
        try:
            akim = sd.InputStream(
                samplerate=ORNEKLEME_HIZI, device=aygit, channels=kanal,
                dtype="float32", callback=callback, blocksize=1024, latency="low",
            )
            akim.start()
            return akim
        except Exception as e:
            son_hata = e
            if akim is not None:
                try:
                    akim.close()
                except Exception:
                    pass
    raise RuntimeError(f"Giriş aygıtı açılamadı ({bilgi.get('name', aygit)}): {son_hata}")


def _akimi_kapat(akim) -> None:
    if akim is None:
        return
    try:
        akim.abort()
    except Exception:
        pass
    try:
        akim.close()
    except Exception:
        pass


class _HalkaTampon:
    """Giriş ve çıkış akışları arasında küçük, kilitli halka tampon.

    Çıkış, ``onyukleme`` kadar örnek birikene kadar sessizlik verir; tampon
    taşarsa en eski örnekler atılır (gecikme sınırlı kalır).
    """

    def __init__(self, kapasite: int, onyukleme: int):
        self._buf = np.zeros(kapasite, dtype=np.float32)
        self._kap = kapasite
        self._on = onyukleme
        self._r = 0
        self._dolu = 0
        self._hazir = False
        self._kilit = threading.Lock()

    def yaz(self, x: np.ndarray) -> None:
        with self._kilit:
            n = len(x)
            if n >= self._kap:
                x = x[-self._kap:]
                n = self._kap
            tasan = self._dolu + n - self._kap
            if tasan > 0:
                self._r = (self._r + tasan) % self._kap
                self._dolu -= tasan
            w = (self._r + self._dolu) % self._kap
            ilk = min(n, self._kap - w)
            self._buf[w:w + ilk] = x[:ilk]
            if ilk < n:
                self._buf[: n - ilk] = x[ilk:]
            self._dolu += n

    def oku(self, n: int) -> np.ndarray:
        cikti = np.zeros(n, dtype=np.float32)
        with self._kilit:
            if not self._hazir:
                if self._dolu < self._on:
                    return cikti
                self._hazir = True
            k = min(n, self._dolu)
            ilk = min(k, self._kap - self._r)
            cikti[:ilk] = self._buf[self._r:self._r + ilk]
            if ilk < k:
                cikti[ilk:k] = self._buf[: k - ilk]
            self._r = (self._r + k) % self._kap
            self._dolu -= k
            if self._dolu == 0:
                self._hazir = False  # boşaldı; yeniden ön yükleme bekle
        return cikti


class _GirisYoneticisi:
    """Tek bir InputStream'i birden çok abone (kayıt, mikrofon, dinleme) arasında paylaşır."""

    def __init__(self):
        self._kilit = threading.RLock()
        self._akim = None
        self._aygit = None
        self._aboneler: dict[str, object] = {}
        self.tepe = 0.0

    def _callback(self, indata, frames, time_info, status):
        try:
            if indata.shape[1] == 1:
                mono = indata[:, 0].copy()
            else:
                mono = indata.mean(axis=1).astype(np.float32)
            self.tepe = float(np.max(np.abs(mono))) if len(mono) else 0.0
            for fn in tuple(self._aboneler.values()):
                try:
                    fn(mono)
                except Exception:
                    pass
        except Exception:
            pass

    def abone_ol(self, ad: str, fn, aygit: int | None) -> None:
        with self._kilit:
            yeni = dict(self._aboneler)
            yeni[ad] = fn
            if self._akim is not None and self._aygit == aygit:
                self._aboneler = yeni
                return
            # Akış yok ya da aygıt değişti: (yeniden) aç
            eski = self._akim
            self._akim = None
            _akimi_kapat(eski)
            self._aboneler = yeni
            try:
                self._akim = _giris_akimi_ac(aygit, self._callback)
                self._aygit = aygit
            except Exception:
                yeni = dict(self._aboneler)
                yeni.pop(ad, None)
                self._aboneler = yeni
                if yeni:
                    # Diğer aboneler için eski aygıtı yeniden açmayı dene
                    try:
                        self._akim = _giris_akimi_ac(self._aygit, self._callback)
                    except Exception:
                        self._akim = None
                        self._aboneler = {}
                raise

    def ayril(self, ad: str) -> None:
        with self._kilit:
            if ad not in self._aboneler:
                return
            yeni = dict(self._aboneler)
            yeni.pop(ad, None)
            self._aboneler = yeni
            if not yeni:
                eski = self._akim
                self._akim = None
                _akimi_kapat(eski)
                self.tepe = 0.0

    def abone_mi(self, ad: str) -> bool:
        return ad in self._aboneler

    def acik(self) -> bool:
        return self._akim is not None


class _Calma:
    """Tek bir çalma işleminin durumu (ses iş parçacığı ile paylaşılır)."""

    __slots__ = ("veri", "konum", "dongu", "bitince", "iptal", "bitti", "aktif", "akim")

    def __init__(self, veri, dongu, bitince):
        self.veri = veri
        self.konum = 0
        self.dongu = dongu
        self.bitince = bitince
        self.iptal = False
        self.bitti = False
        self.aktif = True
        self.akim = None


# ---------------------------------------------------------------------------
# Ses motoru
# ---------------------------------------------------------------------------

class SesMotoru:
    """Çalma, mikrofon aktarma ve kayıt işlemlerini yöneten motor.

    Öznitelikler:
        cikis_aygiti: Çıkış aygıt indeksi (None = Windows varsayılanı).
        giris_aygiti: Giriş aygıt indeksi (None = Windows varsayılanı).
        ses_seviyesi: Çıkışa uygulanan genel kazanç (varsayılan 1.0). Çalma
            ve mikrofon aktarma sırasında anında etkilidir.

    Aygıt değişiklikleri bir sonraki ``cal`` / ``mikrofon_baslat`` /
    ``kayit_baslat`` çağrısında geçerli olur.
    """

    def __init__(self):
        self.cikis_aygiti: int | None = None
        self.giris_aygiti: int | None = None
        self.ses_seviyesi: float = 1.0
        self._kilit = threading.RLock()
        self._calma: _Calma | None = None
        self._giris = _GirisYoneticisi()
        # Mikrofon aktarma
        self._mik_akim = None
        self._mik_tampon: _HalkaTampon | None = None
        # Kayıt
        self._kayit_wav = None
        self._kayit_kuyruk: queue.Queue | None = None
        self._kayit_is = None
        self._kayit_kare = 0
        self._kayit_hata: Exception | None = None

    # ----------------------------------------------------------- çalma
    def cal(self, veri: np.ndarray, dongu=False, bitince=None) -> None:
        """Veriyi ``cikis_aygiti`` üzerinden engellemeden çalar.

        Önceki çalma ve mikrofon aktarma önce durdurulur. ``dongu=True`` ise
        tampon kesintisiz döngüyle tekrarlanır. ``bitince`` çalma doğal olarak
        bittiğinde (``dur()`` ile değil) bir kez, ayrı bir iş parçacığından
        çağrılır. Akış açılamazsa ``RuntimeError`` yükseltir.
        """
        x = np.asarray(veri, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(axis=1).astype(np.float32)
        x = np.ascontiguousarray(x)
        with self._kilit:
            self._calmayi_durdur()
            self._mikrofonu_kapat()
            calma = _Calma(x, bool(dongu) and len(x) > 0, bitince)
            calma.akim = _cikis_akimi_ac(
                self.cikis_aygiti,
                self._calma_callback_olustur(calma),
                finished_callback=self._bitis_callback_olustur(calma),
            )
            self._calma = calma

    def _calma_callback_olustur(self, calma: _Calma):
        def callback(outdata, frames, time_info, status):
            try:
                veri = calma.veri
                L = len(veri)
                kazanc = float(self.ses_seviyesi)
                if calma.iptal or L == 0:
                    outdata.fill(0)
                    calma.bitti = not calma.iptal
                    raise sd.CallbackStop
                if calma.dongu:
                    parca = np.take(veri, np.arange(calma.konum, calma.konum + frames), mode="wrap")
                    calma.konum = (calma.konum + frames) % L
                    k = frames
                else:
                    parca = veri[calma.konum:calma.konum + frames]
                    k = len(parca)
                    calma.konum += k
                if kazanc != 1.0:
                    parca = np.clip(parca * kazanc, -1.0, 1.0)
                outdata[:k] = parca[:, None]
                if k < frames:
                    outdata[k:] = 0
                if not calma.dongu and calma.konum >= L:
                    calma.bitti = True
                    raise sd.CallbackStop
            except sd.CallbackStop:
                raise
            except Exception:
                try:
                    outdata.fill(0)
                except Exception:
                    pass
        return callback

    @staticmethod
    def _bitis_callback_olustur(calma: _Calma):
        def bitis():
            try:
                calma.aktif = False
                if calma.bitti and not calma.iptal and calma.bitince is not None:
                    fn = calma.bitince

                    def cagir():
                        try:
                            fn()
                        except Exception:
                            pass

                    threading.Thread(target=cagir, name="ses_bitince", daemon=True).start()
            except Exception:
                pass
        return bitis

    def _calmayi_durdur(self) -> None:
        calma = self._calma
        self._calma = None
        if calma is not None:
            calma.iptal = True
            _akimi_kapat(calma.akim)
            calma.aktif = False

    def caliyor(self) -> bool:
        """Şu anda bir tampon çalınıyor mu?"""
        calma = self._calma
        return calma is not None and calma.aktif

    def dur(self) -> None:
        """Çalmayı ve mikrofon aktarmayı durdurur. Her zaman güvenle çağrılabilir."""
        with self._kilit:
            self._calmayi_durdur()
            self._mikrofonu_kapat()

    def ilerleme(self) -> float:
        """Geçerli tamponun çalınan kısmı (saniye). Döngüde tampon içindeki konumdur."""
        calma = self._calma
        if calma is None:
            return 0.0
        return float(calma.konum) / ORNEKLEME_HIZI

    # ----------------------------------------------------------- mikrofon
    def mikrofon_baslat(self, kazanc=1.0) -> None:
        """Giriş aygıtından çıkış aygıtına canlı aktarmayı başlatır (~50-200 ms gecikme).

        Geçerli çalma önce durdurulur. Kayıt açıksa aynı giriş akışı paylaşılır.
        Aygıt açılamazsa ``RuntimeError`` yükseltir.
        """
        with self._kilit:
            self._calmayi_durdur()
            self._mikrofonu_kapat()
            tampon = _HalkaTampon(int(0.2 * ORNEKLEME_HIZI), int(0.04 * ORNEKLEME_HIZI))
            k = float(kazanc)

            def girisi_al(mono):
                tampon.yaz(np.clip(mono * k, -1.0, 1.0) if k != 1.0 else mono)

            def cikis_callback(outdata, frames, time_info, status):
                try:
                    parca = tampon.oku(frames)
                    kz = float(self.ses_seviyesi)
                    if kz != 1.0:
                        parca = np.clip(parca * kz, -1.0, 1.0)
                    outdata[:] = parca[:, None]
                except Exception:
                    try:
                        outdata.fill(0)
                    except Exception:
                        pass

            self._mik_tampon = tampon
            self._mik_akim = _cikis_akimi_ac(self.cikis_aygiti, cikis_callback, latency="low")
            try:
                self._giris.abone_ol("mikrofon", girisi_al, self.giris_aygiti)
            except Exception:
                _akimi_kapat(self._mik_akim)
                self._mik_akim = None
                self._mik_tampon = None
                raise

    def _mikrofonu_kapat(self) -> None:
        self._giris.ayril("mikrofon")
        akim = self._mik_akim
        self._mik_akim = None
        self._mik_tampon = None
        _akimi_kapat(akim)

    def mikrofon_durdur(self) -> None:
        """Mikrofon aktarmayı durdurur (idempotent)."""
        with self._kilit:
            self._mikrofonu_kapat()

    def mikrofon_acik(self) -> bool:
        return self._mik_akim is not None

    # ----------------------------------------------------------- dinleme / seviye
    def dinleme_baslat(self) -> None:
        """Yalnızca VU göstergesi için giriş aygıtını dinler (kayıt yapmaz)."""
        with self._kilit:
            self._giris.abone_ol("dinleme", lambda mono: None, self.giris_aygiti)

    def dinleme_durdur(self) -> None:
        with self._kilit:
            self._giris.ayril("dinleme")

    def dinleme_acik(self) -> bool:
        return self._giris.abone_mi("dinleme")

    def seviye(self) -> float:
        """Son giriş bloğunun tepe seviyesi (0..1). Giriş kapalıyken 0."""
        if not self._giris.acik():
            return 0.0
        return min(1.0, float(self._giris.tepe))

    # ----------------------------------------------------------- kayıt
    def kayit_baslat(self, yol: str) -> None:
        """``giris_aygiti`` sesini 16 bit mono WAV dosyasına akış halinde kaydeder.

        Ses bloğu kuyruğa atılır, ayrı bir yazıcı iş parçacığı diske yazar.
        Zaten kayıt varsa veya dosya/aygıt açılamazsa ``RuntimeError`` yükseltir.
        """
        with self._kilit:
            if self._kayit_wav is not None:
                raise RuntimeError("Kayıt zaten açık.")
            try:
                wav = wave.open(str(yol), "wb")
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(ORNEKLEME_HIZI)
            except Exception as e:
                raise RuntimeError(f"Kayıt dosyası açılamadı: {e}") from e

            kuyruk: queue.Queue = queue.Queue()
            self._kayit_wav = wav
            self._kayit_kuyruk = kuyruk
            self._kayit_kare = 0
            self._kayit_hata = None

            def yazici():
                while True:
                    parca = kuyruk.get()
                    if parca is None:
                        break
                    if self._kayit_hata is not None:
                        continue
                    try:
                        wav.writeframes(_int16_bayt(parca))
                        self._kayit_kare += len(parca)
                    except Exception as e:  # disk dolu vb.
                        self._kayit_hata = e

            self._kayit_is = threading.Thread(target=yazici, name="ses_kayit", daemon=True)
            self._kayit_is.start()

            try:
                self._giris.abone_ol("kayit", kuyruk.put_nowait, self.giris_aygiti)
            except Exception:
                self._kayidi_kapat()
                raise

    def _kayidi_kapat(self) -> float | None:
        if self._kayit_wav is None:
            return None
        self._giris.ayril("kayit")
        if self._kayit_kuyruk is not None:
            self._kayit_kuyruk.put(None)
        if self._kayit_is is not None:
            self._kayit_is.join(timeout=5.0)
        try:
            self._kayit_wav.close()
        except Exception:
            pass
        sure = self._kayit_kare / ORNEKLEME_HIZI
        self._kayit_wav = None
        self._kayit_kuyruk = None
        self._kayit_is = None
        return sure

    def kayit_durdur(self) -> float | None:
        """Kaydı durdurur, dosyayı kapatır; kayıt süresini (s) döndürür. Kayıt yoksa None."""
        with self._kilit:
            return self._kayidi_kapat()

    def kayit_acik(self) -> bool:
        return self._kayit_wav is not None

    def kayit_hatasi(self) -> Exception | None:
        """Kayıt sırasında diske yazma hatası olduysa onu döndürür."""
        return self._kayit_hata

    # ----------------------------------------------------------- genel
    def kapat(self) -> None:
        """Tüm akışları (çalma, mikrofon, dinleme, kayıt) durdurur."""
        with self._kilit:
            self._calmayi_durdur()
            self._mikrofonu_kapat()
            self._kayidi_kapat()
            self._giris.ayril("dinleme")
