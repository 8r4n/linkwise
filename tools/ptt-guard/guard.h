// Independent one-shot interlock. All times are unsigned milliseconds.
// No serial command can arm, clear a fault or extend the absolute deadline.
#pragma once
#include <stdint.h>

struct Guard {
    enum { OK=1, READY=2, DRIVE=4, PTT=8, RF=16, TRIP=32, QUIET=64, SEEN=128 };
    enum { Q='?', KEY='K', HEART='H', STOP='S' };
    enum { TIMEOUT=200, LIMIT=6200, START=650, DROPOUT=250, QUIET_MS=300 };
    uint32_t start=0, last=0, last_rf=0, quiet_since=0, arm_time=0;
    bool low_seen=false, armed=false, driving=false, spent=false, trip=false;
    bool seen=false, measuring=false, quiet=false;
    uint8_t flags=0;
    void stop(bool fault) {
        trip |= fault;
        spent = true;
        armed = driving = false;
    }
    // Port D bits 2..7: safety chain, arm, PTT off/on, RF quiet/present.
    uint8_t poll(uint32_t now, uint8_t pins, uint8_t cmd=0) {
        const bool arm = pins & 8, ptt = pins & 32, rf = pins & 128;
        const bool valid = (pins & 4) && (bool(pins & 16) != ptt)
                           && (bool(pins & 64) != rf);
        if (cmd == STOP) stop(false);
        if (!valid || ptt || rf || driving) {
            measuring = quiet = false;
        } else {
            if (!measuring) { measuring=true; quiet_since=now; }
            quiet = now-quiet_since >= QUIET_MS;
        }
        if (driving) {
            if (rf && ptt) { seen=true; last_rf=now; }
            if (!valid || !arm || now-start >= LIMIT || now-last >= TIMEOUT ||
                (!seen && now-start >= START) || (seen && (!ptt || now-last_rf >= DROPOUT)) ||
                cmd == KEY) stop(true);
            else if (cmd == HEART) last = now;
        } else if (!spent) {
            if (armed && (!arm || !quiet || now-arm_time >= 30000)) stop(true);
            if (!armed && !spent) {
                if (!arm) low_seen=quiet;
                else if (low_seen && quiet) { armed=true; arm_time=now; }
                else low_seen=false;
            }
            if (cmd == KEY) {
                if (armed && quiet) {
                    driving=true; armed=false; start=last=now;
                    measuring=quiet=false;
                } else stop(true);
            }
        }
        if (spent && (!valid || ptt || rf) && !driving) measuring=quiet=false;
        flags=(valid?OK:0)|(armed?READY:0)|(driving?DRIVE:0)|(ptt?PTT:0)|
              (rf?RF:0)|(trip?TRIP:0)|(quiet?QUIET:0)|(seen?SEEN:0);
        return flags;
    }
};

inline uint16_t frame_crc(const uint8_t *bytes) {
    uint16_t crc=0xffff;
    for (uint8_t i=0;i<8;i++) {
        crc ^= uint16_t(bytes[i])<<8;
        for (uint8_t j=0;j<8;j++)
            crc = (crc&0x8000) ? (crc<<1)^0x1021 : crc<<1;
    }
    return crc;
}
