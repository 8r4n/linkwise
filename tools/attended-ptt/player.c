// Dedicated Linux ALSA child. No CAT access. fd 0 is a start pipe,
// fd 1 reports readiness and progress. The last argument names a sealed
// in-memory PCM descriptor inherited from the station supervisor.
#include <alsa/asoundlib.h>
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <sys/prctl.h>
#include <unistd.h>
#include <time.h>

// Pipe records fit in PIPE_BUF. Positive counts are cumulative ALSA accepts.
// Zero is reserved for confirmed drain and close. No writes to disk while keyed.
static int progress(uint64_t frames) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return -1;
    uint64_t record[] = { (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec, frames };
    return write(1, record, sizeof record) == (ssize_t)sizeof record ? 0 : -1;
}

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
        if (read(fd, block, sizeof block) != sizeof block) return 6;
        // A positive short write accepted a prefix. Submit only the suffix.
        // Some USB drivers still signal EAGAIN after switching to blocking mode.
        // Bound backpressure per block. Never restart after an underrun.
        int waits = 0;
        for (int offset = 0; offset < 256;) {
            int left = 256 - offset;
            snd_pcm_sframes_t n = snd_pcm_writei(pcm, block + offset, left);
            if (n == -EAGAIN) {
                if (++waits > 3) return 10;
                int ready = snd_pcm_wait(pcm, 40);
                if (ready != 1) return ready == -EPIPE ? 11 : 10;
                continue;
            }
            if (n == -EPIPE) return 11;
            if (n <= 0 || n > left) return 6;
            offset += (int)n;
            if (progress((uint64_t)i * 256 + offset)) return 7;
        }
    }
    int drain = snd_pcm_drain(pcm);
    if (drain == -EPIPE) return 11;
    if (drain < 0 || snd_pcm_close(pcm) < 0) return 8;
    return progress(0) ? 9 : 0;
}
