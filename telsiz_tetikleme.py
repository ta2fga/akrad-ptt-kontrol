"""telsiz_tetikleme.py — COM3 üzerinde RTS ile 30 sn PTT deneyen basit komut satırı betiği.

Bağlantılar: bağımsızdır (pyserial). Port ve süre koda gömülü; hata yolunda PTT bırakma garantisi
yok (ptt_arayuz.py bunu yapar). Yalnızca donanım denemesi içindir.
"""
import serial
import time

# COM3 portunu aç
telsiz_port = serial.Serial('COM3')

print("Mandal basıldı, telsiz TX modunda.")
telsiz_port.setRTS(True)  # RTS pinini HIGH yapar, BJT iletime geçer ve PTT'yi toprağa çeker

# Yayında kalmak istediğin süre (örneğin 30 saniye)
time.sleep(30)

print("Gönderme bitti.")
telsiz_port.setRTS(False) # RTS pinini LOW yapar, telsiz dinlemeye (RX) döner
telsiz_port.close()