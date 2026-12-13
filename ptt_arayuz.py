import math
import os
import shutil
import sys
import tempfile
from array import array
import tkinter as tk
import wave
import winsound
from tkinter import ttk, messagebox

import serial
import serial.tools.list_ports

# Test tonları (Hz). Telsiz ses bandı yaklaşık 300-3000 Hz arasıdır; bu yüzden
# bas tonlar 300 Hz civarından başlar (daha alt frekanslar CTCSS filtresine takılır).
TEST_TONLARI = {
    "Bas": [300, 400, 500],
    "Orta": [800, 1000, 1500],
    "Tiz": [2000, 2500, 3000],
}

SURELER = ["3 sn", "5 sn", "10 sn", "30 sn", "Sürekli"]
ORNEKLEME_HIZI = 44100
TX_GECIKME_MS = 300   # PTT basıldıktan sonra ton başlamadan önce bekleme
TX_BIRAKMA_MS = 200   # Ton bittikten sonra PTT bırakılmadan önce bekleme
TARAMA_ADIM_SN = 1.5  # Taramada her tonun süresi


def ton_wav_yaz(dosya, segmentler, ses_seviyesi, fade=True):
    """segmentler: [(frekans_hz, sure_sn), ...] listesini 16-bit mono WAV dosyasına yazar."""
    genlik = int(32767 * max(0.0, min(1.0, ses_seviyesi)))
    fade_ornek = int(ORNEKLEME_HIZI * 0.01)  # 10 ms yumuşak giriş/çıkış (tık sesini önler)
    with wave.open(dosya, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(ORNEKLEME_HIZI)
        for frekans, sure in segmentler:
            n = int(ORNEKLEME_HIZI * sure)
            adim = 2 * math.pi * frekans / ORNEKLEME_HIZI
            # Tam sayı Hz için 1 sn'lik blok tam periyot içerir; bloğu tekrarlayarak hızlı üret
            blok = array("h", (int(genlik * math.sin(adim * i)) for i in range(ORNEKLEME_HIZI)))
            ornekler = blok * (n // ORNEKLEME_HIZI) + blok[:n % ORNEKLEME_HIZI]
            if fade:
                for i in range(min(fade_ornek, n // 2)):
                    c = i / fade_ornek
                    ornekler[i] = int(ornekler[i] * c)
                    ornekler[n - 1 - i] = int(ornekler[n - 1 - i] * c)
            if sys.byteorder == "big":
                ornekler.byteswap()
            w.writeframes(ornekler.tobytes())


class PTTControlApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AKRAD PTT Kontrol")
        self.root.geometry("460x560")
        self.root.minsize(440, 520)

        self.is_transmitting = False
        self.telsiz_port = None

        self.ton_caliyor = False
        self.ton_ptt_bizde = False  # PTT'yi ton fonksiyonu mu bastı?
        self.zamanlayicilar = []
        self.gecici_klasor = tempfile.mkdtemp(prefix="akrad_ptt_")

        # Üst Kısım: Port Seçimi Arayüzü
        frame_top = tk.Frame(root)
        frame_top.pack(pady=15, fill='x', padx=10)

        tk.Label(frame_top, text="Bağlı Cihazlar:").pack(side='left')

        self.port_combo = ttk.Combobox(frame_top, state="readonly", width=35)
        self.port_combo.pack(side='left', padx=5)

        self.btn_refresh = tk.Button(frame_top, text="Yenile", command=self.refresh_ports)
        self.btn_refresh.pack(side='left')

        self.btn_connect = tk.Button(root, text="Seçili Porta Bağlan", command=self.toggle_connection, width=20)
        self.btn_connect.pack(pady=5)

        # Anahtarlama Düğmesi (Başlangıçta pasif ve gri renkte)
        self.btn_ptt = tk.Button(
            root,
            text="MANDAL BAS (TX)",
            font=("Helvetica", 16, "bold"),
            bg="gray",
            fg="white",
            state="disabled",
            command=self.toggle_ptt
        )
        self.btn_ptt.pack(fill='x', padx=30, pady=10, ipady=18)

        self._test_tonu_arayuzu()

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.refresh_ports()

    # ------------------------------------------------------------------ Arayüz
    def _test_tonu_arayuzu(self):
        frame = tk.LabelFrame(self.root, text=" Test Tonu ", padx=10, pady=8)
        frame.pack(fill='both', expand=True, padx=15, pady=(0, 10))

        self.secili_frekans = tk.IntVar(value=1000)
        grid = tk.Frame(frame)
        grid.pack(fill='x')
        for sutun, (grup, frekanslar) in enumerate(TEST_TONLARI.items()):
            tk.Label(grid, text=grup, font=("Helvetica", 10, "bold")).grid(row=0, column=sutun, padx=12, sticky='w')
            for satir, f in enumerate(frekanslar, start=1):
                tk.Radiobutton(grid, text=f"{f} Hz", variable=self.secili_frekans, value=f
                               ).grid(row=satir, column=sutun, padx=12, sticky='w')
        for sutun in range(3):
            grid.grid_columnconfigure(sutun, weight=1)

        ayar = tk.Frame(frame)
        ayar.pack(fill='x', pady=(8, 0))
        tk.Label(ayar, text="Süre:").grid(row=0, column=0, sticky='w')
        self.sure_combo = ttk.Combobox(ayar, state="readonly", values=SURELER, width=10)
        self.sure_combo.current(1)
        self.sure_combo.grid(row=0, column=1, sticky='w', padx=5)

        tk.Label(ayar, text="Seviye (%):").grid(row=1, column=0, sticky='w', pady=(4, 0))
        self.seviye = tk.Scale(ayar, from_=5, to=100, orient='horizontal', length=220)
        self.seviye.set(50)
        self.seviye.grid(row=1, column=1, sticky='w', padx=5)

        self.oto_ptt = tk.BooleanVar(value=True)
        tk.Checkbutton(frame, text="Ton çalarken PTT'yi otomatik bas (port bağlıysa)",
                       variable=self.oto_ptt).pack(anchor='w', pady=(4, 0))

        butonlar = tk.Frame(frame)
        butonlar.pack(fill='x', pady=(8, 0))
        self.btn_ton = tk.Button(butonlar, text="▶ Tonu Gönder", bg="#1f6feb", fg="white",
                                 font=("Helvetica", 11, "bold"), command=self.ton_baslat)
        self.btn_ton.pack(side='left', expand=True, fill='x', padx=(0, 4))
        self.btn_tarama = tk.Button(butonlar, text="Tarama (tüm tonlar)",
                                    command=self.tarama_baslat)
        self.btn_tarama.pack(side='left', expand=True, fill='x', padx=4)
        self.btn_dur = tk.Button(butonlar, text="■ Durdur", state="disabled", command=self.ton_durdur)
        self.btn_dur.pack(side='left', expand=True, fill='x', padx=(4, 0))

        self.durum = tk.Label(frame, text="Hazır. Ses, Windows varsayılan çıkış aygıtından çalınır.",
                              fg="gray", wraplength=400, justify='left')
        self.durum.pack(anchor='w', pady=(8, 0))

    # ------------------------------------------------------------------ Port
    def refresh_ports(self):
        """Bilgisayara bağlı COM portlarını tarar ve menüye ekler"""
        self.port_combo.set('')
        ports = serial.tools.list_ports.comports()
        port_list = [f"{port.device} - {port.description}" for port in ports]
        self.port_combo['values'] = port_list
        if port_list:
            self.port_combo.current(0)

    def port_bagli(self):
        return self.telsiz_port is not None and self.telsiz_port.is_open

    def toggle_connection(self):
        """Seçilen portu açar veya açık portu kapatır"""
        if not self.port_bagli():
            selection = self.port_combo.get()
            if not selection:
                messagebox.showwarning("Uyarı", "Lütfen donanım listesinden bir port seçin!")
                return

            port_name = selection.split(" - ")[0]
            try:
                self.telsiz_port = serial.Serial(port_name)
                self.telsiz_port.setRTS(False)  # Başlangıçta mandalı bırak

                self.btn_connect.config(text="Bağlantıyı Kes", fg="red")
                self.btn_ptt.config(state="normal", bg="green", activebackground="darkgreen")
                self.port_combo.config(state="disabled")
                self.btn_refresh.config(state="disabled")
            except Exception as e:
                messagebox.showerror("Port Hatası", f"{port_name} açılamadı.\nBaşka bir program kullanıyor olabilir.\n\nHata: {e}")
        else:
            self.ton_durdur()
            self.telsiz_port.setRTS(False)
            self.telsiz_port.close()
            self.telsiz_port = None
            self.is_transmitting = False

            self.btn_connect.config(text="Seçili Porta Bağlan", fg="black")
            self.btn_ptt.config(state="disabled", bg="gray", text="MANDAL BAS (TX)")
            self.port_combo.config(state="readonly")
            self.btn_refresh.config(state="normal")

    # ------------------------------------------------------------------ PTT
    def ptt_ayarla(self, tx):
        """RTS pinini tetikleyerek telsizi TX veya RX moduna geçirir"""
        if not self.port_bagli():
            return
        self.telsiz_port.setRTS(tx)
        self.is_transmitting = tx
        if tx:
            self.btn_ptt.config(text="MANDAL BIRAK (RX)", bg="red", activebackground="darkred")
        else:
            self.btn_ptt.config(text="MANDAL BAS (TX)", bg="green", activebackground="darkgreen")

    def toggle_ptt(self):
        if self.ton_caliyor:
            # Ton sırasında mandal bırakılırsa tonu da durdur
            self.ton_durdur()
            return
        self.ptt_ayarla(not self.is_transmitting)

    # ------------------------------------------------------------------ Ton
    def _zamanla(self, ms, fonk):
        self.zamanlayicilar.append(self.root.after(ms, fonk))

    def _zamanlayicilari_iptal(self):
        for z in self.zamanlayicilar:
            try:
                self.root.after_cancel(z)
            except Exception:
                pass
        self.zamanlayicilar = []

    def _arayuz_caliyor(self, caliyor):
        self.btn_ton.config(state="disabled" if caliyor else "normal")
        self.btn_tarama.config(state="disabled" if caliyor else "normal")
        self.btn_dur.config(state="normal" if caliyor else "disabled")

    def ton_baslat(self):
        frekans = self.secili_frekans.get()
        sure_metin = self.sure_combo.get()
        surekli = sure_metin == "Sürekli"
        seviye = self.seviye.get() / 100.0

        dosya = os.path.join(self.gecici_klasor, "ton.wav")
        if surekli:
            # 1 sn'lik döngü; tam sayı Hz değerleri 1 sn'de tam periyot verir, döngü kesintisiz olur
            ton_wav_yaz(dosya, [(frekans, 1.0)], seviye, fade=False)
            bayrak = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP
            sure_ms = None
            metin = f"{frekans} Hz sürekli gönderiliyor..."
        else:
            sure = float(sure_metin.split()[0])
            ton_wav_yaz(dosya, [(frekans, sure)], seviye)
            bayrak = winsound.SND_FILENAME | winsound.SND_ASYNC
            sure_ms = int(sure * 1000)
            metin = f"{frekans} Hz, {int(sure)} sn gönderiliyor..."

        self._calmaya_basla(dosya, bayrak, sure_ms, metin)

    def tarama_baslat(self):
        seviye = self.seviye.get() / 100.0
        frekanslar = [f for grup in TEST_TONLARI.values() for f in grup]
        dosya = os.path.join(self.gecici_klasor, "tarama.wav")
        ton_wav_yaz(dosya, [(f, TARAMA_ADIM_SN) for f in frekanslar], seviye)
        sure_ms = int(len(frekanslar) * TARAMA_ADIM_SN * 1000)
        self._calmaya_basla(dosya, winsound.SND_FILENAME | winsound.SND_ASYNC, sure_ms,
                            "Tarama başlıyor...", tarama=frekanslar)

    def _calmaya_basla(self, dosya, bayrak, sure_ms, metin, tarama=None):
        self.ton_durdur()
        self.ton_caliyor = True
        self._arayuz_caliyor(True)

        gecikme = 0
        if self.oto_ptt.get() and self.port_bagli():
            if not self.is_transmitting:
                self.ptt_ayarla(True)
                self.ton_ptt_bizde = True
                gecikme = TX_GECIKME_MS
            metin += "  [TX]"
        else:
            metin += "  [sadece yerel çalma]"

        def cal():
            winsound.PlaySound(dosya, bayrak)
            self.durum.config(text=metin, fg="#b30000" if self.is_transmitting else "black")
            if tarama:
                for i, f in enumerate(tarama):
                    self._zamanla(int(i * TARAMA_ADIM_SN * 1000),
                                  lambda i=i, f=f: self.durum.config(
                                      text=f"Tarama: {f} Hz ({i + 1}/{len(tarama)})"))
            if sure_ms is not None:
                self._zamanla(sure_ms, self.ton_durdur)

        self._zamanla(gecikme, cal)

    def ton_durdur(self):
        if not self.ton_caliyor:
            return
        self._zamanlayicilari_iptal()
        winsound.PlaySound(None, 0)
        self.ton_caliyor = False
        self._arayuz_caliyor(False)
        self.durum.config(text="Ton durduruldu.", fg="gray")
        if self.ton_ptt_bizde:
            self.ton_ptt_bizde = False
            self.root.after(TX_BIRAKMA_MS, lambda: self.ptt_ayarla(False))

    # ------------------------------------------------------------------ Kapanış
    def on_closing(self):
        """Pencere kapatıldığında sesi durdurur ve portları güvenlice serbest bırakır"""
        self._zamanlayicilari_iptal()
        winsound.PlaySound(None, 0)
        if self.port_bagli():
            self.telsiz_port.setRTS(False)
            self.telsiz_port.close()
        shutil.rmtree(self.gecici_klasor, ignore_errors=True)
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = PTTControlApp(root)
    root.mainloop()
