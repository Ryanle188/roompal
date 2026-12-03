# Distance sensor check: does the echo reach GPIO24?
from gpiozero import DigitalOutputDevice, DigitalInputDevice
from time import sleep, perf_counter

trig = DigitalOutputDevice(23)
echo = DigitalInputDevice(24)

print("Echo pin at rest:", echo.value, "(should be 0)")
for i in range(5):
    trig.on(); sleep(0.00001); trig.off()      # 10 microsecond trigger pulse
    t0 = perf_counter()
    while echo.value == 0 and perf_counter() - t0 < 0.05:
        pass                                    # wait up to 50 ms for echo to go high
    if echo.value == 0:
        print(f"try {i+1}: no echo pulse")
    else:
        start = perf_counter()
        while echo.value == 1 and perf_counter() - start < 0.05:
            pass                                # time how long echo stays high
        width = perf_counter() - start
        print(f"try {i+1}: echo pulse {width*1e6:.0f} us = about {width*17150:.0f} cm")
    sleep(0.3)
