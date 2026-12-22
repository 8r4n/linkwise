// Native tests exercise the same state machine as the AVR build. No I/O.
#include <initializer_list>
#include "guard.h"
#include <cassert>
#include <cstdio>
constexpr uint8_t safe=4|16|64, arm=safe|8, tx=4|8|32|128;
static Guard start(uint32_t t=0) {
    Guard g;
    g.poll(t, safe);
    g.poll(t+300, safe);
    assert(g.poll(t+301, arm)==(Guard::OK|Guard::READY|Guard::QUIET));
    assert(g.poll(t+302,arm,Guard::KEY)==(Guard::OK|Guard::DRIVE));
    return g;
}
int main(){
    const uint8_t wire[]={'L','W',1,'?',4,5,6,7};
    assert(frame_crc(wire)==0xf27d);
    Guard g;
    g.poll(0,arm);
    assert(!(g.poll(500,arm,Guard::KEY)&Guard::DRIVE));
    g=start();
    assert(g.poll(320,tx,Guard::HEART)&Guard::SEEN);
    assert(g.poll(519,tx)&Guard::DRIVE);
    assert(g.poll(520,tx,Guard::HEART)&Guard::TRIP);
    assert(!g.driving);
    g.poll(525,safe);
    g.poll(900,safe);
    assert(!(g.poll(901,arm,Guard::KEY)&Guard::DRIVE));
    for (auto pins : {tx&~4, tx&~8, tx&~128, tx|64, tx&~32, tx|16}) {
        g=start();
        assert(g.poll(320,pins)&Guard::TRIP);
        assert(!g.driving);
    }
    g=start();
    g.poll(320,tx);
    g.poll(321,tx,Guard::STOP);
    assert(!g.driving);
    assert(!(g.poll(700,tx)&Guard::QUIET));
    g.poll(701,safe);
    assert(!(g.poll(1000,safe)&Guard::QUIET));
    assert(g.poll(1001,safe)&Guard::QUIET);
    assert(!(g.poll(1002,tx)&Guard::QUIET));
    for (uint32_t offset : {0u,0xfffff000u}) {
        g=start(offset);
        for (uint32_t t=303;t<6502;++t)
            assert(g.poll(offset+t,tx,Guard::HEART)&Guard::DRIVE);
        assert(g.poll(offset+6502,tx,Guard::HEART)&Guard::TRIP);
    }
    g=start();
    for (int i=303;i<=952;i++)g.poll(i,arm,Guard::HEART);
    assert(g.trip && !g.driving);
    g=start();
    g.poll(320,tx);
    for (int i=321;i<=570;i++)g.poll(i,4|8|32|64,Guard::HEART);
    assert(g.trip && !g.driving);
    g=start();
    assert(g.poll(321,tx,Guard::KEY)&Guard::TRIP);
    puts("Guard logic passed. Outputs and release timing remain unmeasured.");
}
