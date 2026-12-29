// No external pins; safe serial-only sample for ESP boards.
void setup() {
  Serial.begin(115200);
}
void loop() {
  Serial.println(millis());
  delay(1000);
}
