# First-use walkthrough

**Measured human participants: 0.** The three time targets are open. A clean-directory replay exercised every shell command on each homepage with Python 3.9.6, an empty executable search path and separate practice ledgers. Both runs observed the change to Birch, the excluded API endpoint, 14 imported events, a readable queue and a new report. The raw timings cover subprocesses only. Downloading, reading, finding Python and interpreting the output require a first-time participant. [Commands, stdout and elapsed times](walkthrough.json)

## Run one complete participant session

Recruit a consenting first-time user and record the exact candidate commit, language, platform and prior CLI experience. Give them the corresponding homepage and a machine with Python 3.9+. Start one cumulative clock when the page first appears. Let them browse, run the example and explain what happened without coaching. A facilitator timestamps each observation and keeps their words, command output and any obstacle. Pause transcription after the session to avoid adding typing time to spoken answers.

| Target from opening the page | Observable result | Human result |
|---|---|---|
| 30 seconds | Explains in their own words why multiple projects share the queue and who releases the next project. | Unmeasured |
| 2 minutes | Traces worker → frozen evidence → named reviewer → next head, and explains what happens after an uncertain resource return. | Unmeasured |
| 10 minutes | Independently runs the offline example, points out Atlas’s return and subsequent acceptance, and identifies Birch as the new head. | Unmeasured |

Record elapsed seconds, independently correct/incorrect, assistance, failures and quotations separately for each checkpoint. Keep incomplete sessions in the denominator. Record any provider call or accidental real task as an incident and stop that session. The coordinator can run the technical replay again with the command below.

```sh
python3 -S evaluation/check_walkthrough.py
```
