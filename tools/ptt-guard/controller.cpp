// ATmega328P, 16 MHz, dedicated isolated UART. No bootloader or internal pullups.
// External fail-off bias and an independent series inhibit are mandatory.
#include <avr/io.h>
#include <avr/interrupt.h>
#include <avr/wdt.h>
#include <util/atomic.h>
#include "guard.h"

static volatile uint32_t ticks;
ISR(TIMER0_COMPA_vect) { ++ticks; }

static void outputs(const Guard &g) { PORTB = g.driving ? 3 : 0; }

int main() {
    PORTB=0;
    DDRB=3;
    MCUSR=0;
    wdt_enable(WDTO_120MS);
    TCCR0A=_BV(WGM01);
    OCR0A=249;
    TIMSK0=_BV(OCIE0A);
    TCCR0B=_BV(CS01)|_BV(CS00);
    UBRR0=25; // 38400, 8N1
    UCSR0B=_BV(RXEN0)|_BV(TXEN0);
    UCSR0C=_BV(UCSZ00)|_BV(UCSZ01);
    sei();
    Guard g;
    uint8_t b[10], n=0;
    uint32_t then=0;
    for (;;) {
        uint32_t now;
        ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { now=ticks; }
        g.poll(now,PIND);
        outputs(g);
        wdt_reset();
        const uint8_t status=UCSR0A;
        if (!(status&_BV(RXC0))) continue;
        const uint8_t x=UDR0;
        if (status&(_BV(FE0)|_BV(DOR0)|_BV(UPE0))) { g.stop(true); n=0; continue; }
        if (now-then>15) n=0;
        then=now;
        if (n==0 && x!='L') continue;
        b[n++]=x;
        if (n!=sizeof b) continue;
        n=0;
        if (b[1]!='W' || b[2]!=1 || frame_crc(b)!=(uint16_t(b[9])<<8 | b[8])) {
            g.stop(true);
            continue;
        }
        b[1]='R';
        b[3]=g.poll(now,PIND,b[3]);
        outputs(g);
        uint16_t crc=frame_crc(b);
        b[8]=crc; b[9]=crc>>8;
        for (auto v:b) {
            while (!(UCSR0A&_BV(UDRE0))) {}
            UDR0=v;
        }
    }
}
