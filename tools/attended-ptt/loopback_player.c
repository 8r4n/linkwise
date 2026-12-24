// Offline build of player.c. Only the ALSA file -> null route exists.
// The runner supplies a new, private working directory for each capture.
#include <alsa/asoundlib.h>
#include <string.h>
static int loopback_open(snd_pcm_t **pcm, const char *name, snd_pcm_stream_t stream, int mode) {
    static const char route[] =
        "pcm.loop { type file slave.pcm { type null } file \"returned.s16\" format raw }";
    if (strcmp(name, "hw:CARD=CODEC,DEV=0") || stream != SND_PCM_STREAM_PLAYBACK)
        return -EINVAL;
    snd_config_t *config;
    snd_input_t *input;
    int rc = snd_config_top(&config);
    if (rc < 0) return rc;
    rc = snd_input_buffer_open(&input, route, sizeof(route) - 1);
    if (rc >= 0) {
        rc = snd_config_load(config, input);
        snd_input_close(input);
        if (rc >= 0) rc = snd_pcm_open_lconf(pcm, "loop", stream, mode, config);
    }
    snd_config_delete(config);
    return rc;
}

#define snd_pcm_open loopback_open
#include "player.c"
