#include <Pololu3piPlus2040.h>
#include <Scheduler.h>
#include "Odometry.h"
#include <ArduinoJson.h>

//-------------------------
// Hardware Objects
//-------------------------
Motors motors;
Encoders encoders;
ButtonA buttonA;             // Button to toggle motion on/off.
UART myUART(28, 29);         // myUART on GP28 (TX) and GP29 (RX)


// Odometry + motor battery + motion state go back to the Pi as JSON every 100 ms
// (see sendOdometryTask). Example commands:
// {"vl":150,"vr":150}      wheel speeds (mm/s)
// {"vl":300,"vr":300}
// {"enable":1}             motion on  - the GUI's virtual button A
// {"enable":0}             motion off   (button A on the Zumo still toggles it too)
// Communication timeout: no speed command for commandTimeout ms -> motors stop.
//-------------------------
// Odometry Instance
//-------------------------
// Wheel diameter: 37.5 mm, Gear ratio: 75, Encoder pulses per rev: 12, Wheel distance: 98 mm.
Odometry odom(37.5, 75, 12, 98);
int lastRightCount = 0;
int lastLeftCount  = 0;

//-------------------------
// Teleoperation & Velocity Control Variables
//-------------------------
int desiredSpeedLeft = 0;    // Desired left wheel velocity (units as per your system, e.g., mm/s)
int desiredSpeedRight = 0;   // Desired right wheel velocity
unsigned long lastCommandTime = 0;  // Last valid command time (ms)
const unsigned long commandTimeout = 500;   // Timeout in ms (the Pi sends every 100 ms)
bool commTimedOut = false;                  // so the timeout message is printed once
bool motionEnabled = false;  // When false, motion is disabled regardless of incoming commands

//-------------------------
// Motor battery measurement (same method as the BatteryStatus example)
//-------------------------
// The battery voltage is divided down to the ADC on GP26.
const int   BATTERY_ADC_PIN = 26;
const float BATTERY_DIVIDER = 9.2;      // calibrated against a multimeter
const float ADC_REF_VOLTAGE = 3.3;
const int   ADC_MAX         = 4095;     // 12-bit ADC
const int   BATTERY_CELLS   = 1;        // cells in series
// Li-ion cell voltage -> state of charge (%), descending order
const float cellVoltages[] = {4.20, 4.10, 4.00, 3.90, 3.80, 3.70, 3.60, 3.50, 3.40, 3.30, 3.20, 3.00};
const int   cellSoC[]      = { 100,   90,   80,   70,   60,   50,   40,   30,   20,   10,    5,    0};
const int   SOC_ENTRIES    = sizeof(cellVoltages) / sizeof(cellVoltages[0]);
float batteryVoltage = 0;               // filtered battery voltage (V)

// PI controller gains (tune these to suit your robot)
const float Kp = 1.0;       // Proportional gain
const float Ki = 2.5;        // Integral gain

// Integral error accumulators (for each wheel)
static float intErrorLeft = 0;
static float intErrorRight = 0;

//-------------------------
// Task: Poll myUART for Incoming JSON Commands
//-------------------------
void pollUART() {
  static String uartBuffer = "";
  
  while (myUART.available()) {
    char c = myUART.read();
    if (c == '\n') {
      String jsonMessage = uartBuffer;
      uartBuffer = "";      // Clear the buffer.
      jsonMessage.trim();   // Remove stray whitespace.
      
      if (jsonMessage.length() > 0) {
        StaticJsonDocument<128> doc;
        DeserializationError error = deserializeJson(doc, jsonMessage);
        if (error) {
          myUART.print("JSON Parse Error: ");
          myUART.println(error.c_str());
        } else if (doc.containsKey("enable")) {
          // virtual button A from the Pi (GUI): set motion on/off explicitly
          motionEnabled = doc["enable"].as<int>() != 0;
          Serial.print("Motion ");
          Serial.println(motionEnabled ? "Enabled (from Pi)" : "Disabled (from Pi)");
        } else if (doc.containsKey("vl") && doc.containsKey("vr")) {
          desiredSpeedLeft = doc["vl"];
          desiredSpeedRight = doc["vr"];
          lastCommandTime = millis();
          Serial.print("Updated speeds - Left: ");
          Serial.print(desiredSpeedLeft);
          Serial.print(" Right: ");
          Serial.println(desiredSpeedRight);
        } else {
          myUART.println("Missing keys in JSON command");
        }
      }
    } else {
      uartBuffer += c;
    }
  }
  yield();
}

//-------------------------
// Task: Merged Control Task with Velocity PI Control
//-------------------------
//
// This task updates the odometry and implements a velocity PI controller for each wheel.
// It runs at a fixed frequency (approximately every 10 ms for odometry updates).

void controlTask() {
  static unsigned long lastTimeMicros = micros();
  unsigned long nowMicros = micros();
  
  if (nowMicros - lastTimeMicros >= 10000UL) {  // ~10 ms interval.
    unsigned long dtMicros = nowMicros - lastTimeMicros;
    lastTimeMicros = nowMicros;
    
    // Calculate dtControl in seconds using dtMicros.
    float dtControl = dtMicros / 1000000.0;
    
    // --- Odometry Update ---
    int currentRight = encoders.getCountsRight();
    int currentLeft  = encoders.getCountsLeft();
    
    int deltaRight = currentRight - lastRightCount;
    int deltaLeft  = currentLeft - lastLeftCount;
    
    lastRightCount = currentRight;
    lastLeftCount = currentLeft;
    
    odom.update(deltaRight, deltaLeft, dtMicros);
    
    // --- Velocity Control ---
    if (!motionEnabled) {
      // When motion is disabled, reset speeds and integrators.
      desiredSpeedLeft = 0;
      desiredSpeedRight = 0;
      intErrorLeft = 0;
      intErrorRight = 0;
      motors.setSpeeds(0, 0);
    } else {
      // Check for communication timeout.
      if (millis() - lastCommandTime > commandTimeout) {
        desiredSpeedLeft = 0;
        desiredSpeedRight = 0;
        intErrorLeft = 0;
        intErrorRight = 0;
        if (!commTimedOut) Serial.println("Command timeout. Stopping motors.");
        commTimedOut = true;
      } else {
        commTimedOut = false;
      }
      
      // Compute PI controller for the left wheel:
      float errorLeft = (float)desiredSpeedLeft - odom.v_left;
      intErrorLeft += errorLeft * dtControl;
      float outputLeft = Kp * errorLeft + Ki * intErrorLeft;
      
      // Compute PI controller for the right wheel:
      float errorRight = (float)desiredSpeedRight - odom.v_right;
      intErrorRight += errorRight * dtControl;
      float outputRight = Kp * errorRight + Ki * intErrorRight;
      
      // Saturate outputs to the range [-400, 400]
      if (outputLeft > 400) outputLeft = 400;
      if (outputLeft < -400) outputLeft = -400;
      if (outputRight > 400) outputRight = 400;
      if (outputRight < -400) outputRight = -400;
      
      motors.setSpeeds((int)outputLeft, (int)outputRight);
    }
  }
  
  yield();
}

//-------------------------
// Battery helpers
//-------------------------
float readBatteryVoltageRaw() {
  int raw = analogRead(BATTERY_ADC_PIN);
  return (float)raw / ADC_MAX * ADC_REF_VOLTAGE * BATTERY_DIVIDER;
}

// Update the filtered battery voltage. The motors pull the voltage down in short dips,
// so a slow low-pass filter (~2 s at 10 Hz) gives a steady reading.
void updateBattery() {
  float v = readBatteryVoltageRaw();
  if (batteryVoltage <= 0.1) batteryVoltage = v;          // first sample
  else batteryVoltage += 0.05 * (v - batteryVoltage);
}

// State of charge (%) from the cell voltage, linear between table points.
int batteryPercent(float packVoltage) {
  float cell = packVoltage / BATTERY_CELLS;
  if (cell >= cellVoltages[0]) return cellSoC[0];
  if (cell <= cellVoltages[SOC_ENTRIES - 1]) return cellSoC[SOC_ENTRIES - 1];
  for (int i = 0; i < SOC_ENTRIES - 1; i++) {
    if (cell <= cellVoltages[i] && cell > cellVoltages[i + 1]) {
      float f = (cell - cellVoltages[i + 1]) / (cellVoltages[i] - cellVoltages[i + 1]);
      return (int)(cellSoC[i + 1] + (cellSoC[i] - cellSoC[i + 1]) * f + 0.5);
    }
  }
  return 0;
}

//-------------------------
// Task: Send Odometry Data via myUART
//-------------------------
//
// This task sends a JSON-formatted string containing the current odometry and the
// motor battery every 100 ms, e.g.
// {"x":0,"y":0,"theta":0,"vL":0,"vR":0,"bat":3.95,"batPct":76}
void sendOdometryTask() {
  static unsigned long lastSentTime = 0;
  unsigned long now = millis();

  if (now - lastSentTime >= 100) {
    lastSentTime = now;
    updateBattery();

    StaticJsonDocument<256> doc;
    doc["x"] = odom.posX;
    doc["y"] = odom.posY;
    doc["theta"] = odom.theta * 57.2958;  // Convert radians to degrees.
    doc["vL"] = odom.v_left;
    doc["vR"] = odom.v_right;
    doc["bat"] = round(batteryVoltage * 100) / 100.0;   // motor battery (V), 2 decimals
    doc["batPct"] = batteryPercent(batteryVoltage);     // motor battery (%)
    doc["en"] = motionEnabled ? 1 : 0;                  // motion on/off (button A or the Pi)

    char outBuffer[256];
    size_t n = serializeJson(doc, outBuffer, sizeof(outBuffer));
    myUART.write((const uint8_t*)outBuffer, n);
    myUART.write((const uint8_t*)"\n", 1);
    
    Serial.print("Sent odometry: ");
    Serial.println(outBuffer);
  }
  yield();
}

//-------------------------
// Setup and Main Loop
//-------------------------
void setup() {
  Serial.begin(115200);
  delay(100);
  
  myUART.begin(115200, SERIAL_8N1);

  // Motor battery ADC
  pinMode(BATTERY_ADC_PIN, INPUT);
  analogReadResolution(12);
  Serial.println("Teleoperation control with PI velocity loop starting over myUART");
  
  // Initialize encoder counts.
  lastRightCount = encoders.getCountsRight();
  lastLeftCount = encoders.getCountsLeft();
  
  // Initialize the last command time.
  lastCommandTime = millis();
  
  // Start scheduled tasks.
  Scheduler.startLoop(pollUART);
  Scheduler.startLoop(controlTask);     // Merged control (odometry update + PI control)
  Scheduler.startLoop(sendOdometryTask);
}

void loop() {
  // --- ButtonA Check in Main Loop ---
  // Toggle motionEnabled on a rising edge of ButtonA press.
  static bool lastButtonState = false;
  bool currentState = buttonA.isPressed();
  if (currentState && !lastButtonState) {
    motionEnabled = !motionEnabled;
    Serial.print("Motion ");
    Serial.println(motionEnabled ? "Enabled" : "Disabled");
  }
  lastButtonState = currentState;
  
  yield();
}
