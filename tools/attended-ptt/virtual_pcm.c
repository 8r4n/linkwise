// Offline test double for player.c. Link without libasound. No audio devices.
#include <alsa/asoundlib.h>
#include <stdint.h>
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
snd_pcm_sframes_t snd_pcm_writei(snd_pcm_t *p, const void *buffer, snd_pcm_uframes_t n) {
    if (!p || n != 256) return -1;
    for (int i = 0; i < 256; ++i) total += abs(((const int16_t *)buffer)[i]);
    if (++blocks % 8 == 0) usleep(42667);
    return n;
}
int snd_pcm_drain(snd_pcm_t *p) { return p && blocks == 1008 && total ? 0 : -1; }
int snd_pcm_close(snd_pcm_t *p) { return p ? 0 : -1; }
