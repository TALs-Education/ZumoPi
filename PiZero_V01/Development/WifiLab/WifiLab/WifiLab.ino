// Internal test: measures the Wi-Fi link to the Pi, controlled by wifi_lab.py on the Pi.
// Board: Arduino Nano ESP32 (Nano RP2040 Connect: needs the WiFiNINA library)
//
// The board connects to the Pi (TCP 5010) and waits for commands, one per line:
//   info                     answers "BOARD RSSI"
//   udp SIZE PERIOD_US MS    sends UDP packets of SIZE bytes to port 5011 (period 0 = as fast
//                            as possible), then answers "SENT FAILED RSSI"
//   tcp SIZE MS              sends TCP data in blocks of SIZE bytes to port 5013,
//                            then answers "BYTES RSSI"
//   e......                  answers with the same line (round trip over TCP)
// UDP packets that arrive on port 5012 are sent back (round trip over UDP).

#if defined(ARDUINO_ARCH_ESP32)
#include <WiFi.h>
#define BOARD "ESP32"
#else
#include <WiFiNINA.h>
#define BOARD "Connect"
#endif
#include <WiFiUdp.h>

const char WIFI_NAME[] = "PiZeroNet-XXXX";      // the name of your Pi's hotspot
const char WIFI_PASSWORD[] = "controllab";
const IPAddress PI_ADDRESS(10, 42, 0, 1);

WiFiClient control;
WiFiUDP echo, data;
char line[1500];
int length = 0;
uint8_t block[1460];

void connectWiFi() {
  while (WiFi.status() != WL_CONNECTED) {
    WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
    for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) delay(500);
  }
#if defined(ARDUINO_ARCH_ESP32)
  WiFi.setSleep(false);
#else
  WiFi.noLowPowerMode();
#endif
  echo.begin(5012);
  data.begin(5011);
}

void sendUdp(int size, unsigned long period, unsigned long duration) {
  size = constrain(size, 4, (int)sizeof(block));
  uint32_t sent = 0, failed = 0;
  unsigned long start = millis(), next = micros();
  while (millis() - start < duration) {
    if (period && (long)(micros() - next) < 0) continue;
    next += period;
    memcpy(block, &sent, 4);                    // packet number, to count lost packets
    data.beginPacket(PI_ADDRESS, 5011);
    data.write(block, size);
    if (data.endPacket()) {
      sent++;
    } else {
      failed++;                                 // the send buffer is full
      delay(1);
    }
  }
  control.print(String(sent) + " " + failed + " " + WiFi.RSSI() + "\n");
}

void sendTcp(int size, unsigned long duration) {
  size = constrain(size, 1, (int)sizeof(block));
  uint32_t bytes = 0;
  WiFiClient client;
  if (client.connect(PI_ADDRESS, 5013)) {
#if defined(ARDUINO_ARCH_ESP32)
    client.setNoDelay(true);                    // send every block at once, do not collect
#endif
    unsigned long start = millis();
    while (millis() - start < duration && client.connected()) bytes += client.write(block, size);
    client.stop();
  }
  control.print(String(bytes) + " " + WiFi.RSSI() + "\n");
}

void handleLine() {
  int size;
  unsigned long a, b;
  if (line[0] == 'e') {
    line[length++] = '\n';
    control.write((uint8_t *)line, length);
  } else if (strcmp(line, "info") == 0) {
    control.print(String(BOARD) + " " + WiFi.RSSI() + "\n");
  } else if (sscanf(line, "udp %d %lu %lu", &size, &a, &b) == 3) {
    sendUdp(size, a, b);
  } else if (sscanf(line, "tcp %d %lu", &size, &a) == 2) {
    sendTcp(size, a);
  } else {
    control.print("unknown\n");
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  for (unsigned i = 0; i < sizeof(block); i++) block[i] = 'x';
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  digitalWrite(LED_BUILTIN, control.connected());

  if (!control.connected()) {
    control.stop();
    length = 0;
    if (!control.connect(PI_ADDRESS, 5010)) {
      delay(1000);
      return;
    }
#if defined(ARDUINO_ARCH_ESP32)
    control.setNoDelay(true);
#endif
  }

  int size = echo.parsePacket();
  if (size > 0) {
    size = echo.read(block, sizeof(block));
    echo.beginPacket(echo.remoteIP(), echo.remotePort());
    echo.write(block, size);
    echo.endPacket();
  }

  // Read in blocks: reading single characters takes much longer than the Wi-Fi itself
  int count = control.available() ? control.read(block, sizeof(block)) : 0;
  for (int i = 0; i < count; i++) {
    char c = block[i];
    if (c == '\n') {
      line[length] = 0;
      handleLine();
      length = 0;
    } else if (length < (int)sizeof(line) - 2) {
      line[length++] = c;
    }
  }
}
