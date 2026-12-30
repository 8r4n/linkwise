# A prospective independent comparison

This is a proposed study design. No external replication has been claimed.
First extract the [release](https://github.com/8r4n/linkwise/releases/tag/research-bw500-1.0)
on another computer, check both digest lists, follow [the build guide](README.md)
and retain the commands, OS, CPU, compiler and library versions, numerical
thread count, results and deviations. Report which checks were possible.
An agreement on synthetic examples does not independently verify a field frame.

## Freeze the design before collecting outcomes

1. Register one pair of independent GPS-tagged I/Q receivers, a fixed
   Level 1 mode, nominal frequency, receiver gain settings, schedule and
   analysis revision. A third station is a predeclared secondary arm.
   Use separate calibration observations to select a weak, comparable
   pair within 3 dB and name the stronger baseline before scoring. Keep
   the calibration observations out of the trial. A single audio feed
   permits a separate decode check only.
2. Plan 100 distinct scheduled frames in ten sessions of ten. Use unique
   payloads and precommit their control bytes and body hashes. Space
   midpoints at least 70 seconds apart. Stop after the scheduled trials
   or a safety or permission stop. Log missing visits without replacement.
   Never stop on favorable results. This pilot estimates uncertainty and
   has no guaranteed power to detect a small effect.
3. Collect only permitted observations. Confirm common timing, tuning,
   gain history, no missing packets, no clipping and clean coverage of
   all nine windows in [the field specification](field/README.md).
   Flag changes above ±3 dB relative to calibration in any background
   window. Record each exclusion before revealing message truth. Count
   the complete schedule, the number eligible and each reason separately.
4. Use fixed pilot acquisition and the frozen HF cross-ambiguity rule.
   Keep the individual fits. Record unresolved ambiguity as a failure
   of that processing arm. Weight the primary coherent sum by estimated
   channel and inverse calibration noise. Freeze weights before scoring.
   Report raw controls first. Predeclare separate blanked and common-time
   comparisons, retaining the raw exclusion. Do not fit to expected bytes.
5. Hide reference contents until every acquisition and decode decision
   has been committed. Count exact only on valid CRC, correct control and
   every payload byte. Retain wrong CRC-valid bodies and disagreements.
   Score the combined arm, both individual arms and the union of individual
   successes. A rescue means only the combination is exact. A loss means
   at least one individual is exact and the combination fails.

## Analysis and reporting

Primary endpoint is the paired difference in exact-frame proportion
between the coherent sum and the prespecified stronger site on eligible
trials. Also show the realized best individual, the individual union,
rescues minus losses, wrong outputs, no-frame cases and exclusions.
Provide a sensitivity table counting all missed or ineligible attempts
as failures. Report uncertainty with a paired session bootstrap using
10,000 draws with replacement and seed 6122801, retaining complete
sessions and the 2.5th and 97.5th percentiles. Report empty draws.
Ten sessions give limited precision. Repeat on other paths before
generalizing. Show SNR and SNDR changes separately from delivery outcomes.

An optional timing study needs shared oscillator evidence and simultaneous
60 kHz recordings at both sites. Predeclare identification, amplitude,
phase residual and cycle-slip thresholds on separate calibration data
before enrollment. If thresholds are unset or either site fails, label
the timing comparison unscored. Keep the same HF events for the assisted
and HF-only arms. Remove LF arrays entirely in the HF control. The public
Level 1 tool implements HF replay only. The paired LF comparison here
is prospective and needs a qualified field timing estimator.

Share only cleared inputs and reports. A useful discrepancy record
includes archive digest, environment, command, first divergent event,
expected and actual results, rejected cases and any deviations.
