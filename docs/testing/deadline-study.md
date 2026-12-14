# Reserving time for one retry

[Issue #71](https://github.com/8r4n/linkwise/issues/71) asks whether a station
can complete more local client transfers before a mission deadline by using
duration estimates. This study compares three policies on synthetic inputs.
The candidate exists only in the offline `station-evaluation` feature. The
installed ranker and MCP authorization path are unchanged.

**Keep the reserve policy experimental.** It completed 12 more local
transfers by deadline than production and 17 fewer than freshest eligible.
It missed every deadline on the 16 large objects in the inverted-service
family. More transfers overall did not translate into the best on-time rate.

## Reserved comparison

The [held-out summary](data/deadline-2026-12-14/heldout/summary.json)
covers 128 matched scenarios and 384 policy runs. Every offer is in the
denominator, including late completions, failed sessions and timeouts.

| Outcome | Production | Freshest eligible | Deadline reserve |
| --- | ---: | ---: | ---: |
| Offered / admitted | 128 / 128 | 128 / 128 | 128 / 128 |
| Rejected | 0 | 0 | 0 |
| On time | 89 (69.53%) | 118 (92.19%) | 101 (78.91%) |
| Expired without on-time transfer | 39 | 10 | 27 |
| Attempts | 185 | 179 | 185 |
| Connected / attempts with known status | 128 / 149 | 142 / 176 | 143 / 167 |
| Local transfers / attempts with known status | 113 / 149 | 123 / 176 | 124 / 167 |
| Late transfers | 24 | 5 | 23 |
| Failed attempts | 36 | 53 | 43 |
| Timed out with unknown status | 36 | 3 | 18 |
| Wait / no route | 0 / 0 | 0 / 0 | 0 / 0 |
| Rankings replayed | 185 | 179 | 185 |

The primary difference was **+9.38 percentage points** against production,
with a paired 95% bootstrap interval of **+4.69 to +14.06**. Reserve won
26 matched deadline outcomes, tied 88 and lost 14. The secondary difference
was **−13.28 points** against freshest eligible, with an interval of
**−18.75 to −8.59**. Reserve won 4, tied 103 and lost 21.

### Where the regressions occurred

Each cell gives **on-time objects / attempts**, with 16 offers per policy
on each row. The right-hand count measures work spent, including retries.

| Family | Bytes | Production | Freshest eligible | Deadline reserve |
| --- | ---: | ---: | ---: | ---: |
| Trusted primary | 900 | 16 / 17 | 16 / 31 | 16 / 17 |
| Trusted primary | 1,800 | 15 / 17 | 14 / 27 | 14 / 25 |
| Narrow backup | 900 | 16 / 22 | 16 / 22 | 16 / 22 |
| Narrow backup | 1,800 | 0 / 32 | 14 / 26 | 14 / 23 |
| Inverted service | 900 | 16 / 20 | 14 / 18 | 16 / 20 |
| Inverted service | 1,800 | 12 / 20 | 15 / 17 | 0 / 32 |
| Fresh relay | 900 | 14 / 25 | 14 / 20 | 14 / 25 |
| Fresh relay | 1,800 | 0 / 32 | 15 / 18 | 11 / 21 |

Production and reserve tied on all 64 smaller objects. For large objects,
reserve gained 14 deadline completions in narrow backup and 11 in fresh
relay. It lost one in trusted primary and 12 in inverted service. In
trusted primary, production also spent eight fewer attempts than reserve
on large objects.

In the large inverted-service cases, the operator profile estimated
BETA at 10.5 seconds. Every BETA attempt timed out at 20 seconds. At the
20,001 ms observation, even the shortest estimated backup exceeded the
4,999 ms left. The rule tried GAMMA anyway. Fifteen retries completed late
and one failed. This failure mode makes duration error and the cost of
a retry with too little time important limits on any operational inference.

The [development summary](data/deadline-2026-12-14/development/summary.json)
contains four separate scenarios. Production and reserve each completed
three by deadline, freshest eligible two. Development data were excluded
from the reserved comparison. The same executable and plan ran each split
once. The study does not compare queue contention or admission rejection.

## Frozen design

The [pre-result commit](https://github.com/8r4n/linkwise/commit/14bdae1c3c8ddbb0a83c21bc2f2f160bf2ceb377)
pins the [plan](../../rust/tests/fixtures/station-deadline-v1.json),
[selector](../../rust/src/olm/evaluation/deadline/selector.rs) and
[generator](../../rust/src/olm/evaluation/deadline.rs). The plan SHA-256 is
`441b703e2feb5aa235ba607fd99925beae52bf3d59d65b167d029d24b8a1d67f`.
The [earlier benchmark](station-policy-evaluation.md) motivated the question.
None of its outcomes or seeds enter this comparison.

Every trial offers and admits one local object at virtual time zero. The
station has 25 seconds, at most three attempts, a 20-second session limit and
a 20-second failure cooldown. A transfer counts as on time if the client
finishes by the deadline. Each attempt costs an extra millisecond to observe
its terminal state. A late completion ends the trial and misses the primary
endpoint. A timeout leaves both connection and transfer telemetry unknown.

The station sees the same fresh inventory, forecast-shaped scores and report
ages in all three arms. Production prefers ALPHA. The freshest eligible
report belongs to GAMMA. Prior failures can change which channels are eligible.
Each choice goes through the same station preparation, authorization, start,
terminal-state and release checks. The evaluator restarts the station
with mutable provider files removed and requires every recorded ranking to replay.
The Python verifier checks the policy decisions separately.

### Information available to the candidate

The selector receives the station ranking, remaining attempts and one
queue record. Its deadline, size, operator profile and service estimates are
visible in each trace. The estimator adds 1,500 ms setup to the payload
duration rounded up to the next millisecond. Rates are declared planning
assumptions. No rates were fitted to trial results.

| Channel | Forecast score (bp) | Assumed bytes/s | 900 bytes | 1,800 bytes |
| --- | ---: | ---: | ---: | ---: |
| ALPHA | 9,000 | 100 | 10,500 ms | 19,500 ms |
| BETA | 6,500 | 200 | 6,000 ms | 10,500 ms |
| GAMMA | 4,000 | 300 | 4,500 ms | 7,500 ms |

For a station select decision, the candidate takes the highest ranked
eligible channel that leaves time for one different eligible retry if
another attempt is available. Each projected attempt must fit strictly
below the session limit and pay its observation tick. If no pair fits, the
candidate prefers the highest ranked single attempt that fits. If none fit,
it tries the shortest estimate, breaking ties by rank. An estimate can be
wrong. A retry always needs a new decision and authorization. Station waits
and no-route decisions take precedence.

For example, the 1,800-byte ALPHA and GAMMA estimates cost 27,002 ms
together. BETA and GAMMA cost 18,002 ms, so the candidate tries BETA first.
At 900 bytes, ALPHA and GAMMA cost 15,002 ms, so the candidate tries ALPHA.

### Independent synthetic scenarios

Development uses the balanced family and two seeds. The reserved study uses
16 different seeds, four distinct families and both payload sizes. Each
family, seed and size determines one persistent world shared by all three
policies. The private world controls connection, conditional transfer,
setup jitter and service rates. Its family, seed, durations and outcomes
are absent from the selector arguments. Production may use fewer attempts
when the preferred channel is reliable. The inverted-service family tests
whether wrong speed assumptions can harm the candidate.

The primary contrast is candidate minus production in on-time transfers
per offer. The secondary comparison uses freshest eligible. Each of 10,000
bootstrap samples draws entire seed clusters with replacement, keeping both
sizes, all four families and all three policies together. The 95% intervals
use ordered estimates 250 and 9,750. They describe variation across these
synthetic seeds. They have no simultaneous coverage guarantee and cannot
establish forecast skill, physical radio behavior, gateway acceptance or
recipient delivery.

## Reproduction

Use the frozen Rust revision above, a stable Rust toolchain, a native linker
and cached locked crates. Use the current verifier with the frozen source
root for byte comparisons. The commands below assume a Unix shell, Python
3.9 or later with its standard library, and two unused output paths.
The recorded Xavier run also passed the verifier and evidence tests on its
existing Python 3.8.10 interpreter. No external provider, radio, audio
endpoint or credentials are needed.

```sh
cargo build --locked --offline --manifest-path rust/Cargo.toml \
  --features station-evaluation --bin station-policy-bench
bench="${CARGO_TARGET_DIR:-rust/target}/debug/station-policy-bench"
for split in development heldout
do
  "$bench" --manifest rust/tests/fixtures/station-deadline-v1.json \
    --split "$split" --output "/tmp/linkwise-deadline-$split"
done
```

The runner defaults to the original two-policy study if the manifest is
omitted. The deadline study rejects a changed plan or an existing output
directory. It writes a summary, source digests, worlds, traces and raw station
journals. Paths, UUIDs and executable hashes may vary across builds.
The compact evidence includes every trial. For an offline consistency check
from the repository root run

```sh
python3 tools/verify-station-policy-evidence.py \
  docs/testing/data/deadline-2026-12-14/heldout
```

Pass a newly generated output directory instead to include raw journal checks.
Add `--source-root PATH` and `--executable PATH` to compare exact bytes.
Use `--output NEW_FILE` for a verification receipt. The verifier checks
the declared worlds, queue estimates, selections, telemetry, totals and both
intervals. It exits nonzero on disagreement. These checks establish internal
consistency only. They cannot authenticate a build or independently establish
real performance.

Run `python3 tools/test-deadline-evidence.py` for six development-evidence
checks. They exercise unchanged data and altered durations, public estimates,
decisions, leaked evaluator fields and bootstrap limits. The tests update
the affected trace and file hashes so the verifier must detect the changed
meaning. See the [evidence index](data/deadline-2026-12-14/README.md) for
the full-run receipts and archive scope.
