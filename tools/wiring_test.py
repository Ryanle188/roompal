# RoomPal wiring test: LEDs, buzzer, button, distance sensor
from gpiozero import RGBLED, PWMOutputDevice, Button, DistanceSensor
from time import sleep

led = RGBLED(red=13, green=27, blue=22)  # red moved off GPIO17
buzzer = PWMOutputDevice(18, frequency=4000)  # piezo sounder needs a 4 kHz tone
button = Button(25)            # built-in pull-up; pressed = connected to GND
sonar = DistanceSensor(echo=24, trigger=23, max_distance=2)

for name, color in [("red", (1, 0, 0)), ("green", (0, 1, 0)),
                    ("blue", (0, 0, 1)), ("red + green", (1, 1, 0))]:
    print("LED:", name)
    led.color = color
    sleep(1)
led.off()

print("Buzzer: two beeps")
for _ in range(2):
    buzzer.value = 0.5         # 50% duty cycle = 4 kHz square wave
    sleep(0.15)
    buzzer.off()
    sleep(0.2)

button.when_pressed = lambda: print("button pressed")
print("Move your hand in front of the sensor and press the button. Click Stop to quit.")
while True:
    print(f"distance: {sonar.distance * 100:.0f} cm")
    sleep(0.5)
