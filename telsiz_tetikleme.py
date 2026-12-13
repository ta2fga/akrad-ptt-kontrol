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