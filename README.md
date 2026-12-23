# Метеорадар ВС — курсовая работа

Макет вычислительного блока метеорадара самолёта. Антенна на двух сервоприводах обходит сектор,
HB100 принимает доплеровский сигнал, HC-SR04 меряет дальность, MPU-6050 нужен для стабилизации луча.
Результат выводится на ноутбук (экран в стиле Airbus) и на TFT-экран на Arduino UNO.

![Экран](images/nd_pfd_airbus.png)

Предупреждение W/S AHEAD (опасное эхо впереди):

![W/S AHEAD на ноутбуке](images/pc_windshear.png)

![W/S AHEAD на TFT](images/tft_windshear.png)

## Подключение

- HB100 + усилитель LM358 — D34
- HC-SR04 — TRIG D5, ECHO D17 (через делитель 1к/2к)
- MPU-6050 — SDA D22, SCL D21
- SG90 — D18 (азимут), D19 (угол места), питание отдельно, общий GND
- ESP32 — COM4, Arduino UNO с экраном — COM6

## Файлы

- `firmware/meteoradar_esp32` — программа для ESP32
- `firmware/tft_radar_uno` — программа для экрана на UNO
- `pc/radar_display.py` — экран на ноутбуке (Airbus)
- `pc/radar_display_boeing.py` — вариант в стиле Boeing
- `images` — снимки экрана

## Запуск

ESP32 прошивается через Arduino IDE (ядро esp32 3.x). После включения первые секунды не трогать, идёт калибровка.

```
pip install -r pc/requirements.txt
python pc/radar_display.py --port COM4 --screen COM6
```

Без макета можно запустить с `--demo`.
