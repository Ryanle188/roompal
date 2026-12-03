# Sensor signal check with a multimeter (DC volts, black probe on a - rail)
from gpiozero import DigitalOutputDevice
from time import sleep, monotonic

trig = DigitalOutputDevice(23)

print("PART 1 (15 s): Trig held HIGH.")
print("  Measure row 55 (F-I). Should read about 3.3 V.")
trig.on()
sleep(15)
trig.off()

print("PART 2 (30 s): sensor pinging non-stop. Point it at a far wall.")
print("  Measure row 56 (F-I, the Echo pin). Should read more than 0.1 V.")
print("  Then measure 56A (after R1). Should read about 2/3 of that.")
end = monotonic() + 30
while monotonic() < end:
    trig.on(); sleep(0.00001); trig.off()   # one 10 us trigger pulse
    sleep(0.03)                              # about 30 pings a second
print("Done.")
