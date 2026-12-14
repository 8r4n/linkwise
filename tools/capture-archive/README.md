# Coordinate passive capture and archival progress

The local receiver writes ten-second PCM blocks. Two decoders consume them
at different speeds. A separate FLAC worker compresses batches, verifies
each round trip and periodically retires old PCM. An empty decoder progress
file used to terminate that worker. See [issue 109](https://github.com/8r4n/linkwise/issues/109).

Use Python 3.8 or newer, the standard library and one trusted private
directory per recording on a local filesystem with atomic same-directory
replacement. Use exactly one writer per cursor. Run the synthetic tests
from the repository root, without receiver hardware, files or credentials.

~~~sh
python3 -B tools/capture-archive/test_checkpoint.py
~~~

All eight tests should pass on Linux. The open-descriptor check requires
POSIX semantics. The tests inject a rename failure and exercise both
decoder backlogs, malformed state, restart and the initial capture window.

## Integrate with the local workers

Place `checkpoint.py` beside the workers or put its directory on their
Python import path. Use `pathlib.Path` for filenames. The private recorder
and its raw data are outside this repository. The following calls belong
in the corresponding worker after its own output is committed.

~~~python
from pathlib import Path
import checkpoint

run = Path("/private/capture/current")
# Primary decoder only, after handling block i.
checkpoint.publish(run / "through", i)
# Secondary decoder only, after handling block j.
checkpoint.publish(run / "weakthrough", j)
~~~

In the archiver, publish the **next unarchived** block after checking
the FLAC against the original PCM and recording the result. Both decoder
indices above are **last completed**. Existing decimal files are accepted.

~~~python
checkpoint.publish(run / "archived", next_block)
limit = checkpoint.retire_before(run, next_block)
if limit is None:
    print("Progress unavailable. Skipping this cleanup pass.")
~~~

Continue archiving on a skipped pass. A numeric result is an exclusive
upper bound on any cleanup already permitted by the operator's policy.
Zero protects the entire prefix. Use only separately verified, safely
retained archives. The helper never removes audio. Keep at least 90
archived blocks (15 minutes) and guard both decoders by subtracting two
from each progress value. For example, next block 930 and completed
blocks 925 and 929 yield 840. A slow secondary at 33 lowers this to 31.
Missing, unreadable, empty or malformed progress suspends cleanup.
Progress at or beyond the archive cursor also needs a corresponding
nine-digit, zero-padded PCM filename such as `000000935.pcm`.

## Failure and storage limits

Each successful publish replaces one cursor with a private decimal file.
A failed write or rename raises an exception. Preserve the old cursor
and reconcile output before retrying. A killed writer can leave an
unreferenced temporary file. Readers accept a bounded unsigned decimal
up to 2⁶³ − 1 with an optional final LF. A valid earlier cursor can be
stale. Check input continuity, cursor advancement and free space separately.

Atomic replacement provides visibility to concurrent readers. It does
not guarantee power-loss durability, validate the recording or detect
reuse of a directory, dishonest progress or a plausible numeric prefix
from a legacy writer. A missing archive cursor in a populated directory
requires reconciliation against the archive log before restart. Do not
default it to zero. Avoid multiple archivers or reusing old cursors.
Bound the raw spool and the verified archive separately. At 48 kHz,
16-bit mono, each ten-second block is 960,000 bytes. A 90-block reserve
alone consumes 86,400,000 bytes. Stalled workers can require more space.
No time limit, deletion policy, receiver control or service is installed.
