# Direct peer queue and retry evidence

The directory mailbox supports a single destination per envelope. Every
To and Cc address must match the connected peer. It leaves other mail alone.
A scheduled call is one explicit operation. There is no background dialer,
radio permission, routing service or proof of recipient retrieval.

## Inspect a queue

Use the same Linkwise build for every process. Build the CLI with
`cargo build --locked --manifest-path rust/Cargo.toml --bins` and put
`rust/target/debug` on PATH. Use a private, local directory on a filesystem
that supports advisory locks and atomic publication. Stop older clients
and back up the **whole** directory together before upgrading. Older builds
do not enforce the new lease, understand held mail or honor retry delays.

The following commands use a synthetic B2F envelope addressed to SIM002.
Replace RETRY1 with its exact message ID. Queueing initializes the directory.

```sh
linkwise mail queue ./mailbox message.b2f
linkwise mail schedule ./mailbox SIM002
linkwise mail status ./mailbox RETRY1
```

Inspection and conditional calling require an existing inbox, outbox and
finished directory. They can create lock files and the attempts directory.
A missing mount, busy owner, missing message or invalid evidence returns
a nonzero exit status. Treat this as unavailable information. Neither
inspection command opens modem sockets or reads the inbox contents.

| Schedule field | Meaning for the selected peer |
| --- | --- |
| `ready` | Eligible now, including any remaining immediate retry |
| `waiting` | Still within a delay or behind the recorded clock |
| `next_retry_utc_seconds` | Earliest waiting deadline in Unix seconds, or null |
| `exhausted` | No attempts left, original still available |
| `held` | Terminal refusal with uncertain earlier receipt, original retained |
| `unresolved_data` | Possible earlier transfer, overlaps the other counts |

The first four **counts** (ready, waiting, exhausted and held) are mutually
exclusive. Confirmed and definitively rejected envelopes no longer appear.
A status response separates local submission, charged attempts, state,
peer acceptance and recipient retrieval. JSON null means unknown.

| State | Peer acceptance | Evidence |
| --- | --- | --- |
| queued | unknown | Published locally |
| interrupted | unknown | Reservation without a completed outcome |
| deferred | unknown | Peer asked for a later attempt |
| exhausted | unknown | Budget used, no recorded DATA intent |
| ambiguous | unknown | DATA could have left, or pre-upgrade history is absent |
| legacy_refusal | unknown | Old terminal refusal has no attempt record |
| rejected | false | Refusal without possible earlier DATA for this submission |
| confirmed | true | Valid protocol turn following DATA, or prior confirmation marker |

Ambiguity takes precedence over deferral or exhaustion. Consult the
schedule before planning another call. A legacy terminal marker carries
a null attempt count. For pending legacy mail the count starts at zero on
upgrade and reflects only new reservations. Recipient retrieval remains
null even after confirmation. A Sent copy is local evidence only.

## One conditional call

On a two-ended virtual bench with **no physical radio**, an operator may
invoke `linkwise mail exchange --if-due MAILBOX LOCAL PEER COMMAND_PORT DATA_PORT`
against the intended local modem. See the isolated test below for a
complete example with temporary ports. A connection to a real modem can
initiate transmission. Queue readiness confers no authority to transmit.

The command takes the exclusive mailbox lease, reserves up to five
eligible envelopes before opening sockets, then runs one exchange.
`{"exchange":"not_due"}` means no call was made.
`{"exchange":"completed"}` means the session and disconnect succeeded.
Check each message separately. Failed connections consume reservations.
Subsequent batches are charged before the proposal leaves. An interrupted
batch may consume only the durable prefix of its reservations.

Ordinary `mail exchange` and `mail listen` still permit inbound-only
sessions. They charge eligible offers at proposal time. Do not use those
commands as a polling loop. All modes share the same offer budget.

* Four reservations are available per message. The second is immediately
  eligible to recover a lost acknowledgement. The third waits 60 seconds
  and the fourth waits 300 seconds after the latest recorded step.
* These are conservative bench settings. Time uses the host UTC clock.
  A backward clock change can postpone eligibility and a forward jump
  can shorten elapsed waits. There is no implicit reset.
* A refusal after possible DATA can mean the peer already holds the ID.
  A terminal ambiguous marker suppresses further calls for that ID.
  Reconcile with independent peer evidence. Preserve the ID, envelope
  and complete history. Do not delete markers to force another offer.

## Persistence and trust

The lease follows the host and worker through cancellation. A separate
short lock serializes submissions. A concurrent completion publishes its
permanent marker before removing the outbox file. Another submission checks
the outbox first, then the marker. It cannot reuse the ID during this handoff.
A busy submitter can cause a temporary enqueue error.

Each new MID reserves its envelope digest before outbox publication.
An interrupted publication can be resumed by submitting the same bytes.
In `attempts/<hexadecimal MID>.b2f/`, up to nine numbered JSON files
record the version, sequence, envelope SHA-256, step and UTC second.
The initial queue record is followed by at most four reservations, each
with at most one deferred or sending step. The sending step precedes DATA.
The reader checks ordering, digest, timestamps and record size.

This is a private recovery log. The directory names are reversible and
the hashes can identify known messages. Protect them with the mailbox.
An owner who deletes trailing records or restores an incomplete backup
can defeat the history. File counts grow with distinct MIDs. Never trim
this state independently of mail. Unix syncs files and directories.
Windows sudden power loss and device filesystems still need qualification.

## Reproduce offline

From the repository root, use Python 3.8 or later without optimization,
a writable temporary directory, loopback TCP and the two built binaries.
No modem or profile is required for the first two tests.

```sh
cli=rust/target/debug/linkwise
modem=rust/target/debug/linkwise-modemd
profile=reference/vara/fixtures/level4/bw500-level4.json
python3 tools/test-winlink-modem.py "$cli" --retry-only
python3 tools/test-winlink-modem.py "$cli" --imap-only
python3 tools/fetch-modem-profile.py
python3 tools/test-winlink-modem.py "$cli" "$modem" "$profile"
python3 tools/test-winlink-modem.py "$cli" "$modem" "$profile" --mail-bridge
```

The profile fetch needs network access unless already cached. The tests
use local subprocesses. The retry test holds two non-listening ports,
checks two connection refusals and a skipped third call, then checks the
unchanged outbox. The IMAP test covers parser and session behavior.
The two virtual exchanges verify hashes, queue status and clean shutdown.
The bridge adds SMTP submission and IMAP retrieval on the bench. A failure
exits nonzero. None qualifies a production mail endpoint or an RMS gateway.
