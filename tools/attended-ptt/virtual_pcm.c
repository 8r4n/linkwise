// Offline test double for player.c. Link without libasound. No audio devices.
#include <alsa/asoundlib.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>

static int blocks;
static unsigned long long total;
static int token;

int snd_pcm_open(snd_pcm_t **p, const char *name, snd_pcm_stream_t stream, int mode) {
    if (strcmp(name, "hw:CARD=CODEC,DEV=0") || stream != SND_PCM_STREAM_PLAYBACK ||
        mode != SND_PCM_NONBLOCK) return -1;
    *p = (snd_pcm_t *)&token;
    return 0;
}
int snd_pcm_set_params(snd_pcm_t *p, snd_pcm_format_t format, snd_pcm_access_t access,
                       unsigned int channels, unsigned int rate, int resample,
                       unsigned int latency) {
    return p && format == SND_PCM_FORMAT_S16_LE && access == SND_PCM_ACCESS_RW_INTERLEAVED &&
        channels == 1 && rate == 48000 && !resample && latency == 40000 ? 0 : -1;
}
int snd_pcm_nonblock(snd_pcm_t *p, int mode) { return p && !mode ? 0 : -1; }
static int backpressure;
int snd_pcm_wait(snd_pcm_t *p, int timeout) {
    if (!p || timeout != 40 || backpressure != 1) return -1;
    backpressure = 2;
    return 1;
}
snd_pcm_sframes_t snd_pcm_writei(snd_pcm_t *p, const void *buffer, snd_pcm_uframes_t n) {
    // The station codec accepted 128 frames on its eighth 256-frame write.
    static int pending;
    static int16_t suffix[128];
    if (!p || n != (pending ? 128u : 256u)) return -1;
    if (pending) {
        if (memcmp(buffer, suffix, sizeof suffix)) return -1;
        if (!backpressure) {
            backpressure = 1;
            return -EAGAIN;
        }
        if (backpressure != 2) return -1;
        pending = 0;
    } else if (blocks == 7) {
        memcpy(suffix, (const int16_t *)buffer + 128, sizeof suffix);
        pending = 1;
        for (int i = 0; i < 128; ++i) total += abs(((const int16_t *)buffer)[i]);
        return 128;
    }
    for (snd_pcm_uframes_t i = 0; i < n; ++i) total += abs(((const int16_t *)buffer)[i]);
    if (++blocks % 8 == 0) usleep(42667);
    return n;
}
int snd_pcm_drain(snd_pcm_t *p) { return p && blocks == 1008 && total ? 0 : -1; }
int snd_pcm_close(snd_pcm_t *p) { return p ? 0 : -1; }
