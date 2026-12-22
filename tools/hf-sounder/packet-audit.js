// Paste into the console of an already connected, permitted KiwiSDR USB session.
// No device, socket, receiver setting or audio recording is created by this script.
(() => {
    const socket = ws_snd;
    const settings = () => [ext_get_freq_Hz(), ext_get_passband(), ext_get_mode(),
        audio_input_rate, audio_compression, agc, manGain, socket.readyState];
    const setup = settings();
    if (window.linkwisePacketAudit || socket.readyState !== 1 ||
        setup[2] !== "usb" || setup[3] !== 12000 || setup[4] !== false || setup[5] !== 0)
        throw new Error("Use a fresh, connected 12 kHz uncompressed fixed-gain USB session");
    const rows = [];
    const stats = {count: 0, events: 0, clip: 0, zero: 0};
    const audit = window.linkwisePacketAudit = {setup, stats, rows};
    // Only on a NIST test frequency, reduce each 5 ms window to three levels.
    // No phase, sample values or playable audio are exported.
    const timeSignal = [2500000, 5000000, 10000000, 15000000, 20000000, 25000000]
        .includes(setup[0].carrier);
    if (timeSignal) audit.levels = [];
    const weights = Array.from({length: 60}, (_, i) => [
        Math.cos(i*Math.PI/6), Math.sin(i*Math.PI/6),
        Math.cos(i*Math.PI/5), Math.sin(i*Math.PI/5)
    ]);
    const power = p => Math.round(10 * Math.log10(1 + p));
    let bin = 0, a = 0, b = 0, c = 0, h = 0, total = 0;
    function updateLevels(v) {
        const w = weights[bin];
        a += w[0]*v; b += w[1]*v; c += w[2]*v; h += w[3]*v;
        total += v*v;
        if (++bin === 60) {
            audit.levels.push([power((a*a+b*b)/900), power((c*c+h*h)/900), power(total/60)]);
            bin = a = b = c = h = total = 0;
        }
    }
    function finish() {
        socket.removeEventListener("message", observe);
        clearTimeout(limit);
        audit.end = settings();
        console.info("Packet audit stopped. Release the receiver.", stats.count);
    }
    function observe(event) {
        const m = performance.now(), w = Date.now();
        stats.events++;
        if (!event.data || !(event.data.byteLength >= 10)) return;
        const d = new DataView(event.data);
        if (d.getUint8(0) !== 83 || d.getUint8(1) !== 78 || d.getUint8(2) !== 68) return;
        const f = d.getUint8(3);
        if ((f & 24) === 0) {
            let nonzero = false;
            for (let i = 10; i + 1 < d.byteLength; i += 2) {
                const v = d.getInt16(i, !!(f & 128));
                if (v) nonzero = true;
                if (timeSignal) updateLevels(v);
                if (Math.abs(v) >= 32767) stats.clip++;
            }
            if (!nonzero) stats.zero++;
        }
        rows.push([m, w, d.getUint32(4, true), f, d.byteLength, audio_input_rate]);
        if (++stats.count >= Math.ceil(120 * 12000 / 512)) finish();
    }
    const limit = setTimeout(finish, 125000);
    socket.addEventListener("message", observe);
})();
