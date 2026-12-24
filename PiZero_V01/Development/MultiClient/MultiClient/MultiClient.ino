// Internal test: plays one or more clients on one board, each with its own UDP and TCP
// connection, for multi_server.py on the Pi. Can run on several boards at once.
// Same messages as the UdpSensor and TcpCommand examples.
// Boards: Arduino Nano ESP32, Nano RP2040 Connect (needs the WiFiNINA library)
// Serial monitor (115200): one status line every 5 seconds
//
// Several clients on one board load the Pi and the Wi-Fi with real traffic, but they share
// one radio and one address. Only several boards show how boards compete for the Wi-Fi.

#if defined(ARDUINO_ARCH_ESP32)
#include <WiFi.h>
const int CLIENTS = 5;                          // 2 sockets each; the ESP32 has 16 in total
#else
#include <WiFiNINA.h>
const int CLIENTS = 1;                          // the Wi-Fi module has few sockets
#endif
#include <WiFiUdp.h>

const char WIFI_NAME[] = "PiZeroNet-XXXX";      // the name of your Pi's hotspot
const char WIFI_PASSWORD[] = "controllab";
const IPAddress PI_ADDRESS(10, 42, 0, 1);
const int UDP_PORT = 5005;                      // on this board: 5005, 5006, ... one per client
const int TCP_PORT = 5006;
const unsigned long PERIOD_US = 50000;          // 20 UDP packets per second for each client

struct NanoClient {
  WiFiUDP udp;
  WiFiClient tcp;
  String line;
  unsigned long number = 0, sentTime = 0, answered = 0, commands = 0, lastTry = 0;
  int connects = 0;
  float roundTrip = 0;
};
NanoClient clients[CLIENTS];
unsigned long lastStatus = 0;
int wifiConnects = 0;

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
  for (int i = 0; i < CLIENTS; i++) clients[i].udp.begin(UDP_PORT + i);
  wifiConnects++;
}

void handleUdp(NanoClient &c) {
  if (micros() - c.sentTime >= PERIOD_US) {
    c.number++;
    int value = analogRead(A0);
    c.sentTime = micros();
    c.udp.beginPacket(PI_ADDRESS, UDP_PORT);
    c.udp.print(c.number);
    c.udp.print(',');
    c.udp.print(value);
    c.udp.print(',');
    c.udp.print(c.roundTrip, 2);
    c.udp.endPacket();
  }
  if (c.udp.parsePacket() > 0) {
    char text[16];
    int length = c.udp.read(text, sizeof(text) - 1);
    text[max(length, 0)] = 0;
    if (strtoul(text, NULL, 10) == c.number) {
      c.roundTrip = (micros() - c.sentTime) / 1000.0;
      c.answered++;
    }
  }
}

void handleTcp(NanoClient &c) {
  if (!c.tcp.connected()) {
    if (millis() - c.lastTry < 2000) return;    // UDP goes on between the tries
    c.lastTry = millis();
    c.tcp.stop();
    c.line = "";
    if (c.tcp.connect(PI_ADDRESS, TCP_PORT)) c.connects++;
    return;
  }
  while (c.tcp.available()) {
    char character = c.tcp.read();
    if (character == '\n') {
      c.line.trim();
      c.tcp.print(c.line == "read" ? String(analogRead(A0)) + "\n" : String("unknown command\n"));
      c.commands++;
      c.line = "";
    } else if (c.line.length() < 50) {
      c.line += character;
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  analogReadResolution(12);
  // Spread the clients over the period, as separate boards would be
  for (int i = 0; i < CLIENTS; i++) clients[i].sentTime = micros() + i * (PERIOD_US / CLIENTS) - PERIOD_US;
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  for (int i = 0; i < CLIENTS; i++) {
    handleUdp(clients[i]);
    handleTcp(clients[i]);
  }
  digitalWrite(LED_BUILTIN, millis() / 500 % 2);

  if (millis() - lastStatus >= 5000) {
    lastStatus = millis();
    Serial.print(WiFi.localIP());
    Serial.print("  signal ");
    Serial.print(WiFi.RSSI());
    Serial.print(" dBm  Wi-Fi connects ");
    Serial.println(wifiConnects);
    for (int i = 0; i < CLIENTS; i++) {
      NanoClient &c = clients[i];
      Serial.print("  client ");
      Serial.print(i + 1);
      Serial.print(": UDP sent ");
      Serial.print(c.number);
      Serial.print(", answered ");
      Serial.print(c.answered);
      Serial.print("  TCP connects ");
      Serial.print(c.connects);
      Serial.print(", commands ");
      Serial.println(c.commands);
    }
  }
}
