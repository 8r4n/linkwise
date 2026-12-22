// Observe a single Kiwi socket through both time references and the sounding.
// The caller sets retainPcm only for a permitted recording.
(() => {
    const socket = ws_snd;
    if (window.lwSession || !socket.url.startsWith('wss://kiwisdr.kk6uc.org/'))
        throw new Error("Expected a fresh UCSD secure receiver session");
    const state = window.lwSession = {socket, packets: [], levels: [], pcm: [],
        phase: 'before', index: 0, retained: 0, fault: false};
    // A 1 kHz tuning offset places the two time-code sidebands at 900/1100 Hz.
    const lf = typeof wwvbTime !== 'undefined' && wwvbTime;
    const coded = lf || (typeof timeCode !== 'undefined' && timeCode);
    const scale = coded ? 2 : 1;
    const codeWeights = Array.from({length: 120}, (_, i) => [900,1000,1100].flatMap(f =>
        [Math.cos(i*Math.PI*f/6000), Math.sin(i*Math.PI*f/6000)]));
    const sums = new Float64Array(6);
    state.code = [];
    let sub = 0;
    const weights = Array.from({length: 60}, (_, i) => [
        Math.cos(i*Math.PI*scale/6), Math.sin(i*Math.PI*scale/6),
        Math.cos(i*Math.PI*(coded ? 11/30 : 1/5)), Math.sin(i*Math.PI*(coded ? 11/30 : 1/5))
    ]);
    let bin = 0, a = 0, b = 0, c = 0, h = 0, power = 0;
    const db = p => Math.round(10 * Math.log10(1 + p));
    socket.addEventListener('close', () => { state.fault = true; });
    socket.addEventListener('message', event => {
        // A context switch between the clock reads can mimic a clock step.
        // Keep only a tightly paired read. Never relax the clock step limit.
        let m, w, end;
        for (let attempt = 0; attempt < 3; attempt++) {
            m = performance.now();
            w = Date.now();
            end = performance.now();
            if (end - m <= 3) break;
        }
        if (end - m > 3) state.fault = true;
        m = (m + end) / 2;
        if (!event.data || !(event.data.byteLength >= 10)) return;
        const d = new DataView(event.data);
        if (d.getUint8(0) !== 83 || d.getUint8(1) !== 78 || d.getUint8(2) !== 68) return;
        try {
            const phase = state.phase;
            const f = d.getUint8(3), seq = d.getUint32(4, true);
            const freq = ext_get_freq_Hz(), cuts = ext_get_passband();
            const ok = socket === ws_snd && socket.readyState === 1 &&
                ext_get_mode() === 'usb' && audio_compression === false &&
                agc === 0 && manGain === 50 && cuts.low === 300 && cuts.high === 2600;
            if (!ok || (f & 24) || d.byteLength !== 1034) state.fault = true;
            const ref = phase === 'before' || phase === 'after';
            const capture = phase === 'target' && state.retained < 2813;
            let clip = 0, nonzero = false, bytes = '';
            if (!ref) bin = a = b = c = h = power = 0;
            if (!ref) { sub = 0; sums.fill(0); }
            for (let p = 10; p + 1 < d.byteLength; p += 2) {
                const v = d.getInt16(p, !!(f & 128));
                if (v) nonzero = true;
                if (Math.abs(v) >= 32767) clip++;
                if (capture && retainPcm) bytes += String.fromCharCode(v & 255, (v >> 8) & 255);
                if (ref) {
                    if (coded) {
                        const u = codeWeights[sub++];
                        for (let k = 0; k < 6; k++) sums[k] += u[k]*v;
                        if (sub === 120) {
                            const level = k => db((sums[k]**2+sums[k+1]**2)/3600);
                            // Preserve the signed 1 kHz phasor for WWVB phase decoding.
                            state.code.push(lf ? [phase,sums[2],sums[3]] :
                                [phase,level(0),level(2),level(4)]);
                            sub = 0;
                            sums.fill(0);
                        }
                    }
                    const z = weights[bin++];
                    a += z[0]*v; b += z[1]*v; c += z[2]*v; h += z[3]*v; power += v*v;
                    if (bin === 60) {
                        state.levels.push([phase, db((a*a+b*b)/900), db((c*c+h*h)/900), db(power/60)]);
                        bin = a = b = c = h = power = 0;
                    }
                }
            }
            if (capture) {
                if (retainPcm) state.pcm.push(btoa(bytes));
                state.retained++;
            }
            state.packets.push([m,w,seq,f,d.byteLength,audio_input_rate,
                                phase,freq.carrier,clip,nonzero,state.index++]);
        } catch (e) { state.fault = true; }
    });
})();
