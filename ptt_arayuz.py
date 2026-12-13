import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports

class PTTControlApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AKRAD PTT Kontrol")
        self.root.geometry("400x250")
        
        self.is_transmitting = False
        self.telsiz_port = None
        
        # Üst Kısım: Port Seçimi Arayüzü
        frame_top = tk.Frame(root)
        frame_top.pack(pady=15, fill='x', padx=10)
        
        tk.Label(frame_top, text="Bağlı Cihazlar:").pack(side='left')
        
        # Açılır Menü (Combobox)
        self.port_combo = ttk.Combobox(frame_top, state="readonly", width=35)
        self.port_combo.pack(side='left', padx=5)
        
        # Yenile Butonu
        self.btn_refresh = tk.Button(frame_top, text="Yenile", command=self.refresh_ports)
        self.btn_refresh.pack(side='left')
        
        # Bağlan / Bağlantıyı Kes Butonu
        self.btn_connect = tk.Button(root, text="Seçili Porta Bağlan", command=self.toggle_connection, width=20)
        self.btn_connect.pack(pady=5)
        
        # Anahtarlama Düğmesi (Başlangıçta pasif ve gri renkte)
        self.btn_ptt = tk.Button(
            root, 
            text="MANDAL BAS (TX)", 
            font=("Helvetica", 16, "bold"), 
            bg="gray", 
            fg="white",
            state="disabled", # Port bağlanana kadar tıklanamaz
            command=self.toggle_ptt
        )
        self.btn_ptt.pack(expand=True, fill='both', padx=30, pady=15)
        
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # Program açılır açılmaz portları tara
        self.refresh_ports()

    def refresh_ports(self):
        """Bilgisayara bağlı COM portlarını tarar ve menüye ekler"""
        self.port_combo.set('')
        ports = serial.tools.list_ports.comports()
        port_list = []
        
        # Bulunan her port için "COMX - Cihaz Adı" şeklinde liste oluştur
        for port in ports:
            port_list.append(f"{port.device} - {port.description}")
        
        self.port_combo['values'] = port_list
        if port_list:
            self.port_combo.current(0) # Listede eleman varsa ilkini otomatik seç

    def toggle_connection(self):
        """Seçilen portu açar veya açık portu kapatır"""
        if self.telsiz_port is None or not self.telsiz_port.is_open:
            # BAĞLANMA İŞLEMİ
            selection = self.port_combo.get()
            if not selection:
                messagebox.showwarning("Uyarı", "Lütfen donanım listesinden bir port seçin!")
                return
            
            # Menüdeki "COM3 - USB Serial Port" yazısından sadece "COM3" kısmını ayırıp alıyoruz
            port_name = selection.split(" - ")[0]
            
            try:
                self.telsiz_port = serial.Serial(port_name)
                self.telsiz_port.setRTS(False) # Başlangıçta mandalı bırak
                
                # Arayüzü bağlı duruma güncelle
                self.btn_connect.config(text="Bağlantıyı Kes", fg="red")
                self.btn_ptt.config(state="normal", bg="green", activebackground="darkgreen")
                self.port_combo.config(state="disabled")
                self.btn_refresh.config(state="disabled")
            except Exception as e:
                messagebox.showerror("Port Hatası", f"{port_name} açılamadı.\nBaşka bir program kullanıyor olabilir.\n\nHata: {e}")
        else:
            # BAĞLANTIYI KESME İŞLEMİ
            self.telsiz_port.setRTS(False) # Portu kapatmadan önce mandalı bırakmayı garantiye al
            self.telsiz_port.close()
            self.telsiz_port = None
            self.is_transmitting = False
            
            # Arayüzü eski haline döndür
            self.btn_connect.config(text="Seçili Porta Bağlan", fg="black")
            self.btn_ptt.config(state="disabled", bg="gray", text="MANDAL BAS (TX)")
            self.port_combo.config(state="readonly")
            self.btn_refresh.config(state="normal")

    def toggle_ptt(self):
        """RTS pinini tetikleyerek telsizi TX veya RX moduna geçirir"""
        if not self.is_transmitting:
            # Göndermeye geç (TX)
            self.telsiz_port.setRTS(True)
            self.btn_ptt.config(text="MANDAL BIRAK (RX)", bg="red", activebackground="darkred")
            self.is_transmitting = True
        else:
            # Dinlemeye dön (RX)
            self.telsiz_port.setRTS(False)
            self.btn_ptt.config(text="MANDAL BAS (TX)", bg="green", activebackground="darkgreen")
            self.is_transmitting = False

    def on_closing(self):
        """Pencere kapatıldığında portları güvenlice serbest bırakır"""
        if self.telsiz_port and self.telsiz_port.is_open:
            self.telsiz_port.setRTS(False) 
            self.telsiz_port.close()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = PTTControlApp(root)
    root.mainloop()