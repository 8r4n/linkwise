// Dedicated Linux ALSA child. No CAT access. fd 0 is a start pipe,
// fd 1 reports readiness and progress. The last argument names a sealed
// in-memory PCM descriptor inherited from the station supervisor.
#include <alsa/asoundlib.h>
#include <signal.h>
#include <stdint.h>
#include <sys/prctl.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 3 || prctl(PR_SET_PDEATHSIG, SIGKILL) ||
        getppid() != (pid_t)atoi(argv[1])) return 2;
    int fd = atoi(argv[2]);
    snd_pcm_t *pcm;
    if (snd_pcm_open(&pcm, "hw:CARD=CODEC,DEV=0", SND_PCM_STREAM_PLAYBACK,
                     SND_PCM_NONBLOCK) < 0) return 3;
    if (snd_pcm_set_params(pcm, SND_PCM_FORMAT_S16_LE,
            SND_PCM_ACCESS_RW_INTERLEAVED, 1, 48000, 0, 40000) < 0 ||
        snd_pcm_nonblock(pcm, 0) < 0) return 4;
    char go;
    if (write(1, "R", 1) != 1 || read(0, &go, 1) != 1 || go != 'G') return 5;
    int16_t block[256];
    for (int i = 0; i < 1008; i++) {
        if (read(fd, block, sizeof block) != sizeof block ||
            snd_pcm_writei(pcm, block, 256) != 256) return 6;
        if (i % 8 == 7 && write(1, ".", 1) != 1) return 7;
    }
    if (snd_pcm_drain(pcm) < 0 || snd_pcm_close(pcm) < 0) return 8;
    return write(1, "D", 1) == 1 ? 0 : 9;
}
