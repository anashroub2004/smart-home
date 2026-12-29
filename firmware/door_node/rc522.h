// The little we need from an RC522 card reader: "is a card there, and what is its number (UID)?"
// Written here so the board needs no extra library. Register names and numbers: NXP MFRC522 datasheet, chapter 9.
#pragma once
#include <SPI.h>

struct Uid { uint8_t len = 0; uint8_t b[7] = {0}; };

class Rc522 {
 public:
  Rc522(int ss, int rst) : ss(ss), rst(rst) {}

  // SPI.begin() first. False = the reader does not answer (wires, or no 3.3V).
  bool begin() {
    pinMode(ss, OUTPUT); digitalWrite(ss, HIGH);
    pinMode(rst, OUTPUT); digitalWrite(rst, LOW); delay(5);
    digitalWrite(rst, HIGH); delay(50);
    wr(CommandReg, 0x0F); delay(50);                       // soft reset
    wr(TModeReg, 0x80); wr(TPrescalerReg, 0xA9);           // its own timer: 40 kHz ...
    wr(TReloadRegH, 0x03); wr(TReloadRegL, 0xE8);          // ... x 1000 = gives up on a silent card after 25 ms
    wr(TxASKReg, 0x40); wr(ModeReg, 0x3D);                 // 100% ASK, CRC start value of ISO 14443A
    wr(RFCfgReg, 0x70);                                    // most sensitive receiver
    wr(TxControlReg, rd(TxControlReg) | 0x03);             // antenna on
    return alive();
  }

  uint8_t version() { return rd(VersionReg); }             // 0x91 / 0x92, clones 0x88 / 0xB2 / 0x12
  bool alive() { uint8_t v = version(); return v != 0x00 && v != 0xFF && (rd(TxControlReg) & 0x03) == 0x03; }

  // One try. A card that stays on the reader may miss every second try: the caller waits a few misses for "gone".
  bool read(Uid& u) {
    uint8_t buf[9], n = 2;
    wr(CollReg, 0x00);
    uint8_t wake = 0x52;                                   // WUPA: also wakes a card we have already read
    if (!talk(&wake, 1, 7, buf, n) || n != 2) return false;
    u.len = 0;
    for (int level = 0; level < 2; level++) {              // 4 byte number = 1 level, 7 byte number = 2 levels
      uint8_t sel = level ? 0x95 : 0x93, ask[2] = {sel, 0x20}, id[5];
      n = 5;
      wr(CollReg, 0x00);
      if (!talk(ask, 2, 0, id, n) || n != 5 || (id[0] ^ id[1] ^ id[2] ^ id[3]) != id[4]) return false;
      uint8_t pick[9] = {sel, 0x70, id[0], id[1], id[2], id[3], id[4]};
      crc(pick, 7, pick + 7);
      n = 3;
      if (!talk(pick, 9, 0, buf, n) || n != 3) return false;
      bool more = buf[0] & 0x04;                           // SAK: the number goes on in the next level
      for (int i = more ? 1 : 0; i < 4; i++) if (u.len < 7) u.b[u.len++] = id[i];
      if (!more) return true;
    }
    return false;
  }

 private:
  enum { CommandReg = 0x01, ComIrqReg = 0x04, ErrorReg = 0x06, FIFODataReg = 0x09, FIFOLevelReg = 0x0A, BitFramingReg = 0x0D,
         CollReg = 0x0E, ModeReg = 0x11, TxControlReg = 0x14, TxASKReg = 0x15, RFCfgReg = 0x26, TModeReg = 0x2A,
         TPrescalerReg = 0x2B, TReloadRegH = 0x2C, TReloadRegL = 0x2D, VersionReg = 0x37 };
  int ss, rst;

  uint8_t bus(uint8_t addr, uint8_t v) {
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));      // slow: the wires on the mockup are long
    digitalWrite(ss, LOW);
    SPI.transfer(addr);
    v = SPI.transfer(v);
    digitalWrite(ss, HIGH);
    SPI.endTransaction();
    return v;
  }
  void wr(uint8_t reg, uint8_t v) { bus(reg << 1, v); }
  uint8_t rd(uint8_t reg) { return bus(0x80 | (reg << 1), 0); }

  // Send to the card and take its answer. lastBits: how many bits of the last byte go out (0 = all 8).
  bool talk(const uint8_t* out, uint8_t nOut, uint8_t lastBits, uint8_t* in, uint8_t& nIn) {
    wr(CommandReg, 0x00);                                  // idle
    wr(ComIrqReg, 0x7F);
    wr(FIFOLevelReg, 0x80);                                // empty the buffer
    for (int i = 0; i < nOut; i++) wr(FIFODataReg, out[i]);
    wr(BitFramingReg, lastBits);
    wr(CommandReg, 0x0C);                                  // transceive
    wr(BitFramingReg, 0x80 | lastBits);                    // go
    uint32_t t = millis();
    while (true) {
      uint8_t irq = rd(ComIrqReg);
      if (irq & 0x20) break;                               // an answer
      if ((irq & 0x01) || millis() - t > 40) return false; // its timer: no card
      delay(1);
    }
    if (rd(ErrorReg) & 0x1B) return false;                 // overflow, collision, parity, protocol
    uint8_t got = rd(FIFOLevelReg);
    if (got > nIn) return false;
    nIn = got;
    for (int i = 0; i < got; i++) in[i] = rd(FIFODataReg);
    return true;
  }

  static void crc(const uint8_t* d, int n, uint8_t* out) {  // CRC_A
    uint16_t c = 0x6363;
    while (n--) {
      uint8_t b = *d++ ^ (uint8_t)c;
      b ^= b << 4;
      c = (c >> 8) ^ ((uint16_t)b << 8) ^ ((uint16_t)b << 3) ^ (b >> 4);
    }
    out[0] = c & 0xFF; out[1] = c >> 8;
  }
};
