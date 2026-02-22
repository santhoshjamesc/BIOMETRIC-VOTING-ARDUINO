#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ST7789.h>
#include <SoftwareSerial.h>
#include <Adafruit_Fingerprint.h>
#include <XPT2046_Touchscreen.h>

// ---------------- TFT ----------------
#define TFT_CS   10
#define TFT_DC    8
#define TFT_RST   9
Adafruit_ST7789 tft = Adafruit_ST7789(TFT_CS, TFT_DC, TFT_RST);

// ---------------- Touch ----------------
#define T_CS  7
#define T_IRQ 255
XPT2046_Touchscreen ts(T_CS, T_IRQ);

#define TS_MINX 200
#define TS_MAXX 3800
#define TS_MINY 200
#define TS_MAXY 3800

// ---------------- Fingerprint ----------------
SoftwareSerial mySerial(2, 3);
Adafruit_Fingerprint finger = Adafruit_Fingerprint(&mySerial);

// ---------------- Vote Counters ----------------
int ldfCount = 0;
int udfCount = 0;
int bjpCount = 0;

bool hasVoted[128];

// Party colors (accurate RGB565)
uint16_t LDF_COLOR = 0x07FF;
uint16_t UDF_COLOR = 0xFC60;
uint16_t BJP_COLOR = 0x039F;

// ---------------- Cancel Flag ----------------
bool enrollCancelled = false;

void setup() {
  Serial.begin(9600);

  finger.begin(57600);
  if (!finger.verifyPassword()) {
    Serial.println("Fingerprint sensor NOT found");
    while (1);
  }
  Serial.println("System Ready");
  Serial.println("Commands: E=Enroll  L=List  D=DeleteAll  R=Results  C=CheckSlot  X=CancelEnroll");

  tft.init(240, 320);
  tft.setRotation(1);
  tft.fillScreen(ST77XX_BLACK);

  ts.begin();
  ts.setRotation(1);

  drawVotingScreen();
}

void loop() {

  // -------- SERIAL COMMANDS --------
  if (Serial.available()) {
    char c = Serial.read();
    if      (c == 'E' || c == 'e') enrollMode();
    else if (c == 'L' || c == 'l') sendStoredIDs();
    else if (c == 'D' || c == 'd') deleteAllFingerprints();
    else if (c == 'R' || c == 'r') sendResults();
    else if (c == 'C' || c == 'c') checkSlot();
    // X during idle does nothing, only matters inside enrollMode()
  }

  // -------- TOUCH VOTING --------
  if (ts.touched()) {
    TS_Point p = ts.getPoint();

    int x = map(p.x, TS_MINX, TS_MAXX, 0, 320);
    int y = map(p.y, TS_MINY, TS_MAXY, 0, 240);
    x = constrain(x, 0, 320);
    y = constrain(y, 0, 240);

    if (y > 160 && y < 220) {
      drawMessageScreen("LDF", LDF_COLOR);
      delay(300);
      processVote(1, LDF_COLOR, "LDF");
    } else if (y > 100 && y < 160) {
      drawMessageScreen("UDF", UDF_COLOR);
      delay(300);
      processVote(2, UDF_COLOR, "UDF");
    } else if (y > 40 && y < 100) {
      drawMessageScreen("BJP", BJP_COLOR);
      delay(300);
      processVote(3, BJP_COLOR, "BJP");
    }

    delay(500);
  }
}

// ---------------- CHECK CANCEL ----------------
// Call this inside any blocking enroll loop.
// Returns true if X was pressed — caller must abort.
bool checkCancel() {
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'X' || c == 'x') {
      enrollCancelled = true;
      return true;
    }
  }
  return false;
}

// ---------------- CHECK SLOT ----------------
void checkSlot() {
  delay(50);
  String idStr = "";
  unsigned long t = millis();
  while (millis() - t < 1000) {
    while (Serial.available()) {
      char ch = Serial.read();
      if (ch == '\n' || ch == '\r') break;
      if (isDigit(ch)) idStr += ch;
    }
    if (idStr.length() > 0) break;
    delay(10);
  }
  int id = idStr.toInt();
  if (id < 1 || id > 127) { Serial.println("FREE"); Serial.flush(); return; }
  if (finger.loadModel(id) == FINGERPRINT_OK) Serial.println("EXISTS");
  else Serial.println("FREE");
  Serial.flush();
}

// ---------------- ENROLL MODE ----------------
void sp(const char* msg) {
  Serial.println(msg);
  Serial.flush();
  delay(80);
}

void enrollMode() {
  enrollCancelled = false;

  sp("Enter ID (1-127): [X to cancel]");
  while (!Serial.available());

  // Check if the very first character is X (cancel before entering ID)
  char first = Serial.peek();
  if (first == 'X' || first == 'x') {
    Serial.read(); // consume it
    sp("Enroll Cancelled");
    sp("Enroll Done");
    return;
  }

  int id = Serial.parseInt();
  if (id <= 0 || id > 127) { sp("Invalid ID"); return; }

  Serial.print("Enrolling ID #"); Serial.println(id); Serial.flush(); delay(80);
  sp("Place finger... [X to cancel]");

  // ---- WAIT FOR 1ST FINGER SCAN ----
  int p = -1;
  while (p != FINGERPRINT_OK) {
    if (checkCancel()) {
      sp("Enroll Cancelled");
      sp("Enroll Done");
      return;
    }
    p = finger.getImage();
    delay(10);
  }

  if (finger.image2Tz(1) != FINGERPRINT_OK) {
    sp("Image conversion failed");
    sp("Enroll Done");
    return;
  }

  if (finger.fingerSearch() == FINGERPRINT_OK) {
    Serial.print("Already exists at ID #"); Serial.println(finger.fingerID); Serial.flush(); delay(80);
    sp("Duplicate fingerprint");
    sp("Enroll Done");
    return;
  }

  sp("Remove finger... [X to cancel]");
  delay(2000);

  // ---- WAIT FOR FINGER REMOVAL ----
  p = 0;
  while (p != FINGERPRINT_NOFINGER) {
    if (checkCancel()) {
      sp("Enroll Cancelled");
      sp("Enroll Done");
      return;
    }
    p = finger.getImage();
    delay(10);
  }

  sp("Place same finger again... [X to cancel]");

  // ---- WAIT FOR 2ND FINGER SCAN ----
  p = -1;
  while (p != FINGERPRINT_OK) {
    if (checkCancel()) {
      sp("Enroll Cancelled");
      sp("Enroll Done");
      return;
    }
    p = finger.getImage();
    delay(10);
  }

  if (finger.image2Tz(2) != FINGERPRINT_OK) {
    sp("Image conversion failed");
    sp("Enroll Done");
    return;
  }

  if (finger.createModel() == FINGERPRINT_OK) {
    if (finger.storeModel(id) == FINGERPRINT_OK) {
      sp("Stored Successfully!");
      hasVoted[id] = false;
    } else {
      sp("Store Failed");
    }
  } else {
    sp("Fingerprints did not match");
  }

  sp("Enroll Done");
}

// ---------------- LIST IDs ----------------
void sendStoredIDs() {
  Serial.println("LIST_START");
  for (int i = 1; i <= 127; i++) {
    if (finger.loadModel(i) == FINGERPRINT_OK) {
      Serial.print("ID:"); Serial.println(i);
    }
  }
  Serial.println("LIST_END");
}

// ---------------- DELETE ALL ----------------
void deleteAllFingerprints() {
  Serial.println("Deleting ALL fingerprints...");
  if (finger.emptyDatabase() == FINGERPRINT_OK) {
    Serial.println("All fingerprints deleted!");
    for (int i = 1; i <= 127; i++) hasVoted[i] = false;
  } else {
    Serial.println("Error deleting database");
  }
}

// ---------------- SEND RESULTS ----------------
void sendResults() {
  Serial.print("RESULT:LDF:"); Serial.println(ldfCount);
  Serial.print("RESULT:UDF:"); Serial.println(udfCount);
  Serial.print("RESULT:BJP:"); Serial.println(bjpCount);
  Serial.println("RESULT_END");
}

// ---------------- PROCESS VOTE ----------------
void processVote(int party, uint16_t color, String partyName) {
  drawMessageScreen("PLACE FINGER", ST77XX_YELLOW);

  int id = matchFingerprint();

  if (id > 0) {
    if (hasVoted[id]) {
      Serial.print("ALREADY:"); Serial.println(id);
      drawMessageScreen("ALREADY VOTED", 0x07FF);
      delay(1500);
      drawVotingScreen();
      return;
    }
    hasVoted[id] = true;
    if (party == 1) ldfCount++;
    if (party == 2) udfCount++;
    if (party == 3) bjpCount++;

    Serial.print("VOTE:"); Serial.print(partyName); Serial.print(":"); Serial.println(id);

    drawVoteCounted(partyName, color);
    delay(1500);
  } else {
    Serial.println("NOT_VERIFIED");
    drawMessageScreen("NOT VERIFIED", 0x07FF);
    delay(1500);
  }

  drawVotingScreen();
}

// ---------------- MATCH FINGERPRINT ----------------
int matchFingerprint() {
  unsigned long startTime = millis();
  while (millis() - startTime < 5000) {
    if (finger.getImage() == FINGERPRINT_OK) {
      if (finger.image2Tz() != FINGERPRINT_OK) return -1;
      if (finger.fingerSearch() == FINGERPRINT_OK) return finger.fingerID;
      return -1;
    }
  }
  return -1;
}

// ---------------- SCREENS ----------------
void drawVotingScreen() {
  tft.fillScreen(ST77XX_BLACK);
  tft.setTextSize(3);

  tft.setTextColor(ST77XX_WHITE);
  tft.setCursor(20, 0);
  tft.print("SELECT PARTY");

  tft.fillRoundRect(10, 45, 300, 50, 8, LDF_COLOR);
  tft.setTextColor(ST77XX_WHITE);
  tft.setCursor(130, 57);
  tft.print("LDF");

  tft.fillRoundRect(10, 105, 300, 50, 8, UDF_COLOR);
  tft.setTextColor(ST77XX_WHITE);
  tft.setCursor(130, 117);
  tft.print("UDF");

  tft.fillRoundRect(10, 165, 300, 50, 8, BJP_COLOR);
  tft.setTextColor(ST77XX_WHITE);
  tft.setCursor(130, 177);
  tft.print("BJP");
}

void drawVoteCounted(String partyName, uint16_t color) {
  tft.fillScreen(color);                          // Full background in party color

  // "VOTE COUNTED" — small, centered near top
  tft.setTextSize(2);
  tft.setTextColor(ST77XX_WHITE);
  int16_t labelX = (320 - (12 * 12)) / 2;        // 12 chars x ~12px at size 2
  tft.setCursor(labelX < 0 ? 0 : labelX, 70);
  tft.print("VOTE COUNTED");

  // Party name — big, centered in the middle
  tft.setTextSize(5);
  tft.setTextColor(ST77XX_WHITE);
  int16_t nameLen = partyName.length() * 30;      // ~30px per char at size 5
  int16_t nameX = (320 - nameLen) / 2;
  tft.setCursor(nameX < 0 ? 0 : nameX, 120);
  tft.print(partyName);
}

void drawMessageScreen(String msg, uint16_t color) {
  tft.fillScreen(ST77XX_BLACK);
  tft.setTextSize(3);
  tft.setTextColor(color);
  tft.setCursor(20, 120);
  tft.print(msg);
}
