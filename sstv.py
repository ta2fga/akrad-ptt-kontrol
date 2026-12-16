"""sstv.py — görüntüden SSTV sesi üreten kodlayıcı (ptt_arayuz.py çağırır).

Bilinen eksik: otomatik test yok; alıcı tarafında elle doğrulanır.

SSTV kodlayıcı (görüntü -> ses).

Desteklenen modlar: Martin M1, Scottie S1, Robot 36.

Sentez faz-sürekli FM ile yapılır: her örnek için anlık frekans bulunur,
faz bu frekanslardan biriktirilir (tonlar arasında faz asla sıfırlanmaz).
Zamanlama, her pikselin tam (kesirli) süresi üzerinden biriktirilen zaman
sınırlarından hesaplanır; böylece piksel başına yuvarlama yapılmaz ve
alıcıda eğiklik (slant) oluşmaz.

Frekans eşlemesi: 1500 Hz = siyah, 2300 Hz = beyaz, senkron 1200 Hz.

Kullanım:
    import sstv
    img = sstv.goruntu_hazirla("foto.jpg", "Martin M1", metin="TA2FGA")
    ses = sstv.kodla(img, "Martin M1", sr=48000)   # float32, [-1, 1]
"""

from __future__ import annotations

import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

__all__ = ["MODLAR", "mod_bilgisi", "goruntu_hazirla", "kodla"]

MODLAR = ["Martin M1", "Scottie S1", "Robot 36"]

# Frekans sabitleri (Hz)
_F_SIYAH = 1500.0
_F_BEYAZ = 2300.0
_F_SYNC = 1200.0
_F_LEADER = 1900.0
_F_VIS_1 = 1100.0
_F_VIS_0 = 1300.0

# Mod tanımları (süreler milisaniye cinsinden)
_MODLAR = {
    "Martin M1": {
        "vis": 44, "genislik": 320, "yukseklik": 256,
        "sync": 4.862, "porch": 0.572, "ayirici": 0.572, "tarama": 146.432,
    },
    "Scottie S1": {
        "vis": 60, "genislik": 320, "yukseklik": 256,
        "sync": 9.0, "porch": 1.5, "ayirici": 1.5, "tarama": 138.240,
    },
    "Robot 36": {
        "vis": 8, "genislik": 320, "yukseklik": 240,
        "sync": 9.0, "porch": 3.0, "ayirici": 4.5, "porch2": 1.5,
        "y_tarama": 88.0, "c_tarama": 44.0,
    },
}


def _mod_al(mod: str) -> dict:
    """Mod adını doğrular ve tanımını döndürür."""
    if mod not in _MODLAR:
        raise ValueError(f"Bilinmeyen SSTV modu: {mod!r}. Geçerli: {MODLAR}")
    return _MODLAR[mod]


def _satir_suresi_ms(mod: str) -> float:
    """Bir tarama satırının süresi (ms)."""
    m = _mod_al(mod)
    if mod == "Martin M1":
        return m["sync"] + m["porch"] + 3 * (m["tarama"] + m["ayirici"])
    if mod == "Scottie S1":
        return 3 * m["tarama"] + 2 * m["ayirici"] + m["sync"] + m["porch"]
    # Robot 36
    return m["sync"] + m["porch"] + m["y_tarama"] + m["ayirici"] + m["porch2"] + m["c_tarama"]


def _baslik_suresi_ms(vox: bool = True) -> float:
    """VOX/kalibrasyon başlığı + VIS kodunun süresi (ms)."""
    sure = 10 * 30.0  # başlangıç biti + 7 veri + parite + bitiş biti
    if vox:
        sure += 300.0 + 10.0 + 300.0
    return sure


def mod_bilgisi(mod: str) -> dict:
    """Mod hakkında bilgi döndürür.

    Dönen sözlük: {"genislik", "yukseklik", "sure_sn", "vis", "satir_ms"}.
    "sure_sn", VOX başlığı ve VIS dahil yaklaşık toplam süredir (saniye).
    """
    m = _mod_al(mod)
    satir = _satir_suresi_ms(mod)
    goruntu_ms = satir * m["yukseklik"]
    if mod == "Scottie S1":
        goruntu_ms += m["sync"]  # yalnızca bir kez gönderilen ilk senkron darbesi
    toplam = (goruntu_ms + _baslik_suresi_ms(True)) / 1000.0
    return {
        "genislik": m["genislik"],
        "yukseklik": m["yukseklik"],
        "sure_sn": round(toplam, 2),
        "vis": m["vis"],
        "satir_ms": satir,
    }


# ---------------------------------------------------------------------------
# Görüntü hazırlama
# ---------------------------------------------------------------------------

def _font_yukle(boyut: int):
    """Okunaklı kalın bir TrueType font dener; bulunamazsa varsayılan font."""
    adaylar = ["arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"]
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for ad in adaylar:
        for yol in (ad, os.path.join(windir, "Fonts", ad)):
            try:
                return ImageFont.truetype(yol, boyut)
            except (OSError, IOError):
                continue
    try:
        return ImageFont.load_default(size=boyut)
    except TypeError:  # çok eski Pillow
        return ImageFont.load_default()


def goruntu_hazirla(yol_veya_pil, mod: str, metin: str | None = None) -> Image.Image:
    """Görüntüyü SSTV moduna hazırlar.

    - Dosya yolu, PIL görüntüsü veya numpy dizisi kabul eder.
    - RGB'ye çevirir, mod boyutuna ortalanmış "kırp-doldur" ile ölçekler.
    - `metin` verilirse (ör. çağrı işareti) sol üst köşeye siyah kontürlü
      beyaz, büyük ve okunaklı biçimde yazar.
    """
    m = _mod_al(mod)
    boyut = (m["genislik"], m["yukseklik"])

    if isinstance(yol_veya_pil, Image.Image):
        img = yol_veya_pil
    elif isinstance(yol_veya_pil, np.ndarray):
        img = Image.fromarray(yol_veya_pil)
    else:
        img = Image.open(yol_veya_pil)
        img.load()

    img = ImageOps.exif_transpose(img) if hasattr(ImageOps, "exif_transpose") else img
    img = img.convert("RGB")
    if img.size != boyut:
        img = ImageOps.fit(img, boyut, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    else:
        img = img.copy()

    if metin:
        ciz = ImageDraw.Draw(img)
        font_boyut = max(12, int(m["yukseklik"] * 0.14))
        font = _font_yukle(font_boyut)
        kontur = max(2, font_boyut // 12)
        # Metin genişliği çok büyükse fontu küçült
        for _ in range(10):
            sol, ust, sag, alt = ciz.textbbox((0, 0), metin, font=font, stroke_width=kontur)
            if sag - sol <= boyut[0] - 8 or font_boyut <= 12:
                break
            font_boyut = int(font_boyut * 0.85)
            font = _font_yukle(font_boyut)
            kontur = max(2, font_boyut // 12)
        sol, ust, _, _ = ciz.textbbox((0, 0), metin, font=font, stroke_width=kontur)
        konum = (4 - sol, 4 - ust)
        ciz.text(konum, metin, font=font, fill=(255, 255, 255),
                 stroke_width=kontur, stroke_fill=(0, 0, 0))
    return img


# ---------------------------------------------------------------------------
# Sinyal parçaları
# ---------------------------------------------------------------------------

def _deger_frekans(deger: np.ndarray) -> np.ndarray:
    """0..255 değeri 1500..2300 Hz frekansa çevirir."""
    return _F_SIYAH + (_F_BEYAZ - _F_SIYAH) * (np.asarray(deger, dtype=np.float64) / 255.0)


def _baslik_ogeleri(vis: int, vox: bool):
    """VOX başlığı ve VIS kodu için (frekanslar, süreler_ms) listesi."""
    f, d = [], []
    if vox:
        f += [_F_LEADER, _F_SYNC, _F_LEADER]
        d += [300.0, 10.0, 300.0]
    f.append(_F_SYNC)
    d.append(30.0)  # başlangıç biti
    birler = 0
    for i in range(7):  # LSB önce
        bit = (vis >> i) & 1
        birler += bit
        f.append(_F_VIS_1 if bit else _F_VIS_0)
        d.append(30.0)
    f.append(_F_VIS_1 if (birler % 2) else _F_VIS_0)  # çift parite
    d.append(30.0)
    f.append(_F_SYNC)
    d.append(30.0)  # bitiş biti
    return np.array(f), np.array(d)


def _martin_ogeleri(rgb: np.ndarray, m: dict):
    """Martin M1 satır öğeleri: sync, porch, G, ayırıcı, B, ayırıcı, R, ayırıcı."""
    h, w, _ = rgb.shape
    px = m["tarama"] / w
    sabit = lambda deger: np.full((h, 1), deger)
    frek = np.hstack([
        sabit(_F_SYNC), sabit(_F_SIYAH),
        _deger_frekans(rgb[:, :, 1]), sabit(_F_SIYAH),
        _deger_frekans(rgb[:, :, 2]), sabit(_F_SIYAH),
        _deger_frekans(rgb[:, :, 0]), sabit(_F_SIYAH),
    ])
    sure_satir = np.concatenate([
        [m["sync"], m["porch"]],
        np.full(w, px), [m["ayirici"]],
        np.full(w, px), [m["ayirici"]],
        np.full(w, px), [m["ayirici"]],
    ])
    sure = np.broadcast_to(sure_satir, frek.shape)
    return frek.ravel(), np.ascontiguousarray(sure).ravel()


def _scottie_ogeleri(rgb: np.ndarray, m: dict):
    """Scottie S1: başta tek senkron, sonra her satır:
    ayırıcı, G, ayırıcı, B, sync (satır ortası), porch, R."""
    h, w, _ = rgb.shape
    px = m["tarama"] / w
    sabit = lambda deger: np.full((h, 1), deger)
    frek = np.hstack([
        sabit(_F_SIYAH), _deger_frekans(rgb[:, :, 1]),
        sabit(_F_SIYAH), _deger_frekans(rgb[:, :, 2]),
        sabit(_F_SYNC), sabit(_F_SIYAH),
        _deger_frekans(rgb[:, :, 0]),
    ])
    sure_satir = np.concatenate([
        [m["ayirici"]], np.full(w, px),
        [m["ayirici"]], np.full(w, px),
        [m["sync"], m["porch"]], np.full(w, px),
    ])
    sure = np.broadcast_to(sure_satir, frek.shape)
    f = np.concatenate([[_F_SYNC], frek.ravel()])
    d = np.concatenate([[m["sync"]], np.ascontiguousarray(sure).ravel()])
    return f, d


def _robot36_ogeleri(rgb: np.ndarray, m: dict):
    """Robot 36: YUV 4:2:0. Her satır: sync, porch, Y, ayırıcı, porch2, renk.
    Çift satırlar R-Y, tek satırlar B-Y taşır (satır çifti ortalaması)."""
    h, w, _ = rgb.shape
    r, g, b = (rgb[:, :, i].astype(np.float64) for i in range(3))
    # ITU-R BT.601 (stüdyo aralığı), MMSSTV/QSSTV ile uyumlu katsayılar
    y = 16.0 + (65.738 * r + 129.057 * g + 25.064 * b) / 256.0
    ry = 128.0 + (112.439 * r - 94.154 * g - 18.285 * b) / 256.0
    by = 128.0 + (-37.945 * r - 74.494 * g + 112.439 * b) / 256.0
    if h % 2:
        raise ValueError("Robot 36 için yükseklik çift olmalı")
    ry2 = (ry[0::2] + ry[1::2]) / 2.0
    by2 = (by[0::2] + by[1::2]) / 2.0
    renk = np.empty_like(y)
    renk[0::2] = ry2
    renk[1::2] = by2
    y = np.clip(y, 0, 255)
    renk = np.clip(renk, 0, 255)

    ayirici_f = np.where(np.arange(h) % 2 == 0, _F_SIYAH, _F_BEYAZ)[:, None]
    sabit = lambda deger: np.full((h, 1), deger)
    frek = np.hstack([
        sabit(_F_SYNC), sabit(_F_SIYAH),
        _deger_frekans(y),
        ayirici_f, sabit(_F_LEADER),
        _deger_frekans(renk),
    ])
    sure_satir = np.concatenate([
        [m["sync"], m["porch"]],
        np.full(w, m["y_tarama"] / w),
        [m["ayirici"], m["porch2"]],
        np.full(w, m["c_tarama"] / w),
    ])
    sure = np.broadcast_to(sure_satir, frek.shape)
    return frek.ravel(), np.ascontiguousarray(sure).ravel()


def _sentezle(frek: np.ndarray, sure_ms: np.ndarray, sr: int, seviye: float) -> np.ndarray:
    """Faz-sürekli FM sentezi.

    Öğe sınırları tam (kesirli) zamanlardan biriktirilir; her örnek,
    örnek anının düştüğü öğenin frekansını alır. Faz, anlık frekansın
    birikimli toplamıdır (hiçbir yerde sıfırlanmaz).
    """
    sinirlar = np.cumsum(sure_ms, dtype=np.float64) / 1000.0  # öğe bitiş zamanları (s)
    toplam = sinirlar[-1]
    n = int(np.ceil(toplam * sr))
    t = np.arange(n, dtype=np.float64) / sr
    idx = np.searchsorted(sinirlar, t, side="right")
    np.minimum(idx, len(frek) - 1, out=idx)
    f_ornek = frek[idx]
    faz = np.cumsum(f_ornek) * (2.0 * np.pi / sr)
    sinyal = np.sin(faz)
    # Uçlarda tık sesi olmaması için çok kısa (2 ms) yumuşak giriş/çıkış
    k = min(int(0.002 * sr), n // 2)
    if k > 0:
        rampa = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, k))
        sinyal[:k] *= rampa
        sinyal[-k:] *= rampa[::-1]
    return (sinyal * float(seviye)).astype(np.float32)


def kodla(goruntu, mod: str, sr: int = 48000, seviye: float = 0.5, vox: bool = True) -> np.ndarray:
    """Görüntüyü SSTV sesine kodlar.

    goruntu: PIL görüntüsü veya dosya yolu. Boyut moda uymuyorsa
             goruntu_hazirla() ile kırp-doldur yapılır.
    mod:     MODLAR içindeki bir ad.
    sr:      örnekleme hızı (Hz).
    seviye:  genlik (0..1).
    vox:     True ise VIS öncesi kalibrasyon başlığı (1900 Hz 300 ms,
             1200 Hz 10 ms, 1900 Hz 300 ms) eklenir.

    Dönüş: float32 mono numpy dizisi, [-1, 1] aralığında.
    """
    m = _mod_al(mod)
    seviye = float(np.clip(seviye, 0.0, 1.0))
    boyut = (m["genislik"], m["yukseklik"])
    if not isinstance(goruntu, Image.Image) or goruntu.size != boyut:
        goruntu = goruntu_hazirla(goruntu, mod)
    rgb = np.asarray(goruntu.convert("RGB"), dtype=np.uint8)

    bf, bd = _baslik_ogeleri(m["vis"], vox)
    if mod == "Martin M1":
        gf, gd = _martin_ogeleri(rgb, m)
    elif mod == "Scottie S1":
        gf, gd = _scottie_ogeleri(rgb, m)
    else:
        gf, gd = _robot36_ogeleri(rgb, m)

    frek = np.concatenate([bf, gf])
    sure = np.concatenate([bd, gd])
    return _sentezle(frek, sure, int(sr), seviye)
